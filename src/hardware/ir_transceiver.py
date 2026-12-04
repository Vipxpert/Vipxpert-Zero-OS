# /vipxpert_minimal_os/src/hardware/ir_transceiver.py
import asyncio
import os
import glob
import time
import subprocess

class IRTransceiver:
    """
    Hardware abstraction for the Infrared subsystem.
    Interfaces with the modern Linux 'ir-ctl' (v4l-utils) toolkit to send
    and receive pulse-space timing waveforms via the kernel LIRC drivers.
    """
    def __init__(self):
        self.rx_device = None
        self.tx_device = None
        self._probe_hardware()

    def _probe_hardware(self):
        """Dynamically scans /dev/lirc* features via subprocess to assign correct tx/rx nodes."""
        import os
        import subprocess
        
        self.tx_device = None
        self.rx_device = None
        
        try:
            # Grab all lirc nodes, sorted so it's deterministic
            lirc_nodes = sorted([f"/dev/{d}" for d in os.listdir('/dev') if d.startswith('lirc')])
        except FileNotFoundError:
            print("[IR Hardware] WARNING: No /dev/lirc devices found.")
            return
            
        for node in lirc_nodes:
            try:
                # Run ir-ctl feature probe
                result = subprocess.run(['ir-ctl', '-d', node, '-f'], capture_output=True, text=True, check=True)
                output = result.stdout
                
                if "Device can send raw IR" in output:
                    print(f"[IR Hardware] Found Transmitter on {node}")
                    self.tx_device = node
                
                if "Device can receive raw IR" in output:
                    print(f"[IR Hardware] Found Receiver on {node}")
                    self.rx_device = node
                    
            except Exception as e:
                print(f"[IR Hardware] Failed to probe {node}: {e}")

        if not self.tx_device:
            print("[IR Hardware] WARNING: No IR Transmitter found.")
        if not self.rx_device:
            print("[IR Hardware] WARNING: No IR Receiver found.")

    def is_ready(self) -> bool:
        return bool(self.tx_device and self.rx_device)

    @staticmethod
    def _tokens_to_i32(tokens: list):
        import ctypes
        vals = []
        for t in tokens:
            if isinstance(t, int):
                vals.append(t)
            elif isinstance(t, str) and len(t) >= 2 and (t[0] == "+" or t[0] == "-") and t[1:].isdigit():
                v = int(t[1:])
                vals.append(v if t[0] == "+" else -v)
        arr = (ctypes.c_int32 * max(1, len(vals)))(*vals)
        return arr, len(vals)

    @staticmethod
    def parse_pulses(raw_str: str):
        """Parses ir-ctl output lines (+9000 -4500 or pulse 9000 / space 4500) into signed microsecond ints (+mark, -space)."""
        if not raw_str:
            return []
        import ctypes
        from src.scenes.savers import get_rust_scenes_lib
        rlib = get_rust_scenes_lib()
        if rlib is not None and hasattr(rlib, "ir_parse_pulses"):
            raw_b = raw_str.encode("utf-8", errors="ignore")
            cap = max(64, len(raw_b) // 3)
            out_arr = (ctypes.c_int32 * cap)()
            n = int(rlib.ir_parse_pulses(raw_b, len(raw_b), out_arr, cap))
            return [int(out_arr[i]) for i in range(n)]
        out = []
        toks = raw_str.replace("pulse ", "+").replace("space ", "-").split()
        for t in toks:
            if (t.startswith("+") or t.startswith("-")) and t[1:].isdigit():
                val = int(t[1:])
                out.append(val if t[0] == "+" else -val)
        return out

    @classmethod
    def decode_protocol(cls, pulses: list) -> str:
        """Automatically decodes NEC, Samsung, Sony SIRC, Philips RC5, or RC6 hex addresses from signed us timings."""
        import ctypes
        from src.scenes.savers import get_rust_scenes_lib
        rlib = get_rust_scenes_lib()
        if rlib is not None and hasattr(rlib, "ir_decode_protocol"):
            out_buf = ctypes.create_string_buffer(64)
            if not pulses:
                n = int(rlib.ir_decode_protocol(None, 0, out_buf, 64))
            else:
                p_arr = (ctypes.c_int32 * len(pulses))(*[int(p) for p in pulses])
                n = int(rlib.ir_decode_protocol(p_arr, len(pulses), out_buf, 64))
            return out_buf.raw[:n].decode("ascii", errors="ignore")

        pairs = []
        i = 0
        while i < len(pulses):
            if pulses[i] > 0:
                mk = pulses[i]
                sp = abs(pulses[i + 1]) if (i + 1 < len(pulses) and pulses[i + 1] < 0) else 25000
                pairs.append((mk, sp))
                i += 2
            else:
                i += 1
        if not pairs:
            return "WAITING..."

        h_mk, h_sp = pairs[0]
        if 7500 <= h_mk <= 10500 and 1700 <= h_sp <= 2800 and len(pairs) <= 3:
            return "NEC REPEAT"
        if 7500 <= h_mk <= 10500 and 3600 <= h_sp <= 5400 and len(pairs) >= 33:
            bits = 0
            for idx in range(1, 33):
                _, sp = pairs[idx]
                if sp > 1100:
                    bits |= (1 << (idx - 1))
            return f"NEC {bits & 0xFFFF:04X}:{(bits >> 16) & 0xFF:02X}"
        if 3600 <= h_mk <= 5400 and 3600 <= h_sp <= 5400 and len(pairs) >= 33:
            bits = 0
            for idx in range(1, 33):
                _, sp = pairs[idx]
                if sp > 1100:
                    bits |= (1 << (idx - 1))
            return f"SAM {bits & 0xFFFF:04X}:{(bits >> 16) & 0xFF:02X}"
        if 1900 <= h_mk <= 2900 and 350 <= h_sp <= 950 and len(pairs) >= 12:
            nbits = min(20, len(pairs) - 1)
            bits = 0
            for idx in range(1, nbits + 1):
                mk, _ = pairs[idx]
                if mk > 900:
                    bits |= (1 << (idx - 1))
            return f"SIRC {bits >> 7:02X}:{bits & 0x7F:02X} ({nbits}b)"
        if 2100 <= h_mk <= 3200 and 600 <= h_sp <= 1250 and len(pairs) >= 10:
            sig = 0
            for idx, (mk, sp) in enumerate(pairs[1:17]):
                if mk > 650 or sp > 650:
                    sig |= (1 << idx)
            return f"RC6 0x{sig:04X} ({len(pairs)}p)"
        if 600 <= h_mk <= 1950 and len(pairs) >= 6 and all(450 <= m <= 2200 for m, _ in pairs[:6]):
            sig = 0
            for idx, (mk, sp) in enumerate(pairs[:14]):
                if mk > 1300 or sp > 1300:
                    sig |= (1 << idx)
            return f"RC5 0x{sig:04X} ({len(pairs)}p)"
        tot_us = sum(m + min(s, 10000) for m, s in pairs)
        return f"RAW {len(pairs)}p ({tot_us/1000.0:.1f}ms)"

    @staticmethod
    def _clean_burst(tokens: list) -> list:
        """Strips leading/trailing spaces and <280us EMI glitches so raw LIRC bursts start and end cleanly on real +pulses."""
        import ctypes
        from src.scenes.savers import get_rust_scenes_lib
        rlib = get_rust_scenes_lib()
        if rlib is not None and hasattr(rlib, "ir_clean_and_normalize"):
            in_arr, n_in = IRTransceiver._tokens_to_i32(tokens)
            if n_in == 0:
                return []
            out_arr = (ctypes.c_int32 * n_in)()
            n_out = int(rlib.ir_clean_and_normalize(in_arr, n_in, 0, out_arr, n_in))
            return [f"+{out_arr[i]}" if out_arr[i] >= 0 else f"{out_arr[i]}" for i in range(n_out)]

        out = [t for t in tokens if (t.startswith("+") or t.startswith("-")) and t[1:].isdigit()]
        while out:
            if out[0].startswith("-"):
                out.pop(0)
            elif int(out[0][1:]) < 280:
                out.pop(0)
                if out and out[0].startswith("-"):
                    out.pop(0)
            else:
                break
        while out:
            if out[-1].startswith("-"):
                out.pop()
            elif int(out[-1][1:]) < 280:
                out.pop()
                if out and out[-1].startswith("-"):
                    out.pop()
            else:
                break
        return out

    def _tokens_match(self, tokens1: list, tokens2: list, tolerance: float = 0.25, min_abs_us: int = 200) -> bool:
        if not tokens1 or len(tokens1) != len(tokens2):
            return False
        from src.scenes.savers import get_rust_scenes_lib
        rlib = get_rust_scenes_lib()
        if rlib is not None and hasattr(rlib, "ir_tokens_fuzzy_match"):
            a1, n1 = self._tokens_to_i32(tokens1)
            a2, n2 = self._tokens_to_i32(tokens2)
            if n1 != len(tokens1) or n2 != len(tokens2):
                return False
            return bool(rlib.ir_tokens_fuzzy_match(a1, n1, a2, n2, float(tolerance), int(min_abs_us)))
        for t1, t2 in zip(tokens1, tokens2):
            if t1[0] != t2[0]:
                return False
            try:
                val1 = int(t1[1:])
                val2 = int(t2[1:])
                # Comment (invariant): Floor tolerance at 200us so GPIO IR receiver pulse-widening/space-narrowing jitter on 400-600us bits never causes false mismatches.
                allowed = max(min_abs_us, max(val1, val2) * tolerance)
                if abs(val1 - val2) > allowed:
                    return False
            except ValueError:
                return False
        return True

    def _normalize_repeating_burst(self, burst: list, repeat_count: int = 3) -> list:
        """Detects short-gap (<20ms, >=5.5ms) repeating sub-frames (e.g. 12-bit fan remotes) and canonicalizes them to a fixed repeat count."""
        # Comment (invariant): Remotes with 5.5ms-19ms inter-frame gaps emit 4-9 repeats per tap (variable token count); normalizing >=2 matching sub-frames makes captures deterministic while preserving non-repeating 2-part A/C frames.
        import ctypes
        from src.scenes.savers import get_rust_scenes_lib
        rlib = get_rust_scenes_lib()
        if rlib is not None and hasattr(rlib, "ir_clean_and_normalize"):
            in_arr, n_in = self._tokens_to_i32(burst)
            if n_in == 0:
                return burst
            cap = max(n_in + 16, n_in * max(1, repeat_count))
            out_arr = (ctypes.c_int32 * cap)()
            n_out = int(rlib.ir_clean_and_normalize(in_arr, n_in, max(1, int(repeat_count)), out_arr, cap))
            return [f"+{out_arr[i]}" if out_arr[i] >= 0 else f"{out_arr[i]}" for i in range(n_out)]

        subframes = []
        gaps = []
        cur = []
        for t in burst:
            if t.startswith("-") and int(t[1:]) >= 5500:
                if cur:
                    subframes.append(self._clean_burst(cur))
                    gaps.append(int(t[1:]))
                    cur = []
            else:
                cur.append(t)
        if cur:
            subframes.append(self._clean_burst(cur))

        valid_subs = [sf for sf in subframes if sum(1 for x in sf if x.startswith("+")) >= 8]
        if len(valid_subs) < 2:
            return burst

        best_cluster = []
        for cand in valid_subs:
            cluster = [sf for sf in valid_subs if self._tokens_match(cand, sf)]
            if len(cluster) > len(best_cluster):
                best_cluster = cluster

        if len(best_cluster) < 2:
            return burst

        rep = best_cluster[0]
        med_gap = sorted(gaps)[len(gaps) // 2] if gaps else 8000
        out = []
        for i in range(repeat_count):
            if i > 0:
                out.append(f"-{med_gap}")
            out.extend(rep)
        return out

    def _fuzzy_match_signals(self, sig1: str, sig2: str, tolerance: float = 0.25, min_abs_us: int = 200) -> bool:
        """Compares two cleaned IR strings: exact pulse count, matching signs, and within max(200us, 25%) jitter."""
        tokens1 = self._clean_burst(sig1.split())
        tokens2 = self._clean_burst(sig2.split())
        return self._tokens_match(tokens1, tokens2, tolerance=tolerance, min_abs_us=min_abs_us)

    async def receive_raw(self, timeout: int = 5, cancel_event: asyncio.Event = None) -> str | None:
        """Records incoming IR pulses by streaming real-time density windows."""
        if not self.is_ready():
            self._probe_hardware()
            
        # Lock to a local variable to satisfy strict type-checkers
        rx_node = self.rx_device
        if not rx_node:
            return None
            
        try:
            # Direct executable invocation prevents orphaned background shell processes
            process = await asyncio.create_subprocess_exec(
                "stdbuf", "-o0", "ir-ctl", "-d", rx_node, "-r",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
            
            captured_lines = []
            start_time = time.time()
            
            while time.time() - start_time < timeout:
                if cancel_event and cancel_event.is_set():
                    try:
                        process.kill()
                        await process.wait()
                    except Exception: pass
                    return "CANCELLED"
                    
                try:
                    if process.stdout is None:
                        break
                    read_task = process.stdout.readline()
                    line_bytes = await asyncio.wait_for(read_task, timeout=0.200)
                    
                    if not line_bytes:
                        # Stream ended. Did it crash?
                        await process.wait()
                        if process.returncode != 0 and process.stderr:
                            err = await process.stderr.read()
                            raise Exception(err.decode().strip() or "Device busy or rejected")
                        break
                        
                    line = line_bytes.decode().strip()
                    if line:
                        captured_lines.append(line)
                        
                except asyncio.TimeoutError:
                    # 200ms of silence detected. Run the Payload Isolator!
                    all_tokens = " ".join(captured_lines).split()
                    bursts = []
                    current_burst = []
                    
                    for token in all_tokens:
                        if token.startswith("-") and token[1:].isdigit() and int(token[1:]) > 20000:
                            if current_burst:
                                bursts.append(current_burst)
                                current_burst = []
                            continue
                        current_burst.append(token)
                    if current_burst:
                        bursts.append(current_burst)

                    # Comment (invariant): Reject <=280us ambient EMI spikes on /dev/lirc1 (measured up to +184us idle) by requiring >=12 pulses >=300us and at least one >=750us mark.
                    for raw_burst in bursts:
                        burst = self._clean_burst(raw_burst)
                        pulses = [int(t[1:]) for t in burst if t.startswith("+")]
                        valid_pulses = sum(1 for p in pulses if p >= 300)
                        max_pulse = max(pulses, default=0)

                        if valid_pulses >= 12 and max_pulse >= 750:
                            try:
                                process.kill()
                                await process.wait()
                            except Exception: pass
                            norm_burst = self._normalize_repeating_burst(burst)
                            isolated_string = " ".join(norm_burst)
                            head_preview = " ".join(norm_burst[:6])
                            print(f"[IR Engine] Signal isolated! ({len(burst)}->{len(norm_burst)} tokens: {head_preview} ...)", flush=True)
                            return isolated_string
                            
                    # Only noise found so far. Clear buffer and keep listening.
                    captured_lines.clear()
            
            # Timeout reached without success
            try:
                process.kill()
                await process.wait()
            except Exception:
                pass
            return None
                
        except Exception as e:
            print(f"[IR Hardware Fault] Stream tracking failed: {e}", flush=True)
            try:
                process.kill()
                await process.wait()
            except Exception:
                pass
            raise e  # Bubble this back up to the UI Toast!
        return None

    async def send_raw(self, pulse_string: str) -> bool:
        """Blasts raw pulse-space strings out of the transmitter node."""
        if not self.is_ready():
            self._probe_hardware()
            
        # Lock to a local variable to satisfy strict type-checkers
        tx_node = self.tx_device
        if not tx_node or not pulse_string:
            return False
            
        # --- Translate math symbols to lirc syntax ---
        formatted_lines = []
        for token in pulse_string.split():
            if token.startswith('+'):
                formatted_lines.append(f"pulse {token[1:]}")
            elif token.startswith('-'):
                formatted_lines.append(f"space {token[1:]}")
        lirc_payload = "\n".join(formatted_lines) + "\n"
            
        try:
            # Some ir-ctl versions reject '-' for stdin. 
            # We dump to a RAM-backed temp file to guarantee execution.
            tmp_file = "/tmp/ir_payload.txt"
            with open(tmp_file, "w") as f:
                f.write(lirc_payload)

            # Direct executable invocation prevents orphaned shells
            # Explicitly force 38kHz carrier so the TV receiver doesn't filter it as noise
            process = await asyncio.create_subprocess_exec(
                "ir-ctl", "-d", tx_node, "--carrier=38000", "-s", tmp_file,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
            
            _, stderr = await process.communicate()
            
            if process.returncode != 0:
                err_text = stderr.decode().strip()
                raise Exception(f"ir-ctl: {err_text}" if err_text else "ir-ctl process failed")
                
            return True
        except Exception as e:
            # Bubble this up to the UI so it doesn't fail silently
            raise e

    async def stream_raw_continuous(self):
        """Continuously yields raw IR pulses for real-time oscilloscope tracking."""
        if not self.is_ready():
            self._probe_hardware()
            
        rx_node = self.rx_device
        if not rx_node:
            yield "ERROR: No RX Device"
            return
            
        process = await asyncio.create_subprocess_exec(
            "stdbuf", "-o0", "ir-ctl", "-d", rx_node, "-r",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        
        try:
            while True:
                if process.stdout is None:
                    break
                try:
                    read_task = process.stdout.readline()
                    # 150ms timeout precisely defines the end of an IR burst
                    line_bytes = await asyncio.wait_for(read_task, timeout=0.150)
                    if not line_bytes:
                        break
                    line = line_bytes.decode().strip()
                    if line:
                        yield line
                except asyncio.TimeoutError:
                    yield "SILENCE"
        finally:
            try:
                process.kill()
                await process.wait()
            except Exception:
                pass
