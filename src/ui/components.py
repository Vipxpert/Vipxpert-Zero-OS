# /vipxpert_minimal_os/src/ui/components.py
from src.ui.base_app import BaseApp
import time
import asyncio
from typing import Optional

DEFAULT_MARQUEE_SPEED = 3.0
CURRENT_FRAME_TIME = 0.0

def scroll_text(text: str, max_chars: int, speed: Optional[float] = None, pause_beats: int = 4, max_scrolls: int = 30, start_time: float = None) -> str:
    """Emits a declarative marquee token evaluated by Display's V-Sync Slot Marquee Engine."""
    if len(text) <= max_chars:
        return text
    if speed is None:
        speed = DEFAULT_MARQUEE_SPEED

    gap_size = max(4, max_chars // 2)
    cycle_text = text + (" " * gap_size)
    pause_ms = int(pause_beats * 300) if pause_beats > 0 else 1200
    max_sc = max_scrolls if start_time is not None else 0
    return f"\x1f{speed:.1f}:{max_chars}:{pause_ms}:{max_sc}\x1f{cycle_text}\x1f"


def render_progress_alert(display, title: str, subtitle: str, progress_pct: Optional[float] = None):
    # Universal Centered Alert & Progress Card (Renders bordered modal with auto-scrolling subtitle and optional progress bar)
    box_w, box_h = 116, (40 if progress_pct is not None else 32)
    cx, cy = 64, 34
    x1, y1 = cx - box_w // 2, cy - box_h // 2
    x2, y2 = x1 + box_w, y1 + box_h
    display.draw.rectangle((x1, y1, x2, y2), fill=0, outline=1)
    display.draw.rectangle((x1 + 1, y1 + 1, x2 - 1, y1 + 12), fill=1)
    hdr = title[:18]
    if progress_pct is not None:
        pct_i = int(round(max(0.0, min(1.0, progress_pct)) * 100.0))
        hdr = f"{title[:12]} {pct_i}%"
    display.draw.text((x1 + 4, y1 + 1), hdr, font=display.font_small, fill=0)
    safe_sub = scroll_text(str(subtitle), max_chars=16)
    display.draw_text(x1 + 4, y1 + 15, safe_sub)
    if progress_pct is not None:
        pct = max(0.0, min(1.0, float(progress_pct)))
        bar_y = y1 + 30
        display.draw.rectangle((x1 + 5, bar_y, x2 - 5, bar_y + 5), outline=1, fill=0)
        fill_w = int((box_w - 12) * pct)
        if fill_w > 0:
            display.draw.rectangle((x1 + 6, bar_y + 1, x1 + 6 + fill_w, bar_y + 4), fill=1)
    display.has_active_marquee = True


def step_smooth_list_cursor(ui, display, item_count: int, window_size: int, font_h: int, top_index: int, cursor_index: int, cur_px: float, cur_c: float, dt: float):
    """Single-source DRY smooth viewport scroll + gliding arrow step with edge pinning and Minimal Mode instant snap."""
    db_obj = getattr(ui, "db", None)
    if hasattr(ui, "is_smooth_ui"):
        smooth_on = ui.is_smooth_ui()
    else:
        is_min = ui.is_minimal_ui() if hasattr(ui, "is_minimal_ui") else False
        smooth_on = (not is_min) and ((db_obj.get_setting("ui_smooth_scroll", "1") != "0") if db_obj else True)
    target_px = float(top_index * font_h)
    max_px = float(max(0, item_count - window_size) * font_h)
    cur_px = max(0.0, min(max_px, float(cur_px)))
    target_c = float(cursor_index)
    cur_c = max(0.0, min(float(max(0, item_count - 1)), float(cur_c)))
    # Comment (decision): Cap initial-step dt so an idle menu never jumps 90% on frame 1; ease scroll and cursor together at -16/s for a crisp ~130ms glide.
    ease_alpha = 1.0 - (2.718281828 ** (-16.0 * min(dt, 0.025)))
    prev_rel = cur_c - (cur_px / float(font_h))
    target_rel = target_c - float(top_index)
    if not smooth_on or abs(target_px - cur_px) > font_h * (window_size + 2):
        cur_px = target_px
    elif abs(target_px - cur_px) > 0.35:
        cur_px += (target_px - cur_px) * ease_alpha
        if abs(target_px - cur_px) <= 0.35:
            cur_px = target_px
        else:
            display.has_active_marquee = True
    else:
        cur_px = target_px
    # Comment (invariant): Keep viewport-relative arrow pinned at the bottom/top edge when scrolling past the window boundary so the arrow never dips upward and bounces back.
    at_edge_scroll = (
        smooth_on and abs(target_px - cur_px) > 0.01 and (
            (prev_rel >= float(window_size - 1) - 0.05 and target_rel >= float(window_size - 1) - 0.05 and target_c > cur_c)
            or (prev_rel <= 0.05 and target_rel <= 0.05 and target_c < cur_c)
        )
    )
    if not smooth_on or abs(target_c - cur_c) > float(window_size + 1):
        cur_c = target_c
    elif at_edge_scroll:
        cur_c = (cur_px / float(font_h)) + target_rel
    elif abs(target_c - cur_c) > 0.02:
        cur_c += (target_c - cur_c) * ease_alpha
        if abs(target_c - cur_c) <= 0.02:
            cur_c = target_c
        else:
            display.has_active_marquee = True
    else:
        cur_c = target_c
    return cur_px, cur_c, cur_c - (cur_px / float(font_h))


class SmoothScrollController:
    """Single-source DRY vertical scroll & gliding cursor controller uniting exponential tap-easing, edge-pinned cursor glide, 130ms hold-scroll, and Minimal Mode snap."""
    def __init__(self, track_cursor: bool = False):
        self.track_cursor = bool(track_cursor)
        self.offset = 0
        self.cursor = 0
        self.anim_px = 0.0
        self.anim_cursor = 0.0
        self.key_down_dir = 0
        self.key_down_t0 = 0.0
        self.hold_dir = 0
        self.hold_last_t = 0.0
        self.last_step_t = 0.0

    def reset(self, offset: int = 0, cursor: Optional[int] = None):
        self.offset = max(0, int(offset))
        self.cursor = self.offset if cursor is None else max(0, int(cursor))
        self.anim_px = float(self.offset * 12)
        self.anim_cursor = float(self.cursor)
        self.stop_hold()

    def stop_hold(self):
        self.hold_dir = 0
        self.key_down_dir = 0

    def is_active(self, font_h: int = 12) -> bool:
        return (self.hold_dir != 0) or (self.key_down_dir != 0) or (abs(float(self.offset * font_h) - self.anim_px) > 0.35) or (self.track_cursor and abs(float(self.cursor) - self.anim_cursor) > 0.02)

    def handle_key(self, action: str, key: str, item_count: int, window_size: int, font_h: int = 12, up_key: str = 'A', down_key: str = 'B', wrap: bool = False, jump: int = 1) -> bool:
        if key not in (up_key, down_key):
            return False
        now_k = time.monotonic()
        max_sc = max(0, int(item_count) - max(1, int(window_size)))
        new_dir = 1 if key == down_key else -1
        if action in ('DOWN', 'REPEAT'):
            self.hold_last_t = now_k
            if action == 'DOWN':
                self.hold_dir = 0
                self.key_down_dir = new_dir
                self.key_down_t0 = now_k
                self._step_discrete(new_dir, item_count, window_size, max_sc, wrap, jump)
            elif jump == 1 and max_sc > 0:
                # Comment (decision): Engage continuous deterministic 3px/frame scroll on REPEAT instead of discrete +12px target impulses so held A/B glides smoothly without lurch-and-brake sawtooth steps (bug_dash_hold_scroll).
                self.key_down_dir = 0
                self.hold_dir = new_dir
            else:
                self._step_discrete(new_dir, item_count, window_size, max_sc, wrap, jump)
            return True
        if action == 'UP':
            was_holding = (self.hold_dir != 0)
            self.stop_hold()
            if was_holding and item_count > 0:
                self.offset = max(0, min(max_sc, int(round(self.anim_px / float(font_h)))))
                self.cursor = max(self.offset, min(min(item_count - 1, self.offset + window_size - 1), int(round(self.anim_cursor)))) if self.track_cursor else self.offset
            return True
        return False

    def _step_discrete(self, direction: int, item_count: int, window_size: int, max_sc: int, wrap: bool, jump: int):
        if item_count <= 0:
            self.offset = self.cursor = 0
            return
        if not self.track_cursor:
            self.offset = self.cursor = max(0, min(max_sc, self.offset + direction * jump))
            return
        self.cursor += direction * jump
        if self.cursor < 0:
            self.cursor = (self.cursor % item_count) if wrap else 0
            if wrap:
                self.offset = max_sc
        elif self.cursor >= item_count:
            self.cursor = (self.cursor % item_count) if wrap else (item_count - 1)
            if wrap:
                self.offset = 0
        if self.cursor < self.offset:
            self.offset = self.cursor
        elif self.cursor >= self.offset + window_size:
            self.offset = self.cursor - window_size + 1
        self.offset = max(0, min(max_sc, self.offset))

    def step(self, ui, display, item_count: int, window_size: int, font_h: int = 12, now_t: Optional[float] = None):
        now_t = time.monotonic() if now_t is None else float(now_t)
        dt = max(0.004, min(0.08, now_t - (self.last_step_t or (now_t - 0.016))))
        self.last_step_t = now_t
        max_sc = max(0, int(item_count) - max(1, int(window_size)))
        max_px = float(max_sc * font_h)
        self.offset = max(0, min(max_sc, int(self.offset)))
        self.cursor = max(0, min(item_count - 1, int(self.cursor))) if (self.track_cursor and item_count > 0) else self.offset
        if self.key_down_dir != 0 and (now_t - self.key_down_t0) >= 0.13:
            self.hold_dir = self.key_down_dir
            self.key_down_dir = 0
            self.hold_last_t = now_t
        if self.hold_dir != 0 and (now_t - self.hold_last_t) > 0.18:
            self.hold_dir = 0
            self.offset = max(0, min(max_sc, int(round(max(0.0, min(max_px, self.anim_px)) / float(font_h)))))
            self.cursor = max(self.offset, min(max(0, item_count - 1), self.cursor)) if self.track_cursor else self.offset
        smooth_on = ui.is_smooth_ui() if hasattr(ui, "is_smooth_ui") else (not (ui.is_minimal_ui() if hasattr(ui, "is_minimal_ui") else False))
        if self.hold_dir != 0 and smooth_on and max_sc > 0:
            # Comment (invariant): Advance by a deterministic 3px integer step per latched physical frame (~240 px/s = 20 rows/s on the 80Hz SHM-latched bus) instead of round(vel*dt) so every physical frame shifts by an exact constant 3px with zero quantization jitter.
            cur_px = max(0.0, min(max_px, float(int(round(self.anim_px)) + self.hold_dir * 3)))
            self.offset = max(0, min(max_sc, int(round(cur_px / float(font_h)))))
            self.anim_px = cur_px
            if self.track_cursor:
                edge_c = min(item_count - 1, self.offset + window_size - 1) if self.hold_dir > 0 else self.offset
                self.cursor = edge_c
                self.anim_cursor = (cur_px / float(font_h)) + float(edge_c - self.offset)
            else:
                self.cursor = self.offset
                self.anim_cursor = cur_px / float(font_h)
            if (self.hold_dir > 0 and cur_px < max_px - 0.01) or (self.hold_dir < 0 and cur_px > 0.01):
                display.has_active_marquee = True
            return self.anim_px, self.anim_cursor, self.anim_cursor - (self.anim_px / float(font_h))
        if self.hold_dir != 0:
            self._step_discrete(self.hold_dir, item_count, window_size, max_sc, False, 1)
            self.hold_dir = 0
        self.anim_px, self.anim_cursor, rel_c = step_smooth_list_cursor(ui, display, item_count, window_size, font_h, self.offset, self.cursor, self.anim_px, self.anim_cursor, dt)
        return self.anim_px, self.anim_cursor, rel_c


class ListMenuApp(BaseApp):
    """A reusable scrolling list menu with Marquee text, Sort modes, and action callbacks."""
    def __init__(self, display, ui_manager, title: str, items: list, static_items: Optional[list] = None, sort_methods: Optional[dict] = None, default_sort_key: Optional[str] = None, parent_app_id: str = 'home', use_numbers: bool = False):
        super().__init__(display)
        self.ui = ui_manager
        self.title = title
        self.parent_app_id = parent_app_id
        self.use_numbers = use_numbers
        
        # Sorting Engine
        self.sort_methods = sort_methods or {}
        self.sort_keys = list(self.sort_methods.keys())
        self.current_sort_idx = -1 # -1 means "Original Order"
        if default_sort_key and default_sort_key in self.sort_keys:
            self.current_sort_idx = self.sort_keys.index(default_sort_key)
            
        # UI State
        self._scroll_ctrl = SmoothScrollController(track_cursor=True)
        self.cursor_index = 0
        self._anim_cursor_idx = 0.0
        self.top_index = 0
        self._anim_scroll_px = 0.0
        self._last_scroll_t = 0.0
        self.last_direction = 1  # 1 for Down, -1 for Up
        if hasattr(self.ui, 'draw_top_right_battery'):
            self.layout.header_right_cb = self.ui.draw_top_right_battery
        
        # Unified OS State
        self.toast_task: Optional[asyncio.Task] = None
        self.is_working: bool = False
        self.pending_multiplier: int = 1
        
        # Data Compartments
        self.static_items = static_items or []
        self.original_dynamic = []
        self.items = []
        
        # Load the initial data through the hydration engine
        self.update_items(items)

    def update_items(self, new_dynamic_items: list, preserve_cursor: bool = False, new_static_items: Optional[list] = None):
        """Hydrates the list, automatically reapplying the active sort mode and clamping the cursor."""
        self.original_dynamic = list(new_dynamic_items)
        if new_static_items is not None:
            self.static_items = list(new_static_items)
        
        if self.current_sort_idx == -1:
            dynamic_sorted = list(self.original_dynamic)
        else:
            sort_name = self.sort_keys[self.current_sort_idx]
            sort_config = self.sort_methods[sort_name]
            
            # Support advanced (lambda, reverse) tuples or simple lambdas
            if isinstance(sort_config, tuple):
                dynamic_sorted = sorted(self.original_dynamic, key=sort_config[0], reverse=sort_config[1])
            else:
                dynamic_sorted = sorted(self.original_dynamic, key=sort_config)
                
        q = (getattr(self, 'search_query', '') or '').strip().lower()
        if q:
            filtered = []
            for it in dynamic_sorted:
                hay = " ".join(str(it.get(k, '') or '') for k in ('name', 'suffix', 'prefix', 'room')).lower()
                if q in hay:
                    filtered.append(it)
            if not filtered:
                filtered = [{"name": f"(No match: {self.search_query})", "raw": None, "action": lambda: None}]
            dynamic_sorted = filtered

        # Stitch the dynamic sorted items and static footer items together
        self.items = dynamic_sorted + self.static_items
        self._dynamic_count = len(dynamic_sorted)
                
        if preserve_cursor and self.items:
            self.cursor_index = min(self.cursor_index, max(0, len(self.items) - 1))
            # Comment (invariant): Clamp top_index to valid viewport bounds when item count shrinks (e.g. entering CRUD mode) to prevent viewport jump/shake.
            win = max(1, getattr(self, 'window_size', 4))
            max_top = max(0, len(self.items) - win)
            self.top_index = max(0, min(self.top_index, max_top))
            if self.cursor_index < self.top_index:
                self.top_index = self.cursor_index
            elif self.cursor_index >= self.top_index + win:
                self.top_index = max(0, self.cursor_index - win + 1)
        else:
            self.cursor_index = 0
            self.top_index = 0
        self._anim_cursor_idx = float(self.cursor_index)
        if hasattr(self, '_scroll_ctrl'):
            self._scroll_ctrl.stop_hold()
        
    async def on_start(self):
        await self.update()

    async def on_stop(self):
        self._scroll_ctrl.stop_hold()
        if self.toast_task and not self.toast_task.done():
            self.toast_task.cancel()
            self.toast_task = None
        self.layout.toast_text = None
        if hasattr(self.ui, 'clear_toast'):
            self.ui.clear_toast()

    def show_blocking_toast(self, message: str):
        """Displays a universal blocking toast and locks menu input."""
        self.layout.toast_text = None
        self.is_working = True
        if hasattr(self.ui, 'show_toast'):
            self.ui.show_toast(message, blocking=True)
        else:
            self.layout.toast_text = message
            self.ui.request_render()

    def show_info_toast(self, message: str, duration: float = 1.5, timeout: Optional[float] = None):
        """Delegates to the single universal compositor toast and unlocks keypad."""
        if timeout is not None:
            duration = timeout
        self.layout.toast_text = None
        self.is_working = False
        if hasattr(self.ui, 'show_toast'):
            self.ui.show_toast(message, duration=duration, blocking=False)
        else:
            self.layout.toast_text = message
            self.ui.request_render()

    def clear_toast(self):
        """Clears any active blocking or info toast from both local layout and the universal UIManager compositor."""
        self.layout.toast_text = None
        self.is_working = False
        if hasattr(self.ui, 'clear_toast'):
            self.ui.clear_toast()
        else:
            self.ui.request_render()

    async def handle_key(self, action: str, key: str):
        # Ensure tuning state exists cleanly
        if not hasattr(self, 'is_tuning'):
            self.is_tuning = False

        # Hardware Lock check
        if self.is_working:
            return

        # Ask the layout engine exactly how many items fit right now
        window_size = self.layout.get_body_capacity()

        # Dismiss non-blocking universal info toast immediately on next menu keypress
        if action == 'DOWN' and getattr(self.ui, '_toast_message', None) and not getattr(self.ui, '_toast_blocking', False):
            self.ui.clear_toast()

        # --- Continuous Repeat Block ---
        if action in ['DOWN', 'REPEAT']:
            # Intercept A/B for Active Tuning Mode
            if getattr(self, 'is_tuning', False) and key in ['A', 'B']:
                if self.items:
                    active_item = self.items[self.cursor_index]
                    if 'on_tune' in active_item:
                        jump = getattr(self, 'pending_multiplier', 1)
                        # A = Increase (+), B = Decrease (-)
                        delta = jump if key == 'A' else -jump
                        res = active_item['on_tune'](delta)
                        if __import__('inspect').isawaitable(res):
                            await res
                        self.pending_multiplier = 1  # One-shot reset
                        return

            if not self.items:
                return

            if key in ('A', 'B'):
                self.last_direction = -1 if key == 'A' else 1
                jump = getattr(self, 'pending_multiplier', 1)
                self._scroll_ctrl.offset, self._scroll_ctrl.cursor = self.top_index, self.cursor_index
                self._scroll_ctrl.handle_key(action, key, len(self.items), window_size, self.layout.font_h, wrap=True, jump=jump)
                self.top_index, self.cursor_index = self._scroll_ctrl.offset, self._scroll_ctrl.cursor
                self.pending_multiplier = 1  # One-shot reset
                await self.update()
                return

        if action == 'UP' and key in ('A', 'B') and self.items:
            self._scroll_ctrl.offset, self._scroll_ctrl.cursor = self.top_index, self.cursor_index
            if self._scroll_ctrl.handle_key('UP', key, len(self.items), window_size, self.layout.font_h, wrap=True):
                self.top_index, self.cursor_index = self._scroll_ctrl.offset, self._scroll_ctrl.cursor
                await self.update()
            return

        if action == 'HOLD' and key == '#':
            # Comment (invariant): Launch search TextInputModal as a background task so handle_key() never blocks the keypad loop.
            __import__('asyncio').create_task(self._open_search_popup())
            return

        # NOW we kill anything that isn't a single click
        if action != 'CLICK':
            return

        # --- Single Click Actions ---
        if key in ['1', '2', '3', '4', '5', '6', '7', '8', '9']:  # Charge Multiplier
            self.pending_multiplier = int(key)
            self.show_info_toast(f"Scroll: {self.pending_multiplier}x", duration=1.0)
            return
            
        # Any other click (C, D, #) resets the multiplier as a safety abort
        self.pending_multiplier = 1
            
        if key == '#':  # Cycle Sort Mode
            if self.sort_keys:
                # Advance cycle: [-1 (Original)] -> [0] -> [1] -> back to [-1]
                self.current_sort_idx += 1
                if self.current_sort_idx >= len(self.sort_keys):
                    self.current_sort_idx = -1
                    
                # +1 because Original (-1) counts as a valid mode in the total cycle
                total_modes = len(self.sort_keys) + 1 
                current_mode_num = self.current_sort_idx + 2 # Shift -1 to 1 for display
                    
                if self.current_sort_idx == -1:
                    sort_name = "Original"
                else:
                    sort_name = self.sort_keys[self.current_sort_idx]
                    
                # Rehydrate using the new sort setting, resetting the cursor to the top
                self.update_items(self.original_dynamic, preserve_cursor=False)
                
                # Show Tripwire Toast! (e.g., "Sort 2/3: Name")
                self.show_info_toast(f"Sort {current_mode_num}/{total_modes}: {sort_name}", duration=1.0)
                
        elif key == 'C':  # Select / Enter
            if self.items:
                active_item = self.items[self.cursor_index]
                if getattr(self, 'is_tuning', False):
                    # Confirm and exit tuning state
                    self.is_tuning = False
                elif 'on_tune' in active_item:
                    # Enter tuning state
                    self.is_tuning = True
                    self.pending_multiplier = 1
                    self.show_info_toast("Tuning Mode", duration=1.0)
                else:
                    # Standard click action routing
                    target = active_item.get('action')
                    if callable(target):
                        result = target() # Execute dynamic lambda callback
                        # Only await it if the callback was an async function
                        if asyncio.iscoroutine(result):
                            await result
                    elif target:
                        await self.ui.switch_app(str(target)) # Route to app ID
            return
            
        elif key == 'D':  # Back / Cancel
            if getattr(self, 'is_tuning', False):
                self.is_tuning = False
                return
            if getattr(self, 'search_query', ''):
                self.search_query = ""
                self.update_items(self.original_dynamic, preserve_cursor=False)
                self.show_info_toast("Search cleared", duration=0.9)
                await self.update()
                return
            await self.ui.switch_app(self.parent_app_id)
            return

        # Keep cursor visible in the dynamically sized window
        if self.cursor_index < self.top_index:
            self.top_index = self.cursor_index
        elif self.cursor_index >= self.top_index + window_size:
            self.top_index = self.cursor_index - window_size + 1
            
        await self.update()

    async def update(self):
        # Triggered by external events. Request compositor hardware flush.
        self.ui.request_render()

    async def _open_search_popup(self):
        """DRY hold-# popup search input modal shared across all ListMenuApp / CrudListApp screens."""
        cur_q = getattr(self, 'search_query', '') or ''

        async def _on_complete(val):
            self.search_query = (val or '').strip()
            self.ui.active_overlay = None
            self.update_items(self.original_dynamic, preserve_cursor=False)
            if self.search_query:
                self.show_info_toast(f"Filter: {self.search_query}", duration=1.0)
            else:
                self.show_info_toast("Search cleared", duration=0.9)
            self._draw_state()
            self.ui.request_render()

        async def _on_cancel():
            self.ui.active_overlay = None
            self._draw_state()
            self.ui.request_render()

        modal = TextInputModal(self.display, self.ui, "Search:", _on_complete, _on_cancel, default_text=cur_q)
        modal.is_dismissed = False
        self.ui.active_overlay = modal
        self.ui.request_render()

    def _draw_state(self):
        """Synchronous layout compilation and render function."""
        q = (getattr(self, 'search_query', '') or '').strip()
        self.layout.header_text = f"{self.title} [/{q}]" if q else self.title
        
        if not self.items:
            self.layout.full_scroll_lines = None
            self.layout.scroll_px = None
            self.layout.cursor_row = None
            self.layout.body_lines = [("", "(Empty List)", "")]
            self.layout.scrollbar = None
            self.layout.render()
            return

        window_size = self.layout.get_body_capacity()
        font_h = self.layout.font_h
        target_px = float(self.top_index * font_h)
        now_t = time.monotonic()
        ctrl = getattr(self, "_scroll_ctrl", None)
        if ctrl is None:
            ctrl = SmoothScrollController(track_cursor=True)
            self._scroll_ctrl = ctrl
        ctrl.offset, ctrl.cursor = self.top_index, self.cursor_index
        ctrl.anim_px = float(getattr(self, "_anim_scroll_px", target_px))
        ctrl.anim_cursor = float(getattr(self, "_anim_cursor_idx", float(self.cursor_index)))
        if getattr(self, "_last_scroll_t", 0.0):
            ctrl.last_step_t = self._last_scroll_t
        cur_px, cur_c, rel_c = ctrl.step(self.ui, self.display, len(self.items), window_size, font_h, now_t=now_t)
        self._last_scroll_t = now_t
        self.top_index, self.cursor_index = ctrl.offset, ctrl.cursor
        self._anim_scroll_px, self._anim_cursor_idx, self.layout.cursor_row = cur_px, cur_c, rel_c

        first_vis = max(0, int(cur_px // font_h))
        last_vis = min(len(self.items), first_vis + window_size + 2)

        def _fmt_row(global_idx: int):
            item = self.items[global_idx]
            name = item.get('name', '')
            suffix = item.get('suffix', '')
            prefix = item.get('prefix', '')
            end_indicator = item.get('end_indicator', '')
            # Comment (decision): Universally extract trailing submenu arrows ('>' or '->') into right-pinned end_indicator so submenu buttons stay visually distinct from inline value toggles across all apps.
            if not end_indicator and suffix:
                s_strip = suffix.strip()
                if s_strip in ('>', '->'):
                    end_indicator = s_strip
                    suffix = ''
                elif s_strip.endswith(' ->'):
                    end_indicator = '->'
                    suffix = s_strip[:-3].rstrip()
                elif s_strip.endswith(' >'):
                    end_indicator = '>'
                    suffix = s_strip[:-2].rstrip()

            cursor_str = "  "
            if self.use_numbers and global_idx < getattr(self, '_dynamic_count', len(self.items)):
                num_str = f"{global_idx + 1}. "
            else:
                num_str = ""
            left_pinned = f"{cursor_str}{num_str}{prefix}"

            # Comment (invariant): Universal DRY 2-Column Row Engine — whenever an item has a right-side value (`suffix`) or `end_indicator`, keep Column 1 (`name`) and Column 2 (`suffix` + `end_indicator`) strictly in their own columns and marquee-scroll Column 2 independently when >9 chars (or >54px) so values NEVER merge/disappear on focus and NEVER collide with Column 1!
            font = getattr(self.display, "font_small", None)
            px_fn = (lambda s: int(round(font.getlength(s)))) if (font is not None and hasattr(font, "getlength")) else (lambda s: len(s) * 6)
            right_edge = 123 if len(self.items) > window_size else 126
            left_px = px_fn(left_pinned)

            is_active = (global_idx == self.cursor_index)
            is_tune_row = is_active and getattr(self, 'is_tuning', False)

            if suffix or is_tune_row:
                val_core = f"<{suffix}>" if is_tune_row else suffix
                max_col2_chars = max(5, 9 - len(end_indicator))
                if px_fn(f"{val_core}{end_indicator}") > 58 or len(val_core) > max_col2_chars:
                    scrolled_val = scroll_text(val_core, max_chars=max_col2_chars)
                    right_pinned = f"{scrolled_val}{end_indicator}"
                else:
                    right_pinned = f"{val_core}{end_indicator}"
            else:
                right_pinned = end_indicator

            right_px = px_fn(right_pinned) if right_pinned else 0
            avail_col1_px = max(24, right_edge - left_px - (right_px + 5 if right_px else 0))
            if px_fn(name) > avail_col1_px:
                max_c1_chars = max(4, avail_col1_px // 6)
                display_name = scroll_text(name, max_chars=max_c1_chars)
            else:
                display_name = name
            return (left_pinned, display_name, right_pinned)

        if abs(cur_px - target_px) > 0.01:
            full_rows = [("", "", "")] * len(self.items)
            for g_i in range(first_vis, last_vis):
                full_rows[g_i] = _fmt_row(g_i)
            self.layout.full_scroll_lines = full_rows
            self.layout.scroll_px = cur_px
            self.layout.scrollbar = (len(self.items), window_size, cur_px / float(font_h))
        else:
            self.layout.full_scroll_lines = None
            self.layout.scroll_px = None
            self.layout.body_lines = [_fmt_row(g_i) for g_i in range(self.top_index, min(len(self.items), self.top_index + window_size))]
            self.layout.scrollbar = (len(self.items), window_size, float(self.top_index))
        self.layout.render()

class TextInputModal(BaseApp):
    """A Nokia-style T9 multi-tap text entry overlay with Viewport and Cursor animations."""
    def __init__(self, display, ui_manager, title: str, on_complete, on_cancel, default_text: str = ""):
        super().__init__(display)
        self.ui = ui_manager
        self.title = title
        self.on_complete = on_complete  
        self.on_cancel = on_cancel      
        
        self.text = list(default_text)
        self.cursor = len(self.text)
        self.is_pristine = bool(default_text)
        self.window_start = 0
        self.input_mode = 0  # 0: [abc], 1: [ABC], 2: [123]
        
        # T9 State
        self.active_key = None
        self.last_time = 0.0
        self.cycle_idx = 0
        self.blink_task: Optional[asyncio.Task] = None
        self.is_dismissed = False
        
        # Numbers stripped to force pure multi-tap. [123] mode handles numbers natively.
        self.KEY_MAP = {
            '2': ['a', 'b', 'c'],
            '3': ['d', 'e', 'f'],
            '4': ['g', 'h', 'i'],
            '5': ['j', 'k', 'l'],
            '6': ['m', 'n', 'o'],
            '7': ['p', 'q', 'r', 's'],
            '8': ['t', 'u', 'v'],
            '9': ['w', 'x', 'y', 'z'],
            '0': [' '],
            '1': ['-', '_', '.', '@'],
            '*': ['!', '#', '$', '%', '^', '&', '*', '?', '/']
        }

    async def _blink_loop(self):
        """Asynchronous animation task to blink the cursor every 0.5s."""
        try:
            while True:
                await asyncio.sleep(0.5)
                if self.ui.current_app is self:
                    self.ui.request_render()
        except asyncio.CancelledError:
            pass

    async def on_start(self):
        self.blink_task = asyncio.create_task(self._blink_loop())
        await self.update()
        
    async def on_stop(self):
        if self.blink_task:
            self.blink_task.cancel()
        if self.ui.previous_app_id:
            parent_app = self.ui.active_apps.get(self.ui.previous_app_id)
            if parent_app and hasattr(parent_app, 'layout'):
                parent_app.layout.modal = None

    def _get_parent_app(self):
        """Resolve parent layout whether mounted as a global overlay or via previous_app_id."""
        if getattr(self.ui, 'active_overlay', None) is self:
            return self.ui.current_app
        if self.ui.previous_app_id:
            return self.ui.active_apps.get(self.ui.previous_app_id)
        return None

    def _clear_canvas(self):
        """Brutally wipes the floating box from the parent layout before executing callbacks."""
        parent_app = self._get_parent_app()
        if parent_app and hasattr(parent_app, 'layout'):
            parent_app.layout.modal = None
            parent_app.layout.render()

    async def handle_key(self, action: str, key: str):
        if action == 'REPEAT' and key in ('A', 'B', 'D'):
            pass
        elif action != 'CLICK':
            return

        current_time = time.time()
        
        if key == 'C':  # Confirm
            self._clear_canvas()
            self.is_dismissed = True
            await self.on_complete("".join(self.text))
            return
            
        elif key == 'D':  # Backspace / Cancel
            if self.is_pristine:
                self.text.clear()
                self.cursor = 0
                self.is_pristine = False
            elif len(self.text) > 0:
                if self.cursor > 0:
                    self.text.pop(self.cursor - 1)
                    self.cursor -= 1
                self.active_key = None
                self.last_time = 0.0
            else:
                self._clear_canvas()
                self.is_dismissed = True
                await self.on_cancel()
                return
            await self.update()
            return
            
        elif key == '#':  # Cycle 3-State Mode
            self.is_pristine = False
            self.input_mode = (self.input_mode + 1) % 3
            self.active_key = None
            self.last_time = 0.0
            await self.update()
            return
            
        elif key == 'A':  # Cursor Left
            self.is_pristine = False
            self.cursor = max(0, self.cursor - 1)
            self.active_key = None
            self.last_time = 0.0
            await self.update()
            return
            
        elif key == 'B':  # Cursor Right
            self.is_pristine = False
            self.cursor = min(len(self.text), self.cursor + 1)
            self.active_key = None
            self.last_time = 0.0
            await self.update()
            return
            
        # --- Handle Typing Mechanics ---
        if self.is_pristine:
            self.text.clear()
            self.cursor = 0
            self.is_pristine = False
            
        if self.input_mode == 2:  # [123] Number Mode (Instant Execution)
            val = key if key.isdigit() else '*'
            self.text.insert(self.cursor, val)
            self.cursor += 1
            self.active_key = None
            self.last_time = 0.0
            
        else:  # [abc] or [ABC] Mode (Multi-Tap Execution)
            if key in self.KEY_MAP:
                chars = self.KEY_MAP[key]
                
                if key == self.active_key and (current_time - self.last_time) < 1.5:
                    # Cycle the existing character behind the cursor
                    self.cycle_idx = (self.cycle_idx + 1) % len(chars)
                    char = chars[self.cycle_idx]
                    if self.input_mode == 1 and char.isalpha():
                        char = char.upper()
                    self.text[self.cursor - 1] = char
                else:
                    # Insert fresh character
                    self.cycle_idx = 0
                    char = chars[0]
                    if self.input_mode == 1 and char.isalpha():
                        char = char.upper()
                    self.text.insert(self.cursor, char)
                    self.cursor += 1
                    
                self.active_key = key
                self.last_time = current_time
                
        await self.update()

    async def update(self):
        self._draw_state()

    def _draw_state(self):
        if self.is_dismissed:
            return
        parent_app = self._get_parent_app()
        active_layout = parent_app.layout if (parent_app and hasattr(parent_app, 'layout')) else self.layout
        
        modes = ["[abc]", "[ABC]", "[123]"]
        mode_str = modes[self.input_mode]
        
        # --- Sliding Viewport Math ---
        max_w = 14 # Reserve space for cursor
        if self.cursor < self.window_start:
            self.window_start = self.cursor
        elif self.cursor > self.window_start + max_w:
            self.window_start = self.cursor - max_w
            
        visible_text = self.text[self.window_start : self.window_start + max_w + 1]
        
        # --- Dynamic Cursor Rendering ---
        current_time = time.time()
        is_cycling = (self.active_key is not None) and (current_time - self.last_time < 1.5)
        
        # Cursor blinks every 0.5s, but stays solid if you are actively cycling a letter
        show_cursor = is_cycling or (int(current_time * 2) % 2 == 0)
        # Using '#' as a solid font-safe alternative to the missing Unicode block glyph
        cursor_char = "#" if is_cycling else "_"
        
        # Inject the cursor into the exact horizontal string position
        local_cursor = self.cursor - self.window_start
        display_str = "".join(visible_text[:local_cursor])
        if show_cursor:
            display_str += cursor_char
        display_str += "".join(visible_text[local_cursor:])
        
        t9_hint = ""
        if is_cycling and self.input_mode in (0, 1) and self.active_key in self.KEY_MAP:
            grp = "".join(self.KEY_MAP[self.active_key])
            t9_hint = f" {self.active_key}:{grp.upper() if self.input_mode == 1 else grp}"
        active_layout.modal = {
            'title': f"{self.title}{t9_hint or (' ' + mode_str)}",
            'body': [display_str], # Locked to a single scrolling line!
            'footer': "[C] OK   [D] Del"
        }
        active_layout.render()

class MultiSelectModal(BaseApp):
    """DRY multi-select checklist overlay with optional inline Add/Edit/Delete option CRUD."""
    def __init__(self, display, ui_manager, title: str, options, selected, on_complete, on_cancel, crud_callbacks=None):
        super().__init__(display)
        self.ui = ui_manager
        self.title = title
        self._options_source = options
        self.options = list(options() if callable(options) else (options or []))
        self.selected = {s.strip() for s in (selected or []) if str(s).strip()}
        self.on_complete = on_complete
        self.on_cancel = on_cancel
        self.crud_callbacks = crud_callbacks or {}
        self.sub_mode = 'NORMAL'  # NORMAL | EDIT | DELETE
        self.cursor_index = 0
        self.top_index = 0
        self.window_size = 2
        self.is_dismissed = False

    def _get_parent_app(self):
        if getattr(self.ui, 'active_overlay', None) is self:
            return self.ui.current_app
        if self.ui.previous_app_id:
            return self.ui.active_apps.get(self.ui.previous_app_id)
        return None

    def _clear_canvas(self):
        parent_app = self._get_parent_app()
        if parent_app and hasattr(parent_app, 'layout'):
            parent_app.layout.modal = None
            parent_app.layout.render()

    def _reload_options(self):
        if callable(self._options_source):
            self.options = list(self._options_source() or [])
        rows = self._build_rows()
        if rows:
            self.cursor_index = min(self.cursor_index, len(rows) - 1)
            max_top = max(0, len(rows) - self.window_size)
            self.top_index = max(0, min(self.top_index, max_top))
        else:
            self.cursor_index = 0
            self.top_index = 0

    def _build_rows(self):
        rows = []
        if self.sub_mode == 'NORMAL':
            for opt in self.options:
                mark = "[x]" if opt in self.selected else "[ ]"
                rows.append(('opt', opt, f"{mark} {opt}"))
            rows.append(('save', None, "[ Save ]"))
            if 'on_add' in self.crud_callbacks:
                rows.append(('add', None, "[ + Add ]"))
            if 'on_edit' in self.crud_callbacks and self.options:
                rows.append(('mode_edit', None, "[ Edit ]"))
            if 'on_delete' in self.crud_callbacks and self.options:
                rows.append(('mode_del', None, "[ Del ]"))
        else:
            tag = "[E]" if self.sub_mode == 'EDIT' else "[D]"
            for opt in self.options:
                rows.append(('crud_opt', opt, f"{tag} {opt}"))
            rows.append(('cancel_sub', None, "[ Back ]"))
        return rows

    async def _prompt_text(self, title: str, default_text: str = ""):
        asyncio = __import__('asyncio')
        ans = []
        ev = asyncio.Event()

        async def _ok(val):
            ans.append(val)
            ev.set()

        async def _no():
            ev.set()

        tm = TextInputModal(self.display, self.ui, title, _ok, _no, default_text=default_text)
        tm.is_dismissed = False
        self.ui.active_overlay = tm
        self.ui.request_render()
        await ev.wait()
        self.ui.active_overlay = self
        self.ui.request_render()
        return ans[0] if ans else None

    async def _do_add_option(self):
        new_val = await self._prompt_text("New:")
        if new_val and new_val.strip():
            clean = new_val.strip()
            cb = self.crud_callbacks['on_add']
            r = cb(clean)
            if __import__('asyncio').iscoroutine(r):
                await r
            self.selected.add(clean)
            self._reload_options()
        self._draw_state()

    async def _do_edit_option(self, val: str):
        new_val = await self._prompt_text("Rename:", default_text=val)
        if new_val and new_val.strip() and new_val.strip() != val:
            clean = new_val.strip()
            cb = self.crud_callbacks['on_edit']
            r = cb(val, clean)
            if __import__('asyncio').iscoroutine(r):
                await r
            if val in self.selected:
                self.selected.remove(val)
                self.selected.add(clean)
            self._reload_options()
        self.sub_mode = 'NORMAL'
        self.cursor_index = 0
        self.top_index = 0
        self._draw_state()

    async def _finish(self):
        self.is_dismissed = True
        self._clear_canvas()
        if getattr(self.ui, 'active_overlay', None) is self:
            self.ui.active_overlay = None
        ordered = [o for o in self.options if o in self.selected]
        for s in sorted(self.selected):
            if s not in ordered:
                ordered.append(s)
        res = self.on_complete(ordered)
        if __import__('asyncio').iscoroutine(res):
            await res

    async def handle_key(self, action: str, key: str):
        if self.is_dismissed:
            return
        rows = self._build_rows()
        if not rows:
            return

        if action in ('DOWN', 'REPEAT') and key in ('A', 'B'):
            if not hasattr(self, '_anim_cursor_idx'):
                self._anim_cursor_idx = float(self.cursor_index)
            if key == 'A':
                self.cursor_index = (self.cursor_index - 1) % len(rows)
            else:
                self.cursor_index = (self.cursor_index + 1) % len(rows)
            if self.cursor_index < self.top_index:
                self.top_index = self.cursor_index
            elif self.cursor_index >= self.top_index + self.window_size:
                self.top_index = self.cursor_index - self.window_size + 1
            self._draw_state()
            return

        if action != 'CLICK':
            return

        if key == '#' and self.sub_mode == 'NORMAL':
            await self._finish()
            return
        elif key == 'D':
            if self.sub_mode != 'NORMAL':
                self.sub_mode = 'NORMAL'
                self.cursor_index = 0
                self.top_index = 0
                self._anim_cursor_idx = 0.0
                self._draw_state()
                return
            self.is_dismissed = True
            self._clear_canvas()
            if getattr(self.ui, 'active_overlay', None) is self:
                self.ui.active_overlay = None
            res = self.on_cancel()
            if __import__('asyncio').iscoroutine(res):
                await res
            return
        elif key == 'C':
            kind, val, _ = rows[self.cursor_index]
            if kind == 'opt':
                if val in self.selected:
                    self.selected.remove(val)
                else:
                    self.selected.add(val)
            elif kind == 'save':
                await self._finish()
                return
            elif kind == 'add':
                # Comment (invariant): Never await a nested TextInputModal inside handle_key() — doing so blocks the keypad event loop and freezes all input.
                __import__('asyncio').create_task(self._do_add_option())
                return
            elif kind == 'mode_edit':
                self.sub_mode = 'EDIT'
                self.cursor_index = 0
                self.top_index = 0
            elif kind == 'mode_del':
                self.sub_mode = 'DELETE'
                self.cursor_index = 0
                self.top_index = 0
            elif kind == 'cancel_sub':
                self.sub_mode = 'NORMAL'
                self.cursor_index = 0
                self.top_index = 0
            elif kind == 'crud_opt':
                if self.sub_mode == 'EDIT':
                    __import__('asyncio').create_task(self._do_edit_option(val))
                    return
                elif self.sub_mode == 'DELETE':
                    cb = self.crud_callbacks['on_delete']
                    r = cb(val)
                    if __import__('asyncio').iscoroutine(r):
                        await r
                    self.selected.discard(val)
                    self._reload_options()
                    self.sub_mode = 'NORMAL'
                    self.cursor_index = 0
                    self.top_index = 0

        rows = self._build_rows()
        if rows:
            self.cursor_index = max(0, min(self.cursor_index, len(rows) - 1))
            if self.cursor_index < self.top_index:
                self.top_index = self.cursor_index
            elif self.cursor_index >= self.top_index + self.window_size:
                self.top_index = self.cursor_index - self.window_size + 1
        self._draw_state()

    def _draw_state(self):
        if self.is_dismissed:
            return
        parent_app = self._get_parent_app()
        active_layout = parent_app.layout if (parent_app and hasattr(parent_app, 'layout')) else self.layout
        rows = self._build_rows()
        footer = "C:Ok #:Save D:Back" if self.sub_mode == 'NORMAL' else "C:Pick  D:Back"
        if not rows:
            active_layout.modal = {'title': self.title, 'body': ["(None)"], 'footer': footer, 'no_wrap': True}
            active_layout.render()
            return

        font_h = active_layout.font_h
        window_size = self.window_size
        target_px = float(self.top_index * font_h)
        now_t = time.monotonic()
        dt = max(0.004, min(0.08, now_t - getattr(self, "_last_scroll_t", now_t - 0.016)))
        self._last_scroll_t = now_t
        cur_px, cur_c, rel_c = step_smooth_list_cursor(
            self.ui,
            self.display,
            len(rows),
            window_size,
            font_h,
            self.top_index,
            self.cursor_index,
            getattr(self, "_anim_scroll_px", target_px),
            getattr(self, "_anim_cursor_idx", float(self.cursor_index)),
            dt,
        )
        self._anim_scroll_px = cur_px
        self._anim_cursor_idx = cur_c

        font = getattr(self.display, "font_small", None)
        px_fn = (lambda s: int(round(font.getlength(s)))) if (font is not None and hasattr(font, "getlength")) else (lambda s: len(s) * 6)
        has_sb = len(rows) > window_size
        avail_w = 109 if has_sb else 113

        def _fmt_modal_row(g_i: int) -> str:
            kind, val, label = rows[g_i]
            cursor_str = " "
            if kind in ('opt', 'crud_opt') and " " in label:
                tag, text_part = label.split(" ", 1)
                prefix = f"{cursor_str}{tag} "
                rem_px = max(24, avail_w - px_fn(prefix))
                if px_fn(text_part) > rem_px:
                    max_c = max(4, rem_px // 6)
                    if g_i == self.cursor_index:
                        self.display.has_active_marquee = True
                        text_part = scroll_text(text_part, max_chars=max_c)
                    else:
                        text_part = text_part[:max(1, max_c - 2)] + ".."
                return f"{prefix}{text_part}"
            full = f"{cursor_str}{label}"
            if px_fn(full) > avail_w and g_i == self.cursor_index:
                self.display.has_active_marquee = True
                return f"{cursor_str}{scroll_text(label, max_chars=max(4, (avail_w - 6) // 6))}"
            return full

        if abs(cur_px - target_px) > 0.01:
            first_vis = max(0, int(cur_px // font_h))
            last_vis = min(len(rows), first_vis + window_size + 2)
            full_rows = [""] * len(rows)
            for g_i in range(first_vis, last_vis):
                full_rows[g_i] = _fmt_modal_row(g_i)
            active_layout.modal = {
                'title': self.title,
                'scroll_lines': full_rows,
                'scroll_px': cur_px,
                'cursor_row': rel_c,
                'no_wrap': True,
                'scrollbar': (len(rows), window_size, cur_px / float(font_h)),
                'footer': footer
            }
        else:
            vis_rows = [_fmt_modal_row(g_i) for g_i in range(self.top_index, min(len(rows), self.top_index + window_size))]
            active_layout.modal = {
                'title': self.title,
                'body': vis_rows,
                'cursor_row': rel_c,
                'no_wrap': True,
                'scrollbar': (len(rows), window_size, float(self.top_index)),
                'footer': footer
            }
        active_layout.render()

    async def on_start(self):
        await self.update()

    async def on_stop(self):
        self._clear_canvas()

    async def update(self):
        self._draw_state()


async def run_multi_field_input(display, ui_manager, fields, initial_values=None):
    """DRY sequential multi-field wizard (text & multiselect): confirm advances, D returns to previous field (or cancels on field 0)."""
    asyncio = __import__('asyncio')
    specs = []
    for f in fields:
        if isinstance(f, dict):
            specs.append(dict(f, label=f.get('label', f['key']), type=f.get('type', 'text')))
        else:
            specs.append({'key': str(f), 'label': str(f), 'type': 'text'})
    if not specs:
        return {}

    values = dict(initial_values or {})
    idx = 0
    total = len(specs)
    # Comment (invariant): Preserve entered values in `values` across D-back steps so users can tweak a previous field without retyping.
    while 0 <= idx < total:
        spec = specs[idx]
        key = spec['key']
        label = spec['label']
        ftype = spec.get('type', 'text')
        title = f"{label} ({idx + 1}/{total})" if total > 1 else f"{label}"
        answer = []
        event = asyncio.Event()

        async def on_complete(val, ev=event, ans=answer):
            ans.append(val)
            ev.set()

        async def on_cancel(ev=event):
            ev.set()

        if ftype == 'multiselect':
            cur_raw = values.get(key, "")
            if isinstance(cur_raw, (list, set, tuple)):
                cur_sel = [str(x).strip() for x in cur_raw if str(x).strip()]
            else:
                cur_sel = [x.strip() for x in str(cur_raw).split(",") if x.strip()]
            opts_src = spec.get('options', [])
            if asyncio.iscoroutinefunction(opts_src):
                opts_src = await opts_src()
            modal = MultiSelectModal(
                display, ui_manager, title, opts_src, cur_sel, on_complete, on_cancel,
                crud_callbacks=spec.get('crud_callbacks')
            )
            modal.is_dismissed = False
            ui_manager.active_overlay = modal
            ui_manager.request_render()
            await event.wait()
            if not answer:
                if idx == 0:
                    ui_manager.active_overlay = None
                    ui_manager.request_render()
                    return None
                idx -= 1
                continue
            values[key] = ", ".join(answer[0])
            idx += 1
        else:
            default_val = str(values.get(key, ""))
            modal = TextInputModal(display, ui_manager, f"{title}:", on_complete, on_cancel, default_text=default_val)
            modal.is_dismissed = False
            ui_manager.active_overlay = modal
            ui_manager.request_render()
            await event.wait()
            if not answer:
                if idx == 0:
                    ui_manager.active_overlay = None
                    ui_manager.request_render()
                    return None
                idx -= 1
                continue
            values[key] = answer[0]
            idx += 1

    ui_manager.active_overlay = None
    ui_manager.request_render()
    return values


class ConfirmModal(BaseApp):
    """A simple Yes/No confirmation overlay."""
    def __init__(self, display, ui_manager, title: str, prompt, on_yes, on_no, footer: str = "[C] Yes  [D] No"):
        super().__init__(display)
        self.ui = ui_manager
        self.title = title
        self.prompt = prompt
        self.on_yes = on_yes
        self.on_no = on_no
        self.footer = footer
        self.is_dismissed = False

    def _get_parent_app(self):
        """Dynamically resolve parent layout whether mounted as an app or global overlay."""
        if getattr(self.ui, 'active_overlay', None) is self:
            return self.ui.current_app
        if self.ui.previous_app_id:
            return self.ui.active_apps.get(self.ui.previous_app_id)
        return None

    async def on_start(self):
        await self.update()

    def _clear_canvas(self):
        """Wipes the floating box from the parent layout before jumping."""
        parent_app = self._get_parent_app()
        if parent_app and hasattr(parent_app, 'layout'):
            parent_app.layout.modal = None
            parent_app.layout.render()

    async def handle_key(self, action: str, key: str):
        if action != 'CLICK' or self.is_dismissed:
            return
        if key in ('C', 'D'):
            cb = self.on_yes if key == 'C' else self.on_no
            if not callable(cb):
                return
            self.is_dismissed = True
            self._clear_canvas()
            if getattr(self.ui, 'active_overlay', None) is self:
                self.ui.active_overlay = None
                if hasattr(self.ui, '_process_pending_overlays'):
                    self.ui._process_pending_overlays()
            res = cb()
            if asyncio.iscoroutine(res):
                await res

    def _draw_state(self):
        if self.is_dismissed:
            return
        parent_app = self._get_parent_app()
            
        active_layout = parent_app.layout if (parent_app and hasattr(parent_app, 'layout')) else self.layout
        body_lines = self.prompt if isinstance(self.prompt, list) else [str(self.prompt)]
        
        active_layout.modal = {
            'title': self.title,
            'body': body_lines,
            'footer': self.footer
        }
        active_layout.render()

    async def update(self):
        self._draw_state()

    async def on_stop(self):
        if self.ui.previous_app_id:
            parent_app = self.ui.active_apps.get(self.ui.previous_app_id)
            if parent_app and hasattr(parent_app, 'layout'):
                parent_app.layout.modal = None

class CrudListApp(ListMenuApp):
    """Reusable CRUD List combining a Mode Engine and a Multi-Field Input Wizard."""
    def __init__(self, display, ui_manager, title, items, crud_config, parent_app_id=None, **kwargs):
        self.crud_config = crud_config
        self.action_mode = 'NORMAL'
        self.raw_dynamic_items = items
        super().__init__(display, ui_manager, title, [], parent_app_id=parent_app_id, **kwargs)
        self._apply_mode('NORMAL')

    async def _safe_call(self, func, *args):
        """Helper to safely execute both sync and async lambda callbacks."""
        res = func(*args)
        if __import__('asyncio').iscoroutine(res):
            await res

    def _apply_mode(self, mode):
        self.action_mode = mode
        
        processed_items = []
        prefix = ""
        if mode == 'DELETE': prefix = "[D] "
        elif mode == 'EDIT': prefix = "[E] "
        else:
            for cm in self.crud_config.get('custom_modes', []):
                if mode == cm['mode']: prefix = cm.get('prefix', '')
        
        # Comment (invariant): Non-CRUD utility rows (raw is None or non_crud=True) must never appear as targets in EDIT/DELETE/custom modes.
        for item in self.raw_dynamic_items:
            if mode != 'NORMAL' and (item.get('raw') is None or item.get('non_crud')):
                continue
            new_item = item.copy()
            new_item['prefix'] = prefix + new_item.get('prefix', '')
            processed_items.append(new_item)
            
        static_items = []
        if mode != 'NORMAL':
            static_items.append({"name": "Cancel", "action": lambda: self._apply_mode('NORMAL')})
        else:
            if 'on_add' in self.crud_config:
                static_items.append({"name": "Add", "action": lambda: __import__('asyncio').create_task(self._run_wizard())})
            if 'on_edit' in self.crud_config:
                static_items.append({"name": "Edit", "action": lambda: self._apply_mode('EDIT')})
            if 'on_delete' in self.crud_config:
                static_items.append({"name": "Delete", "action": lambda: self._apply_mode('DELETE')})
            for cm in self.crud_config.get('custom_modes', []):
                static_items.append({"name": cm['label'], "action": lambda m=cm['mode']: self._apply_mode(m)})
                
        self.update_items(processed_items, preserve_cursor=True, new_static_items=static_items)
        self._draw_state()

    async def _run_wizard(self, edit_item=None):
        fields = self.crud_config.get('fields', [])
        return_app_id = self.ui.current_app_id
        initial_values = {}
        raw_obj = edit_item.get('raw') if isinstance(edit_item, dict) else None
        for spec in fields:
            if isinstance(spec, dict):
                key = spec['key']
                raw_key = spec.get('raw_key', key.lower())
                if isinstance(raw_obj, dict) and raw_key in raw_obj and raw_obj[raw_key] is not None:
                    initial_values[key] = str(raw_obj[raw_key])
                elif edit_item and key == 'Name':
                    initial_values[key] = str(edit_item.get('name', ''))
                elif not edit_item and callable(spec.get('default_fn')):
                    initial_values[key] = str(spec['default_fn']() or "")
                elif not edit_item and 'default' in spec:
                    initial_values[key] = str(spec['default'] or "")
            else:
                if edit_item and spec == 'Name':
                    initial_values[spec] = str(edit_item.get('name', ''))

        results = await run_multi_field_input(self.display, self.ui, fields, initial_values=initial_values)
        if results is None:
            self._apply_mode('NORMAL')
            self.ui.active_overlay = None
            self.ui.request_render()
            return
                
        self.show_blocking_toast("Saving...")
        try:
            if edit_item and 'on_edit' in self.crud_config:
                await self._safe_call(self.crud_config['on_edit'], edit_item['raw'], results)
            elif not edit_item and 'on_add' in self.crud_config:
                await self._safe_call(self.crud_config['on_add'], results)
        except Exception as e:
            print(f"[CRUD Error] {e}")
        finally:
            # Drop the toast sign and RELEASE the hardware lock now that the job is done
            self.layout.toast_text = None
            self.is_working = False
            
        self._apply_mode('NORMAL')
        if 'on_refresh' in self.crud_config:
            await self._safe_call(self.crud_config['on_refresh'])
        await self.ui.switch_app(return_app_id)

    async def handle_key(self, action: str, key: str):
        if action == 'CLICK' and key == 'C':
            global_idx = self.cursor_index
            is_dynamic = global_idx < getattr(self, '_dynamic_count', len(self.items))
            
            if is_dynamic and self.action_mode != 'NORMAL':
                item = self.items[global_idx]
                if item.get('raw') is None:
                    self._apply_mode('NORMAL')
                    return
                    
                if self.action_mode == 'DELETE':
                    async def on_yes():
                        try:
                            await self._safe_call(self.crud_config['on_delete'], item['raw'])
                        except Exception as e:
                            pass
                        self._apply_mode('NORMAL')
                        if 'on_refresh' in self.crud_config:
                            await self._safe_call(self.crud_config['on_refresh'])
                        self.ui.request_render()
                        
                    async def on_no():
                        self._apply_mode('NORMAL')
                        self.ui.request_render()
                        
                    modal = ConfirmModal(self.display, self.ui, "Delete?", f"Del {item.get('name', '')[:10]}?", on_yes, on_no)
                    self.ui.active_overlay = modal
                    self.ui.request_render()
                    return
                    
                elif self.action_mode == 'EDIT':
                    __import__('asyncio').create_task(self._run_wizard(edit_item=item))
                    return
                    
                else:
                    for cm in self.crud_config.get('custom_modes', []):
                        if self.action_mode == cm['mode']:
                            await self._safe_call(cm['on_select'], item['raw'])
                            self._apply_mode('NORMAL')
                            if 'on_refresh' in self.crud_config:
                                await self._safe_call(self.crud_config['on_refresh'])
                            return
                            
        await super().handle_key(action, key)
        
    def refresh_dynamic_items(self, new_items):
        self.raw_dynamic_items = new_items
        # Rehydrate and rebuild the master items list while preserving the active CRUD mode prefixes and cursor
        self._apply_mode(self.action_mode)
