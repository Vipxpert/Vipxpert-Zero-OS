# /vipxpert_minimal_os/src/ui/dock_carousel.py
import asyncio
import time
from typing import Callable, Dict, List, Optional
from PIL import Image
from src.ui.components import ListMenuApp, scroll_text

ICON_W = 24
ICON_H = 18
_VECTOR_STAMP_CACHE: Dict[str, Image.Image] = {}


def _get_dock_vector_stamp(kind: str) -> Image.Image:
    stamp = _VECTOR_STAMP_CACHE.get(kind)
    if stamp is None:
        from PIL import ImageDraw
        stamp = Image.new("1", (24, 22), 0)
        _draw_dock_vector_primitives(ImageDraw.Draw(stamp), 12, 11, kind)
        _VECTOR_STAMP_CACHE[kind] = stamp
    return stamp


def draw_dock_vector_icon(draw, cx: int, cy: int, kind: str, dst_img: Optional[Image.Image] = None):
    if dst_img is not None:
        stamp = _get_dock_vector_stamp(kind)
        dst_img.paste(1, (cx - 12, cy - 11), stamp)
        return
    _draw_dock_vector_primitives(draw, cx, cy, kind)


def _draw_dock_vector_primitives(draw, cx: int, cy: int, kind: str):
    """Single-source crisp pixel-art vector icons for OS Apps, Cartridge Categories, and ROM platforms."""
    d = draw
    if kind == "gamepad":
        d.rectangle((cx - 9, cy - 5, cx + 9, cy + 5), outline=1, fill=0)
        d.line((cx - 5, cy - 2, cx - 5, cy + 2), fill=1)
        d.line((cx - 7, cy, cx - 3, cy), fill=1)
        d.point((cx + 4, cy - 1), fill=1)
        d.point((cx + 6, cy + 1), fill=1)
    elif kind == "j2me":
        # Classic J2ME feature-phone silhouette (screen + 3x3 keypad)
        d.rectangle((cx - 5, cy - 8, cx + 5, cy + 7), outline=1, fill=0)
        d.rectangle((cx - 3, cy - 6, cx + 3, cy - 1), outline=1, fill=0)
        for ky in (cy + 2, cy + 4, cy + 6):
            for kx in (cx - 3, cx, cx + 3):
                d.point((kx, ky), fill=1)
    elif kind == "nes":
        d.rectangle((cx - 8, cy - 7, cx + 8, cy + 6), outline=1, fill=0)
        d.line((cx - 5, cy - 7, cx - 5, cy + 3), fill=1)
        d.rectangle((cx - 2, cy - 4, cx + 5, cy), outline=1, fill=0)
        d.line((cx - 5, cy + 6, cx + 5, cy + 6), fill=1)
    elif kind in ("gb", "gbc"):
        d.rectangle((cx - 6, cy - 8, cx + 6, cy + 7), outline=1, fill=0)
        d.rectangle((cx - 4, cy - 6, cx + 4, cy - 1), outline=1, fill=0)
        d.line((cx - 3, cy + 3, cx - 1, cy + 3), fill=1)
        d.line((cx - 2, cy + 2, cx - 2, cy + 4), fill=1)
        d.point((cx + 2, cy + 4), fill=1)
        d.point((cx + 4, cy + 2), fill=1)
    elif kind == "gba":
        d.rectangle((cx - 10, cy - 5, cx + 10, cy + 5), outline=1, fill=0)
        d.rectangle((cx - 4, cy - 3, cx + 4, cy + 3), outline=1, fill=0)
        d.line((cx - 8, cy, cx - 6, cy), fill=1)
        d.line((cx - 7, cy - 1, cx - 7, cy + 1), fill=1)
        d.point((cx + 7, cy - 1), fill=1)
        d.point((cx + 8, cy + 1), fill=1)
    elif kind == "wasm4":
        d.rectangle((cx - 6, cy - 6, cx + 6, cy + 6), outline=1, fill=0)
        d.rectangle((cx - 2, cy - 2, cx + 2, cy + 2), fill=1)
        for o in (-4, 0, 4):
            d.line((cx + o, cy - 8, cx + o, cy - 7), fill=1)
            d.line((cx + o, cy + 7, cx + o, cy + 8), fill=1)
            d.line((cx - 8, cy + o, cx - 7, cy + o), fill=1)
            d.line((cx + 7, cy + o, cx + 8, cy + o), fill=1)
    elif kind == "all_grid":
        for gy in (-5, 1):
            for gx in (-5, 1):
                d.rectangle((cx + gx, cy + gy, cx + gx + 4, cy + gy + 4), outline=1, fill=0)
    elif kind == "folder":
        d.line((cx - 8, cy - 6, cx - 2, cy - 6), fill=1)
        d.line((cx - 2, cy - 6, cx, cy - 4), fill=1)
        d.rectangle((cx - 8, cy - 4, cx + 8, cy + 6), outline=1, fill=0)
    elif kind == "rescan":
        d.arc((cx - 6, cy - 6, cx + 6, cy + 6), 35, 315, fill=1)
        d.line((cx + 3, cy - 6, cx + 6, cy - 6), fill=1)
        d.line((cx + 6, cy - 6, cx + 6, cy - 3), fill=1)
    elif kind == "music":
        d.line((cx - 3, cy + 4, cx - 3, cy - 6), fill=1)
        d.line((cx + 5, cy + 3, cx + 5, cy - 7), fill=1)
        d.line((cx - 3, cy - 6, cx + 5, cy - 7), fill=1)
        d.line((cx - 3, cy - 4, cx + 5, cy - 5), fill=1)
        d.rectangle((cx - 6, cy + 2, cx - 3, cy + 5), fill=1)
        d.rectangle((cx + 2, cy + 1, cx + 5, cy + 4), fill=1)
    elif kind == "audio":
        for ox, kh in ((-6, -2), (0, 3), (6, -4)):
            d.line((cx + ox, cy - 7, cx + ox, cy + 7), fill=1)
            d.rectangle((cx + ox - 2, cy + kh - 1, cx + ox + 2, cy + kh + 1), fill=1)
    elif kind == "bt":
        d.line((cx, cy - 7, cx, cy + 7), fill=1)
        d.line((cx, cy - 7, cx + 5, cy - 3), fill=1)
        d.line((cx + 5, cy - 3, cx - 4, cy + 4), fill=1)
        d.line((cx, cy + 7, cx + 5, cy + 3), fill=1)
        d.line((cx + 5, cy + 3, cx - 4, cy - 4), fill=1)
    elif kind == "wifi":
        d.arc((cx - 9, cy - 7, cx + 9, cy + 11), 215, 325, fill=1)
        d.arc((cx - 6, cy - 4, cx + 6, cy + 8), 215, 325, fill=1)
        d.arc((cx - 3, cy - 1, cx + 3, cy + 5), 215, 325, fill=1)
        d.rectangle((cx - 1, cy + 4, cx + 1, cy + 6), fill=1)
    elif kind == "ir":
        d.rectangle((cx - 8, cy - 3, cx - 2, cy + 5), outline=1, fill=0)
        d.point((cx - 5, cy + 1), fill=1)
        d.arc((cx - 3, cy - 7, cx + 7, cy + 3), 290, 20, fill=1)
        d.arc((cx - 5, cy - 10, cx + 10, cy + 5), 290, 20, fill=1)
    elif kind == "tasks":
        d.rectangle((cx - 7, cy - 6, cx + 4, cy + 2), outline=1, fill=0)
        d.rectangle((cx - 4, cy - 3, cx + 7, cy + 6), outline=1, fill=0)
    else:
        d.ellipse((cx - 6, cy - 6, cx + 6, cy + 6), outline=1, fill=0)
        d.ellipse((cx - 2, cy - 2, cx + 2, cy + 2), outline=1, fill=0)
        for dx, dy in ((0, -8), (0, 8), (-8, 0), (8, 0), (-6, -6), (6, 6), (-6, 6), (6, -6)):
            d.point((cx + dx, cy + dy), fill=1)


class IconDockCarousel:
    """
    Single-source DRY Modern Icon Dock Carousel <-> Minimal ListMenuApp controller.
    Supports both 1-bit pixel-art vector icons and 4-shade 24x18 embedded bitmap icons (e.g. J2ME MIDlet PNGs).
    """

    def __init__(
        self,
        display,
        ui_manager,
        db,
        title: str,
        entries: List[Dict],
        parent_app_id: str,
        on_select: Callable,
        on_back: Optional[Callable] = None,
    ):
        self.display = display
        self.ui = ui_manager
        self.db = db
        self.title = title
        self.entries: List[Dict] = []
        self.parent_app_id = parent_app_id
        self.on_select = on_select
        self.on_back = on_back
        self.cursor_index = 0
        self._anim_pos = 0.0
        self._last_t = time.monotonic()
        self._marquee_t0 = time.monotonic()
        self._side_icon_cache: Dict[int, bytes] = {}
        self._title_w_cache: Dict[str, int] = {}
        self._gray_canvas = bytearray(8192)
        self._zero_8192 = bytes(8192)
        self._minimal_menu = ListMenuApp(
            display,
            ui_manager,
            title=title,
            items=[],
            parent_app_id=parent_app_id,
            use_numbers=True,
        )
        self._minimal_menu.layout.header_right_cb = self.ui.draw_top_right_battery
        self.set_entries(entries, title=title, preserve_cursor=False)

    def is_minimal(self) -> bool:
        if hasattr(self.ui, "is_minimal_ui") and self.ui.is_minimal_ui():
            return True
        return self.db.get_setting("ui_launcher_style", "modern") == "minimal"

    def set_entries(
        self,
        entries: List[Dict],
        title: Optional[str] = None,
        preserve_cursor: bool = True,
        cursor_index: Optional[int] = None,
    ):
        if title is not None:
            self.title = title
            self._minimal_menu.title = title
        self.entries = list(entries)
        self._side_icon_cache.clear()
        n = len(self.entries)
        if cursor_index is not None:
            self.cursor_index = max(0, min(max(0, n - 1), int(cursor_index)))
        elif not preserve_cursor or self.cursor_index >= n:
            self.cursor_index = max(0, min(self.cursor_index, max(0, n - 1)))
        self._anim_pos = float(self.cursor_index)
        self._marquee_t0 = time.monotonic()

        min_items = [
            {
                "name": e.get("minimal_name") or e["name"],
                "suffix": e.get("suffix", "->"),
                "entry_idx": i,
            }
            for i, e in enumerate(self.entries)
        ]
        self._minimal_menu.update_items(min_items, preserve_cursor=preserve_cursor)
        self.sync_minimal_cursor()

    def sync_minimal_cursor(self):
        if not self._minimal_menu.items:
            return
        self._minimal_menu.cursor_index = max(0, min(len(self._minimal_menu.items) - 1, self.cursor_index))
        cap = max(1, self._minimal_menu.layout.get_body_capacity())
        if self._minimal_menu.cursor_index < self._minimal_menu.top_index:
            self._minimal_menu.top_index = self._minimal_menu.cursor_index
        elif self._minimal_menu.cursor_index >= self._minimal_menu.top_index + cap:
            self._minimal_menu.top_index = self._minimal_menu.cursor_index - cap + 1
        self._minimal_menu._anim_scroll_px = float(self._minimal_menu.top_index * self._minimal_menu.layout.font_h)

    def on_enter(self):
        self._last_t = time.monotonic()
        self._marquee_t0 = time.monotonic()
        self._anim_pos = float(self.cursor_index)
        self.sync_minimal_cursor()

    def toggle_style(self):
        nxt = "modern" if self.is_minimal() else "minimal"
        self.db.set_setting("ui_launcher_style", nxt)
        if nxt == "minimal":
            self.sync_minimal_cursor()
            if hasattr(self.ui, "show_toast"):
                self.ui.show_toast("View: Minimal List", duration=1.1)
        else:
            if self._minimal_menu.items and 0 <= self._minimal_menu.cursor_index < len(self._minimal_menu.items):
                self.cursor_index = int(
                    self._minimal_menu.items[self._minimal_menu.cursor_index].get("entry_idx", self.cursor_index)
                )
            self._anim_pos = float(self.cursor_index)
            if hasattr(self.ui, "show_toast"):
                self.ui.show_toast("View: Icon Dock", duration=1.1)
        self.ui.request_render()

    async def _call(self, fn: Callable, *args):
        res = fn(*args)
        if asyncio.iscoroutine(res):
            await res

    async def handle_key(self, action: str, key: str):
        # CLICK '#' toggles Modern Dock <-> Minimal List in both views (leaving HOLD '#' for ListMenuApp search)
        if action == "CLICK" and key == "#":
            self.toggle_style()
            return

        n = len(self.entries)
        if self.is_minimal():
            if action == "CLICK" and key == "D" and self.on_back is not None:
                await self._call(self.on_back)
                return
            if action == "CLICK" and key == "C" and self._minimal_menu.items:
                cur_row = self._minimal_menu.items[self._minimal_menu.cursor_index]
                idx = int(cur_row.get("entry_idx", self._minimal_menu.cursor_index))
                if 0 <= idx < n:
                    self.cursor_index = idx
                    await self._call(self.on_select, idx, self.entries[idx])
                return
            if action == "CLICK" and key in ("1", "2", "3", "4", "5", "6", "7", "8", "9"):
                idx = int(key) - 1
                if 0 <= idx < n:
                    self.cursor_index = idx
                    self.sync_minimal_cursor()
                    await self._call(self.on_select, idx, self.entries[idx])
                    return
            await self._minimal_menu.handle_key(action, key)
            if self._minimal_menu.items and 0 <= self._minimal_menu.cursor_index < len(self._minimal_menu.items):
                self.cursor_index = int(
                    self._minimal_menu.items[self._minimal_menu.cursor_index].get("entry_idx", self.cursor_index)
                )
            return

        if action == "DOWN" and getattr(self.ui, "_toast_message", None) and not getattr(self.ui, "_toast_blocking", False):
            self.ui.clear_toast()

        if n > 0 and action in ("DOWN", "REPEAT"):
            if key in ("A", "4"):
                self.cursor_index = (self.cursor_index - 1) % n
                self._marquee_t0 = time.monotonic()
                self.ui.request_render()
                return
            if key in ("B", "6"):
                self.cursor_index = (self.cursor_index + 1) % n
                self._marquee_t0 = time.monotonic()
                self.ui.request_render()
                return

        if action != "CLICK":
            return

        if key in ("1", "2", "3", "5", "7", "8", "9") and n > 0:
            idx = int(key) - 1
            if 0 <= idx < n:
                self.cursor_index = idx
                self._marquee_t0 = time.monotonic()
                await self._call(self.on_select, idx, self.entries[idx])
            return
        if key == "C" and n > 0:
            await self._call(self.on_select, self.cursor_index, self.entries[self.cursor_index])
            return
        if key == "D":
            if self.on_back is not None:
                await self._call(self.on_back)
            elif self.parent_app_id:
                await self.ui.switch_app(self.parent_app_id)

    def _get_side_icon_bytes(self, idx: int, full_gray: bytes) -> bytes:
        cached = self._side_icon_cache.get(idx)
        if cached is not None:
            return cached
        import ctypes
        from src.scenes.savers import get_rust_scenes_lib
        rlib = get_rust_scenes_lib()
        if rlib is not None and hasattr(rlib, "dock_downsample_24x18_to_16x12"):
            out_192 = ctypes.create_string_buffer(16 * 12)
            rlib.dock_downsample_24x18_to_16x12(full_gray, out_192)
            dimmed = out_192.raw
        else:
            im = Image.frombytes("L", (ICON_W, ICON_H), full_gray).resize((16, 12), Image.Resampling.BILINEAR)
            dimmed = bytes(int(p * 0.58) for p in im.tobytes())
        self._side_icon_cache[idx] = dimmed
        return dimmed

    def _blit_clipped_gray(self, x0: int, y0: int, w: int, h: int, gray_bytes: bytes):
        if x0 >= 128 or x0 + w <= 0 or y0 >= 64 or y0 + h <= 0:
            return
        if 0 <= x0 and x0 + w <= 128 and 0 <= y0 and y0 + h <= 64:
            self.display.draw_gray_frame(x0, y0, w, h, gray_bytes)
            return
        cx0 = max(0, x0)
        cy0 = max(0, y0)
        cx1 = min(128, x0 + w)
        cy1 = min(64, y0 + h)
        cw = cx1 - cx0
        ch = cy1 - cy0
        if cw <= 0 or ch <= 0:
            return
        im = Image.frombytes("L", (w, h), gray_bytes).crop((cx0 - x0, cy0 - y0, cx1 - x0, cy1 - y0))
        self.display.draw_gray_frame(cx0, cy0, cw, ch, im.tobytes())

    def draw(self):
        if self.is_minimal():
            self._minimal_menu._draw_state()
            return

        now_t = time.monotonic()
        dt = max(0.004, min(0.08, now_t - self._last_t))
        self._last_t = now_t

        d = self.display.draw
        n = len(self.entries)
        if n == 0:
            self.display.draw_text(2, 0, self.title)
            self.ui.draw_top_right_battery()
            d.line((0, 12, 127, 12), fill=1)
            self.display.draw_text(12, 28, "No items found")
            self.display.draw_text(2, 53, "D:Back")
            return

        target = float(self.cursor_index)
        diff = target - self._anim_pos
        if n > 2:
            if diff > n * 0.5:
                diff -= n
            elif diff < -n * 0.5:
                diff += n

        if now_t - getattr(self, "_smooth_cfg_ts", 0.0) > 1.0:
            self._smooth_cfg_ts = now_t
            smooth_base = self.ui.is_smooth_ui() if hasattr(self.ui, "is_smooth_ui") else (self.db.get_setting("ui_smooth_scroll", "1") != "0")
            self._smooth_cfg_on = (not self.is_minimal()) and smooth_base
        smooth_on = getattr(self, "_smooth_cfg_on", True)
        if smooth_on and abs(diff) > 0.01:
            step = diff * (1.0 - (2.718281828 ** (-22.0 * dt)))
            self._anim_pos = (self._anim_pos + step) % n if n > 2 else (self._anim_pos + step)
            self.display.has_active_marquee = True
        else:
            self._anim_pos = target

        hdr_txt = f"{self.title} {self.cursor_index + 1}/{n}"
        self.display.draw_text(2, 0, hdr_txt[:15])
        self.ui.draw_top_right_battery()
        d.line((0, 12, 127, 12), fill=1)

        spacing = 42.0
        gray_patches = []
        side_boxes = []
        slots = (-2, -1, 1, 2, 0) if n >= 3 else tuple(range(n))
        drawn_indices = set()
        any_gray = any(
            isinstance(e.get("icon_gray"), (bytes, bytearray)) and len(e.get("icon_gray")) == ICON_W * ICON_H
            for e in self.entries
        )

        for slot in slots:
            if n >= 3:
                idx = (int(round(self._anim_pos)) + slot) % n
                rel = idx - self._anim_pos
                if rel > n * 0.5:
                    rel -= n
                elif rel < -n * 0.5:
                    rel += n
            else:
                idx = slot
                if idx in drawn_indices:
                    continue
                drawn_indices.add(idx)
                rel = float(idx) - self._anim_pos

            if abs(rel) > 1.65:
                continue
            cx = int(round(64.0 + rel * spacing))
            cy = 27
            entry = self.entries[idx]
            icon_gray = entry.get("icon_gray")
            has_gray = isinstance(icon_gray, (bytes, bytearray)) and len(icon_gray) == ICON_W * ICON_H
            is_focus = (idx == self.cursor_index and abs(rel) < 0.45)

            if is_focus:
                d.rectangle((cx - 17, cy - 12, cx + 17, cy + 11), outline=1, fill=0)
                d.rectangle((cx - 18, cy - 11, cx + 18, cy + 10), outline=1, fill=0)
                if has_gray:
                    gray_patches.append((cx - ICON_W // 2, cy - ICON_H // 2, ICON_W, ICON_H, bytes(icon_gray)))
                else:
                    draw_dock_vector_icon(d, cx, cy, entry.get("icon", "gear"), dst_img=self.display.image)
            else:
                x0, y0, x1, y1 = max(0, cx - 13), cy - 9, min(127, cx + 13), cy + 8
                if x1 - x0 >= 6:
                    side_boxes.append((x0, y0, x1, y1, idx))
                    # Comment (order): In vector-icon docks (not any_gray), draw the shaded card outline and clear its inner box BEFORE draw_dock_vector_icon so the side app icon renders inside the gray shadow frame instead of being wiped by fill=0.
                    if not any_gray:
                        self.display.draw_shaded_rect(x0, y0, x1, y1, shade=0.35, phase_id=idx)
                        d.rectangle((x0 + 1, y0 + 1, x1 - 1, y1 - 1), fill=0)
                    if has_gray:
                        gray_patches.append((cx - 8, cy - 6, 16, 12, self._get_side_icon_bytes(idx, bytes(icon_gray))))
                    else:
                        draw_dock_vector_icon(d, cx, cy, entry.get("icon", "gear"), dst_img=self.display.image)

        # Comment (optimization): When grayscale icons are visible, composite side-card borders (gray=89 -> 1/3 PWM duty) and icon patches into a single 8192B fullscreen buffer without _pwm_rects so Display.draw_gray_frame() hits the zero-PIL Rust compile_gray_fullscreen fast path instead of 3-plane PIL copies every marquee frame, and cache the immutable 8192B bytes while the dock is stationary during title marquees.
        if gray_patches:
            dock_sig = (round(self._anim_pos, 3), self.cursor_index, n, id(self.entries))
            cached_g = getattr(self, "_cached_gray_frame", None)
            if cached_g is not None and cached_g[0] == dock_sig:
                g_out = cached_g[1]
            else:
                import ctypes
                from src.scenes.savers import get_rust_scenes_lib
                rlib = get_rust_scenes_lib()
                if rlib is not None and hasattr(rlib, "dock_begin_gray_l8"):
                    r_gbuf = getattr(self, "_rust_gbuf_8192", None)
                    if r_gbuf is None:
                        r_gbuf = ctypes.create_string_buffer(8192)
                        self._rust_gbuf_8192 = r_gbuf
                        self._rust_sboxes = (ctypes.c_int32 * (8 * 4))()
                    n_sb = min(8, len(side_boxes))
                    sb_arr = self._rust_sboxes
                    for i_sb in range(n_sb):
                        bx0, by0, bx1, by1, _ = side_boxes[i_sb]
                        sb_arr[i_sb * 4] = bx0
                        sb_arr[i_sb * 4 + 1] = by0
                        sb_arr[i_sb * 4 + 2] = bx1
                        sb_arr[i_sb * 4 + 3] = by1
                    rlib.dock_begin_gray_l8(sb_arr, n_sb, r_gbuf)
                    for gx, gy, gw, gh, gbytes in gray_patches:
                        rlib.dock_blit_patch_l8(gx, gy, gw, gh, gbytes, r_gbuf)
                    g_out = r_gbuf.raw
                else:
                    gbuf = self._gray_canvas
                    gbuf[:] = self._zero_8192
                    for x0, y0, x1, y1, _idx in side_boxes:
                        span = x1 - x0 + 1
                        row_gray = b"\x59" * span
                        gbuf[y0 * 128 + x0 : y0 * 128 + x1 + 1] = row_gray
                        gbuf[y1 * 128 + x0 : y1 * 128 + x1 + 1] = row_gray
                        for ry in range(y0 + 1, y1):
                            r_off = ry * 128
                            gbuf[r_off + x0] = 89
                            gbuf[r_off + x1] = 89
                    for gx, gy, gw, gh, gbytes in gray_patches:
                        cx0 = max(0, gx)
                        cy0 = max(0, gy)
                        cx1 = min(128, gx + gw)
                        cy1 = min(64, gy + gh)
                        cw = cx1 - cx0
                        if cw > 0 and cy1 > cy0:
                            sx0 = cx0 - gx
                            for ry in range(cy0, cy1):
                                s_off = (ry - gy) * gw + sx0
                                d_off = ry * 128 + cx0
                                gbuf[d_off : d_off + cw] = gbytes[s_off : s_off + cw]
                    g_out = bytes(gbuf)
                self._cached_gray_frame = (dock_sig, g_out)
            self.display.draw_gray_frame(0, 0, 128, 64, g_out)

        cur_entry = self.entries[self.cursor_index]
        sub = cur_entry.get("sub", "")
        title = f"{cur_entry['name']} ({sub})" if sub and cur_entry.get("show_sub_inline") else cur_entry["name"]
        tw = self._title_w_cache.get(title)
        if tw is None:
            if len(self._title_w_cache) > 256:
                self._title_w_cache.clear()
            font = self.display.font_small
            tw = int(round(font.getlength(title))) if hasattr(font, "getlength") else len(title) * 6
            self._title_w_cache[title] = tw
        if tw <= 120:
            tx = max(2, (128 - tw) // 2)
            self.display.draw_text(tx, 41, title)
        else:
            # Comment (invariant): Delegate long titles to Display.draw_text()'s V-Sync Slot Marquee Engine via scroll_text() so scrolling steps on exact 51.73Hz _frame_px_step ticks with a cached 1-bit sprite strip instead of wall-clock jitter.
            max_ch = min(17, max(8, len(title) - 1))
            self.display.draw_text(4, 41, scroll_text(title, max_chars=max_ch, pause_beats=2))

        # Windowed pagination dots (never collides with A/B or C:Open even with 50+ ROMs)
        max_dots = min(n, 11)
        win_start = max(0, min(n - max_dots, self.cursor_index - max_dots // 2))
        dots_w = max_dots * 5 - 2
        dx0 = (128 - dots_w) // 2
        for di in range(max_dots):
            gi = win_start + di
            px = dx0 + di * 5
            if gi == self.cursor_index:
                d.rectangle((px, 57, px + 2, 59), fill=1)
            else:
                d.point((px + 1, 58), fill=1)
        self.display.draw_text(2, 53, "A/B")
        self.display.draw_text(100, 53, "C:Open")
