# /vipxpert_minimal_os/src/apps/ir_app.py
import asyncio
from src.ui.base_app import BaseApp
from src.ui.components import CrudListApp
from src.ui.components import ConfirmModal

class IRRootApp(CrudListApp):
    """Custom root app for IR to intercept exit and safely restore Wi-Fi."""
    def __init__(self, display, ui_manager, title, items, crud_config, controller, **kwargs):
        self.controller = controller
        super().__init__(display, ui_manager, title, items, crud_config, **kwargs)

    async def _prompt_wifi_disable(self):
        """Safely checks and prompts to disable Wi-Fi once per IR app launch."""
        if self.controller.db.get_setting('ir_wifi_prompt', '1') != '1':
            return
        # Comment (invariant): Fire once per IR launch so CRUD refreshes (_mount_remotes -> switch_app('ir_remotes')) and child menus never re-prompt; reset only on D exit.
        if getattr(self.controller, 'wifi_prompted', False):
            return
        self.controller.wifi_prompted = True
        self.controller.wifi_was_on = await self.controller._check_wifi()
        if self.controller.wifi_was_on:
            async def on_yes():
                self.show_blocking_toast("Disabling...")
                try:
                    await self.controller._set_wifi(False)
                finally:
                    self.is_working = False
                    self.layout.toast_text = None
                    self.ui.request_render()
            
            async def on_no():
                pass
                
            modal = ConfirmModal(self.display, self.ui, "IR Timing", "Disable Wi-Fi?", on_yes, on_no)
            self.ui.active_overlay = modal
            self.ui.request_render()

    async def on_start(self):
        # Trigger super class boot if it exists, then check Wi-Fi
        if hasattr(super(), 'on_start'):
            await super().on_start()
        await self._prompt_wifi_disable()

    async def on_resume(self, previous_app_id: str = None):
        """Intercepts the new UIManager wakeup hook."""
        # The invisible controller double-hops and masks the parent ID.
        # Instead, we just verify we are NOT returning from a known child menu!
        if previous_app_id not in ['ir_remotes', 'ir_tester', 'ir_commands', 'ir_commands_manage']:
            await self._prompt_wifi_disable()

    async def handle_key(self, action: str, key: str):
        # Intercept the 'D' button only if we are at the root level (NORMAL mode)
        if action == 'CLICK' and key == 'D' and getattr(self, 'action_mode', 'NORMAL') == 'NORMAL':
            if getattr(self.controller, 'wifi_was_on', False):
                
                # Check actual current state before prompting
                current_wifi = await self.controller._check_wifi()
                
                if not current_wifi:
                    async def on_yes():
                        self.show_blocking_toast("Restoring...")
                        try:
                            await self.controller._set_wifi(True)
                        finally:
                            self.controller.wifi_was_on = False
                            self.controller.wifi_prompted = False
                            self.is_working = False
                            self.layout.toast_text = None
                            await self.ui.switch_app(self.parent_app_id)
                            
                    async def on_no():
                        self.controller.wifi_was_on = False
                        self.controller.wifi_prompted = False
                        await self.ui.switch_app(self.parent_app_id)
                        
                    modal = ConfirmModal(self.display, self.ui, "Leaving IR", "Restore Wi-Fi?", on_yes, on_no)
                    self.ui.active_overlay = modal
                    self.ui.request_render()
                    return
            
            # If wifi wasn't on initially, or it is ALREADY on right now, just exit cleanly
            self.controller.wifi_was_on = False
            self.controller.wifi_prompted = False
            await self.ui.switch_app(self.parent_app_id)
            return
                
        await super().handle_key(action, key)

class IRControllerApp(BaseApp):
    """
    Stateful Controller App acting as a dynamic router for the IR subsystem.
    It provisions CrudListApps on the fly to seamlessly handle IR hardware logic.
    """
    def __init__(self, display, ui_manager, db, ir_hardware):
        super().__init__(display)
        self.ui = ui_manager
        self.db = db
        self.ir = ir_hardware
        self.wifi_was_on = False
        self.wifi_prompted = False
        self.connected_wifi_ssid = ""

    async def _check_wifi(self) -> bool:
        """Polls the kernel for actual Wi-Fi radio state."""
        proc = await asyncio.create_subprocess_shell("nmcli radio wifi", stdout=asyncio.subprocess.PIPE)
        stdout, _ = await proc.communicate()
        return "enabled" in stdout.decode().strip()

    async def _set_wifi(self, enable: bool):
        """Executes sudo rfkill/nmcli toggle."""
        state = "on" if enable else "off"
        proc = await asyncio.create_subprocess_shell(f"sudo nmcli radio wifi {state}")
        await proc.communicate()

    async def _get_connected_wifi_ssid(self) -> str:
        """Fast active Wi-Fi SSID lookup via active NM connection (~115ms, never triggers a slow Wi-Fi scan)."""
        try:
            proc = await asyncio.create_subprocess_exec(
                'nmcli', '-t', '-f', 'TYPE,NAME', 'con', 'show', '--active',
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
            )
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=1.5)
            profile_name = ""
            for line in stdout.decode().strip().split('\n'):
                if line.startswith('802-11-wireless:'):
                    profile_name = line.split(':', 1)[1].strip()
                    break
            if not profile_name:
                return ""
            p2 = await asyncio.create_subprocess_exec(
                'nmcli', '-t', '-f', '802-11-wireless.ssid', 'con', 'show', 'id', profile_name,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
            )
            o2, _ = await asyncio.wait_for(p2.communicate(), timeout=1.5)
            s = o2.decode().strip()
            return s.split(':', 1)[1].strip() if ':' in s else profile_name
        except Exception:
            return ""

    async def _refresh_wifi_ssid_bg(self):
        live_ssid = await self._get_connected_wifi_ssid()
        if live_ssid and live_ssid != self.connected_wifi_ssid:
            self.connected_wifi_ssid = live_ssid
            if getattr(self.ui, 'current_app_id', None) == 'ir_remotes':
                await self._mount_remotes(refresh_ssid=False)

    async def _get_saved_wifi_ssids(self) -> list:
        """Returns sorted saved Wi-Fi SSIDs from NetworkManager profiles (works even if Wi-Fi radio is off)."""
        try:
            proc = await asyncio.create_subprocess_exec(
                'nmcli', '-t', '-f', 'NAME,TYPE', 'con', 'show',
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
            )
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=2.5)
            profiles = []
            for line in out.decode().strip().split('\n'):
                if ':' not in line:
                    continue
                pname, ptype = line.rsplit(':', 1)
                if ptype == '802-11-wireless' and pname:
                    profiles.append(pname)

            async def _fetch_ssid(pname: str):
                p = await asyncio.create_subprocess_exec(
                    'nmcli', '-t', '-f', '802-11-wireless.ssid', 'con', 'show', 'id', pname,
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
                )
                o, _ = await asyncio.wait_for(p.communicate(), timeout=1.5)
                s = o.decode().strip()
                return s.split(':', 1)[1].strip() if ':' in s else ""

            ssids = await asyncio.gather(*(_fetch_ssid(n) for n in profiles)) if profiles else []
            unique = sorted({s for s in ssids if s}, key=lambda x: x.lower())
            if self.connected_wifi_ssid and not any(x.lower() == self.connected_wifi_ssid.lower() for x in unique):
                unique.insert(0, self.connected_wifi_ssid)
            return unique
        except Exception:
            return [self.connected_wifi_ssid] if self.connected_wifi_ssid else []

    async def on_start(self):
        # Mount the visual list first so the background isn't black. 
        # The IRRootApp now handles the Wi-Fi entry prompt securely via on_start/on_resume.
        await self._mount_remotes()

    async def on_stop(self): pass
    
    async def update(self):
        await self._mount_remotes()
        
    async def handle_key(self, action: str, key: str): pass


    # --- 1. REMOTE HUB ---

    @staticmethod
    def _matches_wifi(device_ssids: str, current_ssid: str) -> bool:
        if not device_ssids or not current_ssid:
            return False
        cur = current_ssid.strip().lower()
        return any(s.strip().lower() == cur for s in device_ssids.split(",") if s.strip())

    async def _mount_remotes(self, refresh_ssid: bool = True):
        # Comment (invariant): Mount immediately with cached SSID so IR launch has 0ms delay, then refresh active SSID asynchronously.
        if refresh_ssid:
            asyncio.create_task(self._refresh_wifi_ssid_bg())

        devices = self.db.get_ir_devices()
        items = []

        # Inject Room/Wi-Fi hubs, hardware tester, and Wi-Fi prompt toggle at the top of the hub
        items.append({
            "name": "[ Rooms ]",
            "raw": None,
            "is_pinned_tool": True,
            "wifi_match": False,
            "room": "",
            "action": lambda: asyncio.create_task(self._mount_rooms_bulk())
        })
        items.append({
            "name": "[ Wi-Fi Pins ]",
            "raw": None,
            "is_pinned_tool": True,
            "wifi_match": False,
            "room": "",
            "action": lambda: asyncio.create_task(self._mount_wifi_bulk())
        })
        items.append({
            "name": "[ Test Receiver ]",
            "raw": None,
            "is_pinned_tool": True,
            "wifi_match": False,
            "room": "",
            "action": self._launch_tester
        })
        wifi_prompt_on = (self.db.get_setting('ir_wifi_prompt', '1') == '1')
        items.append({
            "name": f"[ Wi-Fi Prompt: {'ON' if wifi_prompt_on else 'OFF'} ]",
            "raw": None,
            "is_pinned_tool": True,
            "wifi_match": False,
            "room": "",
            "action": lambda: asyncio.create_task(self._toggle_wifi_prompt())
        })

        for d in devices:
            room = (d.get('room') or "").strip()
            wifi_ssid = (d.get('wifi_ssid') or "").strip()
            matched = self._matches_wifi(wifi_ssid, self.connected_wifi_ssid)
            display_name = f"★ {d['name']}" if matched else d['name']
            suffix = f"[{room}]" if room else ""
            items.append({
                "name": display_name,
                "suffix": suffix,
                "raw": d,
                "is_pinned_tool": False,
                "wifi_match": matched,
                "room": room,
                "action": lambda dev=d: asyncio.create_task(self._mount_commands(dev))
            })

        if not items:
            items.append({"name": "(No Devices)", "raw": None, "action": lambda: None})

        crud_config = {
            'fields': [
                {'key': 'Name', 'label': 'Name', 'raw_key': 'name'},
                {
                    'key': 'Room',
                    'label': 'Room',
                    'type': 'multiselect',
                    'raw_key': 'room',
                    'options': self.db.get_ir_rooms,
                    'crud_callbacks': {
                        'on_add': self.db.add_ir_room,
                        'on_edit': self.db.rename_ir_room,
                        'on_delete': self.db.delete_ir_room,
                    }
                },
                {
                    'key': 'Wi-Fi',
                    'label': 'Wi-Fi Pin',
                    'type': 'multiselect',
                    'raw_key': 'wifi_ssid',
                    'options': self._get_saved_wifi_ssids,
                    'default_fn': lambda: self.connected_wifi_ssid
                }
            ],
            'on_add': lambda res: self.db.add_ir_device(res['Name'], res.get('Room', ''), res.get('Wi-Fi', '')),
            'on_edit': lambda dev, res: self.db.update_ir_device(dev['id'], res['Name'], res.get('Room', ''), res.get('Wi-Fi', '')),
            'on_delete': lambda dev: self.db.delete_ir_device(dev['id']),
            'on_refresh': self._mount_remotes
        }

        safe_sorts = {
            "Smart": (lambda x: (
                0 if x.get('is_pinned_tool') else (1 if x.get('wifi_match') else 2),
                (x.get('room') or 'zzz').lower(),
                (x.get('raw', {}).get('name') if isinstance(x.get('raw'), dict) else x.get('name', '')).lower()
            ), False),
            "Room": (lambda x: (
                0 if x.get('is_pinned_tool') else 1,
                (x.get('room') or 'zzz').lower(),
                (x.get('raw', {}).get('name') if isinstance(x.get('raw'), dict) else x.get('name', '')).lower()
            ), False),
            "A-Z": (lambda x: (0 if x.get('is_pinned_tool') else 1, x.get('name', '').lstrip('★ ').lower()), False),
            "Z-A": (lambda x: (0 if x.get('is_pinned_tool') else 1, x.get('name', '').lstrip('★ ').lower()), True)
        }

        active_apps = getattr(self.ui, 'active_apps', {})
        if 'ir_remotes' in active_apps:
            app = active_apps['ir_remotes']
            app.crud_config = crud_config
            app.refresh_dynamic_items(items)
            await self.ui.switch_app('ir_remotes')
        else:
            app = IRRootApp(self.display, self.ui, "IR Remotes", items, crud_config, controller=self, sort_methods=safe_sorts, default_sort_key="Smart", parent_app_id='app_selector')
            await self.ui.switch_app('ir_remotes', fallback_app=app)

    async def _toggle_wifi_prompt(self):
        cur = self.db.get_setting('ir_wifi_prompt', '1') == '1'
        self.db.set_setting('ir_wifi_prompt', '0' if cur else '1')
        await self._mount_remotes()

    async def _open_bulk_assign(self, title: str, column: str, tag_value: str, on_save_cb, on_done_refresh):
        """DRY bulk multi-select overlay to tick which IR remotes belong to a given room or Wi-Fi SSID."""
        from src.ui.components import MultiSelectModal
        devices = self.db.get_ir_devices()
        all_names = [d['name'] for d in devices]
        preselected = []
        for d in devices:
            parts = [p.strip().lower() for p in str(d.get(column) or '').split(',') if p.strip()]
            if tag_value.strip().lower() in parts:
                preselected.append(d['name'])

        async def _on_complete(selected_names):
            on_save_cb(tag_value, selected_names)
            await on_done_refresh()

        async def _on_cancel():
            self.ui.request_render()

        modal = MultiSelectModal(self.display, self.ui, title, all_names, preselected, _on_complete, _on_cancel)
        modal.is_dismissed = False
        self.ui.active_overlay = modal
        self.ui.request_render()

    async def _mount_filtered_remotes(self, title: str, field_key: str, target_val: str, db_setter, parent_app_id: str, refresh_parent):
        """Show IR remotes matching a Room or Wi-Fi SSID for direct use, plus [ Assign Remotes ] bulk tagging."""
        from src.ui.components import ListMenuApp
        devices = self.db.get_ir_devices()
        matched = [
            d for d in devices
            if any(p.strip().lower() == target_val.lower() for p in str(d.get(field_key) or '').split(','))
        ]
        items = []
        for dev in matched:
            items.append({
                "name": dev['name'],
                "raw": dev,
                "action": lambda d=dev: asyncio.create_task(self._mount_commands(d))
            })
        if not items:
            items.append({"name": "(No Remotes)", "raw": None, "action": lambda: None})

        async def _after_assign():
            await refresh_parent()
            await self._mount_filtered_remotes(title, field_key, target_val, db_setter, parent_app_id, refresh_parent)

        static_items = [{
            "name": "[ Assign Remotes ]",
            "raw": None,
            "action": lambda: asyncio.create_task(
                self._open_bulk_assign(title, field_key, target_val, db_setter, _after_assign)
            )
        }]
        app = ListMenuApp(self.display, self.ui, title, items, static_items=static_items, parent_app_id=parent_app_id)
        await self.ui.switch_app('ir_filtered_remotes', fallback_app=app)

    async def _mount_rooms_bulk(self):
        """Room manager: Add/Edit/Delete rooms, or select a room to access its IR remotes directly."""
        from src.ui.components import CrudListApp
        rooms = self.db.get_ir_rooms()
        devices = self.db.get_ir_devices()
        items = []
        for r in rooms:
            cnt = sum(
                1 for d in devices
                if any(p.strip().lower() == r.lower() for p in str(d.get('room') or '').split(','))
            )
            items.append({
                "name": r,
                "suffix": f"({cnt})",
                "raw": r,
                "action": lambda rn=r: asyncio.create_task(
                    self._mount_filtered_remotes(f"Room: {rn}", 'room', rn, self.db.set_ir_room_devices, 'ir_rooms_bulk', self._mount_rooms_bulk)
                )
            })
        if not items:
            items.append({"name": "(No Rooms)", "raw": None, "action": lambda: None})

        crud_config = {
            'fields': ['Name'],
            'on_add': lambda res: self.db.add_ir_room(res['Name']),
            'on_edit': lambda old_r, res: self.db.rename_ir_room(old_r, res['Name']),
            'on_delete': lambda old_r: self.db.delete_ir_room(old_r),
            'on_refresh': self._mount_rooms_bulk
        }
        active_apps = getattr(self.ui, 'active_apps', {})
        if 'ir_rooms_bulk' in active_apps:
            app = active_apps['ir_rooms_bulk']
            app.refresh_dynamic_items(items)
            await self.ui.switch_app('ir_rooms_bulk')
        else:
            app = CrudListApp(self.display, self.ui, "IR Rooms", items, crud_config, parent_app_id='ir_remotes')
            await self.ui.switch_app('ir_rooms_bulk', fallback_app=app)

    async def _mount_wifi_bulk(self):
        """Saved Wi-Fi list: select any saved SSID to access its pinned IR remotes directly."""
        from src.ui.components import ListMenuApp
        ssids = await self._get_saved_wifi_ssids()
        devices = self.db.get_ir_devices()
        items = []
        for s in ssids:
            cnt = sum(
                1 for d in devices
                if any(p.strip().lower() == s.lower() for p in str(d.get('wifi_ssid') or '').split(','))
            )
            is_cur = bool(self.connected_wifi_ssid and s.lower() == self.connected_wifi_ssid.lower())
            items.append({
                "name": f"★ {s}" if is_cur else s,
                "suffix": f"({cnt})",
                "raw": s,
                "action": lambda ssid=s: asyncio.create_task(
                    self._mount_filtered_remotes(f"Wi-Fi: {ssid}", 'wifi_ssid', ssid, self.db.set_ir_wifi_devices, 'ir_wifi_bulk', self._mount_wifi_bulk)
                )
            })
        if not items:
            items.append({"name": "(No Saved Wi-Fi)", "raw": None, "action": lambda: None})

        active_apps = getattr(self.ui, 'active_apps', {})
        if 'ir_wifi_bulk' in active_apps:
            app = active_apps['ir_wifi_bulk']
            app.update_items(items, preserve_cursor=True)
            await self.ui.switch_app('ir_wifi_bulk')
        else:
            app = ListMenuApp(self.display, self.ui, "IR Wi-Fi Pins", items, parent_app_id='ir_remotes')
            await self.ui.switch_app('ir_wifi_bulk', fallback_app=app)

    def _launch_tester(self):
        """Spawns the raw Oscilloscope UI."""
        from src.apps.ir_test_app import IRTestApp
        app = getattr(self.ui, 'ir_tester', None)
        if not app:
            app = IRTestApp(self.display, self.ui, self.ir)
            self.ui.ir_tester = app
            
        asyncio.create_task(self.ui.switch_app('ir_tester', fallback_app=app))

    # --- 2. COMMAND HUB (3x3 Instant-Blast Grid + C: Manage/Learn) ---

    async def _mount_commands(self, device):
        active_apps = getattr(self.ui, 'active_apps', {})
        if 'ir_commands' in active_apps and isinstance(active_apps['ir_commands'], IRCommandGridApp):
            app = active_apps['ir_commands']
            app.set_device(device)
            await self.ui.switch_app('ir_commands')
        else:
            app = IRCommandGridApp(self.display, self.ui, self.db, self.ir, self, device)
            await self.ui.switch_app('ir_commands', fallback_app=app)

    async def _mount_command_manager(self, device):
        cmds = self.db.get_ir_commands(device['id'])

        items = []
        for c in cmds:
            slot = c.get('slot_index', 0) or 0
            pg = (slot // 9) + 1
            kp = (slot % 9) + 1
            slot_tag = f"P{pg}:#{kp}"
            suffix = slot_tag if c['payload'] else f"{slot_tag} ?"
            items.append({
                "name": c['name'],
                "suffix": suffix,
                "raw": c,
                "action": lambda cmd=c: asyncio.create_task(self._fire_payload(cmd))
            })

        if not items:
            items.append({"name": "(No Keys)", "raw": None, "action": lambda: None})

        crud_config = {
            'fields': ['Name'],
            'on_add': lambda res: self.db.add_ir_command(device['id'], res['Name']),
            'on_edit': lambda cmd, res: self.db.update_ir_command(cmd['id'], res['Name']),
            'on_delete': lambda cmd: self.db.delete_ir_command(cmd['id']),
            'on_refresh': lambda: self._mount_command_manager(device),
            'custom_modes': [
                {'mode': 'LEARN', 'label': 'Learn Mode', 'prefix': '[L] ', 'on_select': lambda cmd: self._do_learn_capture(cmd, device)}
            ]
        }

        safe_sorts = {
            "A-Z": (lambda x: x.get('name', '').lower(), False),
            "Z-A": (lambda x: x.get('name', '').lower(), True)
        }

        active_apps = getattr(self.ui, 'active_apps', {})
        if 'ir_commands_manage' in active_apps:
            app = active_apps['ir_commands_manage']
            if app.title != device['name']:
                app.title = device['name']
                app.cursor_index = 0
                app.top_index = 0
            app.crud_config = crud_config
            app.refresh_dynamic_items(items)
            await self.ui.switch_app('ir_commands_manage')
        else:
            app = CrudListApp(self.display, self.ui, device['name'], items, crud_config, sort_methods=safe_sorts, default_sort_key="A-Z", parent_app_id='ir_commands')
            await self.ui.switch_app('ir_commands_manage', fallback_app=app)

    async def _fire_payload(self, cmd):
        if not cmd['payload']:
            return
            
        app = self.ui.current_app
        if hasattr(app, 'show_blocking_toast'):
            app.show_blocking_toast("Transmitting...")
            
        try:
            success = await self.ir.send_raw(cmd['payload'])
            if hasattr(app, 'show_info_toast'):
                app.show_info_toast("Sent!" if success else "Failed!")
        except Exception as e:
            if hasattr(app, 'show_info_toast'):
                app.show_info_toast("Error")


    # --- 3. HARDWARE RECEIVER ---
    
    async def _do_learn_capture(self, cmd, device, return_to_grid: bool = False):
        app = self.ui.current_app
        cancel_event = asyncio.Event()
        
        # We spawn a ConfirmModal configured for single-key Cancel ('D')
        async def on_cancel():
            cancel_event.set()
            
        modal = ConfirmModal(
            self.display, self.ui, f"Learn: {cmd['name']}",
            ["Point remote at Pi", "Press key (1/2)..."],
            None, on_cancel, footer="[D] Cancel Capture"
        )
        self.ui.active_overlay = modal
        self.ui.request_render()
        
        def update_modal(line1: str, line2: str, is_error: bool = False):
            modal.title = f"Learn: {cmd['name']}"
            modal.prompt = [line1, line2]
            modal.footer = "[D] Cancel Capture"
            self.ui.request_render()
        
        captures = []
        max_attempts = 8
        target_matches = 2
        
        try:
            for attempt in range(1, max_attempts + 1):
                if cancel_event.is_set():
                    break
                    
                if attempt == 1:
                    update_modal("Point remote at Pi", "Press key (1/2)...")
                elif attempt == 2:
                    update_modal("Signal seen!", "Press again (2/2)...")
                else:
                    update_modal("Mismatch! Need 3", f"Press key ({attempt}/{max_attempts})", is_error=(attempt==3))
                    if attempt == 3:
                        await asyncio.sleep(0.5) # Give them time to read the error on the first mismatch

                if attempt > 1:
                    # Comment (invariant): Brief post-capture settle prevents a held button or trailing repeat frame from immediately feeding into the next attempt.
                    await asyncio.sleep(0.35)

                payload = await self.ir.receive_raw(timeout=7, cancel_event=cancel_event)
                
                if payload == "CANCELLED":
                    break
                    
                if not payload:
                    if hasattr(app, 'show_info_toast'):
                        app.show_info_toast("Timeout.")
                    break
                    
                captures.append(payload)
                
                # Evaluate Capture State
                if len(captures) == 2:
                    if self.ir._fuzzy_match_signals(captures[0], captures[1]):
                        self.db.update_ir_command(cmd['id'], payload=captures[1])
                        if hasattr(app, 'show_info_toast'):
                            app.show_info_toast("Verified & Saved!")
                        break
                    else:
                        target_matches = 3
                        
                elif len(captures) >= 3:
                    # Find the largest cluster of matching signals
                    best_match_count = 0
                    best_payload = None
                    
                    for base_sig in captures:
                        match_count = sum(1 for c in captures if self.ir._fuzzy_match_signals(base_sig, c))
                        if match_count > best_match_count:
                            best_match_count = match_count
                            best_payload = base_sig
                            
                    if best_match_count >= target_matches:
                        self.db.update_ir_command(cmd['id'], payload=best_payload)
                        if hasattr(app, 'show_info_toast'):
                            app.show_info_toast("Verified & Saved!")
                        break
                        
                if attempt == max_attempts:
                    if hasattr(app, 'show_info_toast'):
                        app.show_info_toast("Too much noise. Fail.")
                        
        except Exception as e:
            if hasattr(app, 'show_info_toast'):
                app.show_info_toast("Hardware Error")
                
        finally:
            if hasattr(app, 'layout'):
                app.layout.modal = None
                app.layout.render()
            self.ui.active_overlay = None

        if return_to_grid:
            await self._mount_commands(device)
        else:
            await self._mount_command_manager(device)


class IRCommandGridApp(BaseApp):
    """3x3 9-slot IR keypad grid: 1-9 instant blast, A/B page switch, * move/swap, C manage/learn, D back."""
    def __init__(self, display, ui_manager, db, ir_hardware, controller, device):
        super().__init__(display)
        self.ui = ui_manager
        self.db = db
        self.ir = ir_hardware
        self.controller = controller
        self.device = device
        self.cmds = []
        self.slot_map = {}
        self.page = 0
        self.active_slot = None
        self.status_tag = ""
        self.swap_mode = False
        self.swap_cmd = None
        self._tx_lock = asyncio.Lock()
        self._status_clear_task = None
        self.layout.hide_header = True
        self.layout.footer_text = ""
        self._reload_commands()

    def set_device(self, device):
        if self.device.get('id') != device.get('id'):
            self.page = 0
        self.device = device
        self.active_slot = None
        self.status_tag = ""
        self.swap_mode = False
        self.swap_cmd = None
        self._reload_commands()

    def _reload_commands(self):
        self.cmds = self.db.get_ir_commands(self.device['id'])
        self.slot_map = {c['slot_index']: c for c in self.cmds if c.get('slot_index') is not None}
        total_pages = self._total_pages()
        if self.page >= total_pages:
            self.page = max(0, total_pages - 1)

    def _total_pages(self) -> int:
        max_slot = max(self.slot_map.keys(), default=0)
        used_pages = max(1, (max_slot // 9) + 1)
        # Comment (decision): Always expose at least 2 keypad pages so A/B switches between layouts even with <=9 keys, plus 1 blank overflow page during 0-key Move/Swap.
        pages = max(2, used_pages)
        if self.swap_mode and used_pages >= pages:
            pages = used_pages + 1
        return pages

    async def on_start(self):
        self._reload_commands()
        self.ui.request_render()

    async def on_resume(self, previous_app_id: str = None):
        self._reload_commands()
        self.ui.request_render()

    async def on_stop(self):
        if self._status_clear_task and not self._status_clear_task.done():
            self._status_clear_task.cancel()
        self.active_slot = None
        self.status_tag = ""
        self.swap_mode = False
        self.swap_cmd = None

    async def update(self):
        pass

    async def _set_transient_status(self, tag: str, hold_sec: float = 0.65):
        if self._status_clear_task and not self._status_clear_task.done():
            self._status_clear_task.cancel()
        self.status_tag = tag
        self.ui.request_render()

        async def _clear():
            try:
                await asyncio.sleep(hold_sec)
                self.status_tag = ""
                self.ui.request_render()
            except asyncio.CancelledError:
                pass

        self._status_clear_task = asyncio.create_task(_clear())

    def show_info_toast(self, msg: str):
        """Maps shared controller toast messages to compact top-right grid header tags."""
        low = (msg or "").lower()
        if "saved" in low:
            tag = "SAVED!"
        elif "timeout" in low:
            tag = "TIMEO"
        elif "noise" in low:
            tag = "NOISE"
        elif "error" in low or "fail" in low:
            tag = "ERR"
        else:
            tag = (msg or "")[:7]
        asyncio.create_task(self._set_transient_status(tag, 0.9))

    async def _blast_slot(self, slot_idx: int):
        # Comment (invariant): Guard hardware LIRC TX/RX with _tx_lock so rapid 1-9 taps never interleave raw IR bursts or overlap learn capture.
        if self._tx_lock.locked():
            return
        abs_slot = self.page * 9 + slot_idx
        cmd = self.slot_map.get(abs_slot)
        if cmd is None:
            return
        if not cmd.get('payload'):
            async with self._tx_lock:
                self.active_slot = slot_idx
                self.ui.request_render()
                try:
                    await self.controller._do_learn_capture(cmd, self.device, return_to_grid=True)
                finally:
                    self.active_slot = None
                    self._reload_commands()
                    self.ui.request_render()
            return

        async with self._tx_lock:
            self.active_slot = slot_idx
            self.status_tag = "TX!"
            self.ui.request_render()
            try:
                ok = await self.ir.send_raw(cmd['payload'])
                await self._set_transient_status("OK" if ok else "ERR", 0.55)
            except Exception:
                await self._set_transient_status("ERR", 0.65)
            finally:
                self.active_slot = None
                self.ui.request_render()

    async def _handle_swap_key(self, slot_idx: int):
        abs_slot = self.page * 9 + slot_idx
        if self.swap_cmd is None:
            picked = self.slot_map.get(abs_slot)
            if picked is None:
                await self._set_transient_status("EMPTY", 0.45)
                return
            self.swap_cmd = picked
            self.ui.request_render()
            return

        src_cmd = self.swap_cmd
        self.swap_mode = False
        self.swap_cmd = None
        if src_cmd.get('slot_index') == abs_slot:
            self._reload_commands()
            await self._set_transient_status("SAME", 0.45)
            return

        swapped = self.db.assign_ir_command_slot(self.device['id'], src_cmd['id'], abs_slot)
        self._reload_commands()
        self.page = min(abs_slot // 9, self._total_pages() - 1)
        await self._set_transient_status("SWAP!" if swapped else "MOVED!", 0.7)

    async def handle_key(self, action: str, key: str):
        if action != 'CLICK':
            return
        if key == 'D':
            if self.swap_mode:
                self.swap_mode = False
                self.swap_cmd = None
                self._reload_commands()
                self.ui.request_render()
                return
            await self.ui.switch_app('ir_remotes')
            return
        # Comment (constraint): '*' is reserved OS-wide for the lock screen; use unused '0' for grid Move/Swap mode.
        if key == '0':
            if self.swap_mode:
                self.swap_mode = False
                self.swap_cmd = None
                self._reload_commands()
            else:
                self.swap_mode = True
                self.swap_cmd = None
                self.status_tag = ""
            self.ui.request_render()
            return
        if key == 'C':
            self.swap_mode = False
            self.swap_cmd = None
            await self.controller._mount_command_manager(self.device)
            return
        if key == 'A':
            total = self._total_pages()
            if total > 1:
                self.page = (self.page - 1) % total
                self.ui.request_render()
            return
        if key == 'B':
            total = self._total_pages()
            if total > 1:
                self.page = (self.page + 1) % total
                self.ui.request_render()
            return
        if key in ('1', '2', '3', '4', '5', '6', '7', '8', '9'):
            slot_idx = int(key) - 1
            if self.swap_mode:
                await self._handle_swap_key(slot_idx)
            else:
                asyncio.create_task(self._blast_slot(slot_idx))

    def _fit_text(self, text: str, max_px: int) -> str:
        font = getattr(self.display, 'font_small', None)
        if not text:
            return ""
        if font is None or not hasattr(font, 'getlength'):
            return text[:max(1, max_px // 6)]
        if font.getlength(text) <= max_px:
            return text
        out = text
        while len(out) > 1 and font.getlength(out) > max_px:
            out = out[:-1]
        return out

    def _text_w(self, text: str) -> int:
        if not text:
            return 0
        w_cache = getattr(self.display, '_text_w_cache', None)
        if w_cache is None:
            w_cache = {}
            self.display._text_w_cache = w_cache
        cached = w_cache.get(text)
        if cached is not None:
            return cached
        font = getattr(self.display, 'font_small', None)
        val = int(round(font.getlength(text))) if (font is not None and hasattr(font, 'getlength')) else len(text) * 6
        if len(w_cache) > 256:
            w_cache.clear()
        w_cache[text] = val
        return val

    def _draw_state(self):
        super()._draw_state()
        draw = self.display.draw

        # 1. Top Inverted Header (y=0..11): Device/Mode left, Status or Page right
        draw.rectangle((0, 0, 127, 11), fill=1)
        total_pages = self._total_pages()
        right_str = self.status_tag if self.status_tag else f"{self.page + 1}/{total_pages}"
        right_w = self._text_w(right_str)
        right_x = max(64, 126 - right_w)
        if self.swap_mode:
            if self.swap_cmd is None:
                left_raw = "SWAP:PICK"
            else:
                left_raw = f"TO:{self.swap_cmd.get('name', '')}"
        else:
            left_raw = self.device.get('name', 'IR')
        title_str = self._fit_text(left_raw, right_x - 6)
        self.draw_inverted_text(2, 0, title_str)
        self.draw_inverted_text(right_x, 0, right_str)

        # 2. 3x3 9-Slot Keypad Grid (x: 0..42, 43..85, 86..127 | y: 13..29, 30..46, 47..63)
        col_bounds = ((0, 42), (43, 85), (86, 127))
        row_bounds = ((13, 29), (30, 46), (47, 63))
        base_idx = self.page * 9

        for slot in range(9):
            r = slot // 3
            c = slot % 3
            x0, x1 = col_bounds[c]
            y0, y1 = row_bounds[r]
            abs_slot = base_idx + slot
            cmd = self.slot_map.get(abs_slot)
            is_selected = (self.swap_cmd is not None and cmd is not None and cmd['id'] == self.swap_cmd['id'])
            is_active = (self.active_slot == slot) or is_selected

            draw.rectangle((x0, y0, x1, y1), outline=1, fill=1 if is_active else 0)
            cell_w = (x1 - x0) - 3
            if cmd is not None:
                raw_name = cmd.get('name', '') or f"Key{slot + 1}"
                if not cmd.get('payload'):
                    raw_name = f"?{raw_name}"
                label = self._fit_text(raw_name, cell_w)
                lw = self._text_w(label)
                tx = x0 + max(2, ((x1 - x0 + 1) - lw) // 2)
                ty = y0 + 2
                if is_active:
                    self.draw_inverted_text(tx, ty, label)
                else:
                    self.display.draw_text(tx, ty, label)
            else:
                slot_lbl = str(slot + 1)
                lw = self._text_w(slot_lbl)
                tx = x0 + ((x1 - x0 + 1) - lw) // 2
                ty = y0 + 2
                if is_active:
                    self.draw_inverted_text(tx, ty, slot_lbl)
                else:
                    self.display.draw_text(tx, ty, slot_lbl)
