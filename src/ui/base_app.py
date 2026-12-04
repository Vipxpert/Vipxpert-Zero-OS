# /vipxpert_minimal_os/src/ui/base_app.py
from abc import ABC, abstractmethod
from PIL import Image, ImageDraw
from src.ui.layout import LayoutEngine

class BaseApp(ABC):
    def _draw_state(self):
        """Default compositor hook to paint the layout to the active RAM canvas."""
        if hasattr(self, 'layout') and self.layout:
            self.layout.render()

    def draw_inverted_text(self, x: int, y: int, s_txt: str, font_type: str = "small"):
        """Single-source DRY black (fill=0) text blitter sharing Display._text_sprite_cache (~90x faster than per-frame FreeType)."""
        if not s_txt:
            return
        cache = getattr(self.display, "_text_sprite_cache", None)
        if cache is None:
            cache = {}
            self.display._text_sprite_cache = cache
        ck = (font_type, s_txt)
        entry = cache.get(ck)
        if entry is None:
            if len(cache) > 256:
                cache.clear()
            font = (
                self.display.font_large
                if font_type == "large"
                else (self.display.font_icons if font_type == "icons" else self.display.font_small)
            )
            w_p = max(1, int(round(font.getlength(s_txt))) if hasattr(font, "getlength") else len(s_txt) * 6)
            h_p = 28 if font_type == "large" else 13
            sp = Image.new("1", (w_p + 2, h_p), 0)
            ImageDraw.Draw(sp).text((0, 0), s_txt, font=font, fill=1)
            entry = (sp, w_p)
            cache[ck] = entry
        self.display.image.paste(0, (int(x), int(y)), mask=entry[0])

    """
    Abstract Base Class representing a dynamic system application.
    All OS interface layers must implement this lifecycle interface.
    """
    # Shared library of standard safe UI sort configurations (supports both dict items and tuple/string items)
    STANDARD_TEXT_SORTS = {
        "A-Z": (lambda x: (x.get('name', '') if isinstance(x, dict) else str(x[0])).lower(), False),
        "Z-A": (lambda x: (x.get('name', '') if isinstance(x, dict) else str(x[0])).lower(), True)
    }

    def __init__(self, display):
        self.display = display  # Shared reference to the SH1106 OLED display
        self.layout = LayoutEngine(display)  # All-in-one declarative layout engine
        self.is_paused = False
        self._fg_tasks = []

    def bind_foreground_task(self, coro_factory, start_now: bool = True):
        """Registers a coroutine factory that runs strictly while foregrounded, auto-cancelling on freeze() and restarting on thaw()."""
        import asyncio
        task = asyncio.create_task(coro_factory()) if (start_now and not self.is_paused) else None
        self._fg_tasks.append([coro_factory, task])
        return task

    async def _cancel_foreground_tasks(self):
        import asyncio
        for entry in self._fg_tasks:
            t = entry[1]
            entry[1] = None
            if t is not None and not t.done():
                t.cancel()
                try:
                    await t
                except asyncio.CancelledError:
                    pass

    def _start_foreground_tasks(self):
        import asyncio
        for entry in self._fg_tasks:
            factory, t = entry
            if t is None or t.done():
                entry[1] = asyncio.create_task(factory())

    async def on_pause(self):
        """Triggered automatically when the app moves to the background or display sleeps."""
        pass

    async def on_resume(self, previous_app_id=None):
        """Triggered automatically when a cached background app returns to the foreground."""
        await self.update()

    async def freeze(self):
        """DRY background suspension: halts bound foreground tasks and invokes on_pause()."""
        if self.is_paused:
            return
        self.is_paused = True
        await self._cancel_foreground_tasks()
        await self.on_pause()

    async def thaw(self, previous_app_id=None, resume_app: bool = True):
        """DRY foreground restoration: restarts bound foreground tasks and invokes on_resume()."""
        if self.is_paused:
            self.is_paused = False
            self._start_foreground_tasks()
        if resume_app:
            await self.on_resume(previous_app_id=previous_app_id)

    @abstractmethod
    async def on_start(self):
        """Triggered exactly once when the application shifts into the active foreground."""
        pass

    @abstractmethod
    async def on_stop(self):
        """Triggered exactly once right before the application is closed or swapped out."""
        pass

    @abstractmethod
    async def update(self):
        """Periodic UI frame execution loop (for updating state views or UI renders)."""
        pass

    @abstractmethod
    async def handle_key(self, action: str, key: str):
        """Targeted input routing block triggered whenever a keypad press occurs while focused."""
        pass
