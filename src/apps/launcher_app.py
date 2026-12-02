# /vipxpert_minimal_os/src/apps/launcher_app.py
import time
from src.ui.base_app import BaseApp
from src.ui.components import ListMenuApp


from src.ui.dock_carousel import IconDockCarousel


class AppLauncherApp(BaseApp):
    """
    Reversible Modern <-> Minimal App Launcher delegating 100% to the shared DRY IconDockCarousel.
    """

    APP_ENTRIES = [
        {"name": "Cartridges", "sub": "J2ME / NES / W4", "action": "cartridges", "icon": "gamepad"},
        {"name": "Offline Music", "sub": "Local Mixtapes", "action": "music_app", "icon": "music"},
        {"name": "Audio Hub", "sub": "DAC / Mic / DSP", "action": "audio_settings", "icon": "audio"},
        {"name": "Bluetooth", "sub": "LDAC / Devices", "action": "bluetooth_manager", "icon": "bt"},
        {"name": "Wi-Fi Hub", "sub": "Networks & Scan", "action": "wifi_manager", "icon": "wifi"},
        {"name": "IR Remote", "sub": "Learn & Blast", "action": "ir_remote", "icon": "ir"},
        {"name": "Voice Eyes", "sub": "OLED Companion", "action": "voice_eyes", "icon": "audio"},
        {"name": "Voice Match", "sub": "Calibrate & Test", "action": "voice_match", "icon": "audio"},
        {"name": "Recent Apps", "sub": "Resume / Kill", "action": "recent_tab", "icon": "tasks"},
        {"name": "Settings", "sub": "System & OLED", "action": "settings", "icon": "gear"},
    ]

    def __init__(self, display, ui_manager, db):
        super().__init__(display)
        self.ui = ui_manager
        self.db = db
        self.dock = IconDockCarousel(
            display=display,
            ui_manager=ui_manager,
            db=db,
            title="Apps",
            entries=self.APP_ENTRIES,
            parent_app_id="home",
            on_select=self._on_select_app,
        )

    @property
    def cursor_index(self) -> int:
        return self.dock.cursor_index

    @cursor_index.setter
    def cursor_index(self, val: int):
        self.dock.cursor_index = int(val)
        self.dock.sync_minimal_cursor()

    async def _on_select_app(self, _idx: int, entry: dict):
        await self.ui.switch_app(entry["action"])

    def _toggle_style(self):
        self.dock.toggle_style()

    async def on_start(self):
        self.dock.on_enter()
        self.ui.request_render()

    async def on_resume(self, previous_app_id=None):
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
