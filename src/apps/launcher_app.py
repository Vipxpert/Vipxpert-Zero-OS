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
        {"name": "IR Remote", "sub": "Learn & Blast", "action": "ir_remote", "icon": "ir"},
        {"name": "Voice Eyes", "sub": "OLED Companion", "action": "voice_eyes", "icon": "audio"},
        {"name": "Recent Apps", "sub": "Resume / Kill", "action": "recent_tab", "icon": "tasks"},
        {"name": "Settings", "minimal_name": "Settings (5)", "sub": "Sys / Audio / Net", "kind": "folder", "folder_id": "settings", "icon": "folder"},
    ]

    SETTINGS_ENTRIES = [
        {"name": "System", "sub": "OLED / Lock / Sys", "action": "settings", "icon": "gear"},
        {"name": "Audio Hub", "sub": "DAC / Mic / DSP", "action": "audio_settings", "icon": "audio"},
        {"name": "Wi-Fi Hub", "sub": "Networks & Scan", "action": "wifi_manager", "icon": "wifi"},
        {"name": "Bluetooth", "sub": "LDAC / Devices", "action": "bluetooth_manager", "icon": "bt"},
        {"name": "Voice Match", "sub": "Calibrate & Test", "action": "voice_match", "icon": "audio"},
    ]

    def __init__(self, display, ui_manager, db):
        super().__init__(display)
        self.ui = ui_manager
        self.db = db
        self._in_settings_folder = False
        self._root_cursor_saved = 0
        self.dock = IconDockCarousel(
            display=display,
            ui_manager=ui_manager,
            db=db,
            title="Apps",
            entries=self.APP_ENTRIES,
            parent_app_id="home",
            on_select=self._on_select_app,
            on_back=self._on_back,
        )

    @property
    def cursor_index(self) -> int:
        return self.dock.cursor_index

    @cursor_index.setter
    def cursor_index(self, val: int):
        self.dock.cursor_index = int(val)
        self.dock.sync_minimal_cursor()

    async def _on_select_app(self, _idx: int, entry: dict):
        if entry.get("kind") == "folder" and entry.get("folder_id") == "settings":
            self._root_cursor_saved = self.dock.cursor_index
            self._in_settings_folder = True
            self.dock.set_entries(self.SETTINGS_ENTRIES, title="Settings", preserve_cursor=False)
            self.ui.request_render()
            return
        await self.ui.switch_app(entry["action"])

    async def _on_back(self):
        if self._in_settings_folder:
            self._in_settings_folder = False
            self.dock.set_entries(self.APP_ENTRIES, title="Apps", cursor_index=self._root_cursor_saved)
            self.ui.request_render()
            return
        await self.ui.switch_app("home")

    def _toggle_style(self):
        self.dock.toggle_style()

    async def on_start(self):
        self._in_settings_folder = False
        self.dock.set_entries(self.APP_ENTRIES, title="Apps", preserve_cursor=False)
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
