# /vipxpert_minimal_os/src/ui/layout.py
import time
import textwrap
from typing import Optional, Tuple, Dict, Any, List

class LayoutEngine:
    """Declarative UI engine handling Flex-Grid math, Headers, Footers, and Modals."""
    def __init__(self, display):
        self.display = display
        self.hide_header: bool = False
        self.header_text: str = ""
        self.header_right_cb = None
        self.footer_text: str = ""
        self.body_lines: List[Tuple[str, str, str]] = [] # [(Left Pinned, Main Text, Right Pinned)]
        self.full_scroll_lines: Optional[List[Tuple[str, str, str]]] = None
        self.scroll_px: Optional[float] = None
        self.cursor_row: Optional[float] = None
        self.scrollbar: Optional[Tuple[int, int, float]] = None
        self.modal: Optional[Dict[str, Any]] = None
        self.toast_text: Optional[str] = None
        
        # Math constants for SH1106 OLED
        self.screen_w = 128
        self.screen_h = 64
        self.font_h = 12
        
    def get_body_capacity(self) -> int:
        """Calculates exactly how many lines fit in the current body bounds."""
        start_y = (self.font_h + 2) if (not self.hide_header and self.header_text) else 0
        end_y = (self.screen_h - self.font_h - 2) if self.footer_text else self.screen_h
        return max(1, (end_y - start_y) // self.font_h)

    def render(self):
        """Paints the declared state to the PIL RAM buffer. Hardware flush is managed by Compositor."""
        # OS Kernel + UIManager Compositor now handle self.display.clear()
        
        start_y = 0
        end_y = self.screen_h
        
        has_header = (not self.hide_header and bool(self.header_text))
        if has_header:
            start_y = self.font_h + 2
        footer_y = self.screen_h - self.font_h
        if self.footer_text:
            end_y = footer_y - 2

        font = getattr(self.display, "font_small", None)
        w_cache = getattr(self.display, "_text_w_cache", None)
        if w_cache is None:
            w_cache = {}
            self.display._text_w_cache = w_cache

        def _px_w(txt: str) -> int:
            if not txt:
                return 0
            cached_w = w_cache.get(txt)
            if cached_w is not None:
                return cached_w
            w_val = int(round(font.getlength(txt))) if (font is not None and hasattr(font, "getlength")) else len(txt) * 6
            if len(w_cache) > 256:
                w_cache.clear()
            w_cache[txt] = w_val
            return w_val

        def _draw_row_2col(y_pos: int, text_left: str, text_main: str, text_right: str):
            right_edge = (self.screen_w - 5) if self.scrollbar else (self.screen_w - 2)
            rw = _px_w(text_right) if text_right else 0
            right_x = max(56, right_edge - rw) if text_right else right_edge
            # Left + Main column hard clip limit: guarantees >=4px clean gap before Column 2 (`text_right`) so columns NEVER overlap!
            col1_limit = (right_x - 4) if text_right else right_edge
            if text_left:
                self.display.draw_text(0, y_pos, text_left)
                left_x = _px_w(text_left)
            else:
                left_x = 0
            if text_main and left_x < col1_limit - 4:
                self.display.draw_text(left_x, y_pos, text_main)
                if _px_w(text_main) + left_x > col1_limit:
                    self.display.draw.rectangle((col1_limit, max(0, y_pos), self.screen_w - 1, min(self.screen_h - 1, y_pos + self.font_h - 1)), fill=0)
            if text_right:
                self.display.draw.rectangle((max(0, right_x - 2), max(0, y_pos), right_edge, min(self.screen_h - 1, y_pos + self.font_h - 1)), fill=0)
                self.display.draw_text(right_x, y_pos, text_right)

        # 1. Flexible Body (Supports smooth high-FPS sub-row pixel scrolling + pixel-exact 2-column separation!)
        if self.full_scroll_lines is not None and self.scroll_px is not None:
            px_off = float(self.scroll_px)
            first_idx = max(0, int(px_off // self.font_h))
            sub_shift = int(round(px_off - first_idx * self.font_h))
            current_y = start_y - sub_shift
            for row_idx in range(first_idx, len(self.full_scroll_lines)):
                if current_y >= end_y:
                    break
                if current_y + self.font_h > start_y:
                    tl, tm, tr = self.full_scroll_lines[row_idx]
                    _draw_row_2col(current_y, tl, tm, tr)
                current_y += self.font_h
            if start_y > 0:
                self.display.draw.rectangle((0, 0, self.screen_w - 1, start_y - 1), fill=0)
            if end_y < self.screen_h:
                self.display.draw.rectangle((0, end_y, self.screen_w - 1, self.screen_h - 1), fill=0)
        else:
            current_y = start_y
            for tl, tm, tr in self.body_lines:
                if current_y + self.font_h > end_y:
                    break
                _draw_row_2col(current_y, tl, tm, tr)
                current_y += self.font_h

        # Comment (decision): Draw gliding selection arrow at viewport-relative fractional row Y so cursor motion slides smoothly instead of teleporting between rows.
        if self.cursor_row is not None:
            arrow_y = start_y + int(round(float(self.cursor_row) * self.font_h))
            arrow_y = max(start_y, min(max(start_y, end_y - self.font_h), arrow_y))
            self.display.draw_text(0, arrow_y, ">")

        # 2. Header (Top Anchor + Optional Fixed Top-Right Battery Badge)
        if has_header:
            self.display.draw_text(0, 0, self.header_text)
            if callable(getattr(self, "header_right_cb", None)):
                self.header_right_cb()
            self.display.draw.line((0, self.font_h, self.screen_w, self.font_h), fill=255)

        # 3. Footer (Bottom Anchor)
        if self.footer_text:
            self.display.draw.line((0, footer_y - 2, self.screen_w, footer_y - 2), fill=255)
            text_px_width = len(self.footer_text) * 6
            if text_px_width > self.screen_w:
                from src.ui.components import scroll_text
                display_text = scroll_text(self.footer_text, 14)
                self.display.draw_text(0, footer_y, display_text)
            else:
                if "  " in self.footer_text:
                    parts = [p.strip() for p in self.footer_text.split("  ") if p.strip()]
                    if len(parts) >= 2:
                        left_text = parts[0]
                        right_text = parts[-1]
                        self.display.draw_text(0, footer_y, left_text)
                        right_x = self.screen_w - (len(right_text) * 6)
                        self.display.draw_text(right_x, footer_y, right_text)
                    else:
                        self.display.draw_text(0, footer_y, self.footer_text)
                else:
                    self.display.draw_text(0, footer_y, self.footer_text)

        # 4. Scroll Bar (Right Edge — Smooth Fractional Thumb!)
        if self.scrollbar:
            total, w_size, top = self.scrollbar
            if total > w_size:
                bar_max_h = end_y - start_y
                bar_h = max(4, int(bar_max_h * (w_size / total)))
                scroll_pct = max(0.0, min(1.0, float(top) / float(total - w_size)))
                bar_y = start_y + int(round((bar_max_h - bar_h) * scroll_pct))
                self.display.draw.line((126, start_y, 126, end_y), fill=255)
                self.display.draw.rectangle((125, bar_y, 127, bar_y + bar_h), fill=255)
                
        def _clip_px(txt: str, max_px: int) -> str:
            txt = str(txt or "")
            # Comment (invariant): Never truncate strings containing \x1f marquee control tokens from scroll_text(); draw_text() parses them and enforces their pixel width.
            if "\x1f" in txt or _px_w(txt) <= max_px:
                return txt
            ell = ".."
            ell_w = _px_w(ell)
            out = txt
            while len(out) > 1 and (_px_w(out) + ell_w) > max_px:
                out = out[:-1]
            return (out + ell) if (_px_w(out) + ell_w) <= max_px else out

        def _wrap_px(lines: List[str], max_px: int, max_lines: int) -> List[str]:
            wrapped: List[str] = []
            for raw in lines:
                raw_s = str(raw or "").strip()
                if not raw_s:
                    wrapped.append("")
                    continue
                if _px_w(raw_s) <= max_px:
                    wrapped.append(raw_s)
                    continue
                cur = ""
                for word in raw_s.split():
                    cand = f"{cur} {word}".strip() if cur else word
                    if _px_w(cand) <= max_px:
                        cur = cand
                    else:
                        if cur:
                            wrapped.append(cur)
                            cur = ""
                        if _px_w(word) <= max_px:
                            cur = word
                        else:
                            # Hard-split single overlong token to fit inside modal bounds
                            chunk = ""
                            for ch in word:
                                if _px_w(chunk + ch) <= max_px:
                                    chunk += ch
                                else:
                                    if chunk:
                                        wrapped.append(chunk)
                                    chunk = ch
                            cur = chunk
                if cur:
                    wrapped.append(cur)
            if len(wrapped) > max_lines:
                wrapped = wrapped[:max_lines]
                wrapped[-1] = _clip_px(wrapped[-1], max_px)
            return wrapped

        # 5. Floating Modal Overlay (Z-Index Top)
        if self.modal:
            # Comment (invariant): Use (4,4)-(123,60) with pixel-measured wrap/clip so 2 body lines + footer never overlap vertically or spill past the border.
            box_x1, box_y1 = 4, 4
            box_x2, box_y2 = 123, 60
            inner_x = box_x1 + 3
            inner_w = (box_x2 - box_x1) - 6

            self.display.draw.rectangle((box_x1, box_y1, box_x2, box_y2), fill="black", outline="white")

            body_top = box_y1 + 2
            if self.modal.get('title'):
                title_txt = _clip_px(self.modal['title'], inner_w)
                self.display.draw_text(inner_x, box_y1 + 2, title_txt)
                self.display.draw.line((box_x1, box_y1 + 14, box_x2, box_y1 + 14), fill="white")
                body_top = box_y1 + 16

            has_footer = bool(self.modal.get('footer'))
            footer_y_pos = box_y2 - self.font_h - 1
            body_bottom = (footer_y_pos - 2) if has_footer else (box_y2 - 2)
            max_body_lines = max(1, (body_bottom - body_top) // self.font_h)

            m_sb = self.modal.get('scrollbar')
            has_m_sb = bool(m_sb and m_sb[0] > m_sb[1])
            body_inner_w = (inner_w - 4) if has_m_sb else inner_w

            scroll_lines = self.modal.get('scroll_lines')
            scroll_px = self.modal.get('scroll_px')
            if scroll_lines is not None and scroll_px is not None:
                # Comment (invariant): Smooth-scroll modal rows in pixel space and repaint title/footer/border bands to clip cleanly without leaking outside the modal body.
                cur_y = body_top - int(round(scroll_px))
                for m_line in scroll_lines:
                    if cur_y + self.font_h > body_top and cur_y < body_bottom:
                        self.display.draw_text(inner_x, cur_y, _clip_px(m_line, body_inner_w))
                    cur_y += self.font_h
                self.display.draw.rectangle((box_x1 + 1, box_y1 + 1, box_x2 - 1, body_top - 1), fill="black")
                self.display.draw.rectangle((box_x1 + 1, body_bottom, box_x2 - 1, box_y2 - 1), fill="black")
                if self.modal.get('title'):
                    self.display.draw_text(inner_x, box_y1 + 2, _clip_px(self.modal['title'], inner_w))
                    self.display.draw.line((box_x1, box_y1 + 14, box_x2, box_y1 + 14), fill="white")
                self.display.draw.rectangle((box_x1, box_y1, box_x2, box_y2), outline="white")
            elif self.modal.get('body'):
                raw_body = self.modal['body'] if isinstance(self.modal['body'], list) else [str(self.modal['body'])]
                if self.modal.get('no_wrap'):
                    fitted_body = [_clip_px(r, body_inner_w) for r in raw_body[:max_body_lines]]
                else:
                    fitted_body = _wrap_px(raw_body, body_inner_w, max_body_lines)
                for i, m_line in enumerate(fitted_body):
                    self.display.draw_text(inner_x, body_top + (i * self.font_h), m_line)

            m_cursor_row = self.modal.get('cursor_row')
            if m_cursor_row is not None:
                m_arrow_y = body_top + int(round(float(m_cursor_row) * self.font_h))
                m_arrow_y = max(body_top, min(max(body_top, body_bottom - self.font_h), m_arrow_y))
                self.display.draw_text(inner_x, m_arrow_y, ">")

            if has_m_sb:
                m_tot, m_win, m_top = m_sb
                bar_max_h = max(4, body_bottom - body_top - 1)
                bar_h = max(4, int(bar_max_h * (m_win / float(m_tot))))
                pct = max(0.0, min(1.0, float(m_top) / float(max(1, m_tot - m_win))))
                bar_y = body_top + int(round((bar_max_h - bar_h) * pct))
                sb_x = box_x2 - 3
                self.display.draw.line((sb_x, body_top, sb_x, body_bottom - 1), fill=255)
                self.display.draw.rectangle((sb_x - 1, bar_y, sb_x + 1, bar_y + bar_h), fill=255)

            if has_footer:
                footer_txt = _clip_px(self.modal['footer'], inner_w)
                self.display.draw_text(inner_x, footer_y_pos, footer_txt)

        # 6. Toast Notification (Bottom Center Float)
        if self.toast_text:
            max_toast_text_w = self.screen_w - 12
            toast_txt = _clip_px(self.toast_text, max_toast_text_w)
            toast_w = min(self.screen_w - 4, _px_w(toast_txt) + 8)
            toast_x = max(2, (self.screen_w - toast_w) // 2)
            toast_y = end_y - self.font_h - 4

            self.display.draw.rectangle((toast_x, toast_y, toast_x + toast_w, toast_y + self.font_h + 2), fill="black", outline="white")
            self.display.draw_text(toast_x + 4, toast_y + 2, toast_txt)
                
        # OS Kernel + UIManager Compositor now handle self.display.show()
