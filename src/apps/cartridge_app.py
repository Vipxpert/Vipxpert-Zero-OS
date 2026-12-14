# /vipxpert_minimal_os/src/apps/cartridge_app.py
import asyncio
import json
import mmap
import os
import struct
import subprocess
import time
from typing import Dict, List, Optional
from src.ui.base_app import BaseApp
from src.ui.components import ListMenuApp

SHM_HEADER_SIZE = 64
OLED_W = 128
OLED_H = 64
SHM_TOTAL_SIZE = SHM_HEADER_SIZE + OLED_W * OLED_H

KEY_TO_BIT = {
    '0': 0, '1': 1, '2': 2, '3': 3, '4': 4, '5': 5, '6': 6, '7': 7,
    '8': 8, '9': 9, 'A': 10, 'B': 11, 'C': 12, 'D': 13, '*': 14, '#': 15,
}

KEY_TO_W4_BIT = {
    '5': 0x01, 'C': 0x01,
    'A': 0x02, 'B': 0x02,
    '4': 0x10,
    '6': 0x20,
    '2': 0x40,
    '8': 0x80,
}

SCALE_MODE_LABELS = ("Scale: Fill (Cover)", "Scale: Fit (64x64)", "Scale: 1:1 Crop")


def _get_repo_root() -> str:
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def _get_cart_dir() -> str:
    return os.path.join(_get_repo_root(), "cartridges")


EXT_TO_RUNTIME = {
    ".wasm": ("wasm4", "[W4]"),
    ".nes": ("libretro:nestopia", "[NES]"),
    ".gb": ("libretro:gambatte", "[GB]"),
    ".gbc": ("libretro:gambatte", "[GBC]"),
    ".gba": ("libretro:mgba", "[GBA]"),
    ".jar": ("libretro:freej2me_plus", "[J2ME]"),
    ".kjx": ("libretro:freej2me_plus", "[J2ME]"),
}


def _parse_jad_metadata(jad_path: str) -> Dict[str, str]:
    meta: Dict[str, str] = {}
    try:
        with open(jad_path, "r", encoding="utf-8", errors="replace") as f:
            last_k = None
            for raw in f:
                line = raw.rstrip("\r\n")
                if not line:
                    continue
                if line.startswith(" ") and last_k:
                    meta[last_k] += line[1:]
                elif ":" in line:
                    k, v = line.split(":", 1)
                    last_k = k.strip()
                    meta[last_k] = v.strip()
    except Exception:
        pass
    return meta


J2ME_RES_PRESETS = (
    "480x240",
    "400x200",
    "320x160",
    "256x128",
    "240x480",
    "160x320",
    "320x240",
    "240x320",
    "176x208",
    "128x160",
    "128x128",
)


def _parse_wh(res_str: str):
    try:
        w_s, h_s = str(res_str).lower().split("x", 1)
        return max(64, min(480, int(w_s))), max(48, min(854, int(h_s)))
    except Exception:
        return 240, 320


def _infer_j2me_res(name_or_meta: str) -> str:
    import re
    m = re.search(
        r"(?<!\d)(480x240|400x200|320x160|256x128|240x480|160x320|192x96|128x64|96x65|101x64|101x80|128x128|130x130|120x160|128x160|160x128|132x176|176x208|176x220|208x208|240x320|320x240)(?!\d)",
        name_or_meta,
        re.IGNORECASE,
    )
    return m.group(1).lower() if m else "480x240"


def _default_category_for_runtime(rt: str, tag: str) -> str:
    if rt == "wasm4":
        return "WASM-4"
    if rt == "libretro:freej2me_plus":
        return "Java ME"
    if rt == "libretro:gambatte":
        return "Game Boy"
    return tag.strip("[]") or "Other"


def _runtime_icon_kind(rt: str) -> str:
    if rt == "libretro:freej2me_plus":
        return "j2me"
    if rt == "libretro:nestopia":
        return "nes"
    if rt == "libretro:gambatte":
        return "gb"
    if rt == "libretro:mgba":
        return "gba"
    if rt == "wasm4":
        return "wasm4"
    return "gamepad"


def discover_cartridges(cart_dir_override: Optional[str] = None) -> List[Dict]:
    """Scans /cartridges/ (and category subfolders) via Rust cart_catalog for .jar/.jad MIDlet icons & ROMs, plus manifest.json bundles."""
    cart_dir = cart_dir_override or _get_cart_dir()
    os.makedirs(cart_dir, exist_ok=True)
    cache_dir = os.path.join(cart_dir, ".icon_cache")
    carts: List[Dict] = []

    catalog_bin = os.path.join(_get_repo_root(), "bin", "cart_catalog")
    used_rust = False
    if os.path.isfile(catalog_bin) and os.access(catalog_bin, os.X_OK):
        try:
            res = subprocess.run(
                [catalog_bin, cart_dir, cache_dir],
                capture_output=True,
                text=True,
                timeout=5.0,
                check=True,
            )
            parsed = json.loads(res.stdout or "[]")
            if isinstance(parsed, list):
                for row in parsed:
                    hex_ico = row.pop("icon_gray_hex", "") or ""
                    if len(hex_ico) == 24 * 18 * 2:
                        try:
                            row["icon_gray"] = bytes.fromhex(hex_ico)
                        except ValueError:
                            pass
                    row.setdefault("icon", _runtime_icon_kind(str(row.get("runtime", ""))))
                    carts.append(row)
                used_rust = True
        except Exception as e:
            print(f"[Cartridges] Rust cart_catalog fallback ({e})", flush=True)

    if used_rust:
        # Append any manifest.json native/wasm bundle directories alongside Rust-scanned ROMs/JARs
        for entry in sorted(os.listdir(cart_dir)):
            if entry.startswith("."):
                continue
            full = os.path.join(cart_dir, entry)
            manifest_path = os.path.join(full, "manifest.json")
            if os.path.isdir(full) and os.path.isfile(manifest_path):
                try:
                    with open(manifest_path, "r", encoding="utf-8") as mf:
                        meta = json.load(mf)
                    runtime = str(meta.get("runtime", "wasm4")).lower()
                    entry_rel = meta.get("entry", "")
                    entry_path = os.path.join(full, entry_rel) if entry_rel else ""
                    if entry_path and os.path.isfile(entry_path):
                        tag = str(meta.get("tag") or ("[J2ME]" if runtime == "libretro:freej2me_plus" else "[APP]"))
                        carts.append({
                            "name": str(meta.get("name") or entry.replace("_", " ").title()),
                            "runtime": runtime,
                            "tag": tag,
                            "category": str(meta.get("category") or _default_category_for_runtime(runtime, tag)),
                            "entry": entry_path,
                            "j2me_res": str(meta.get("j2me_res") or _infer_j2me_res(os.path.basename(entry_path))),
                            "fps": int(meta.get("fps", 30 if runtime == "libretro:freej2me_plus" else 60)),
                            "icon": _runtime_icon_kind(runtime),
                        })
                except Exception as e:
                    print(f"[Cartridges] Invalid manifest in {entry}: {e}", flush=True)
        return carts

    def _scan_folder(folder_path: str, folder_cat: str):
        entries = sorted(os.listdir(folder_path))
        paired_jars = set()
        jad_map: Dict[str, Dict[str, str]] = {}
        for e in entries:
            fp = os.path.join(folder_path, e)
            if os.path.isfile(fp) and e.lower().endswith(".jad"):
                meta = _parse_jad_metadata(fp)
                jar_ref = meta.get("MIDlet-Jar-URL", "").strip()
                cand_jar = (
                    os.path.join(folder_path, os.path.basename(jar_ref))
                    if jar_ref and "://" not in jar_ref
                    else os.path.join(folder_path, os.path.splitext(e)[0] + ".jar")
                )
                if os.path.isfile(cand_jar):
                    paired_jars.add(os.path.abspath(cand_jar))
                    jad_map[fp] = {**meta, "_resolved_jar": os.path.abspath(cand_jar)}

        for entry in entries:
            if entry.startswith("."):
                continue
            full = os.path.join(folder_path, entry)
            ext = os.path.splitext(entry)[1].lower()
            if os.path.isfile(full):
                if os.path.abspath(full) in paired_jars:
                    continue
                if ext == ".jad" and full in jad_map:
                    meta = jad_map[full]
                    stem = os.path.splitext(entry)[0].replace("_", " ").replace("-", " ").title()
                    mid_name = (meta.get("MIDlet-Name") or stem).strip()
                    res_hint = _infer_j2me_res(
                        f"{entry} {meta.get('Nokia-MIDlet-Original-Display-Size', '')} {meta.get('MIDlet-Description', '')}"
                    )
                    carts.append({
                        "name": mid_name,
                        "runtime": "libretro:freej2me_plus",
                        "tag": "[J2ME]",
                        "category": folder_cat or "Java ME",
                        "entry": meta["_resolved_jar"],
                        "jad_path": full,
                        "j2me_res": res_hint,
                        "fps": 30,
                    })
                elif ext in EXT_TO_RUNTIME:
                    rt, tag = EXT_TO_RUNTIME[ext]
                    stem = os.path.splitext(entry)[0].replace("_", " ").replace("-", " ").title()
                    is_j2me = (rt == "libretro:freej2me_plus")
                    item = {
                        "name": stem,
                        "runtime": rt,
                        "tag": tag,
                        "category": folder_cat or _default_category_for_runtime(rt, tag),
                        "entry": full,
                        "fps": 30 if is_j2me else 60,
                    }
                    if is_j2me:
                        item["j2me_res"] = _infer_j2me_res(entry)
                    carts.append(item)
            elif os.path.isdir(full):
                manifest_path = os.path.join(full, "manifest.json")
                if os.path.isfile(manifest_path):
                    meta: Dict = {}
                    try:
                        with open(manifest_path, "r", encoding="utf-8") as mf:
                            meta = json.load(mf)
                    except Exception as e:
                        print(f"[Cartridges] Invalid manifest in {entry}: {e}", flush=True)
                    runtime = str(meta.get("runtime", "")).lower()
                    entry_rel = meta.get("entry")
                    entry_path = os.path.join(full, entry_rel) if entry_rel else ""
                    if not entry_path or not os.path.exists(entry_path):
                        for cand in sorted(os.listdir(full)):
                            cext = os.path.splitext(cand)[1].lower()
                            if cext in EXT_TO_RUNTIME:
                                entry_path = os.path.join(full, cand)
                                runtime = runtime or EXT_TO_RUNTIME[cext][0]
                                break
                    if entry_path and os.path.isfile(entry_path):
                        rt_eff = runtime or "wasm4"
                        tag = str(meta.get("tag") or ("[J2ME]" if rt_eff == "libretro:freej2me_plus" else "[APP]"))
                        carts.append({
                            "name": str(meta.get("name") or entry.replace("_", " ").title()),
                            "runtime": rt_eff,
                            "tag": tag,
                            "category": str(meta.get("category") or folder_cat or _default_category_for_runtime(rt_eff, tag)),
                            "entry": entry_path,
                            "j2me_res": str(meta.get("j2me_res") or _infer_j2me_res(os.path.basename(entry_path))),
                            "fps": int(meta.get("fps", 30 if rt_eff == "libretro:freej2me_plus" else 60)),
                        })
                else:
                    # Subfolder without manifest.json acts as a Cartridge Category folder
                    _scan_folder(full, entry.replace("_", " ").replace("-", " ").title())

    _scan_folder(cart_dir, "")
    return carts


class CartridgeHostApp(BaseApp):
    """Process-isolated SHM+IPC cartridge host blitting 4-shade frames into Display.draw_gray_frame()."""
    def __init__(self, display, ui_manager, cart_spec: Dict):
        super().__init__(display)
        self.ui = ui_manager
        self.cart_spec = cart_spec
        self._proc: Optional[subprocess.Popen] = None
        self._shm_path: Optional[str] = None
        self._shm_fd: Optional[int] = None
        self._shm_mm: Optional[mmap.mmap] = None
        self._last_fb: bytes = bytes(OLED_W * OLED_H)
        self._last_seq: int = 0
        self._buttons_down: int = 0
        self._w4_gamepad1: int = 0
        is_j2me = (cart_spec.get("runtime") == "libretro:freej2me_plus")
        # Comment (quality): Default J2ME to zoom_pct=4 (Fit Height, zero vertical crop so HUD + softkey labels are visible on boot) and 2:1 canvases fill 128x64 100%.
        self._scale_mode: int = 3
        self._zoom_mode: bool = False
        self._zoom_pct: int = 4 if is_j2me else 100
        self._rot: int = 0
        self._rot_swapped_res: bool = False
        self._pan_x: int = 0
        self._pan_y: int = 0
        self._j2me_res: str = str(cart_spec.get("j2me_res") or "480x240")
        self._swap_fallback_res: Optional[str] = None
        self._preset_idx: int = 0
        self._hud_label: str = ""
        self._hud_expire_ts: float = 0.0
        self._last_down_ts: Dict[str, float] = {}
        self._audio_muted: bool = False
        self._arbiter_ducked: bool = False
        self._pump_task: Optional[asyncio.Task] = None
        self._error_msg: Optional[str] = None

    def _safe_worker_cores(self) -> List[int]:
        # Comment (invariant): Strictly isolate Core 1 (OLED_Compositor); PipeWire/WirePlumber run on [0, 2], so including idle Core 3 ([0, 2, 3]) lets heavy J2ME JVMs run without starving PipeWire audio on [0, 2], falling back safely on 1-2 core boards per N007.
        cpu_n = os.cpu_count() or 1
        if cpu_n >= 4:
            return [0, 2, 3]
        return [0]

    def _build_command(self, shm_path: str) -> Optional[List[str]]:
        runtime = self.cart_spec.get("runtime", "wasm4")
        entry = self.cart_spec.get("entry", "")
        if runtime == "wasm4":
            adapter = os.path.join(_get_repo_root(), "bin", "cart_wasm4")
            if not os.path.isfile(adapter):
                self._error_msg = "Missing bin/cart_wasm4"
                return None
            return [adapter, entry, shm_path]
        if runtime.startswith("libretro:"):
            core_name = runtime.split(":", 1)[1]
            adapter = os.path.join(_get_repo_root(), "bin", "cart_libretro")
            if not os.path.isfile(adapter):
                self._error_msg = "Missing bin/cart_libretro"
                return None
            so_name = f"{core_name}_libretro.so"
            core_so = None
            for base in (
                os.path.join(_get_repo_root(), "bin", "libretro"),
                "/usr/lib/aarch64-linux-gnu/libretro",
                "/usr/lib/libretro",
            ):
                cand = os.path.join(base, so_name)
                if os.path.isfile(cand):
                    core_so = cand
                    break
            if not core_so:
                self._error_msg = f"Missing core {so_name}"
                return None
            return [adapter, core_so, entry, shm_path]
        if runtime == "native" and os.access(entry, os.X_OK):
            return [entry, shm_path]
        self._error_msg = f"Unsupported runtime: {runtime}"
        return None

    def _sync_shm_control(self, quit_req: bool = False):
        if self._shm_mm is None:
            return
        # Comment (invariant): Bit 4 (0x10) freezes Rust cartridge workers in place and drops PipeWire game audio while backgrounded; bits 5..6 hold rotation (0..3); bit 1 (0x02) silences audio when manually muted (_audio_muted) or transiently ducked by MediaArbiter (_arbiter_ducked).
        eff_mute = bool(self._audio_muted or getattr(self, "_arbiter_ducked", False))
        flags = (
            (1 if quit_req else 0)
            | (2 if eff_mute else 0)
            | ((self._scale_mode & 0x3) << 2)
            | (0x10 if getattr(self, "is_paused", False) else 0)
            | ((self._rot & 0x3) << 5)
        )
        fps = max(15, min(60, int(self.cart_spec.get("fps", 60))))
        struct.pack_into("<IIII", self._shm_mm, 12, flags, self._buttons_down, self._w4_gamepad1, fps)
        # Comment (invariant): Offset 28 is worker status; pack host zoom/pan at offsets 32..43, worker src_dims at 44..47, and live J2ME canvas WxH at 48..51.
        struct.pack_into("<Iii", self._shm_mm, 32, int(self._zoom_pct), int(self._pan_x), int(self._pan_y))
        if self.cart_spec.get("runtime") == "libretro:freej2me_plus":
            rw, rh = _parse_wh(self._j2me_res)
            struct.pack_into("<I", self._shm_mm, 48, ((rw & 0xFFFF) << 16) | (rh & 0xFFFF))

    def set_external_audio_mute(self, mute: bool):
        """Called by MediaArbiter when a music stream (BT/LOCAL/USB) ducks game audio or hands focus back."""
        if getattr(self, "_arbiter_ducked", False) != bool(mute):
            self._arbiter_ducked = bool(mute)
            self._sync_shm_control(quit_req=False)

    def _current_src_wh(self):
        if self._shm_mm is not None:
            packed = struct.unpack_from("<I", self._shm_mm, 44)[0]
            sw, sh = (packed >> 16) & 0xFFFF, packed & 0xFFFF
            if sw > 0 and sh > 0:
                return sw, sh
        if self.cart_spec.get("runtime") == "libretro:freej2me_plus":
            return _parse_wh(self._j2me_res)
        return 256, 240

    def _effective_zoom_pct(self) -> int:
        if self._zoom_pct in (3, 4):
            sw, sh = self._current_src_wh()
            dw, dh = (OLED_H, OLED_W) if (self._rot & 1) else (OLED_W, OLED_H)
            fit_h = 100.0 * (sw / max(1, sh)) / (dw / dh)
            eff = max(100.0, fit_h) if self._zoom_pct == 3 else min(100.0, fit_h)
            return max(20, min(300, int(round(eff))))
        return int(self._zoom_pct)

    def _get_db(self):
        return getattr(self.ui, "db", None) or getattr(getattr(self.ui, "os_kernel", None), "db", None)

    def _cart_view_key(self) -> str:
        entry = str(self.cart_spec.get("entry") or self.cart_spec.get("name") or "default")
        return f"cart_view_v2:{os.path.basename(entry)}"

    def _load_cart_view(self):
        db = self._get_db()
        if not db:
            return
        try:
            raw = db.get_setting(self._cart_view_key(), "")
            if not raw:
                return
            data = json.loads(raw)
            if "scale_mode" in data:
                self._scale_mode = max(0, min(3, int(data["scale_mode"])))
            if "zoom_pct" in data:
                zp = int(data["zoom_pct"])
                self._zoom_pct = zp if zp in (3, 4) else max(20, min(300, zp))
            if "pan_x" in data:
                self._pan_x = max(-1000, min(1000, int(data["pan_x"])))
            if "pan_y" in data:
                self._pan_y = max(-1000, min(1000, int(data["pan_y"])))
            if "rot" in data:
                self._rot = int(data["rot"]) & 0x3
            if data.get("j2me_res"):
                self._j2me_res = str(data["j2me_res"])
        except Exception as e:
            print(f"[Cartridges] Failed to load saved view: {e}", flush=True)

    def _save_cart_view(self):
        db = self._get_db()
        if not db:
            return
        try:
            payload = {
                "scale_mode": int(self._scale_mode),
                "zoom_pct": int(self._zoom_pct),
                "pan_x": int(self._pan_x),
                "pan_y": int(self._pan_y),
                "rot": int(self._rot) & 0x3,
            }
            if self.cart_spec.get("runtime") == "libretro:freej2me_plus":
                payload["j2me_res"] = self._j2me_res
            db.set_setting(self._cart_view_key(), json.dumps(payload))
        except Exception as e:
            print(f"[Cartridges] Failed to save view: {e}", flush=True)

    async def on_start(self):
        self._error_msg = None
        self._buttons_down = 0
        self._w4_gamepad1 = 0
        self._last_seq = 0
        self._arbiter_ducked = False
        self._load_cart_view()

        shm_path = f"/dev/shm/vipxpert_cart_{os.getpid()}_{id(self) & 0xFFFF:x}.shm"
        self._shm_path = shm_path
        cmd = self._build_command(shm_path)
        if not cmd:
            if hasattr(self.ui, 'show_toast'):
                self.ui.show_toast(self._error_msg or "Cartridge Error", duration=2.0)
            self.ui.request_render()
            return

        try:
            fd = os.open(shm_path, os.O_CREAT | os.O_RDWR | os.O_TRUNC, 0o600)
            os.ftruncate(fd, SHM_TOTAL_SIZE)
            # Comment (audio): FreeJ2ME-Plus outputs MIDI/WAV/tones directly from Java via javax.sound rather than libretro AudioBatch; when vipxpert_os.service runs as root, drop the worker to the PipeWire session owner (e.g. vipxpert uid=1000) and grant SHM + save/log dir ownership so javax.sound opens PipeWire cleanly instead of failing with 'Can not open line'.
            pw_uid = None
            pw_gid = None
            pw_user = None
            pw_home = None
            pw_runtime = None
            for _cand_uid in (1000, 1001):
                _rt = f"/run/user/{_cand_uid}"
                if os.path.exists(os.path.join(_rt, "pipewire-0")):
                    try:
                        import pwd
                        _pw = pwd.getpwuid(_cand_uid)
                        pw_uid, pw_gid, pw_user, pw_home, pw_runtime = _pw.pw_uid, _pw.pw_gid, _pw.pw_name, _pw.pw_dir, _rt
                        break
                    except Exception:
                        pass
            drop_to_pw_user = (
                os.geteuid() == 0
                and pw_uid is not None
                and self.cart_spec.get("runtime") == "libretro:freej2me_plus"
            )
            if drop_to_pw_user:
                try:
                    os.fchmod(fd, 0o660)
                    os.fchown(fd, pw_uid, pw_gid)
                except Exception:
                    os.chmod(shm_path, 0o666)
                for _wdir in (
                    os.path.join(_get_repo_root(), "cartridges", "freej2me"),
                    os.path.join(_get_repo_root(), "bin", "libretro", "system", "freej2me_system"),
                ):
                    try:
                        os.makedirs(_wdir, exist_ok=True)
                        for _root_d, _dirs, _files in os.walk(_wdir):
                            os.chown(_root_d, pw_uid, pw_gid)
                            for _fn in _files:
                                os.chown(os.path.join(_root_d, _fn), pw_uid, pw_gid)
                    except Exception:
                        pass

            mm = mmap.mmap(fd, SHM_TOTAL_SIZE, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE)
            mm[:4] = b"VCRT"
            struct.pack_into("<I", mm, 4, 1)
            self._shm_fd = fd
            self._shm_mm = mm
            self._sync_shm_control(quit_req=False)

            safe_cores = self._safe_worker_cores()

            def _preexec():
                try:
                    os.setsid()
                except Exception:
                    pass
                try:
                    os.sched_setaffinity(0, set(safe_cores))
                except Exception:
                    pass
                if drop_to_pw_user:
                    try:
                        os.initgroups(pw_user, pw_gid)
                        os.setgid(pw_gid)
                        os.setuid(pw_uid)
                    except Exception:
                        pass

            proc_env = os.environ.copy()
            if drop_to_pw_user:
                proc_env["USER"] = pw_user
                proc_env["LOGNAME"] = pw_user
                proc_env["HOME"] = pw_home
                proc_env["XDG_RUNTIME_DIR"] = pw_runtime
                proc_env["PIPEWIRE_RUNTIME_DIR"] = pw_runtime
                proc_env["PULSE_RUNTIME_PATH"] = f"{pw_runtime}/pulse"
            # Comment (audio): Provide a 60ms PulseAudio ring buffer for ALSA/Pulse game streams so JVM class-load/JIT init and Core {0,2} load bursts never trigger audio underruns.
            proc_env.setdefault("PULSE_LATENCY_MSEC", "60")
            if self.cart_spec.get("runtime") == "libretro:freej2me_plus":
                proc_env["VCRT_J2ME_RES"] = str(self._j2me_res)
                proc_env["VCRT_J2ME_SOUND"] = "on"
                proc_env["VCRT_J2ME_FPS"] = "Auto"
                proc_env["VCRT_J2ME_NOALPHA"] = "on"
                # Comment (audio): Without pcm.!default -> pulse, OpenJDK javax.sound opens ALSA ahubi2s0 directly and bypasses PipeWire; scope ALSA_CONFIG_PATH to the J2ME worker so MIDI/WAV route cleanly into PipeWire without altering system ALSA.
                asound_cfg = "/tmp/vipxpert_j2me_asound.conf"
                try:
                    if not os.path.isfile(asound_cfg):
                        with open(asound_cfg, "w", encoding="utf-8") as _af:
                            _af.write(
                                "</usr/share/alsa/alsa.conf>\n"
                                "pcm.!default {\n"
                                "    type pulse\n"
                                "    fallback \"sysdefault\"\n"
                                "}\n"
                                "ctl.!default {\n"
                                "    type pulse\n"
                                "    fallback \"sysdefault\"\n"
                                "}\n"
                            )
                        os.chmod(asound_cfg, 0o644)
                    proc_env["ALSA_CONFIG_PATH"] = asound_cfg
                except Exception:
                    pass
                # Comment (audio): Cap OpenJDK at C1-only compilation (-XX:TieredStopAtLevel=1 -XX:CICompilerCount=2, the minimum valid count) so heavy C2 JIT compilation never spikes Cores {0,2} during game init.
                if "-XX:CICompilerCount=" not in proc_env.get("JAVA_TOOL_OPTIONS", ""):
                    prev_jto = proc_env.get("JAVA_TOOL_OPTIONS", "").strip()
                    proc_env["JAVA_TOOL_OPTIONS"] = f"{prev_jto} -XX:TieredStopAtLevel=1 -XX:CICompilerCount=2".strip()
                jre_bin = os.path.join(_get_repo_root(), "bin", "jre", "bin")
                if os.path.isdir(jre_bin):
                    proc_env["PATH"] = f"{jre_bin}:{proc_env.get('PATH', '')}"
            lr_dir = os.path.join(_get_repo_root(), "bin", "libretro")
            if os.path.isdir(lr_dir):
                prev_ld = proc_env.get("LD_LIBRARY_PATH", "")
                proc_env["LD_LIBRARY_PATH"] = f"{lr_dir}:{prev_ld}" if prev_ld else lr_dir
            # Comment (audio): vipxpert_os.service runs as root while PipeWire runs under user uid (e.g. /run/user/1000); expose XDG_RUNTIME_DIR so pw-cat and javax.sound connect to the live PipeWire daemon.
            if not proc_env.get("XDG_RUNTIME_DIR") or not os.path.exists(os.path.join(proc_env.get("XDG_RUNTIME_DIR", ""), "pipewire-0")):
                for _cand in ("/run/user/1000", "/run/user/1001"):
                    if os.path.exists(os.path.join(_cand, "pipewire-0")):
                        proc_env["XDG_RUNTIME_DIR"] = _cand
                        proc_env["PIPEWIRE_RUNTIME_DIR"] = _cand
                        break

            # Comment (invariant): Keep stdin=PIPE open as a parent-death EOF guard so cart_wasm4 exits immediately even if the host process crashes.
            self._proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                env=proc_env,
                preexec_fn=_preexec,
            )
            self._boosted_audio_tids = set()
            self._fg_tasks.clear()
            self._pump_task = self.bind_foreground_task(self._frame_pump_loop)
            arb = getattr(self.ui, "media_arbiter", None)
            if arb and not self._audio_muted and hasattr(arb, "claim_game_audio"):
                arb.claim_game_audio(self)
            if hasattr(self.ui, 'show_toast'):
                self.ui.show_toast(self.cart_spec.get("name", "Cartridge")[:18], duration=1.0)
        except Exception as e:
            self._error_msg = f"Launch failed: {e}"
            await self.on_stop()
        self.ui.request_render()

    def _boost_worker_audio_threads(self):
        # Comment (audio): Elevate OpenJDK AudioPusher/JitterCorrector/threaded-ml/Java Sound threads inside the worker PGID to nice -15 (~28x CFS weight over nice 0 JIT/GC and SSH tasks on Cores {0,2}).
        if self._proc is None:
            return
        pgid = self._proc.pid
        boosted = getattr(self, "_boosted_audio_tids", None)
        if boosted is None:
            boosted = set()
            self._boosted_audio_tids = boosted
        audio_prefixes = ("AudioPusher", "JitterCorrector", "threaded-ml", "Java Sound")
        try:
            for entry in os.listdir("/proc"):
                if not entry.isdigit():
                    continue
                pid = int(entry)
                if pid != pgid:
                    try:
                        if os.getpgid(pid) != pgid:
                            continue
                    except Exception:
                        continue
                tdir = f"/proc/{pid}/task"
                for te in os.listdir(tdir):
                    if not te.isdigit():
                        continue
                    tid = int(te)
                    if tid in boosted:
                        continue
                    try:
                        tcomm = open(f"{tdir}/{te}/comm", "r", encoding="utf-8", errors="ignore").read().strip()
                        if tcomm.startswith(audio_prefixes):
                            os.setpriority(os.PRIO_PROCESS, tid, -15)
                            boosted.add(tid)
                    except Exception:
                        pass
        except Exception:
            pass

    async def on_pause(self):
        self._buttons_down = 0
        self._w4_gamepad1 = 0
        self._sync_shm_control(quit_req=False)
        arb = getattr(self.ui, "media_arbiter", None)
        if arb and hasattr(arb, "release_game_audio"):
            arb.release_game_audio(self)
        self._save_cart_view()

    async def on_resume(self, previous_app_id=None):
        self._buttons_down = 0
        self._w4_gamepad1 = 0
        if self._proc is None or self._proc.poll() is not None:
            await self.on_start()
            return
        self._sync_shm_control(quit_req=False)
        arb = getattr(self.ui, "media_arbiter", None)
        if arb and not self._audio_muted and hasattr(arb, "claim_game_audio"):
            arb.claim_game_audio(self)
        if self._pump_task is None or self._pump_task.done():
            self._pump_task = self.bind_foreground_task(self._frame_pump_loop)
        self.ui.request_render()

    async def _frame_pump_loop(self):
        exited_cleanly = False
        try:
            while not self.is_paused and self._proc is not None and self._shm_mm is not None:
                rc = self._proc.poll()
                if rc is not None:
                    exited_cleanly = (rc == 0)
                    break
                hud_expired = False
                if self._hud_label and time.monotonic() >= self._hud_expire_ts:
                    self._hud_label = ""
                    hud_expired = True
                seq = struct.unpack_from("<I", self._shm_mm, 8)[0]
                if seq != self._last_seq:
                    self._last_seq = seq
                    if seq in (1, 3, 6, 12, 24, 45, 75, 120):
                        self._boost_worker_audio_threads()
                    fb = self._shm_mm[SHM_HEADER_SIZE:SHM_TOTAL_SIZE]
                    # Comment (optimization): Only wake UIManager.composite_frame when the 8KB grayscale framebuffer actually changed (or a zoom HUD badge expired) so static game menus/title screens sleep at 0Hz instead of spinning MainThread at 60Hz.
                    if fb != self._last_fb:
                        self._last_fb = fb
                        self.ui.request_render()
                    elif hud_expired:
                        self.ui.request_render()
                    # Comment (decision): 100% runtime-adaptive rotation check — once the JVM boots (seq>=95 and lit pixels present), measure the painted content bounding box (bw x bh) in the 128x64 OLED buffer; keep the swapped canvas when a genuine vertical frame is drawn (bw>=44 and bh>=44), or auto-revert to fallback + vertical FILL (zoom_pct=3) if a fixed-screen MIDlet drew a tiny unsupported-screen box.
                    if self._swap_fallback_res is not None and seq >= 95 and max(fb) > 16:
                        xs = [x for y in range(OLED_H) for x in range(OLED_W) if fb[y * OLED_W + x] > 16]
                        ys = [y for y in range(OLED_H) for x in range(OLED_W) if fb[y * OLED_W + x] > 16]
                        bw = (max(xs) - min(xs) + 1) if xs else 0
                        bh = (max(ys) - min(ys) + 1) if ys else 0
                        fallback = self._swap_fallback_res
                        self._swap_fallback_res = None
                        if bw < 44 or bh < 44:
                            self._j2me_res = fallback
                            self._rot_swapped_res = False
                            self._zoom_pct = 3
                            self._save_cart_view()
                            self._set_hud(f"FILL {fallback}", 1.1)
                            asyncio.create_task(self._restart_worker_keep_view())
                            return
                # Comment (timing): Poll the 4-byte SHM frame seq at 4ms (0% CPU when unchanged) instead of 1/60s so asyncio timer overshoot never beats against 60Hz cart_libretro frames and drops frames.
                await asyncio.sleep(0.004)
        except asyncio.CancelledError:
            return
        if exited_cleanly and not self.is_paused and getattr(self.ui, "current_app", None) is self:
            await self.on_stop()
            getattr(self.ui, "active_apps", {}).pop("cartridge_host", None)
            if hasattr(self.ui, "show_toast"):
                self.ui.show_toast("Game Closed", duration=1.0)
            await self.ui.switch_app("cartridges")

    async def _restart_worker_keep_view(self):
        # Comment (invariant): J2ME MIDlets cache Canvas.getWidth()/getHeight() at startApp(); changing _j2me_res mid-run leaves half-painted buffers or black screens unless the worker JVM restarts cleanly with the saved view.
        await self.on_stop()
        await self.on_start()

    async def on_stop(self):
        arb = getattr(self.ui, "media_arbiter", None)
        if arb and hasattr(arb, "release_game_audio"):
            arb.release_game_audio(self)
        self._save_cart_view()
        await self._cancel_foreground_tasks()
        self._pump_task = None

        if self._shm_mm is not None:
            try:
                self._sync_shm_control(quit_req=True)
            except Exception:
                pass

        if self._proc is not None:
            proc = self._proc
            self._proc = None
            # Comment (invariant): setsid() in _preexec makes proc.pid the exact PGID of cart_libretro + its child JVM; always signal -pgid even if cart_libretro already exited after quit_req=True, preventing orphaned java processes from accumulating.
            pgid = proc.pid
            import signal
            try:
                if proc.stdin:
                    proc.stdin.close()
            except Exception:
                pass
            try:
                os.killpg(pgid, signal.SIGCONT)
                os.killpg(pgid, signal.SIGTERM)
            except Exception:
                pass
            if proc.poll() is None:
                try:
                    proc.wait(timeout=0.45)
                except subprocess.TimeoutExpired:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                    try:
                        proc.wait(timeout=0.25)
                    except Exception:
                        pass
            try:
                os.killpg(pgid, signal.SIGKILL)
            except Exception:
                pass

        if self._shm_mm is not None:
            try:
                self._shm_mm.close()
            except Exception:
                pass
            self._shm_mm = None

        if self._shm_fd is not None:
            try:
                os.close(self._shm_fd)
            except Exception:
                pass
            self._shm_fd = None

        if self._shm_path and os.path.exists(self._shm_path):
            try:
                os.unlink(self._shm_path)
            except Exception:
                pass
        self._shm_path = None

    async def update(self):
        pass

    def _draw_state(self):
        if self._error_msg:
            from src.ui.components import scroll_text
            self.layout.hide_header = False
            self.layout.header_text = self.cart_spec.get("name", "Cartridge")[:18]
            self.layout.footer_text = "D: Back"
            err_line = scroll_text(self._error_msg, 20) if len(self._error_msg) > 20 else self._error_msg
            self.layout.body_lines = [("", err_line, "")]
            self.layout.scrollbar = None
            self.layout.render()
            if len(self._error_msg) > 20:
                self.display.has_active_marquee = True
            return
        self.display.draw_gray_frame(0, 0, OLED_W, OLED_H, self._last_fb, scaled_source=True)
        # Comment (constraint): Use a tiny auto-fading top corner badge + 2px crop ticks in '#' mode instead of a centered toast box that covers the game frame.
        if self._zoom_mode and hasattr(self.display, "draw"):
            d = self.display.draw
            for cx, cy in ((0, 0), (OLED_W - 3, 0), (0, OLED_H - 3), (OLED_W - 3, OLED_H - 3)):
                d.rectangle([cx, cy, cx + 2, cy + 2], fill=1)
            if self._hud_label and time.monotonic() < self._hud_expire_ts:
                tw = min(OLED_W - 8, len(self._hud_label) * 6 + 4)
                d.rectangle([4, 2, 4 + tw, 10], fill=0, outline=1)
                self.display.draw_text(6, 3, self._hud_label, font=self.display.font_small, color=1)

    def _set_hud(self, text: str, ttl: float = 0.85):
        import time as _t
        self._hud_label = str(text)
        self._hud_expire_ts = _t.monotonic() + ttl
        self.ui.request_render()

    async def handle_key(self, action: str, key: str):
        import time as _t
        now = _t.monotonic()
        # Comment (timing): Hardware keypad emits DOWN -> UP -> CLICK for every tap; track _last_down_ts so CLICK never double-fires after a real DOWN+UP.
        from_recent_down = (action == "CLICK") and ((now - self._last_down_ts.get(key, 0.0)) < 0.8)
        if action == "DOWN":
            self._last_down_ts[key] = now
        elif action == "CLICK" and from_recent_down:
            self._last_down_ts.pop(key, None)

        if self._zoom_mode:
            if action not in ("DOWN", "REPEAT", "CLICK"):
                return
            is_j2me_z = (self.cart_spec.get("runtime") == "libretro:freej2me_plus")
            if key in ("C", "#") and action == "CLICK":
                self._zoom_mode = False
                self._hud_label = ""
                self._save_cart_view()
                self.ui.request_render()
                return
            if key == "D" and action == "CLICK":
                self._zoom_mode = False
                self._scale_mode = 3
                self._zoom_pct = 4 if is_j2me_z else 100
                self._pan_x = 0
                self._pan_y = 0
                res_changed = False
                if is_j2me_z and self._rot_swapped_res:
                    rw, rh = _parse_wh(self._j2me_res)
                    if rh <= 480 and rw <= 854:
                        self._j2me_res = f"{rh}x{rw}"
                        res_changed = True
                self._rot = 0
                self._rot_swapped_res = False
                self._sync_shm_control()
                self._save_cart_view()
                if res_changed:
                    await self._restart_worker_keep_view()
                self._set_hud("FIT" if is_j2me_z else "100%", 0.9)
                return
            if key == "7" and action in ("DOWN", "CLICK"):
                if from_recent_down:
                    return
                orientations = (
                    (0, "ROT 0"),
                    (1, "VERT 90"),
                    (3, "VERT 270"),
                    (2, "ROT 180"),
                )
                idx = next((i for i, o in enumerate(orientations) if o[0] == self._rot), 0)
                prev_vert = bool(self._rot & 1)
                self._rot, lbl = orientations[(idx + 1) % len(orientations)]
                now_vert = bool(self._rot & 1)
                res_changed = False
                prev_res = self._j2me_res
                # Comment (decision): Universal runtime-adaptive rotation — swap W<->H on every J2ME orientation change so adaptive MIDlets refill portrait/landscape edge-to-edge, while _frame_pump_loop's painted bounding-box check automatically reverts fixed-screen error popups to native canvas + vertical FILL.
                if is_j2me_z and prev_vert != now_vert:
                    rw, rh = _parse_wh(self._j2me_res)
                    if now_vert and rw > rh and rh <= 480 and rw <= 854:
                        self._j2me_res = f"{rh}x{rw}"
                        self._rot_swapped_res = True
                        res_changed = True
                    elif (not now_vert) and rw < rh and (self._rot_swapped_res or rh == rw * 2) and rh <= 480:
                        self._j2me_res = f"{rh}x{rw}"
                        self._rot_swapped_res = False
                        res_changed = True
                self._zoom_pct = 4
                self._pan_x = 0
                self._pan_y = 0
                self._sync_shm_control()
                self._save_cart_view()
                if res_changed:
                    self._swap_fallback_res = prev_res
                    await self._restart_worker_keep_view()
                    self._zoom_mode = True
                self._set_hud(f"{lbl} {self._j2me_res if is_j2me_z else str(self._effective_zoom_pct()) + '%'}", 1.1)
                return
            if is_j2me_z and key in ("1", "3") and action in ("DOWN", "CLICK"):
                if from_recent_down:
                    return
                cur_idx = J2ME_RES_PRESETS.index(self._j2me_res) if self._j2me_res in J2ME_RES_PRESETS else 0
                step_r = -1 if key == "1" else 1
                self._j2me_res = J2ME_RES_PRESETS[(cur_idx + step_r) % len(J2ME_RES_PRESETS)]
                self._rot_swapped_res = False
                self._zoom_pct = 4
                self._pan_x = 0
                self._pan_y = 0
                self._sync_shm_control()
                self._save_cart_view()
                await self._restart_worker_keep_view()
                self._zoom_mode = True
                self._set_hud(f"RES {self._j2me_res}", 1.2)
                return
            if key == "5" and action in ("DOWN", "CLICK"):
                if from_recent_down:
                    return
                self._pan_x = 0
                self._pan_y = 0
                self._sync_shm_control()
                self._set_hud("CENTER", 0.7)
                return
            if key == "0" and action in ("DOWN", "CLICK"):
                if from_recent_down:
                    return
                # Comment (input): '*' is globally reserved for Lock Screen; use '0' inside Zoom & Position mode to cycle fit and edge presets.
                sw, _ = self._current_src_wh()
                native_z = max(50, min(300, int(round(100.0 * sw / OLED_W))))
                presets = (
                    ("FIT", 4, 0, 0),
                    ("FILL W", 3, 0, 0),
                    ("1:1", native_z, 0, 0),
                    ("TOP", 3, 0, -1000),
                    ("BOT", 3, 0, 1000),
                )
                self._preset_idx = (self._preset_idx + 1) % len(presets)
                lbl, zp, px, py = presets[self._preset_idx]
                self._zoom_pct, self._pan_x, self._pan_y = zp, px, py
                self._sync_shm_control()
                self._set_hud(f"{lbl} {self._effective_zoom_pct()}%", 0.95)
                return
            if action in ("DOWN", "REPEAT", "CLICK"):
                if from_recent_down:
                    return
                if key in ("A", "B"):
                    base_z = self._effective_zoom_pct()
                    delta = 8 if key == "A" else -8
                    self._zoom_pct = max(20, min(300, base_z + delta))
                    self._sync_shm_control()
                    self._set_hud(f"Z:{self._zoom_pct}%", 0.75)
                    return
                if key in ("2", "8", "4", "6"):
                    step = 125
                    if key == "4":
                        self._pan_x = max(-1000, self._pan_x - step)
                    elif key == "6":
                        self._pan_x = min(1000, self._pan_x + step)
                    elif key == "2":
                        self._pan_y = max(-1000, self._pan_y - step)
                    elif key == "8":
                        self._pan_y = min(1000, self._pan_y + step)
                    if abs(self._pan_x) <= 75:
                        self._pan_x = 0
                    if abs(self._pan_y) <= 75:
                        self._pan_y = 0
                    self._sync_shm_control()
                    self._set_hud(f"P:{self._pan_x//10},{self._pan_y//10}", 0.75)
                    return
            return

        if key == "D" and action == "CLICK":
            await self.ui.switch_app("cartridges")
            return

        if key == "#" and action == "CLICK":
            self._zoom_mode = True
            self._scale_mode = 3
            self._buttons_down = 0
            self._w4_gamepad1 = 0
            self._sync_shm_control()
            if hasattr(self.ui, "show_toast"):
                if self.cart_spec.get("runtime") == "libretro:freej2me_plus":
                    self.ui.show_toast("AB:Zm 7:Rot 13:Res 0:Fit", duration=1.6)
                else:
                    self.ui.show_toast("AB:Zm 7:Rot 0:Fit", duration=1.5)
            self._set_hud(f"{self._effective_zoom_pct()}% {self._j2me_res if self.cart_spec.get('runtime') == 'libretro:freej2me_plus' else ''}".strip(), 1.1)
            return

        is_j2me = (self.cart_spec.get("runtime") == "libretro:freej2me_plus")
        if key == "0" and ((not is_j2me and action == "CLICK") or (is_j2me and action == "HOLD")):
            if getattr(self, "_arbiter_ducked", False) and not self._audio_muted:
                # One press reclaims game audio from background music without flipping user mute on
                self._arbiter_ducked = False
                self._audio_muted = False
            else:
                self._audio_muted = not self._audio_muted
                if not self._audio_muted:
                    self._arbiter_ducked = False
            self._sync_shm_control()
            arb = getattr(self.ui, "media_arbiter", None)
            if arb:
                if self._audio_muted:
                    if arb.active_source == "GAME":
                        arb.active_source = "NONE"
                    asyncio.create_task(arb._set_game_streams_mute(True, update_host=False))
                elif hasattr(arb, "claim_game_audio"):
                    arb.claim_game_audio(self)
            self._set_hud("MUTE" if self._audio_muted else "AUDIO", 0.8)
            return

        bit = KEY_TO_BIT.get(key)
        w4_bit = KEY_TO_W4_BIT.get(key, 0)
        if action in ("DOWN", "REPEAT"):
            if bit is not None:
                self._buttons_down |= (1 << bit)
            if w4_bit:
                self._w4_gamepad1 |= w4_bit
            self._sync_shm_control()
        elif action == "CLICK":
            if from_recent_down:
                return
            if bit is not None:
                self._buttons_down |= (1 << bit)
            if w4_bit:
                self._w4_gamepad1 |= w4_bit
            self._sync_shm_control()
            async def _release_later(b=bit, wb=w4_bit):
                await asyncio.sleep(0.08)
                if b is not None:
                    self._buttons_down &= ~(1 << b)
                if wb:
                    self._w4_gamepad1 &= ~wb
                self._sync_shm_control()
            asyncio.create_task(_release_later())
        elif action in ("UP", "RELEASE"):
            if bit is not None:
                self._buttons_down &= ~(1 << bit)
            if w4_bit:
                self._w4_gamepad1 &= ~w4_bit
            self._sync_shm_control()


class CartridgeLauncherApp(BaseApp):
    """
    Categorized Cartridge & J2ME Library built on the shared DRY IconDockCarousel:
    Level 0 ('categories'): All Games + auto-platform/folder categories + Rescan.
    Level 1 ('games'): Game cards with embedded 24x18 4-shade J2ME MIDlet icons or platform icons.
    Reversible to Minimal List via '#'.
    """

    CAT_ICON_MAP = {
        "Java ME": "j2me",
        "NES": "nes",
        "Game Boy": "gb",
        "GB": "gb",
        "GBC": "gbc",
        "GBA": "gba",
        "WASM-4": "wasm4",
    }

    def __init__(self, display, ui_manager, db, cart_dir_override: Optional[str] = None):
        super().__init__(display)
        self.ui = ui_manager
        self.db = db
        self._cart_dir_override = cart_dir_override
        self._carts: List[Dict] = []
        self._categories: List[Dict] = []
        self._view_level = "categories"
        self._active_category: str = "All Games"
        self._cat_cursor_saved: int = 0
        from src.ui.dock_carousel import IconDockCarousel
        self.dock = IconDockCarousel(
            display=display,
            ui_manager=ui_manager,
            db=db,
            title="Carts",
            entries=[],
            parent_app_id="app_selector",
            on_select=self._on_dock_select,
            on_back=self._on_dock_back,
        )

    def _reload_list(self, preserve_view: bool = True):
        self._carts = discover_cartridges(self._cart_dir_override)
        cat_buckets: Dict[str, List[int]] = {}
        preferred_order = ["Java ME", "NES", "Game Boy", "GBA", "WASM-4"]
        for i, c in enumerate(self._carts):
            cat = str(c.get("category") or "Other")
            cat_buckets.setdefault(cat, []).append(i)

        ordered_cats = [c for c in preferred_order if c in cat_buckets] + sorted(
            c for c in cat_buckets if c not in preferred_order
        )
        cats: List[Dict] = []
        if self._carts:
            cats.append({
                "kind": "cat",
                "cat_id": "__all__",
                "name": "All Games",
                "minimal_name": f"All Games ({len(self._carts)})",
                "sub": f"{len(self._carts)}",
                "show_sub_inline": True,
                "icon": "all_grid",
            })
            for cname in ordered_cats:
                idxs = cat_buckets[cname]
                sample_gray = next((self._carts[k].get("icon_gray") for k in idxs if self._carts[k].get("icon_gray")), None)
                cat_icon = self.CAT_ICON_MAP.get(cname, "folder")
                entry = {
                    "kind": "cat",
                    "cat_id": cname,
                    "name": cname,
                    "minimal_name": f"{cname} ({len(idxs)})",
                    "sub": f"{len(idxs)}",
                    "show_sub_inline": True,
                    "icon": cat_icon,
                }
                if cat_icon == "folder" and sample_gray:
                    entry["icon_gray"] = sample_gray
                cats.append(entry)
        else:
            cats.append({
                "kind": "empty",
                "name": "Drop .jar/.nes/.wasm",
                "minimal_name": "Drop .jar/.nes in /cartridges",
                "suffix": "",
                "icon": "gamepad",
            })
        cats.append({
            "kind": "rescan",
            "name": "Rescan",
            "minimal_name": "Rescan Cartridges",
            "suffix": "↻",
            "icon": "rescan",
        })
        self._categories = cats

        if preserve_view and self._view_level == "games" and self._carts:
            self._mount_games_view(self._active_category, preserve_cursor=True)
        else:
            self._view_level = "categories"
            self.dock.set_entries(self._categories, title="Carts", preserve_cursor=preserve_view)

    def _mount_games_view(self, cat_id: str, preserve_cursor: bool = False):
        self._view_level = "games"
        self._active_category = cat_id
        filtered = [
            (idx, c)
            for idx, c in enumerate(self._carts)
            if cat_id == "__all__" or str(c.get("category") or "Other") == cat_id
        ]
        if not filtered:
            self._view_level = "categories"
            self.dock.set_entries(self._categories, title="Carts", cursor_index=self._cat_cursor_saved)
            return
        game_entries: List[Dict] = []
        for cart_idx, c in filtered:
            tag = c.get("tag") or "[APP]"
            rt = str(c.get("runtime") or "")
            game_entries.append({
                "kind": "game",
                "cart_idx": cart_idx,
                "name": c["name"],
                "minimal_name": f"{c['name']} {tag}",
                "icon": c.get("icon") or _runtime_icon_kind(rt),
                "icon_gray": c.get("icon_gray"),
            })
        hdr = "All" if cat_id == "__all__" else cat_id[:9]
        self.dock.set_entries(game_entries, title=hdr, preserve_cursor=preserve_cursor)

    async def _on_dock_select(self, _idx: int, entry: Dict):
        kind = entry.get("kind")
        if kind == "rescan":
            self._reload_list(preserve_view=False)
            if hasattr(self.ui, "show_toast"):
                self.ui.show_toast(f"Found {len(self._carts)} cart(s)", duration=1.0)
            self.ui.request_render()
            return
        if kind == "cat":
            self._cat_cursor_saved = self.dock.cursor_index
            self._mount_games_view(entry["cat_id"], preserve_cursor=False)
            self.ui.request_render()
            return
        if kind == "game":
            cidx = int(entry["cart_idx"])
            if 0 <= cidx < len(self._carts):
                spec = self._carts[cidx]
                existing = getattr(self.ui, "active_apps", {}).get("cartridge_host")
                if (
                    isinstance(existing, CartridgeHostApp)
                    and existing.cart_spec.get("entry") == spec.get("entry")
                    and existing._proc is not None
                    and existing._proc.poll() is None
                ):
                    await self.ui.switch_app("cartridge_host")
                else:
                    host = CartridgeHostApp(self.display, self.ui, spec)
                    await self.ui.switch_app("cartridge_host", fallback_app=host)

    async def _on_dock_back(self):
        if self._view_level == "games":
            self._view_level = "categories"
            self.dock.set_entries(self._categories, title="Carts", cursor_index=self._cat_cursor_saved)
            self.ui.request_render()
        else:
            await self.ui.switch_app("app_selector")

    async def on_start(self):
        self._reload_list(preserve_view=False)
        self.dock.on_enter()
        self.ui.request_render()

    async def on_resume(self, previous_app_id=None):
        self._reload_list(preserve_view=True)
        self.dock.on_enter()
        self.ui.request_render()

    async def on_stop(self):
        pass

    async def update(self):
        self.ui.request_render()

    async def handle_key(self, action: str, key: str):
        await self.dock.handle_key(action, key)

    def _draw_state(self):
        self.dock.draw()
