# /vipxpert_minimal_os/src/apps/voice_eyes_app.py
import os
import re
import sys
import json
import math
import time
import random
import asyncio
import threading
import subprocess
import urllib.request
from src.ui.base_app import BaseApp
from src.ui.components import ListMenuApp, TextInputModal, scroll_text


class VoiceSTTService:
    """Shared isolated Vosk + parec subprocess manager supporting foreground, background, and boot-time listening."""

    BASE_DIR = "/home/vipxpert/vipxpert_minimal_os"
    # Comment (constraint): Keep vosk-model-small-en-us-0.15 first on Cortex-A53 so AcceptWaveform stays <25ms per chunk and leaves headroom for llama-server.
    MODEL_PATHS = (
        f"{BASE_DIR}/models/vosk-model-small-en-us-0.15",
        f"{BASE_DIR}/models/vosk-model-en-us-0.22-lgraph",
    )
    LLM_DIR = f"{BASE_DIR}/models/llm"
    LLAMA_BIN = f"{BASE_DIR}/bin/llama-server"
    PIPER_BIN = f"{BASE_DIR}/venv/bin/piper"
    PIPER_MODEL = f"{BASE_DIR}/models/piper/en_US-lessac-low.onnx"
    LLM_PORT = 8081
    NOISE_WORDS = frozenset({"the", "a", "an", "uh", "um", "huh", "hm", "hmm", "ah", "oh"})

    def __init__(self, ui_manager, db):
        self.ui = ui_manager
        self.db = db
        self._proc = None
        self._llm_proc = None
        self._llm_model_loaded = None
        self._llm_busy = False
        self._streaming = False
        self._speaking = False
        self._muted = False
        self._gen_id = 0
        self._tts_procs = None
        self._last_tts_end = 0.0
        self._history = []
        self._last_chat_ts = 0.0
        self._active_until = 0.0
        self._wake_grammar_locked = False
        self._thread = None
        self._running = False
        self._ready = False
        self.rms_level = 0.0
        self.noise_floor = 0.22
        self.user_prompt_text = ""
        self.user_prompt_until = 0.0
        self.status_text = "Idle"
        self.status_until = 0.0
        self._piper_rate = None
        self.loop = None
        self._listener = None

    def _barge_in(self, preview_text: str = ""):
        """Abort active LLM streaming/TTS playback and clear displayed AI text immediately when the user speaks."""
        self._gen_id += 1
        self._streaming = False
        self._llm_busy = False
        self._speaking = False
        procs = self._tts_procs
        self._tts_procs = None
        if procs:
            for p in procs:
                if p is not None:
                    try:
                        p.terminate()
                    except Exception:
                        pass
        if preview_text:
            self.status_text = f"~ {preview_text}"
            self.status_until = time.monotonic() + 2.0
        else:
            self.status_text = "Listening..."
            self.status_until = time.monotonic() + 1.5
        if self._listener:
            try:
                self._listener(self.status_text, "idle", 1.2)
            except Exception:
                pass

    @property
    def is_running(self) -> bool:
        return self._running and self._proc is not None and self._proc.poll() is None

    def set_listener(self, cb):
        self._listener = cb

    def get_gain(self) -> float:
        try:
            return max(0.5, min(10.0, float(self.db.get_setting("voice_stt_gain", "2.0"))))
        except Exception:
            return 2.0

    def get_name(self) -> str:
        name = (self.db.get_setting("voice_name", "Echo") or "Echo").strip()
        return name if name else "Echo"

    def get_mode(self) -> str:
        m = (self.db.get_setting("voice_mode", "wake") or "wake").strip().lower()
        return m if m in ("wake", "judge", "always") else "wake"

    def get_noise_floor(self) -> float:
        try:
            return max(0.03, min(0.65, float(self.db.get_setting("voice_noise_floor", "0.10"))))
        except Exception:
            return 0.10

    def is_voice_gate_enabled(self) -> bool:
        return self.db.get_setting("voice_gate_enabled", "0") == "1"

    def list_llm_models(self) -> list:
        models = ["Off"]
        if os.path.isdir(self.LLM_DIR):
            for fn in sorted(os.listdir(self.LLM_DIR)):
                if fn.endswith(".gguf"):
                    models.append(fn)
        return models

    def get_llm_model(self) -> str:
        avail = self.list_llm_models()
        default = "LFM2.5-350M-Q4_K_M.gguf" if "LFM2.5-350M-Q4_K_M.gguf" in avail else "Off"
        cur = self.db.get_setting("voice_llm_model", default)
        return cur if cur in avail else default

    def _start_llm(self):
        model_name = self.get_llm_model()
        if model_name == "Off" or not os.path.isfile(self.LLAMA_BIN):
            self._stop_llm()
            return
        model_path = os.path.join(self.LLM_DIR, model_name)
        if not os.path.isfile(model_path):
            self._stop_llm()
            return
        if self._llm_proc is not None and self._llm_proc.poll() is None and self._llm_model_loaded == model_name:
            return
        self._stop_llm()
        try:
            self._llm_proc = subprocess.Popen(
                [
                    "taskset", "-c", "0-2",
                    self.LLAMA_BIN,
                    "-m", model_path,
                    "--host", "127.0.0.1",
                    "--port", str(self.LLM_PORT),
                    "-c", "1024",
                    "-t", "3",
                    "--no-webui",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            self._llm_model_loaded = model_name
        except Exception:
            self._llm_proc = None
            self._llm_model_loaded = None

    def _stop_llm(self):
        proc = self._llm_proc
        self._llm_proc = None
        self._llm_model_loaded = None
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    def start(self, loop=None):
        if loop is not None:
            self.loop = loop
        if self.is_running:
            self._start_llm()
            return
        self.stop()
        self._running = True
        self._ready = False
        self.status_text = "Loading STT..."
        self._start_llm()
        self._thread = threading.Thread(target=self._worker_loop, daemon=True)
        self._thread.start()

    def set_muted(self, muted: bool):
        self._muted = bool(muted)
        if self._muted:
            self.rms_level = 0.0
        proc = self._proc
        if proc is not None and proc.poll() is None and proc.stdin is not None:
            try:
                proc.stdin.write(json.dumps({"mute": self._muted}) + "\n")
                proc.stdin.flush()
            except Exception:
                pass

    def set_wake_grammar(self, wake_only: bool):
        self._wake_grammar_locked = bool(wake_only)
        proc = self._proc
        if proc is None or proc.poll() is not None or proc.stdin is None:
            return
        # Comment (constraint): Passing "[]" to KaldiRecognizer.SetGrammar locks Vosk to a 0-word empty grammar; use "" to recreate an unconstrained KaldiRecognizer from the resident model.
        if wake_only:
            n = self.get_name().lower()
            phrases = [f"hey {n}", f"hello {n}", f"hi {n}", f"yo {n}", f"ok {n}", f"okay {n}", n, "[unk]"]
            g_str = json.dumps(phrases)
        else:
            g_str = ""
        try:
            proc.stdin.write(json.dumps({"grammar": g_str}) + "\n")
            proc.stdin.flush()
        except Exception:
            pass

    def stop(self):
        self._running = False
        self._ready = False
        self._muted = False
        self._barge_in()
        self._stop_llm()
        proc = self._proc
        self._proc = None
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=1.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        t = self._thread
        self._thread = None
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=1.0)
        self.rms_level = 0.0
        self.status_text = "Stopped"

    def _worker_loop(self):
        model_path = next((p for p in self.MODEL_PATHS if os.path.isdir(p)), None)
        if not model_path:
            self.status_text = "Model missing"
            self._running = False
            return

        gain = self.get_gain()
        # Comment (constraint): Isolate Vosk (~500MB C++ Kaldi heap) + parec inside a child subprocess so terminating it returns 100% of RAM to the OS instead of retaining glibc arenas in vipxpert_os.
        # Comment (invariant): vip_mic_bus is a PipeWire null-audio-sink; capture its live audio via parec --device=vip_mic_bus.monitor (raw s16le PCM, no WAV header). Service runs as User=vipxpert, so call parec directly (only use runuser if root).
        worker_code = (
            "import os, sys, json, math, array, base64, collections, threading, subprocess, vosk\n"
            "vosk.SetLogLevel(-1)\n"
            "model = vosk.Model(sys.argv[1])\n"
            "rec = vosk.KaldiRecognizer(model, 16000)\n"
            "gain = float(sys.argv[2])\n"
            "init_floor = min(0.22, float(sys.argv[3])) if len(sys.argv) > 3 else 0.12\n"
            "env = os.environ.copy()\n"
            "env.setdefault('XDG_RUNTIME_DIR', '/run/user/1000')\n"
            # Comment (invariant): PulseAudio parec requires 'float32ne' (not 'f32le') to stream raw 32-bit float PCM without exiting.
            # Comment (decision): Capture native 48kHz stereo, strip <120Hz laptop-fan airflow buffeting with a 1-pole HPF, auto-select the quieter-floor mic channel (FR vs FL), and stream continuously into Kaldi so online CMVN tracks room noise without chopping consonants.
            "cmd = ['parec', '--device=vip_mic_bus.monitor', '--format=float32ne', '--rate=48000', '--channels=2', '--latency-msec=25']\n"
            "if os.geteuid() == 0:\n"
            "    cmd = ['runuser', '-u', 'vipxpert', '--', 'env', 'XDG_RUNTIME_DIR=/run/user/1000'] + cmd\n"
            "p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env, bufsize=0)\n"
            "state = {'muted': False, 'hangover': 0, 'speech_frames': 0, 'need_reset': False, 'floor': init_floor, 'pending_grammar': None, 'eof': False}\n"
            "q = collections.deque(maxlen=300)\n"
            "q_cond = threading.Condition()\n"
            "io_lock = threading.Lock()\n"
            "preroll = collections.deque(maxlen=8)\n"
            "utt_pcm = collections.deque(maxlen=250)\n"
            "def _emit(obj):\n"
            "    with io_lock:\n"
            "        print(json.dumps(obj), flush=True)\n"
            "def _clean(s):\n"
            "    return ' '.join(w for w in (s or '').strip().lower().split() if w != '[unk]')\n"
            "def _ctrl():\n"
            "    for line in sys.stdin:\n"
            "        try:\n"
            "            c = json.loads(line)\n"
            "            if 'mute' in c:\n"
            "                state['muted'] = bool(c['mute'])\n"
            "                state['hangover'] = 0\n"
            "                state['speech_frames'] = 0\n"
            "                preroll.clear()\n"
            "                state['need_reset'] = True\n"
            "                with q_cond:\n"
            "                    q.clear()\n"
            "                    q_cond.notify()\n"
            "            if 'grammar' in c:\n"
            "                state['pending_grammar'] = c['grammar']\n"
            "                state['hangover'] = 0\n"
            "                state['speech_frames'] = 0\n"
            "                preroll.clear()\n"
            "                state['need_reset'] = True\n"
            "                with q_cond:\n"
            "                    q.clear()\n"
            "                    q_cond.notify()\n"
            "        except Exception:\n"
            "            pass\n"
            "def _reader():\n"
            "    hp_x = 0.0\n"
            "    hp_y = 0.0\n"
            "    cal_frames = 0\n"
            "    cal_buf = []\n"
            "    try:\n"
            "        while True:\n"
            "            # 40ms stereo float32 @ 48kHz = 1920 frames * 2 ch * 4 bytes = 15360 bytes\n"
            "            raw = p.stdout.read(15360)\n"
            "            if not raw:\n"
            "                break\n"
            "            if state['muted']:\n"
            "                continue\n"
            "            n_pairs = len(raw) // 8\n"
            "            if n_pairs < 6:\n"
            "                continue\n"
            "            f_arr = array.array('f')\n"
            "            f_arr.frombytes(raw[:n_pairs * 8])\n"
            "            fl = f_arr[0::2]\n"
            "            fr = f_arr[1::2]\n"
            "            # 5-tap anti-aliased FIR low-pass + 3:1 decimation (48kHz -> 16kHz) + 120Hz 1-pole wind/fan HPF (alpha=0.954)\n"
            "            fl16 = []\n"
            "            fr16 = []\n"
            "            sq_fl = 0.0\n"
            "            sq_fr = 0.0\n"
            "            hp_fl_x = state.get('hp_fl_x', 0.0)\n"
            "            hp_fl_y = state.get('hp_fl_y', 0.0)\n"
            "            hp_fr_x = state.get('hp_fr_x', 0.0)\n"
            "            hp_fr_y = state.get('hp_fr_y', 0.0)\n"
            "            for i in range(2, n_pairs - 2, 3):\n"
            "                xl = 0.1 * fl[i - 2] + 0.25 * fl[i - 1] + 0.3 * fl[i] + 0.25 * fl[i + 1] + 0.1 * fl[i + 2]\n"
            "                yl = 0.954 * (hp_fl_y + xl - hp_fl_x)\n"
            "                hp_fl_x, hp_fl_y = xl, yl\n"
            "                fl16.append(yl)\n"
            "                sq_fl += yl * yl\n"
            "                xr = 0.1 * fr[i - 2] + 0.25 * fr[i - 1] + 0.3 * fr[i] + 0.25 * fr[i + 1] + 0.1 * fr[i + 2]\n"
            "                yr = 0.954 * (hp_fr_y + xr - hp_fr_x)\n"
            "                hp_fr_x, hp_fr_y = xr, yr\n"
            "                fr16.append(yr)\n"
            "                sq_fr += yr * yr\n"
            "            state['hp_fl_x'], state['hp_fl_y'] = hp_fl_x, hp_fl_y\n"
            "            state['hp_fr_x'], state['hp_fr_y'] = hp_fr_x, hp_fr_y\n"
            "            n16 = max(1, len(fl16))\n"
            "            rms_fl_raw = math.sqrt(sq_fl / n16)\n"
            "            rms_fr_raw = math.sqrt(sq_fr / n16)\n"
            "            # Calibrate 1.2s (30 frames) to pick whichever mic channel has less fan/airflow noise and normalize its level\n"
            "            if cal_frames < 30:\n"
            "                cal_frames += 1\n"
            "                cal_buf.append((rms_fl_raw, rms_fr_raw))\n"
            "                s_fl = sorted(x[0] for x in cal_buf)\n"
            "                s_fr = sorted(x[1] for x in cal_buf)\n"
            "                med_fl = s_fl[len(s_fl) // 2]\n"
            "                med_fr = s_fr[len(s_fr) // 2]\n"
            "                if med_fr < med_fl * 0.85:\n"
            "                    state['ch_mode'] = 'FR'\n"
            "                    state['ch_boost'] = min(3.0, max(1.2, med_fl / max(med_fr, 1e-4)))\n"
            "                    med_sel = med_fr * state['ch_boost']\n"
            "                elif med_fl < med_fr * 0.85:\n"
            "                    state['ch_mode'] = 'FL'\n"
            "                    state['ch_boost'] = 1.0\n"
            "                    med_sel = med_fl\n"
            "                else:\n"
            "                    state['ch_mode'] = 'MONO'\n"
            "                    state['ch_boost'] = 1.0\n"
            "                    med_sel = 0.5 * (med_fl + med_fr)\n"
            "                state['floor'] = min(0.35, max(0.04, med_sel * gain * 8.0))\n"
            "                _emit({'rms': round(state['floor'], 3), 'thresh': round(min(0.55, state['floor'] * 1.45 + 0.03), 3)})\n"
            "                continue\n"
            "            ch_mode = state.get('ch_mode', 'FR')\n"
            "            ch_boost = state.get('ch_boost', 2.2)\n"
            "            if ch_mode == 'FR':\n"
            "                sel = fr16\n"
            "                rms_raw = rms_fr_raw\n"
            "            elif ch_mode == 'FL':\n"
            "                sel = fl16\n"
            "                rms_raw = rms_fl_raw\n"
            "            else:\n"
            "                sel = [0.5 * (a + b) for a, b in zip(fl16, fr16)]\n"
            "                rms_raw = math.sqrt(sum(y * y for y in sel) / n16)\n"
            "            peak = max((abs(y) for y in sel), default=0.0)\n"
            "            rms = min(1.0, rms_raw * gain * ch_boost * 8.0)\n"
            "            stt_gain = max(0.5, gain * ch_boost)\n"
            "            if peak * stt_gain > 0.92 and peak > 1e-6:\n"
            "                stt_gain = 0.92 / peak\n"
            "            s16 = array.array('h', (int(max(-32767, min(32767, y * stt_gain * 32767.0))) for y in sel)).tobytes()\n"
            "            thresh = min(0.55, max(0.07, state['floor'] * 1.45 + 0.03))\n"
            "            msg = {'rms': round(rms, 3), 'thresh': round(thresh, 3)}\n"
            "            if rms >= thresh:\n"
            "                with q_cond:\n"
            "                    state['hangover'] = 22\n"
            "                    state['speech_frames'] += 1\n"
            "                    if state['speech_frames'] >= 2:\n"
            "                        state['had_speech'] = True\n"
            "                        if state['speech_frames'] == 2:\n"
            "                            msg['speech_active'] = True\n"
            "                    q.append((s16, False, bool(state.get('had_speech', False))))\n"
            "                    q_cond.notify()\n"
            "            elif state['hangover'] > 0:\n"
            "                with q_cond:\n"
            "                    state['hangover'] -= 1\n"
            "                    is_end = (state['hangover'] == 0)\n"
            "                    had_sp = bool(state.get('had_speech', False))\n"
            "                    if is_end:\n"
            "                        state['speech_frames'] = 0\n"
            "                        state['had_speech'] = False\n"
            "                    q.append((s16, is_end, had_sp))\n"
            "                    q_cond.notify()\n"
            "            else:\n"
            "                state['speech_frames'] = 0\n"
            "                state['floor'] = min(0.35, max(0.04, state['floor'] * 0.94 + rms * 0.06))\n"
            "                # Feed continuous background frames into Kaldi so online CMVN tracks room/fan noise without chopping consonants\n"
            "                with q_cond:\n"
            "                    q.append((s16, False, False))\n"
            "                    q_cond.notify()\n"
            "            _emit(msg)\n"
            "    finally:\n"
            "        with q_cond:\n"
            "            state['eof'] = True\n"
            "            q_cond.notify()\n"
            "threading.Thread(target=_ctrl, daemon=True).start()\n"
            "threading.Thread(target=_reader, daemon=True).start()\n"
            "_emit({'ready': True})\n"
            "try:\n"
            "    while True:\n"
            "        with q_cond:\n"
            "            while not q and not state['eof'] and not state['need_reset'] and state['pending_grammar'] is None:\n"
            "                q_cond.wait(timeout=0.25)\n"
            "            if not q and state['eof']:\n"
            "                break\n"
            "            batch = []\n"
            "            while q:\n"
            "                batch.append(q.popleft())\n"
            "        if state['pending_grammar'] is not None:\n"
            "            g = state['pending_grammar']\n"
            "            state['pending_grammar'] = None\n"
            "            try:\n"
            "                rec = vosk.KaldiRecognizer(model, 16000)\n"
            "                if g:\n"
            "                    rec.SetGrammar(g)\n"
            "            except Exception:\n"
            "                pass\n"
            "        if state['need_reset']:\n"
            "            state['need_reset'] = False\n"
            "            utt_pcm.clear()\n"
            "            rec.Reset()\n"
            "        if state['muted'] or not batch:\n"
            "            continue\n"
            "        pcm_chunk = b''.join(frame for frame, _, _ in batch)\n"
            "        is_end = any(end_flag for _, end_flag, _ in batch)\n"
            "        had_sp = any(sp_flag for _, _, sp_flag in batch)\n"
            "        if had_sp:\n"
            "            for frame, _, _ in batch:\n"
            "                utt_pcm.append(frame)\n"
            "        msg = {}\n"
            "        if rec.AcceptWaveform(pcm_chunk):\n"
            "            t = _clean(json.loads(rec.Result()).get('text'))\n"
            "            if t and had_sp:\n"
            "                msg['text'] = t\n"
            "                msg['b64'] = base64.b64encode(b''.join(utt_pcm)).decode('ascii')\n"
            "            utt_pcm.clear()\n"
            "        elif is_end:\n"
            "            t = _clean(json.loads(rec.FinalResult()).get('text'))\n"
            "            if t and had_sp:\n"
            "                msg['text'] = t\n"
            "                msg['b64'] = base64.b64encode(b''.join(utt_pcm)).decode('ascii')\n"
            "            utt_pcm.clear()\n"
            "        elif had_sp:\n"
            "            pt = _clean(json.loads(rec.PartialResult()).get('partial'))\n"
            "            if pt:\n"
            "                msg['partial'] = pt\n"
            "        if msg:\n"
            "            _emit(msg)\n"
            "finally:\n"
            "    try: p.terminate()\n"
            "    except Exception: pass\n"
        )

        try:
            noise_floor = self.get_noise_floor()
            self._proc = subprocess.Popen(
                ["taskset", "-c", "0-2", sys.executable, "-u", "-c", worker_code, model_path, f"{gain:.2f}", f"{noise_floor:.3f}"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                bufsize=1,
            )
        except Exception:
            self.status_text = "STT start failed"
            self._running = False
            return

        while self._running and self._proc and self._proc.stdout:
            line = self._proc.stdout.readline()
            if not line:
                break
            try:
                msg = json.loads(line)
            except Exception:
                continue
            if msg.get("ready"):
                self._ready = True
                mode = self.get_mode()
                if mode == "wake":
                    self.set_wake_grammar(True)
                    self.status_text = f"Say Hey {self.get_name()}"
                else:
                    self.set_wake_grammar(False)
                    self.status_text = "Judging..." if mode == "judge" else "Listening..."
                continue
            if self.get_mode() == "wake" and not self._llm_busy and self._active_until > 0.0 and time.monotonic() > self._active_until:
                self._active_until = 0.0
                self.set_wake_grammar(True)
                self.status_text = f"Say Hey {self.get_name()}"
                self.status_until = time.monotonic() + 2.5
                if self._listener:
                    try:
                        self._listener(self.status_text, "idle", 1.0)
                    except Exception:
                        pass
            if self._muted:
                self.rms_level = 0.0
                continue
            now = time.monotonic()
            rms = float(msg.get("rms", 0.0))
            thresh = float(msg.get("thresh", 0.18))
            self.rms_level = rms
            self.noise_floor = thresh

            # Require stronger vocal onset during active TTS speaker output to avoid acoustic echo self-triggering
            if self._speaking:
                user_talking = (rms >= max(thresh * 1.65, 0.36)) and (bool(msg.get("speech_active")) or bool(msg.get("partial")) or bool(msg.get("text")))
            elif now - self._last_tts_end < 0.25:
                user_talking = False
            else:
                user_talking = bool(msg.get("speech_active")) or bool(msg.get("partial")) or bool(msg.get("text"))

            mode = self.get_mode()
            active_conv = (
                (mode != "wake")
                or (not self._wake_grammar_locked)
                or (now <= self._active_until)
                or self._llm_busy
                or self._streaming
                or self._speaking
            )
            pt = (msg.get("partial") or "").replace("[unk]", "").strip()
            txt = (msg.get("text") or "").replace("[unk]", "").strip()

            if user_talking and active_conv and (self._llm_busy or self._streaming or self._speaking or now < self.status_until):
                self._barge_in(preview_text=pt or txt)

            if txt:
                raw_utt = b""
                if msg.get("b64"):
                    try:
                        import base64
                        raw_utt = base64.b64decode(msg["b64"])
                    except Exception:
                        raw_utt = b""
                self._queue_voice_fragment(txt, raw_utt)
            elif pt and active_conv and not self._llm_busy and not self._speaking:
                pending_prefix = " ".join(getattr(self, "_utt_parts", []))
                preview = f"{pending_prefix} {pt}".strip() if pending_prefix else pt
                self.user_prompt_text = f"~ {preview}"
                self.user_prompt_until = time.monotonic() + 3.0

    def _queue_voice_fragment(self, text: str, raw_pcm: bytes = b""):
        if self._speaking:
            return
        now = time.monotonic()
        if not hasattr(self, "_utt_lock"):
            self._utt_lock = threading.Lock()
            self._utt_parts = []
            self._utt_pcm_buf = bytearray()
            self._utt_timer = None
        with self._utt_lock:
            self._utt_parts.append(text.strip())
            if raw_pcm:
                self._utt_pcm_buf.extend(raw_pcm)
            merged = " ".join(p for p in self._utt_parts if p).strip()
            self.user_prompt_text = f"> {merged}"
            self.user_prompt_until = now + 18.0
            if self._utt_timer is not None:
                try:
                    self._utt_timer.cancel()
                except Exception:
                    pass
            # Immediate dispatch for short direct media commands or wake-only call; 0.85s coalesce window for full sentences
            words = merged.lower().split()
            name_l = self.get_name().lower()
            is_wake_only = (len(words) <= 2 and name_l in words)
            is_cmd = merged.lower() in ("play", "resume", "pause", "stop", "next", "skip", "previous", "back", "volume up", "volume down", "louder", "quieter", "home", "dashboard", "music", "settings")
            delay = 0.05 if (is_wake_only or is_cmd) else 1.10
            t = threading.Timer(delay, self._flush_voice_utterance)
            t.daemon = True
            self._utt_timer = t
            t.start()

    def _flush_voice_utterance(self):
        with self._utt_lock:
            merged = " ".join(p for p in self._utt_parts if p).strip()
            raw_pcm = bytes(self._utt_pcm_buf)
            self._utt_parts.clear()
            self._utt_pcm_buf.clear()
            self._utt_timer = None
        if merged:
            self._dispatch_voice_text(merged, raw_pcm)

    def _dispatch_voice_text(self, text: str, raw_pcm: bytes = b""):
        if self._speaking:
            return
        now = time.monotonic()

        if self.is_voice_gate_enabled() and raw_pcm:
            try:
                raw_p = self.db.get_setting("voice_profile_vec", "")
                profile = json.loads(raw_p) if raw_p else None
            except Exception:
                profile = None
            if profile:
                vec = extract_voiceprint(raw_pcm)
                if vec is not None:
                    score = voiceprint_similarity(profile, vec)
                    if score < 0.72:
                        self.status_text = f"Voice Gate ({int(score * 100)}%)"
                        self.status_until = now + 1.8
                        return

        self.user_prompt_text = f"> {text}"
        self.user_prompt_until = now + max(14.0, min(25.0, len(text) * 0.20 + 10.0))

        def _dispatch(coro):
            if self.loop and not self.loop.is_closed():
                asyncio.run_coroutine_threadsafe(coro, self.loop)

        mood = None
        mood_dur = 2.0
        handled = True
        if any(w in text for w in ("play", "resume")):
            mood, mood_dur = "happy", 2.5
            _dispatch(self.ui.media_arbiter.send_action("Play"))
        elif any(w in text for w in ("pause", "stop")):
            mood, mood_dur = "sleepy", 2.5
            _dispatch(self.ui.media_arbiter.send_action("Pause"))
        elif any(w in text for w in ("next", "skip")):
            mood, mood_dur = "wink", 1.8
            _dispatch(self.ui.media_arbiter.send_action("Next"))
        elif any(w in text for w in ("previous", "back")):
            mood, mood_dur = "wink", 1.8
            _dispatch(self.ui.media_arbiter.send_action("Previous"))
        elif "volume up" in text or "louder" in text:
            mood, mood_dur = "surprised", 2.0
            _dispatch(self.ui.adjust_pi_volume(5))
        elif "volume down" in text or "quieter" in text:
            mood, mood_dur = "idle", 2.0
            _dispatch(self.ui.adjust_pi_volume(-5))
        elif "home" in text or "dashboard" in text:
            _dispatch(self.ui.switch_app("home"))
        elif "music" in text:
            _dispatch(self.ui.switch_app("music_app"))
        elif "voice match" in text:
            _dispatch(self.ui.switch_app("voice_match"))
        elif "settings" in text:
            _dispatch(self.ui.switch_app("voice_eyes_settings"))
        else:
            handled = False
            if any(w in text for w in ("hello", "hi", "happy", "good")):
                mood, mood_dur = "happy", 3.0
            elif "sleep" in text or "tired" in text:
                mood, mood_dur = "sleepy", 4.0
            else:
                mood, mood_dur = "surprised", 1.2

        if self._listener:
            try:
                self._listener(text, mood, mood_dur)
            except Exception:
                pass

        if not handled and self.get_llm_model() != "Off" and not self._llm_busy:
            clean = text.strip().lower()
            if len(clean) < 2 or clean in self.NOISE_WORDS:
                return
            mode = self.get_mode()
            name_l = self.get_name().lower()
            woke = False
            prompt_text = text.strip()

            # Check for wake-word addressing (e.g. "hey echo ...", "hello echo", "hi echo", "echo ...")
            if name_l and name_l in clean:
                woke = True
                stripped = re.sub(rf"\b(hey|hello|hi|yo|ok|okay)\s+{re.escape(name_l)}\b", "", clean).strip()
                stripped = re.sub(rf"\b{re.escape(name_l)}\b", "", stripped).strip(" ,.!?")
                prompt_text = stripped if stripped else f"Hi {self.get_name()}!"

            if mode == "wake":
                if woke:
                    was_locked = self._wake_grammar_locked
                    self._active_until = now + 45.0
                    if was_locked:
                        self.set_wake_grammar(False)
                        self.status_text = f"{self.get_name()} listening..."
                        self.status_until = now + 4.0
                        if self._listener:
                            try:
                                self._listener(f"{self.get_name()} listening...", "excited", 2.5)
                            except Exception:
                                pass
                        return
                elif now > self._active_until:
                    # Ambient chatter outside active conversation window: ignore
                    return
                else:
                    if any(fw in clean for fw in ("goodbye", "bye", "see you", "never mind", "go to sleep", "stop listening")):
                        self._active_until = 0.0
                        self.set_wake_grammar(True)
                        self.status_text = f"Say Hey {self.get_name()}"
                        self.status_until = now + 3.0
                        if self._listener:
                            try:
                                self._listener("Bye!", "sleepy", 2.5)
                            except Exception:
                                pass
                        return
                    self._active_until = now + 45.0
                threading.Thread(target=self._ask_llm_and_speak, args=(prompt_text, "chat"), daemon=True).start()
            elif mode == "judge":
                # Hover and judge overheard snippets out of context (skip tiny 1-word blips unless addressed)
                if not woke and len(clean.split()) < 3:
                    return
                threading.Thread(target=self._ask_llm_and_speak, args=(prompt_text, "judge"), daemon=True).start()
            else:
                threading.Thread(target=self._ask_llm_and_speak, args=(prompt_text, "chat"), daemon=True).start()

    def _ask_llm_and_speak(self, prompt: str, persona: str = "chat"):
        self._gen_id += 1
        gen_id = self._gen_id
        self._llm_busy = True
        self._streaming = False
        try:
            now = time.monotonic()
            if now - self._last_chat_ts > 90.0:
                self._history.clear()
            self._last_chat_ts = now

            self.status_text = "Thinking..."
            self.status_until = now + 20.0
            if self._listener:
                try:
                    self._listener("Thinking...", "thinking", 20.0)
                except Exception:
                    pass

            name = self.get_name()
            if persona == "judge":
                sys_prompt = (
                    f"You are {name}, a cheeky tiny OLED companion eavesdropping out of context. "
                    "Drop 1 funny, mildly judgmental sentence under 16 words, plain text only."
                )
            else:
                sys_prompt = (
                    f"You are {name}, a tiny cute offline OLED companion. "
                    "Reply in 1 short sentence, under 18 words, plain text only."
                )

            messages = [{"role": "system", "content": sys_prompt}]
            messages.extend(self._history[-8:])
            messages.append({"role": "user", "content": prompt})

            payload = json.dumps({
                "messages": messages,
                "max_tokens": 56,
                "temperature": 0.7,
                "stream": True,
                "cache_prompt": True,
                "chat_template_kwargs": {"enable_thinking": False},
            }).encode("utf-8")
            resp = None
            deadline = time.monotonic() + 6.5
            while True:
                if gen_id != self._gen_id:
                    return
                req = urllib.request.Request(
                    f"http://127.0.0.1:{self.LLM_PORT}/v1/chat/completions",
                    data=payload,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                try:
                    resp = urllib.request.urlopen(req, timeout=25.0)
                    break
                except Exception as exc:
                    code = getattr(exc, "code", None)
                    if time.monotonic() < deadline and (code == 503 or isinstance(exc, urllib.error.URLError)):
                        time.sleep(0.5)
                        continue
                    raise

            raw_buf = ""
            reply = ""
            with resp:
                for raw_line in resp:
                    if gen_id != self._gen_id:
                        return
                    line = raw_line.decode("utf-8", errors="ignore").strip()
                    if not line.startswith("data:"):
                        continue
                    chunk_str = line[5:].strip()
                    if chunk_str == "[DONE]":
                        break
                    try:
                        chunk_obj = json.loads(chunk_str)
                        delta = (chunk_obj.get("choices", [{}])[0].get("delta") or {}).get("content") or ""
                    except Exception:
                        delta = ""
                    if not delta:
                        continue
                    raw_buf += delta
                    cleaned = re.sub(r"<think>.*?</think>", "", raw_buf, flags=re.DOTALL)
                    if "<think>" in cleaned:
                        cleaned = cleaned.split("<think>", 1)[0]
                    live_txt = " ".join(cleaned.split())
                    if live_txt:
                        reply = live_txt
                        self._streaming = True
                        self.status_text = live_txt
                        self.status_until = time.monotonic() + 8.0

            self._streaming = False
            if gen_id != self._gen_id or not reply:
                return

            self._history.append({"role": "user", "content": prompt})
            self._history.append({"role": "assistant", "content": reply})
            if len(self._history) > 8:
                self._history = self._history[-8:]
            self._last_chat_ts = time.monotonic()

            self.status_text = reply
            self.status_until = time.monotonic() + max(5.0, min(14.0, len(reply) * 0.18 + 2.5))

            rl = reply.lower()
            if "?" in reply or any(w in rl for w in ("not sure", "sorry", "don't know", "confused")):
                mood = "confused"
            elif "!" in reply or any(w in rl for w in ("awesome", "great", "yay", "cool", "love")):
                mood = "excited"
            else:
                mood = "happy"

            tts_on = self.db.get_setting("voice_tts_enabled", "1") == "1"
            if self._listener:
                try:
                    self._listener(reply, "speaking" if tts_on else mood, 4.0)
                except Exception:
                    pass
            if tts_on:
                self._speak_piper(reply, gen_id)
                if gen_id == self._gen_id and self._listener:
                    try:
                        self._listener(reply, mood, 2.5)
                    except Exception:
                        pass
        except Exception:
            if gen_id == self._gen_id:
                self.status_text = "AI loading..."
                self.status_until = time.monotonic() + 2.5
                if self._listener:
                    try:
                        self._listener("AI loading...", "confused", 2.5)
                    except Exception:
                        pass
        finally:
            if gen_id == self._gen_id:
                if self.get_mode() == "wake" and self._active_until > 0.0:
                    last_reply = self._history[-1]["content"] if self._history else ""
                    ext = 60.0 if ("?" in last_reply or len(self._history) >= 4) else 45.0
                    self._active_until = time.monotonic() + ext
                self._streaming = False
                self._llm_busy = False

    def _get_piper_rate(self) -> int:
        if self._piper_rate is not None:
            return self._piper_rate
        rate = 16000
        cfg_path = f"{self.PIPER_MODEL}.json"
        if os.path.isfile(cfg_path):
            try:
                with open(cfg_path, "r", encoding="utf-8") as f:
                    rate = int((json.load(f).get("audio") or {}).get("sample_rate") or 16000)
            except Exception:
                rate = 16000
        self._piper_rate = rate
        return rate

    def _speak_piper(self, text: str, gen_id: int = 0):
        if gen_id and gen_id != self._gen_id:
            return
        if not (os.path.isfile(self.PIPER_BIN) and os.path.isfile(self.PIPER_MODEL)):
            return
        self._speaking = True
        p_tts = None
        p_play = None
        try:
            env = os.environ.copy()
            env.setdefault("XDG_RUNTIME_DIR", "/run/user/1000")
            p_tts = subprocess.Popen(
                [self.PIPER_BIN, "--model", self.PIPER_MODEL, "--output-raw"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env=env,
            )
            play_cmd = ["pw-cat", "--playback", "--rate", str(self._get_piper_rate()), "--channels", "1", "--format", "s16", "-"]
            if os.geteuid() == 0:
                play_cmd = ["runuser", "-u", "vipxpert", "--", "env", "XDG_RUNTIME_DIR=/run/user/1000"] + play_cmd
            p_play = subprocess.Popen(
                play_cmd,
                stdin=p_tts.stdout,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=env,
            )
            self._tts_procs = (p_tts, p_play)
            p_tts.stdout.close()
            p_tts.communicate(input=(text + "\n").encode("utf-8"), timeout=15.0)
            p_play.wait(timeout=15.0)
        except Exception:
            for p in (p_play, p_tts):
                if p is not None:
                    try:
                        p.kill()
                    except Exception:
                        pass
        finally:
            self._tts_procs = None
            self._last_tts_end = time.monotonic()
            self._speaking = False


def get_voice_stt_service(ui_manager, db) -> VoiceSTTService:
    svc = getattr(ui_manager, "_voice_stt_service", None)
    if svc is None:
        svc = VoiceSTTService(ui_manager, db)
        ui_manager._voice_stt_service = svc
    return svc


class VoiceEyesApp(BaseApp):
    """
    Standalone on-demand Expressive OLED Eyes + Offline Vosk Voice Companion.
    Zero CPU/mic drain when closed: PipeWire pw-record and Vosk load only in on_start()
    and are torn down cleanly in on_stop().
    """

    MODEL_PATHS = (
        "/home/vipxpert/vipxpert_minimal_os/models/vosk-model-en-us-0.22-lgraph",
        "/home/vipxpert/vipxpert_minimal_os/models/vosk-model-small-en-us-0.15",
    )
    MOODS = ["idle", "happy", "surprised", "sleepy", "wink"]

    def __init__(self, display, ui_manager, db):
        super().__init__(display)
        self.ui = ui_manager
        self.db = db

        self._running = False
        self._mic_enabled = True
        self._loop = None

        # Eye animation state
        # Comment (invariant): _draw_state() and 4/6 mood preview hotkeys read and write _status_until and _status_text; keep both initialized.
        self._mood = "idle"
        self._mood_until = 0.0
        self._status_text = ""
        self._status_until = 0.0
        self._gaze_x = 0.0
        self._gaze_y = 0.0
        self._target_gaze_x = 0.0
        self._target_gaze_y = 0.0
        self._next_saccade = 0.0
        self._blink_phase = 0.0
        self._next_blink = 0.0
        self._last_tick = time.monotonic()

    async def on_start(self):
        self._running = True
        self._opening_settings = False
        self._mic_enabled = True
        self._loop = asyncio.get_running_loop()
        self._svc = get_voice_stt_service(self.ui, self.db)
        self._svc.set_listener(self._on_voice_event)
        now = time.monotonic()
        self._last_tick = now
        self._next_blink = now + random.uniform(2.0, 4.5)
        self._next_saccade = now + random.uniform(1.2, 3.0)
        self._mood = "happy"
        self._mood_until = now + 1.5
        try:
            await self.ui.sync_mix_stream_volumes(relink=True)
        except Exception:
            pass
        if self._mic_enabled:
            self._svc.start(self._loop)
            self._svc.set_muted(False)
        await self.show_toast("C: Settings")
        self.ui.request_render()

    async def on_stop(self):
        self._running = False
        if getattr(self, "_svc", None):
            self._svc.set_listener(None)
            keep_bg = self.db.get_setting("voice_bg_on_exit", "0") == "1"
            if not keep_bg and not getattr(self, "_opening_settings", False):
                self._svc.stop()

    def _on_voice_event(self, text: str, mood: str, mood_dur: float):
        if self._running:
            self.ui.last_activity = time.time()
        if mood:
            self._mood = mood
            self._mood_until = time.monotonic() + mood_dur


    async def handle_key(self, action: str, key: str):
        if action in ("DOWN", "REPEAT"):
            if key == "2":
                await self.ui.adjust_pi_volume(2)
                return
            elif key == "8":
                await self.ui.adjust_pi_volume(-2)
                return

        if action != "CLICK":
            return

        if key in ("D", "*"):
            await self.ui.switch_app("app_selector")
            return
        elif key == "C":
            self._opening_settings = True
            await self.ui.switch_app("voice_eyes_settings")
            return
        elif key == "5":
            # Comment (invariant): Key 5 pauses/resumes mic capture via set_muted() while keeping Vosk and llama-server resident in RAM; unloading happens only in on_stop() on app suspend.
            self._mic_enabled = not self._mic_enabled
            self._status_text = ""
            self._status_until = 0.0
            svc = getattr(self, "_svc", None)
            if svc:
                if self._mic_enabled:
                    if not svc.is_running:
                        svc.start(self._loop)
                    svc.set_muted(False)
                else:
                    svc.set_muted(True)
            self.ui.request_render()
            return
        elif key == "6":
            idx = (self.MOODS.index(self._mood) + 1) % len(self.MOODS) if self._mood in self.MOODS else 0
            self._mood = self.MOODS[idx]
            self._mood_until = time.monotonic() + 4.0
            self._status_text = f"Mood: {self._mood}"
            self._status_until = time.monotonic() + 2.0
            self.ui.request_render()
            return
        elif key == "4":
            idx = (self.MOODS.index(self._mood) - 1) % len(self.MOODS) if self._mood in self.MOODS else 0
            self._mood = self.MOODS[idx]
            self._mood_until = time.monotonic() + 4.0
            self._status_text = f"Mood: {self._mood}"
            self._status_until = time.monotonic() + 2.0
            self.ui.request_render()
            return

    async def update(self):
        if self._running and self._mic_enabled:
            self.ui.last_activity = time.time()
        self.ui.request_render()

    def _draw_state(self):
        now = time.monotonic()
        dt = min(0.1, max(0.001, now - self._last_tick))
        self._last_tick = now

        # Keep compositor smoothly animating at frame_interval while app is open
        self.display.has_active_marquee = True

        # Keep display awake while actively conversing, thinking, speaking, or receiving above-floor speech
        svc = getattr(self, "_svc", None)
        floor_th = getattr(svc, "noise_floor", 0.18) if svc else 0.18
        net_rms = max(0.0, (svc.rms_level - floor_th) / max(0.25, 1.0 - floor_th)) if svc else 0.0
        if self._running and svc and (svc._llm_busy or svc._speaking or (self._mic_enabled and net_rms > 0.08)):
            self.ui.last_activity = time.time()

        # Reset timed moods and local status preview back to idle
        if self._mood != "idle" and self._mood_until > 0 and now > self._mood_until:
            self._mood = "idle"
        if self._status_until > 0 and now > self._status_until:
            self._status_until = 0.0
            self._status_text = ""

        # Smooth gaze saccades
        if now >= self._next_saccade:
            self._target_gaze_x = random.uniform(-6.0, 6.0)
            self._target_gaze_y = random.uniform(-3.0, 3.0)
            self._next_saccade = now + random.uniform(1.2, 3.2)
        lerp = min(1.0, dt * 8.0)
        self._gaze_x += (self._target_gaze_x - self._gaze_x) * lerp
        self._gaze_y += (self._target_gaze_y - self._gaze_y) * lerp

        # Natural blink cycle
        if self._blink_phase > 0.0:
            self._blink_phase += dt * 7.0
            if self._blink_phase >= 2.0:
                self._blink_phase = 0.0
                self._next_blink = now + random.uniform(2.2, 5.2)
        elif now >= self._next_blink:
            self._blink_phase = 0.01

        blink_close = 0.0
        if self._blink_phase > 0.0:
            blink_close = 1.0 - abs(1.0 - self._blink_phase)

        # Draw on 128x64 canvas (white/shade-3 eyes on pure black background)
        draw = self.display.draw
        draw.rectangle((0, 0, 127, 63), fill=0)

        # Reactive mic bounce (eyes shifted slightly up to reserve 2 bottom text rows for user sentence + AI reply)
        svc = getattr(self, "_svc", None)
        energy = svc.rms_level if (svc and self._mic_enabled) else 0.0
        bounce = int(energy * 4.0)
        eye_w = 26 + bounce
        eye_h = max(4, int((22 + bounce) * (1.0 - blink_close * 0.92)))

        lx = 36 + int(self._gaze_x)
        rx = 92 + int(self._gaze_x)
        cy = 21 + int(self._gaze_y)

        for idx, cx in enumerate((lx, rx)):
            is_right = (idx == 1)
            x0, y0 = cx - eye_w // 2, cy - eye_h // 2
            x1, y1 = cx + eye_w // 2, cy + eye_h // 2

            if self._mood == "happy":
                # Curved happy eyes (^ ^)
                draw.arc((x0, y0 + 2, x1, y1 + 14), start=195, end=345, fill=255, width=4)
            elif self._mood == "wink" and is_right:
                draw.arc((x0, y0 + 4, x1, y1 + 12), start=195, end=345, fill=255, width=3)
            elif self._mood == "sleepy":
                draw.ellipse((x0, y0, x1, y1), fill=255)
                # Heavy upper eyelid
                lid_y = y0 + int((y1 - y0) * 0.58)
                draw.rectangle((x0 - 1, y0 - 1, x1 + 1, lid_y), fill=0)
            elif self._mood == "surprised":
                r = max(6, (eye_h // 2) + 3)
                draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=255)
            elif self._mood == "thinking":
                # Looking up-right with thoughtful squint + subtle pulse
                tx, ty = cx + 4, cy - 4
                tw = eye_w // 2
                th = max(4, (eye_h // 2) - (3 if is_right else 1))
                draw.ellipse((tx - tw, ty - th, tx + tw, ty + th), fill=255)
                draw.rectangle((tx - tw - 1, ty + th - 4, tx + tw + 1, ty + th + 2), fill=0)
            elif self._mood == "confused":
                # Asymmetric: big left eye, squinted right eye with tilted brow
                if is_right:
                    sh = max(5, eye_h // 2)
                    draw.ellipse((x0, cy - sh // 2 + 2, x1, cy + sh // 2 + 2), fill=255)
                    draw.line((x0 - 2, y0 + 2, x1 + 2, y0 - 2), fill=255, width=2)
                else:
                    r = max(7, (eye_h // 2) + 2)
                    draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=255)
                    draw.line((cx - r, cy - r - 4, cx + r, cy - r - 1), fill=255, width=2)
            elif self._mood == "speaking":
                # Cheerful rhythmic pulsing eyes while TTS speaks
                pulse = int(abs(math.sin(now * 14.0)) * 4)
                draw.ellipse((x0, y0 - pulse // 2, x1, y1 + pulse // 2), fill=255)
                draw.rectangle((x0, y1 - 3, x1, y1 + 3), fill=0)
            elif self._mood == "excited":
                # Wide bright eyes with inner glint
                r = max(7, (eye_h // 2) + 3)
                draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=255)
                draw.ellipse((cx - 3, cy - 4, cx + 1, cy), fill=0)
            else:
                draw.ellipse((x0, y0, x1, y1), fill=255)

        # Tiny mic activity bar at y=35 (noise-floor subtracted + smoothed so quiet room = 0px)
        floor_th = getattr(svc, "noise_floor", 0.22) if svc else 0.22
        raw_net = max(0.0, (energy - floor_th) / max(0.25, 1.0 - floor_th)) if self._mic_enabled else 0.0
        prev_bar = getattr(self, "_bar_smooth", 0.0)
        self._bar_smooth = raw_net if raw_net > prev_bar else (prev_bar * 0.72 + raw_net * 0.28)
        if self._mic_enabled and self._bar_smooth > 0.06:
            bar_w = int(min(120, self._bar_smooth * 140))
            bx = (128 - bar_w) // 2
            draw.rectangle((bx, 35, bx + bar_w, 36), fill=255)

        # Row 1 (y=39): Live partial or concluded user sentence (stays visible while AI thinks & streams)
        user_line = ""
        if svc and now < getattr(svc, "user_prompt_until", 0.0):
            user_line = getattr(svc, "user_prompt_text", "")
        if user_line:
            self.display.draw_text(4, 39, scroll_text(user_line, max_chars=20))

        # Row 2 (y=52): Assistant mode prompt, Thinking..., or live streaming AI answer
        if now < self._status_until and self._status_text:
            status = self._status_text
        elif not self._mic_enabled:
            status = "Mic Paused [5=On]"
        elif svc:
            if now < svc.status_until or not svc._ready:
                status = svc.status_text
            else:
                mode = svc.get_mode()
                if mode == "wake" and now > getattr(svc, "_active_until", 0.0):
                    status = f"Say Hey {svc.get_name()}"
                elif mode == "judge":
                    status = "Judging..."
                else:
                    status = "Listening..."
        else:
            status = "Listening..."

        if svc and getattr(svc, "_streaming", False) and len(status) > 20:
            disp_status = status[-20:]
        else:
            disp_status = scroll_text(status, max_chars=20)
        self.display.draw_text(4, 52, disp_status)


class VoiceEyesSettingsApp(ListMenuApp):
    """DRY ListMenuApp settings screen for Voice Eyes sensitivity, background mode, and boot auto-start."""

    GAIN_STEPS = (1.0, 1.5, 2.0, 3.0, 4.0, 6.0)

    def __init__(self, display, ui_manager, db):
        self.db = db
        self._svc = get_voice_stt_service(ui_manager, db)
        super().__init__(display, ui_manager, title="VOICE EYES CFG", items=[], parent_app_id="voice_eyes")

    async def on_start(self):
        self._refresh_menu(preserve_cursor=False)
        await super().on_start()

    @staticmethod
    def _short_model_name(fn: str) -> str:
        if fn == "Off":
            return "OFF"
        return fn.replace("-Q4_K_M.gguf", "").replace("-Instruct", "")[:11]

    def _refresh_menu(self, preserve_cursor: bool = True):
        gain = self._svc.get_gain()
        model = self._svc.get_llm_model()
        name = self._svc.get_name()
        mode = self._svc.get_mode()
        mode_lbl = {"wake": "Wake", "judge": "Judge", "always": "Always"}.get(mode, "Wake")
        tts_on = self.db.get_setting("voice_tts_enabled", "1") == "1"
        bg_exit = self.db.get_setting("voice_bg_on_exit", "0") == "1"
        boot_bg = self.db.get_setting("voice_boot_bg", "0") == "1"
        running = self._svc.is_running

        items = [
            {
                "name": "Name",
                "suffix": name[:10],
                "action": self._edit_name,
            },
            {
                "name": "Listen Mode",
                "suffix": mode_lbl,
                "action": self._cycle_mode,
            },
            {
                "name": "Voice Match",
                "suffix": ">",
                "action": self._open_voice_match,
            },
            {
                "name": "AI Model",
                "suffix": self._short_model_name(model),
                "action": self._cycle_llm_model,
            },
            {
                "name": "Voice TTS",
                "suffix": "ON" if tts_on else "OFF",
                "action": self._toggle_tts,
            },
            {
                "name": "Sensitivity",
                "suffix": f"{gain:.1f}x",
                "action": self._cycle_gain,
            },
            {
                "name": "On Exit",
                "suffix": "Keep BG" if bg_exit else "Stop/Free",
                "action": self._toggle_bg_exit,
            },
            {
                "name": "Boot in BG",
                "suffix": "ON" if boot_bg else "OFF",
                "action": self._toggle_boot_bg,
            },
            {
                "name": "Kill BG AI" if running else "Start BG AI",
                "suffix": "RUN" if running else "OFF",
                "action": self._toggle_bg_worker,
            },
        ]
        self.update_items(items, preserve_cursor=preserve_cursor)

    async def _edit_name(self):
        async def on_complete(val):
            cleaned = (val or "").strip()
            if cleaned:
                self.db.set_setting("voice_name", cleaned)
                if self._svc.is_running and self._svc.get_mode() == "wake" and time.monotonic() > self._svc._active_until:
                    self._svc.set_wake_grammar(True)
                    self._svc.status_text = f"Say Hey {self._svc.get_name()}"
            await self.ui.switch_app("voice_eyes_settings")

        async def on_cancel():
            await self.ui.switch_app("voice_eyes_settings")

        modal = TextInputModal(self.display, self.ui, "Name:", on_complete, on_cancel)
        await self.ui.switch_app("text_input", fallback_app=modal)

    async def _cycle_mode(self):
        order = ("wake", "judge", "always")
        cur = self._svc.get_mode()
        nxt = order[(order.index(cur) + 1) % len(order)] if cur in order else "wake"
        self.db.set_setting("voice_mode", nxt)
        if self._svc.is_running:
            if nxt == "wake":
                self._svc._active_until = 0.0
                self._svc.set_wake_grammar(True)
                self._svc.status_text = f"Say Hey {self._svc.get_name()}"
            else:
                self._svc.set_wake_grammar(False)
                self._svc.status_text = "Judging..." if nxt == "judge" else "Listening..."
        self._refresh_menu(preserve_cursor=True)
        labels = {"wake": f"Wake: Hey {self._svc.get_name()}", "judge": "Mode: Judge", "always": "Mode: Always On"}
        await self.show_toast(labels[nxt])

    async def _open_voice_match(self):
        self.ui._voice_match_parent = "voice_eyes_settings"
        await self.ui.switch_app("voice_match")

    async def _cycle_llm_model(self):
        avail = self._svc.list_llm_models()
        cur = self._svc.get_llm_model()
        idx = avail.index(cur) if cur in avail else 0
        nxt = avail[(idx + 1) % len(avail)]
        self.db.set_setting("voice_llm_model", nxt)
        if self._svc.is_running:
            self._svc._start_llm()
        self._refresh_menu(preserve_cursor=True)
        await self.show_toast(f"AI: {self._short_model_name(nxt)}")

    async def _toggle_tts(self):
        cur = self.db.get_setting("voice_tts_enabled", "1") == "1"
        self.db.set_setting("voice_tts_enabled", "0" if cur else "1")
        self._refresh_menu(preserve_cursor=True)
        await self.show_toast("TTS: ON" if not cur else "TTS: OFF")

    async def _cycle_gain(self):
        cur = self._svc.get_gain()
        idx = next((i for i, g in enumerate(self.GAIN_STEPS) if abs(g - cur) < 0.05), 2)
        nxt = self.GAIN_STEPS[(idx + 1) % len(self.GAIN_STEPS)]
        self.db.set_setting("voice_stt_gain", f"{nxt:.1f}")
        if self._svc.is_running:
            self._svc.stop()
            self._svc.start(asyncio.get_running_loop())
        self._refresh_menu(preserve_cursor=True)
        await self.show_toast(f"Gain: {nxt:.1f}x")

    async def _toggle_bg_exit(self):
        cur = self.db.get_setting("voice_bg_on_exit", "0") == "1"
        self.db.set_setting("voice_bg_on_exit", "0" if cur else "1")
        self._refresh_menu(preserve_cursor=True)
        await self.show_toast("Exit: Keep BG" if not cur else "Exit: Free RAM")

    async def _toggle_boot_bg(self):
        cur = self.db.get_setting("voice_boot_bg", "0") == "1"
        self.db.set_setting("voice_boot_bg", "0" if cur else "1")
        self._refresh_menu(preserve_cursor=True)
        await self.show_toast("Boot BG: ON" if not cur else "Boot BG: OFF")

    async def _toggle_bg_worker(self):
        if self._svc.is_running:
            self._svc.stop()
            self._refresh_menu(preserve_cursor=True)
            await self.show_toast("STT Killed (RAM freed)")
        else:
            self._svc.start(asyncio.get_running_loop())
            self._refresh_menu(preserve_cursor=True)
            await self.show_toast("STT Starting...")


def _capture_mic_pcm(duration_sec: float = 2.0, gain: float = 2.0) -> bytes:
    """Capture raw 16kHz mono s16le PCM from vip_mic_bus.monitor."""
    import audioop
    env = os.environ.copy()
    env.setdefault("XDG_RUNTIME_DIR", "/run/user/1000")
    cmd = ["parec", "--device=vip_mic_bus.monitor", "--format=s16le", "--rate=16000", "--channels=1", "--latency-msec=40"]
    if os.geteuid() == 0:
        cmd = ["runuser", "-u", "vipxpert", "--", "env", "XDG_RUNTIME_DIR=/run/user/1000"] + cmd
    target_bytes = int(16000 * 2 * max(0.3, duration_sec))
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env, bufsize=0)
    buf = bytearray()
    try:
        while len(buf) < target_bytes:
            chunk = p.stdout.read(min(3200, target_bytes - len(buf)))
            if not chunk:
                break
            buf.extend(chunk)
    finally:
        try:
            p.terminate()
            p.wait(timeout=1.0)
        except Exception:
            pass
    raw = bytes(buf)
    if len(raw) & 1:
        raw = raw[:-1]
    if raw and abs(gain - 1.0) > 0.01:
        raw = audioop.mul(raw, 2, gain)
    return raw


def extract_voiceprint(raw_pcm: bytes):
    """Extract a loudness-invariant 12-dim MFCC (C1..C12) voiceprint using Mel filterbanks + DCT-II."""
    import numpy as np
    if not raw_pcm or len(raw_pcm) < 3200:
        return None
    x = np.frombuffer(raw_pcm, dtype=np.int16).astype(np.float32) / 32768.0
    if len(x) < 600:
        return None
    # Pre-emphasis high-pass filter (boosts vocal formants, suppresses room rumble)
    x = np.append(x[0], x[1:] - 0.97 * x[:-1])
    frame_len = 512
    hop = 160
    n_frames = 1 + (len(x) - frame_len) // hop
    if n_frames < 6:
        return None
    win = np.hanning(frame_len).astype(np.float32)
    idx = np.arange(frame_len)[None, :] + np.arange(n_frames)[:, None] * hop
    frames = x[idx] * win
    rms = np.sqrt(np.mean(frames * frames, axis=1))
    thresh = max(0.012, float(np.percentile(rms, 65)))
    active = frames[rms >= thresh]
    if active.shape[0] < 5:
        return None

    pow_spec = (np.abs(np.fft.rfft(active, n=frame_len, axis=1)) ** 2) / frame_len
    n_mels = 20
    sr = 16000.0
    mel_lo = 2595.0 * math.log10(1.0 + 100.0 / 700.0)
    mel_hi = 2595.0 * math.log10(1.0 + 6000.0 / 700.0)
    mel_pts = np.linspace(mel_lo, mel_hi, n_mels + 2)
    hz_pts = 700.0 * (10.0 ** (mel_pts / 2595.0) - 1.0)
    bins = np.floor((frame_len + 1) * hz_pts / sr).astype(int)
    fb = np.zeros((n_mels, frame_len // 2 + 1), dtype=np.float32)
    for m in range(1, n_mels + 1):
        b0, b1, b2 = bins[m - 1], bins[m], bins[m + 1]
        if b1 > b0:
            fb[m - 1, b0:b1] = (np.arange(b0, b1) - b0) / float(b1 - b0)
        if b2 > b1:
            fb[m - 1, b1:b2] = (b2 - np.arange(b1, b2)) / float(b2 - b1)

    mel_e = np.maximum(1e-10, np.dot(pow_spec, fb.T))
    log_m = np.log(mel_e)
    # DCT-II keeping C1..C12 (drops C0 overall loudness)
    k = np.arange(1, 13, dtype=np.float32)[:, None]
    n = (np.arange(n_mels, dtype=np.float32) + 0.5)[None, :]
    dct = np.cos(math.pi * k * n / float(n_mels))
    mfcc = np.dot(log_m, dct.T).mean(axis=0)
    norm = float(np.linalg.norm(mfcc))
    if norm < 1e-5:
        return None
    return (mfcc / norm).tolist()


def voiceprint_similarity(vec_a, vec_b) -> float:
    import numpy as np
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    a = np.array(vec_a, dtype=np.float32)
    b = np.array(vec_b, dtype=np.float32)
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denom < 1e-6:
        return 0.0
    sim = float(np.dot(a, b) / denom)
    return max(0.0, min(1.0, (sim + 1.0) * 0.5))


class VoiceMatchApp(ListMenuApp):
    """Standalone & settings-linked Voice Calibration, Enrollment, and Live Voice Match Test app."""

    def __init__(self, display, ui_manager, db):
        self.db = db
        self._svc = get_voice_stt_service(ui_manager, db)
        parent = getattr(ui_manager, "_voice_match_parent", None) or "app_selector"
        ui_manager._voice_match_parent = None
        super().__init__(display, ui_manager, title="VOICE MATCH", items=[], parent_app_id=parent)

    async def on_start(self):
        try:
            await self.ui.sync_mix_stream_volumes(relink=True)
        except Exception:
            pass
        self._refresh_menu(preserve_cursor=False)
        await super().on_start()

    def _has_profile(self) -> bool:
        return bool((self.db.get_setting("voice_profile_vec", "") or "").strip())

    def _refresh_menu(self, preserve_cursor: bool = True):
        floor = self._svc.get_noise_floor()
        enrolled = self._has_profile()
        gate_on = self._svc.is_voice_gate_enabled() and enrolled
        items = [
            {
                "name": "Calibrate Noise",
                "suffix": f"{int(floor * 100)}%",
                "action": self._calibrate_noise,
            },
            {
                "name": "Enroll My Voice",
                "suffix": "OK" if enrolled else "NONE",
                "action": self._enroll_voice,
            },
            {
                "name": "Live Match Test",
                "suffix": ">",
                "action": self._open_live_test,
            },
            {
                "name": "Voice Gate",
                "suffix": "ON" if gate_on else "OFF",
                "action": self._toggle_voice_gate,
            },
            {
                "name": "Clear Profile",
                "suffix": "DEL" if enrolled else "-",
                "action": self._clear_profile,
            },
        ]
        self.update_items(items, preserve_cursor=preserve_cursor)

    async def _toggle_voice_gate(self):
        if not self._has_profile():
            await self.show_toast("Enroll voice first")
            return
        cur = self._svc.is_voice_gate_enabled()
        self.db.set_setting("voice_gate_enabled", "0" if cur else "1")
        self._refresh_menu(preserve_cursor=True)
        await self.show_toast("Voice Gate: ON" if not cur else "Voice Gate: OFF")

    async def _calibrate_noise(self):
        import audioop
        was_running = self._svc.is_running
        if was_running:
            self._svc.set_muted(True)
        await self.show_toast("Stay quiet 2.5s...", duration=2.6)
        gain = self._svc.get_gain()
        raw = await asyncio.to_thread(_capture_mic_pcm, 2.5, gain)
        if was_running:
            self._svc.set_muted(False)
        if raw:
            rms = min(0.65, max(0.03, (audioop.rms(raw, 2) / 32768.0) * 10.0))
            self.db.set_setting("voice_noise_floor", f"{rms:.3f}")
            if was_running:
                self._svc.stop()
                self._svc.start(asyncio.get_running_loop())
            self._refresh_menu(preserve_cursor=True)
            await self.show_toast(f"Floor: {int(rms * 100)}%")
        else:
            await self.show_toast("Mic read failed")

    async def _enroll_voice(self):
        import audioop
        import numpy as np
        name = self._svc.get_name()
        was_running = self._svc.is_running
        if was_running:
            self._svc.set_muted(True)
        gain = self._svc.get_gain()
        vecs = []
        peak_rms = 0.0
        prompts = (f"1/3: Hey {name}", f"2/3: Hello {name}", f"3/3: Talk normal")
        for idx, p_txt in enumerate(prompts, start=1):
            await self.show_toast(p_txt, duration=2.4)
            raw = await asyncio.to_thread(_capture_mic_pcm, 2.2, gain)
            if raw:
                peak_rms = max(peak_rms, min(1.0, (audioop.rms(raw, 2) / 32768.0) * 10.0))
            v = extract_voiceprint(raw)
            if v is not None:
                vecs.append(np.array(v, dtype=np.float32))
                await self.show_toast(f"{idx}/3 Captured!", duration=0.7)
            else:
                await self.show_toast(f"{idx}/3 Weak mic", duration=0.7)
        if was_running:
            self._svc.set_muted(False)
        if len(vecs) >= 2:
            avg = np.mean(np.stack(vecs, axis=0), axis=0)
            norm = float(np.linalg.norm(avg))
            if norm > 1e-5:
                avg = (avg / norm).tolist()
                self.db.set_setting("voice_profile_vec", json.dumps(avg))
                self._refresh_menu(preserve_cursor=True)
                await self.show_toast("Voice Enrolled!")
                return
        await self.show_toast(f"Quiet ({int(peak_rms * 100)}%) retry")

    async def _open_live_test(self):
        tester = VoiceMatchTestApp(self.display, self.ui, self.db, return_parent=self.parent_app_id)
        await self.ui.switch_app("voice_match_test", fallback_app=tester)

    async def _clear_profile(self):
        self.db.set_setting("voice_profile_vec", "")
        self.db.set_setting("voice_gate_enabled", "0")
        self._refresh_menu(preserve_cursor=True)
        await self.show_toast("Profile Cleared")


class VoiceMatchTestApp(BaseApp):
    """Real-time OLED Voice Match & Mic Level diagnostic screen."""

    def __init__(self, display, ui_manager, db, return_parent: str = "app_selector"):
        super().__init__(display)
        self.ui = ui_manager
        self.db = db
        self._return_parent = return_parent or "app_selector"
        self._svc = get_voice_stt_service(ui_manager, db)
        self._running = False
        self._rms = 0.0
        self._score = 0.0
        self._verdict = "Speak to test..."
        self._profile = None
        self._task = None

    async def on_start(self):
        self._running = True
        try:
            await self.ui.sync_mix_stream_volumes(relink=True)
        except Exception:
            pass
        try:
            raw_p = self.db.get_setting("voice_profile_vec", "")
            self._profile = json.loads(raw_p) if raw_p else None
        except Exception:
            self._profile = None
        if not self._profile:
            self._verdict = "Enroll voice first"
        if self._svc.is_running:
            self._svc.set_muted(True)
        self._task = asyncio.create_task(self._sample_loop())
        self.ui.request_render()

    async def on_stop(self):
        self._running = False
        if self._task and not self._task.done():
            self._task.cancel()
        if self._svc.is_running:
            self._svc.set_muted(False)

    async def _sample_loop(self):
        import audioop
        gain = self._svc.get_gain()
        while self._running:
            self.ui.last_activity = time.time()
            raw = await asyncio.to_thread(_capture_mic_pcm, 1.0, gain)
            if not self._running:
                break
            if raw:
                self._rms = min(1.0, (audioop.rms(raw, 2) / 32768.0) * 10.0)
                if self._profile and self._rms >= max(0.06, self._svc.get_noise_floor() * 1.2):
                    v = extract_voiceprint(raw)
                    if v is not None:
                        self._score = voiceprint_similarity(self._profile, v)
                        self._verdict = "MATCH!" if self._score >= 0.72 else "OTHER VOICE"
                elif self._profile:
                    self._verdict = "Listening..."
            self.ui.request_render()

    async def handle_key(self, action: str, key: str):
        if action == "CLICK" and key in ("D", "*"):
            self.ui._voice_match_parent = self._return_parent
            await self.ui.switch_app("voice_match")

    def _draw_state(self):
        draw = self.display.draw
        draw.rectangle((0, 0, 127, 63), fill=0)
        self.display.draw_text(4, 2, "VOICE MATCH TEST")
        draw.line((0, 14, 127, 14), fill=255)

        # Mic energy bar
        self.display.draw_text(4, 18, f"Mic: {int(self._rms * 100):3d}%")
        draw.rectangle((62, 20, 122, 26), outline=255, fill=0)
        mw = int(58 * min(1.0, self._rms))
        if mw > 0:
            draw.rectangle((63, 21, 63 + mw, 25), fill=255)

        # Match score bar
        pct = int(self._score * 100)
        self.display.draw_text(4, 32, f"Sim: {pct:3d}%")
        draw.rectangle((62, 34, 122, 40), outline=255, fill=0)
        sw = int(58 * min(1.0, self._score))
        if sw > 0:
            draw.rectangle((63, 35, 63 + sw, 39), fill=255)

        self.display.draw_text(4, 49, self._verdict[:20])
