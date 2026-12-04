# /vipxpert_minimal_os/src/apps/dashboard.py
import os
import socket
import asyncio
from src.ui.base_app import BaseApp

class DashboardApp(BaseApp):
    """
    Default Home Screen application. Fetches and displays core hardware 
    metrics (CPU temperature, network IP) utilizing the declarative LayoutEngine.
    """
    LIVE_REFRESH_INTERVAL = 5.0

    def __init__(self, display, ui_manager):
        super().__init__(display)
        self.ui = ui_manager
        self.cpu_temp = "0.0°C"
        self.ram_usage = "N/A"
        self.ip4_address = "Loading..."
        self.ip6_address = None
        self.zt_ip_address = None

    async def on_start(self):
        self.scroll_offset = 0
        if hasattr(self, 'layout_engine'):
            self.layout_engine.selected_index = 0
        self._refresh_network()
        await self.update()

    async def on_live_refresh(self):
        """Universal DRY screen-awake network refresh driven by UIManager (immediate on wake, zero work while asleep)."""
        prev = (self.ip4_address, self.ip6_address, getattr(self, 'zt_ip_address', None))
        self._refresh_network()
        if (self.ip4_address, self.ip6_address, getattr(self, 'zt_ip_address', None)) != prev:
            self.ui.request_render()

    async def on_stop(self):
        self._hold_scroll_dir = 0
        self._key_down_dir = 0

    async def handle_key(self, action: str, key: str):
        # Filter for universal continuous actions only
        if action in ['DOWN', 'REPEAT']:
            if key == '2':
                await self.ui.adjust_pi_volume(1)
                return
            elif key == '8':
                await self.ui.adjust_pi_volume(-1)
                return
            elif key in ('A', 'B'):
                import time as _tm
                cached_fb = getattr(self, '_cached_full_body', None)
                cap = self.layout.get_body_capacity() if hasattr(self, 'layout') else 4
                max_sc = max(0, len(cached_fb) - cap) if cached_fb is not None else 99
                self._hold_scroll_key = key
                self._hold_scroll_last_t = _tm.monotonic()
                now_k = _tm.monotonic()
                new_dir = 1 if key == 'B' else -1
                self._hold_scroll_key = key
                self._hold_scroll_last_t = now_k
                if action == 'DOWN':
                    self._hold_scroll_dir = 0
                    self._key_down_dir = new_dir
                    self._key_down_t0 = now_k
                    if key == 'B':
                        self.scroll_offset = min(max_sc, getattr(self, 'scroll_offset', 0) + 1)
                    else:
                        self.scroll_offset = max(0, getattr(self, 'scroll_offset', 0) - 1)
                else:
                    # Comment (decision): Engage continuous deterministic 3px/frame scroll on REPEAT instead of discrete +12px target impulses so held A/B glides smoothly without lurch-and-brake sawtooth steps (bug_dash_hold_scroll).
                    self._key_down_dir = 0
                    self._hold_scroll_dir = new_dir
                    self.display.has_active_marquee = True
                self.ui.request_render()
                return
            elif key == '9':
                await self.ui.bt_daemon.adjust_bt_volume(4)
                return
            elif key == '7':
                await self.ui.bt_daemon.adjust_bt_volume(-4)
                return

        if action == 'UP' and key in ('A', 'B'):
            was_holding = (getattr(self, '_hold_scroll_dir', 0) != 0)
            self._hold_scroll_dir = 0
            self._key_down_dir = 0
            if was_holding:
                cached_fb = getattr(self, '_cached_full_body', None)
                cap = self.layout.get_body_capacity() if hasattr(self, 'layout') else 4
                max_sc = max(0, len(cached_fb) - cap) if cached_fb is not None else 99
                font_h = getattr(getattr(self, 'layout', None), 'font_h', 12)
                cur_px = float(getattr(self, '_anim_scroll_px', getattr(self, 'scroll_offset', 0) * font_h))
                self.scroll_offset = max(0, min(max_sc, int(round(cur_px / float(font_h)))))
                self.ui.request_render()
            return

        if action != 'CLICK':
            return
            
        if key == '1':
            await self.ui.media_arbiter.restart_dac()
            return
        elif key == '5':
            state = self.ui.media_arbiter.get_now_playing()
            current_status = state.get('status', 'stopped')
            if hasattr(current_status, 'value'): current_status = current_status.value
            
            cmd = 'Pause' if current_status == 'playing' else 'Play'
            await self.ui.media_arbiter.send_action(cmd)
            return
        elif key == '6':
            await self.ui.media_arbiter.send_action('Next')
            return
        elif key == '4':
            await self.ui.media_arbiter.send_action('Previous')
            return
            
        if key == 'C':
            await self.ui.switch_app('app_selector')

    def _refresh_network(self):
        """Native IPv4/IPv6/ZeroTier fetch without spawning kernel subprocesses (0 kernel forks)."""
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(("10.255.255.255", 1))
                self.ip4_address = s.getsockname()[0]
        except Exception:
            self.ip4_address = "Offline"

        # ZeroTier IPv4 via native SIOCGIFCONF ioctl (0 kernel forks, <1ms)
        self.zt_ip_address = None
        try:
            import fcntl
            import struct
            import array
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                buf = array.array('B', b'\0' * 4096)
                out_bytes = struct.unpack('iL', fcntl.ioctl(
                    s.fileno(),
                    0x8912,  # SIOCGIFCONF
                    struct.pack('iL', 4096, buf.buffer_info()[0])
                ))[0]
                raw = buf.tobytes()
                for i in range(0, out_bytes, 40):
                    ifname = raw[i:i+16].split(b'\0', 1)[0].decode('utf-8', errors='ignore')
                    if ifname.startswith('zt'):
                        self.zt_ip_address = socket.inet_ntoa(raw[i+20:i+24])
                        break
        except Exception:
            self.zt_ip_address = None

        try:
            self.ip6_address = None
            if os.path.exists("/proc/net/if_inet6"):
                with open("/proc/net/if_inet6", "r") as f:
                    for line in f:
                        parts = line.strip().split()
                        if len(parts) >= 6 and parts[5] != "lo":
                            raw_ipv6 = parts[0]
                            self.ip6_address = ":".join([raw_ipv6[i:i+4] for i in range(0, 32, 4)])
                            break
        except Exception:
            self.ip6_address = None

    def _refresh_metrics(self):
        """Parses local system endpoints natively without spawning kernel subprocesses."""
        # 1. CPU Temp & RAM Usage: Pure file reads (Execute in < 1ms, 0 kernel forks)
        try:
            if os.path.exists("/sys/class/thermal/thermal_zone0/temp"):
                with open("/sys/class/thermal/thermal_zone0/temp", "r") as f:
                    raw_temp = int(f.read().strip())
                    self.cpu_temp = f"{raw_temp / 1000.0:.1f}°C"
            else:
                self.cpu_temp = "N/A"
        except Exception:
            self.cpu_temp = "Err"

        try:
            if os.path.exists("/proc/meminfo"):
                mem_total = 0
                mem_avail = 0
                with open("/proc/meminfo", "r") as mf:
                    for line in mf:
                        if line.startswith("MemTotal:"):
                            mem_total = int(line.split()[1])
                        elif line.startswith("MemAvailable:"):
                            mem_avail = int(line.split()[1])
                        if mem_total and mem_avail:
                            break
                if mem_total > 0:
                    used_mb = (mem_total - mem_avail) // 1024
                    pct_ram = int(((mem_total - mem_avail) / mem_total) * 100)
                    self.ram_usage = f"{used_mb}M ({pct_ram}%)"
        except Exception:
            self.ram_usage = "N/A"

    async def update(self):
        """Invoked by the UI Manager telemetry loop every 1 second."""
        if not hasattr(self, '_metric_task_running') or not self._metric_task_running:
            self._metric_task_running = True
            prev_metrics = (self.cpu_temp, self.ram_usage)

            async def background_fetch():
                try:
                    await asyncio.to_thread(self._refresh_metrics)
                    if (self.cpu_temp, self.ram_usage) != prev_metrics:
                        self.ui.request_render()
                except Exception:
                    pass
                finally:
                    self._metric_task_running = False
            asyncio.create_task(background_fetch())

        if getattr(self, 'ip4_address', None) is None:
            self.ip4_address = "Loading..."
            self.cpu_temp = "--.-°C"
            self.ui.request_render()
        if getattr(self.ui, 'pi_volume_str', None) is None and not getattr(self, '_vol_init_sent', False):
            self._vol_init_sent = True
            asyncio.create_task(self.ui.adjust_pi_volume(0))
        media = self.ui.media_arbiter.get_now_playing() if getattr(self.ui, 'media_arbiter', None) else {}
        if str(media.get('status', 'stopped')) == 'playing':
            self.ui.request_render()

    def _build_layout(self):
        """Compiles dashboard rows and time-driven marquee slices on every compositor frame."""
        import time as _tm
        import src.ui.components as _uic
        now_t = _tm.monotonic()
        if getattr(self, 'ip4_address', None) is None:
            self.ip4_address = "Loading..."
            self.cpu_temp = "--.-°C"
        media = self.ui.media_arbiter.get_now_playing()
        if not hasattr(self, 'scroll_offset'):
            self.scroll_offset = 0

        self.layout.header_text = "VipXpert OS"
        self.layout.header_right_cb = self.ui.draw_top_right_battery

        if now_t - getattr(self, "_dash_cfg_ts", 0.0) > 1.0:
            self._dash_cfg_ts = now_t
            self._dash_active_dac = self.ui.db.get_setting("active_dac", "usb")
            self._dash_smooth_on = (self.ui.db.get_setting("ui_smooth_scroll", "1") != "0")

        # Fetch volume silently once on boot if not yet populated
        if getattr(self.ui, 'pi_volume_str', None) is None and not getattr(self, '_vol_init_sent', False):
            self._vol_init_sent = True
            asyncio.create_task(self.ui.adjust_pi_volume(0))

        # Helper to safely unpack dbus_next.signature.Variant objects
        raw_title = media.get('title', 'No Media')
        title_str = str(raw_title.value if hasattr(raw_title, 'value') else raw_title)

        raw_artist = media.get('artist', '')
        artist_val = raw_artist.value if hasattr(raw_artist, 'value') else raw_artist
        artist_str = ", ".join(str(a) for a in artist_val) if isinstance(artist_val, list) else str(artist_val)

        raw_status = media.get('status', 'stopped')
        status_str = str(raw_status.value if hasattr(raw_status, 'value') else raw_status)

        bt_vol_raw = self.ui.bt_daemon.media_state.get('bt_volume')
        pi_str = getattr(self.ui, 'pi_volume_str', 'N/A')
        raw_codec = self.ui.bt_daemon.media_state.get('codec', 'N/A')
        codec_str = str(raw_codec.value if hasattr(raw_codec, 'value') else raw_codec)
        i2s_active = self.ui._is_i2s_effectively_active()
        i2s_killed = getattr(self.ui, 'i2s_manually_killed', False)
        active_dac_cfg = getattr(self, "_dash_active_dac", "usb")
        active_hw_dac = getattr(self.ui, 'active_hardware_dac', None)
        mq_spd = round(float(getattr(_uic, "DEFAULT_MARQUEE_SPEED", 3.0)), 2)

        # Comment (optimization): Reuse prebuilt full_body row tuples across 51.73Hz marquee steps when telemetry and media metadata are unchanged so dual-marquee ticks avoid rebuilding all 8-10 layout rows every 19.33ms.
        body_key = (
            title_str,
            artist_str,
            status_str,
            pi_str,
            bt_vol_raw,
            self.cpu_temp,
            getattr(self, 'ram_usage', 'N/A'),
            self.ip4_address,
            getattr(self, 'ip6_address', None),
            getattr(self, 'zt_ip_address', None),
            codec_str,
            i2s_active,
            i2s_killed,
            active_dac_cfg,
            active_hw_dac,
            mq_spd,
        )
        cached_body = getattr(self, "_cached_full_body", None) if getattr(self, "_cached_body_key", None) == body_key else None
        if cached_body is not None:
            full_body = cached_body
        else:
            full_body = []
            scroll_text = _uic.scroll_text

            if title_str and title_str != 'No Media':
                icon = "►" if status_str == 'playing' else "||"

                # Row 1: Title
                display_title = scroll_text(title_str, max_chars=14)
                full_body.append((f"{icon} ", display_title, ""))

                # Row 2: Artist (Indented to group visually under the title)
                if artist_str and artist_str not in ['None', '']:
                    display_artist = scroll_text(artist_str, max_chars=14)
                    full_body.append(("  ", display_artist, ""))

            bt_str = f"{int((bt_vol_raw / 127) * 100)}%" if bt_vol_raw is not None else "N/A"

            # Comment (optimization): Fit standard 14-15 char Vol/IP strings statically inside the ~97px main column (123px - ~26px label) so idle Dashboard frames do not keep has_active_marquee=True and block VRR backoff.
            vol_combined = f"Pi:{pi_str} BT:{bt_str}"
            display_vol = scroll_text(vol_combined, max_chars=15)

            # Stage: Core Hardware Telemetry Rows (Battery % is pinned permanently at top-right of header via UIManager.draw_top_right_battery)
            full_body.append(("Vol: ", display_vol, ""))
            full_body.append(("CPU: ", f"{self.cpu_temp}", ""))
            if getattr(self, 'ram_usage', 'N/A') != 'N/A':
                full_body.append(("RAM: ", f"{self.ram_usage}", ""))

            # Display IPv4, IPv6, and ZeroTier IP in separate scrollable rows
            display_ip4 = scroll_text(self.ip4_address, max_chars=15)
            full_body.append(("IP4: ", display_ip4, ""))

            if getattr(self, 'ip6_address', None):
                display_ip6 = scroll_text(self.ip6_address, max_chars=15)
                full_body.append(("IP6: ", display_ip6, ""))

            if getattr(self, 'zt_ip_address', None):
                display_zt = scroll_text(self.zt_ip_address, max_chars=15)
                full_body.append(("ZT: ", display_zt, ""))

            if i2s_active:
                if i2s_killed:
                    dac_label = "I2S (Killed)"
                elif active_dac_cfg == "usb":
                    dac_label = "PCM5122 (Auto)"
                else:
                    dac_label = "PCM5122 I2S"
                full_body.append(("DAC: ", dac_label, ""))
            elif active_hw_dac:
                full_body.append(("DAC: ", f"{active_hw_dac[:14]}", ""))
            else:
                full_body.append(("DAC: ", "PCM5122 I2S", ""))

            full_body.append(("Codec: ", codec_str, ""))
            self._cached_body_key = body_key
            self._cached_full_body = full_body

        # --- UNIFIED VIEWPORT SLICING ---
        capacity = self.layout.get_body_capacity()
        max_scroll = max(0, len(full_body) - capacity)

        # Auto-correct bounds (e.g. if Bluetooth disconnects and the list suddenly shrinks)
        self.scroll_offset = min(self.scroll_offset, max_scroll)

        # Dynamically update the footer to indicate scrollability
        if max_scroll > 0:
            self.layout.footer_text = "[*] Lock   [A/B] v"
        else:
            self.layout.footer_text = "[*] Lock   [C] Apps"

        font_h = self.layout.font_h
        max_px = float(max_scroll * font_h)
        dt = max(0.004, min(0.08, now_t - getattr(self, "_last_scroll_t", now_t - 0.016)))
        self._last_scroll_t = now_t
        kd_dir = int(getattr(self, "_key_down_dir", 0))
        if kd_dir != 0 and (now_t - getattr(self, "_key_down_t0", now_t)) >= 0.13:
            self._key_down_dir = 0
            self._hold_scroll_dir = kd_dir
            self._hold_scroll_last_t = now_t

        hold_dir = int(getattr(self, "_hold_scroll_dir", 0))
        if hold_dir != 0 and (now_t - getattr(self, "_hold_scroll_last_t", 0.0)) > 0.18:
            hold_dir = 0
            self._hold_scroll_dir = 0
            cur_tmp = max(0.0, min(max_px, float(getattr(self, "_anim_scroll_px", self.scroll_offset * font_h))))
            self.scroll_offset = max(0, min(max_scroll, int(round(cur_tmp / float(font_h)))))

        if hasattr(self.ui, "is_smooth_ui"):
            smooth_on = self.ui.is_smooth_ui()
        else:
            is_min = self.ui.is_minimal_ui() if hasattr(self.ui, "is_minimal_ui") else False
            db_obj = getattr(self.ui, "db", None)
            smooth_on = (not is_min) and ((db_obj.get_setting("ui_smooth_scroll", "1") != "0") if db_obj else True)

        if hold_dir != 0 and smooth_on:
            # Comment (invariant): Advance by a deterministic 3px integer step per latched physical frame (~240 px/s = 20 rows/s on the 80Hz SHM-latched bus) instead of round(vel*dt) so every physical frame shifts by an exact constant 3px with zero quantization jitter.
            cur_px = float(getattr(self, "_anim_scroll_px", self.scroll_offset * font_h))
            cur_px = max(0.0, min(max_px, float(int(round(cur_px)) + hold_dir * 3)))
            self.scroll_offset = max(0, min(max_scroll, int(round(cur_px / float(font_h)))))
            self._anim_scroll_px = cur_px
            if (hold_dir > 0 and cur_px < max_px - 0.01) or (hold_dir < 0 and cur_px > 0.01):
                self.display.has_active_marquee = True
            self.layout.full_scroll_lines = full_body
            self.layout.scroll_px = cur_px
            self.layout.scrollbar = (len(full_body), capacity, cur_px / float(font_h))
        else:
            if hold_dir != 0:
                self._hold_scroll_dir = 0
                self.scroll_offset = max(0, min(max_scroll, self.scroll_offset + hold_dir))
            target_px = float(self.scroll_offset * font_h)
            cur_px, _, _ = _uic.step_smooth_list_cursor(
                self.ui,
                self.display,
                len(full_body),
                capacity,
                font_h,
                self.scroll_offset,
                self.scroll_offset,
                getattr(self, "_anim_scroll_px", target_px),
                float(self.scroll_offset),
                dt,
            )
            self._anim_scroll_px = cur_px
            if abs(cur_px - target_px) > 0.01:
                self.layout.full_scroll_lines = full_body
                self.layout.scroll_px = cur_px
                self.layout.scrollbar = (len(full_body), capacity, cur_px / float(font_h))
            else:
                self.layout.full_scroll_lines = None
                self.layout.scroll_px = None
                self.layout.body_lines = full_body[self.scroll_offset : self.scroll_offset + capacity]
                self.layout.scrollbar = (len(full_body), capacity, float(self.scroll_offset))

    def _draw_state(self):
        """Compositor hook to compile time-driven marquee slices and paint the dashboard layout to RAM."""
        import time as _tm
        now_t = getattr(self.display, "_frame_now", _tm.monotonic())
        media = self.ui.media_arbiter.get_now_playing()
        raw_title = media.get('title', 'No Media')
        title_s = str(raw_title.value if hasattr(raw_title, 'value') else raw_title)
        raw_artist = media.get('artist', '')
        artist_v = raw_artist.value if hasattr(raw_artist, 'value') else raw_artist
        artist_s = ", ".join(str(a) for a in artist_v) if isinstance(artist_v, list) else str(artist_v)
        raw_status = media.get('status', 'stopped')
        status_s = str(raw_status.value if hasattr(raw_status, 'value') else raw_status)
        raw_codec = self.ui.bt_daemon.media_state.get('codec', 'N/A')
        codec_s = str(raw_codec.value if hasattr(raw_codec, 'value') else raw_codec)

        state_key = (
            title_s,
            artist_s,
            status_s,
            getattr(self.ui, 'pi_volume_str', 'N/A'),
            self.ui.bt_daemon.media_state.get('bt_volume'),
            getattr(self, 'cpu_temp', None),
            getattr(self, 'ram_usage', 'N/A'),
            getattr(self, 'ip4_address', None),
            getattr(self, 'ip6_address', None),
            getattr(self, 'zt_ip_address', None),
            codec_s,
            getattr(self.ui, 'active_hardware_dac', None),
            getattr(self.ui, 'i2s_manually_killed', False),
            getattr(self, 'scroll_offset', 0),
            int(round(float(getattr(self, '_anim_scroll_px', 0.0)))),
            int(now_t // 2),
        )

        # Comment (invariant): Never take the static frame-cache early return while vertical smooth-scroll (_hold_scroll_dir, _key_down_dir, or _anim_scroll_px -> scroll_offset*font_h) is active; otherwise frames with step_px==0 skip _build_layout() and freeze the scroll.
        font_h = getattr(self.layout, "font_h", 12)
        target_scroll_px = float(getattr(self, 'scroll_offset', 0) * font_h)
        cur_scroll_px = float(getattr(self, '_anim_scroll_px', target_scroll_px))
        vscroll_active = (int(getattr(self, '_hold_scroll_dir', 0)) != 0) or (int(getattr(self, '_key_down_dir', 0)) != 0) or (abs(target_scroll_px - cur_scroll_px) > 0.35)

        # Comment (optimization): Reuse cached 128x64 PIL frame across stationary ticks and 1.2s marquee read-pauses instead of re-rasterizing TTF layout rows every frame.
        cached_img = getattr(self, "_cached_frame_img", None)
        cached_has_mq = bool(getattr(self, "_cached_has_marquee", False))
        marquee_advancing = False
        earliest_pause_until = 0.0
        if cached_has_mq:
            step_px = getattr(self.display, "_frame_px_step", 1)
            if step_px > 0:
                slots = getattr(self.display, "_marquee_slots", None) or {}
                if not slots:
                    marquee_advancing = True
                else:
                    for sl in slots.values():
                        pu = float(sl.get("pause_until", 0.0))
                        if now_t >= pu:
                            marquee_advancing = True
                            break
                        if earliest_pause_until == 0.0 or pu < earliest_pause_until:
                            earliest_pause_until = pu

        if (
            cached_img is not None
            and getattr(self, "_cached_state_key", None) == state_key
            and not marquee_advancing
            and not vscroll_active
        ):
            self.display.image.paste(cached_img, (0, 0))
            if cached_has_mq:
                # Comment (invariant): Display.clear() evicts _marquee_slots entries with (now - last_seen) > 0.6s; refreshing last_seen and sleeping via next_marquee_wake capped at +0.45s prevents 1.2s read-pauses from resetting to px_shift=0 forever (P-1691) without spinning at 33+ FPS.
                for sl in (getattr(self.display, "_marquee_slots", None) or {}).values():
                    sl["last_seen"] = now_t
                if earliest_pause_until > now_t:
                    self.display.next_marquee_wake = min(earliest_pause_until, now_t + 0.45)
                else:
                    self.display.has_active_marquee = True
            return

        self._build_layout()
        self.layout.render()
        self._cached_state_key = state_key
        self._cached_has_marquee = bool(getattr(self.display, "has_active_marquee", False))
        try:
            self._cached_frame_img = self.display.image.copy()
        except Exception:
            self._cached_frame_img = None
