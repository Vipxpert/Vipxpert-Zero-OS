# /vipxpert_minimal_os/src/hardware/keypad.py
import asyncio
import os
import threading
import time
import gpiod
from gpiod.line import Direction, Value, Bias, Drive

class Keypad:
    # Reverted to confirmed working rows and mapped C4 to valid Pin 7 (PI12 -> GPIO 268)
    # ROWS = [226, 227, 229, 230] 
    # COLS = [231, 232, 233, 268]

    # ROWS = [226, 227, 229, 230] 
    # COLS = [231, 232, 233, 268]

    # Final corrected software-to-hardware mapping layout
    ROWS = [226, 227, 229, 230] 
    COLS = [231, 232, 233, 268]
    
    KEYMAP = [
        ['1', '2', '3', 'A'],
        ['4', '5', '6', 'B'],
        ['7', '8', '9', 'C'],
        ['*', '0', '#', 'D']
    ]

    def __init__(self):
        self.chip_path = "/dev/gpiochip1"
        self.request = None
        self.last_pressed = None
        self.pressed_time = 0
        
        # Dedicated Hardware Thread & Zero-Lag Event Queue State
        self.is_running = False
        self._raw_active_key = None
        self._raw_active_keys = set()
        self._hardware_thread = None
        self._loop = None
        self._event_queue = None
        self._release_miss_count = 0

        # Diagnostics
        self.debug_noise = True

        # Time-Aware Edge Detection Configs (Independent per-key state for simultaneous gaming input)
        self.hold_threshold = 0.8
        self._active_keys = {}
        self.current_key = None
        self.press_time = 0.0
        self.hold_emitted = False
        self.last_repeat_time = 0.0
        self.current_repeat_delay = 0.15


        # Adjust these parameters to eliminate capacitive ghosting / EMI floating triggers.
        
#         self.settle_time = 0.005 # Time (s) for row pin voltage to stabilize after dropping LOW.
#         self.target_samples = 5 # Total matching sequential validations required to accept a press.
#         self.sample_delay = 0.02 # Time (s) between checks inside the multi-sample validation window.
#         self.master_poll_interval = 0.02 # Global sleep time (s) before starting a completely new matrix sweep.

        # --- ALL-16-BUTTON HIGH-SENSITIVITY TIMING KNOBS ---
        # Comment (hardware-quirk): Row 1 (GPIO 226 / PH2: keys 1, 2, 3, A) and Row 2 (GPIO 227 / PH3: keys 4, 5, 6, B) share higher pad capacitance + membrane contact resistance, and the old single-sample gatekeeper + 2-stage polling sleep rejected taps when sample #1 bounced or added ~24ms CLICK lag. Use Drive.OPEN_DRAIN + Bias.PULL_UP on all 4 rows, unconditional 3-pass batch get_values(COLS) 2-of-3 majority voting, 1-sweep release hysteresis, and direct call_soon_threadsafe asyncio.Queue wake.
        self.row0_settle_time = 0.00095   # 950us uniform RC settle for PH2/PH3 UART5 mux pads (Rows 1..2)
        self.settle_time = 0.00085        # 850us RC settle for Rows 3..4
        self.target_samples = 3           # Unconditional 3-pass batch column snapshot per row
        self.min_valid_samples = 2        # 2-of-3 majority threshold (catches >=4ms taps, rejects <350us EMI)
        self.sample_delay = 0.00035       # 350us between batch reads (~1.55ms total per row, ~6.4ms full matrix)
        self.master_poll_interval = 0.004 # 4ms inter-sweep rest (~93Hz full-matrix cadence, <10ms worst-case latency)
        self.release_debounce_sweeps = 1  # Bridge 1 transient open sweep (~9ms) so worn domes never chatter/drop
        self._empty_keys = frozenset()

    def _try_open_rust_keypad(self):
        self._rust_kp_lib = None
        self._rust_kp_handle = None
        try:
            import ctypes
            so_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "bin", "libvip_oled_fast.so"))
            if not os.path.isfile(so_path):
                return False
            lib = ctypes.CDLL(so_path)
            if not hasattr(lib, "keypad_open"):
                return False
            lib.keypad_open.argtypes = [ctypes.c_char_p] + [ctypes.c_uint32] * 8
            lib.keypad_open.restype = ctypes.c_void_p
            lib.keypad_scan_mask.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32]
            lib.keypad_scan_mask.restype = ctypes.c_uint16
            lib.keypad_close.argtypes = [ctypes.c_void_p]
            lib.keypad_close.restype = None
            handle = lib.keypad_open(
                self.chip_path.encode("ascii"),
                self.ROWS[0], self.ROWS[1], self.ROWS[2], self.ROWS[3],
                self.COLS[0], self.COLS[1], self.COLS[2], self.COLS[3],
            )
            if handle:
                self._rust_kp_lib = lib
                self._rust_kp_handle = handle
                self._rust_kp_scan = lib.keypad_scan_mask
                self._rust_kp_args = (
                    int(self.row0_settle_time * 1_000_000),
                    int(self.settle_time * 1_000_000),
                    int(self.sample_delay * 1_000_000),
                    int(self.min_valid_samples),
                )
                return True
        except Exception:
            self._rust_kp_lib = None
            self._rust_kp_handle = None
        return False

    def setup(self):
        if not self._try_open_rust_keypad():
            line_config = {}
            for r in self.ROWS:
                line_config[r] = gpiod.LineSettings(
                    direction=Direction.OUTPUT,
                    drive=Drive.OPEN_DRAIN,
                    bias=Bias.PULL_UP,
                    output_value=Value.ACTIVE,
                )
            for c in self.COLS:
                line_config[c] = gpiod.LineSettings(
                    direction=Direction.INPUT,
                    bias=Bias.PULL_UP,
                )

            self.request = gpiod.request_lines(
                self.chip_path,
                consumer="os-keypad",
                config=line_config,
            )

        self.is_running = True
        self._hardware_thread = threading.Thread(
            target=self._hardware_scan_loop,
            daemon=True,
            name="KeypadScanner",
        )
        self._hardware_thread.start()

    def _emit_event(self, evt):
        loop = self._loop
        q = self._event_queue
        if loop is not None and q is not None and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(q.put_nowait, evt)
            except Exception:
                pass

    def _filter_ghost_hits(self, hit_coords):
        """Allows any 2 simultaneous keys (or same-row/col 3+ keys) while blocking 4th-corner rectangle ghosting on a diode-less matrix."""
        if not hit_coords:
            return set()
        chars = {self.KEYMAP[r][c] for r, c in hit_coords}
        # Comment (hardware-quirk): On a passive diode-less 4x4 matrix scanned with Drive.OPEN_DRAIN, any 2 keys (or 3+ keys sharing a single row or single column) are electrically unambiguous; only >=3 hits spanning >=2 rows and >=2 cols can form a phantom 4th-corner rectangle, so freeze to already-held keys in that case.
        if len(hit_coords) >= 3:
            rows_hit = {r for r, _ in hit_coords}
            cols_hit = {c for _, c in hit_coords}
            if len(rows_hit) >= 2 and len(cols_hit) >= 2:
                return {k for k in self._active_keys if k in chars}
        return chars

    def scan_matrix_sync(self):
        """Unconditional 3-pass batch-ioctl matrix scan across all 16 buttons returning the set of active keys with rectangle ghost guard."""
        rhandle = self._rust_kp_handle
        if rhandle:
            r0_us, st_us, sd_us, min_s = self._rust_kp_args
            mask = self._rust_kp_scan(rhandle, r0_us, st_us, sd_us, min_s)
            if mask == 0:
                return self._empty_keys
            hit_coords = [(idx >> 2, idx & 3) for idx in range(16) if (mask & (1 << idx))]
            return self._filter_ghost_hits(hit_coords)
        if not self.request:
            return set()

        min_hits = self.min_valid_samples
        hit_coords = []
        try:
            for r_idx, r_pin in enumerate(self.ROWS):
                self.request.set_value(r_pin, Value.INACTIVE)
                time.sleep(self.row0_settle_time if r_idx <= 1 else self.settle_time)

                # Take all 3 batch snapshots of COLS unconditionally so an initial contact bounce never aborts detection
                s0 = self.request.get_values(self.COLS)
                time.sleep(self.sample_delay)
                s1 = self.request.get_values(self.COLS)
                time.sleep(self.sample_delay)
                s2 = self.request.get_values(self.COLS)

                self.request.set_value(r_pin, Value.ACTIVE)
                time.sleep(0.00018)

                for c_idx in range(4):
                    low_cnt = (
                        (1 if s0[c_idx] == Value.INACTIVE else 0)
                        + (1 if s1[c_idx] == Value.INACTIVE else 0)
                        + (1 if s2[c_idx] == Value.INACTIVE else 0)
                    )
                    if low_cnt >= min_hits:
                        hit_coords.append((r_idx, c_idx))
        except Exception:
            return set()

        return self._filter_ghost_hits(hit_coords)

    def _process_scan_keys(self, pressed_keys: set, now: float):
        """Updates independent per-key DOWN/HOLD/REPEAT/CLICK/UP state machines for simultaneous multi-key input."""
        self._raw_active_keys = pressed_keys

        # 1. Process newly pressed and continuously held keys independently
        for k in pressed_keys:
            st = self._active_keys.get(k)
            if st is None:
                self._active_keys[k] = {
                    'press_time': now,
                    'hold_emitted': False,
                    'last_repeat_time': now,
                    'repeat_delay': 0.15,
                    'release_miss': 0,
                }
                self.current_key = k
                self._emit_event(('DOWN', k))
            else:
                st['release_miss'] = 0
                duration = now - st['press_time']
                if duration >= self.hold_threshold and not st['hold_emitted']:
                    st['hold_emitted'] = True
                    self._emit_event(('HOLD', k))
                if duration >= 0.25:
                    elapsed = now - st['last_repeat_time']
                    if elapsed >= st['repeat_delay']:
                        ticks = min(4, max(1, int(elapsed / st['repeat_delay'])))
                        for _ in range(ticks):
                            self._emit_event(('REPEAT', k))
                        st['last_repeat_time'] = now
                        st['repeat_delay'] = max(0.020, st['repeat_delay'] * 0.7)

        # 2. Debounce and emit CLICK + UP for any released keys without affecting other still-held keys
        released_now = []
        for k, st in list(self._active_keys.items()):
            if k not in pressed_keys:
                if st['release_miss'] < self.release_debounce_sweeps:
                    st['release_miss'] += 1
                else:
                    released_now.append((k, st['hold_emitted']))
                    del self._active_keys[k]

        for k, was_hold in released_now:
            if not was_hold:
                self._emit_event(('CLICK', k))
            self._emit_event(('UP', k))

        if self._active_keys:
            if self.current_key not in self._active_keys:
                self.current_key = next(reversed(self._active_keys))
            self._raw_active_key = self.current_key
        else:
            self.current_key = None
            self._raw_active_key = None

    def _hardware_scan_loop(self):
        """Deterministic multi-key edge/hold/repeat state machine pinned to Cores 0,2 feeding poll_keys with 0ms polling lag."""
        # Comment (invariant): Pin KeypadScanner strictly to Cores 0,2 and push validated transitions into _event_queue via call_soon_threadsafe so fast <20ms taps on R1/R2/C1 never vanish between poll sleeps and GPIO ioctls never touch Core 1 or Core 3.
        try:
            os.sched_setaffinity(0, {0, 2})
        except Exception:
            pass

        scan_sync = self.scan_matrix_sync
        process_keys = self._process_scan_keys
        empty_keys = self._empty_keys
        mono = time.monotonic
        sleep = time.sleep
        while self.is_running:
            pressed_keys = scan_sync()
            if pressed_keys or self._active_keys:
                process_keys(pressed_keys, mono())
            elif self._raw_active_keys:
                self._raw_active_keys = empty_keys

            ui = getattr(self, 'ui_manager', None)
            # Comment (invariant): UIManager does not always initialize is_screen_off before the first screen-off transition; guard with getattr so KeypadScanner never dies with AttributeError.
            if ui is not None and getattr(ui, 'is_screen_off', False) and not self._active_keys:
                sleep(0.030)  # ~33Hz low-power wake scan (<36ms '*' wake response)
            else:
                sleep(self.master_poll_interval)

    async def poll_keys(self, callback):
        """Awaits hardware key transitions directly from _event_queue with zero polling sleep lag."""
        self._loop = asyncio.get_running_loop()
        q = asyncio.Queue()
        self._event_queue = q
        try:
            while self.is_running:
                evt = await q.get()
                if evt is None:
                    break
                if evt[0] == 'REPEAT' and q.qsize() > 2:
                    continue
                await callback(evt)
                if evt[0] in ('REPEAT', 'HOLD'):
                    self.last_repeat_time = time.monotonic()
        except asyncio.CancelledError:
            return
        except Exception as e:
            if "RequestReleasedError" in type(e).__name__:
                return
            raise e

    def cleanup(self):
        self.is_running = False
        self._emit_event(None)
        if getattr(self, "_rust_kp_handle", None):
            try:
                self._rust_kp_lib.keypad_close(self._rust_kp_handle)
            except Exception:
                pass
            self._rust_kp_handle = None
        if self.request:
            self.request.release()
