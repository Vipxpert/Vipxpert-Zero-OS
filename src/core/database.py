# /vipxpert_minimal_os/src/core/database.py
import sqlite3
import os
import threading
from typing import Optional

class DatabaseManager:
    """
    Local SQLite storage engine. Handles persistent key-value configurations
    and provides the foundation for future application data (like IR signal sequences).
    """
    def __init__(self, db_path="vipxpert_os.db"):
        self.db_path = db_path
        self._local = threading.local()
        self._settings_cache = {}
        self._settings_loaded = False
        self._init_db()

    def _init_db(self):
        """Creates base infrastructure tables if they do not exist."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            # Generic Key-Value table for OS parameters
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
            ''')
            
            # Relational IR Hardware Tables
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS ir_devices (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT UNIQUE NOT NULL,
                    room TEXT DEFAULT '',
                    wifi_ssid TEXT DEFAULT '',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            cursor.execute("PRAGMA table_info(ir_devices)")
            dev_cols = {row[1] for row in cursor.fetchall()}
            if "room" not in dev_cols:
                cursor.execute("ALTER TABLE ir_devices ADD COLUMN room TEXT DEFAULT ''")
            if "wifi_ssid" not in dev_cols:
                cursor.execute("ALTER TABLE ir_devices ADD COLUMN wifi_ssid TEXT DEFAULT ''")
            
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS ir_commands (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    device_id INTEGER NOT NULL,
                    name TEXT NOT NULL,
                    payload TEXT,
                    slot_index INTEGER,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (device_id) REFERENCES ir_devices (id) ON DELETE CASCADE
                )
            ''')
            # Idempotent migration for existing DBs created before 3x3 keypad slot mapping
            cursor.execute("PRAGMA table_info(ir_commands)")
            ir_cols = {row[1] for row in cursor.fetchall()}
            if "slot_index" not in ir_cols:
                cursor.execute("ALTER TABLE ir_commands ADD COLUMN slot_index INTEGER")
            
            # Bluetooth Anti-Spam Blacklist
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS bt_blacklist (
                    mac TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            
            # Offline Music Sessions
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS music_sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT UNIQUE NOT NULL,
                    source_path TEXT NOT NULL,
                    track_index INTEGER DEFAULT 0,
                    position REAL DEFAULT 0.0,
                    is_shuffled BOOLEAN DEFAULT 0,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            conn.commit()

    # --- SETTINGS API ---

    def set_setting(self, key: str, value: str):
        """Upserts a configuration parameter gracefully and updates the in-memory write-through cache."""
        s_val = str(value)
        if not hasattr(self, "_settings_cache"):
            self._settings_cache = {}
        if getattr(self, "_settings_loaded", False) and self._settings_cache.get(key) == s_val:
            return
        self._settings_cache[key] = s_val
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute('''
                INSERT INTO settings (key, value)
                VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value
            ''', (key, s_val))
            conn.commit()

    def get_setting(self, key: str, default: Optional[str] = None) -> Optional[str]:
        """Retrieves a configuration value from the O(1) RAM cache, warming from SQLite once on first access."""
        if not getattr(self, "_settings_loaded", False):
            try:
                with self._get_connection() as conn:
                    cursor = conn.cursor()
                    cursor.execute("SELECT key, value FROM settings")
                    self._settings_cache = dict(cursor.fetchall())
                self._settings_loaded = True
            except Exception:
                self._settings_cache = getattr(self, "_settings_cache", {})
        return self._settings_cache.get(key, default)
        
    # --- IR DATABASE API ---

    def get_ir_devices(self) -> list:
        """Fetches all IR devices as dictionaries."""
        with self._get_connection() as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM ir_devices ORDER BY name COLLATE NOCASE")
            return [dict(row) for row in cursor.fetchall()]

    def add_ir_device(self, name: str, room: str = "", wifi_ssid: str = "") -> bool:
        """Creates a new IR device with optional room and Wi-Fi SSID tags. Returns False if name already exists."""
        try:
            with self._get_connection() as conn:
                conn.cursor().execute(
                    "INSERT INTO ir_devices (name, room, wifi_ssid) VALUES (?, ?, ?)",
                    (name.strip(), (room or "").strip(), (wifi_ssid or "").strip())
                )
                conn.commit()
            return True
        except sqlite3.IntegrityError:
            return False

    def delete_ir_device(self, device_id: int):
        """Deletes a device (cascades to automatically delete its commands)."""
        with self._get_connection() as conn:
            conn.cursor().execute("DELETE FROM ir_devices WHERE id = ?", (device_id,))
            conn.commit()

    def get_ir_commands(self, device_id: int) -> list:
        """Fetches all key slots for a specific device, ensuring every command has a deterministic slot_index."""
        with self._get_connection() as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute(
                "SELECT * FROM ir_commands WHERE device_id = ? ORDER BY COALESCE(slot_index, 999999) ASC, id ASC",
                (device_id,)
            )
            rows = [dict(row) for row in cursor.fetchall()]
            used = {r['slot_index'] for r in rows if r.get('slot_index') is not None}
            dirty = False
            next_free = 0
            for r in rows:
                if r.get('slot_index') is None:
                    while next_free in used:
                        next_free += 1
                    r['slot_index'] = next_free
                    used.add(next_free)
                    cursor.execute("UPDATE ir_commands SET slot_index = ? WHERE id = ?", (next_free, r['id']))
                    dirty = True
            if dirty:
                conn.commit()
                rows.sort(key=lambda r: (r['slot_index'], r['id']))
            return rows

    def add_ir_command(self, device_id: int, name: str, payload: Optional[str] = None):
        """Adds a new key slot to a device at the lowest unused keypad slot_index."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT slot_index FROM ir_commands WHERE device_id = ? AND slot_index IS NOT NULL", (device_id,))
            used = {row[0] for row in cursor.fetchall()}
            slot = 0
            while slot in used:
                slot += 1
            cursor.execute(
                "INSERT INTO ir_commands (device_id, name, payload, slot_index) VALUES (?, ?, ?, ?)",
                (device_id, name, payload, slot)
            )
            conn.commit()

    def assign_ir_command_slot(self, device_id: int, command_id: int, target_slot: int) -> bool:
        """Assigns command_id to target_slot; if target_slot is occupied, swaps the two commands instead of overwriting. Returns True if swapped."""
        if target_slot < 0:
            return False
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT slot_index FROM ir_commands WHERE id = ? AND device_id = ?",
                (command_id, device_id)
            )
            row = cursor.fetchone()
            if row is None:
                return False
            old_slot = row[0]
            if old_slot == target_slot:
                return False

            cursor.execute(
                "SELECT id FROM ir_commands WHERE device_id = ? AND slot_index = ? AND id != ?",
                (device_id, target_slot, command_id)
            )
            occ = cursor.fetchone()
            swapped = False
            if occ is not None:
                occ_id = occ[0]
                if old_slot is None:
                    cursor.execute("SELECT slot_index FROM ir_commands WHERE device_id = ? AND slot_index IS NOT NULL", (device_id,))
                    used = {r[0] for r in cursor.fetchall()}
                    used.add(target_slot)
                    fallback = 0
                    while fallback in used:
                        fallback += 1
                    old_slot = fallback
                # Comment (invariant): Atomic swap on collision so reassigning an occupied keypad slot never overwrites or orphans an existing IR command.
                cursor.execute("UPDATE ir_commands SET slot_index = ? WHERE id = ?", (old_slot, occ_id))
                swapped = True

            cursor.execute("UPDATE ir_commands SET slot_index = ? WHERE id = ?", (target_slot, command_id))
            conn.commit()
            return swapped

    def update_ir_command(self, command_id: int, name: Optional[str] = None, payload: Optional[str] = None):
        """Updates the name or payload of an existing key slot."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            if name is not None:
                cursor.execute("UPDATE ir_commands SET name = ? WHERE id = ?", (name, command_id))
            if payload is not None:
                cursor.execute("UPDATE ir_commands SET payload = ? WHERE id = ?", (payload, command_id))
            conn.commit()
            
    def update_ir_device(self, device_id: int, name: str, room: Optional[str] = None, wifi_ssid: Optional[str] = None):
        """Updates the name, room, and/or Wi-Fi SSID of an existing device."""
        try:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                if room is not None and wifi_ssid is not None:
                    cursor.execute(
                        "UPDATE ir_devices SET name = ?, room = ?, wifi_ssid = ? WHERE id = ?",
                        (name.strip(), room.strip(), wifi_ssid.strip(), device_id)
                    )
                else:
                    cursor.execute("UPDATE ir_devices SET name = ? WHERE id = ?", (name.strip(), device_id))
                conn.commit()
        except sqlite3.IntegrityError:
            pass

    def get_ir_rooms(self) -> list:
        """Returns sorted saved IR room categories, auto-seeding any rooms already used by ir_devices."""
        import json
        raw = self.get_setting('ir_rooms', '[]')
        try:
            rooms = [str(r).strip() for r in json.loads(raw) if str(r).strip()]
        except Exception:
            rooms = []
        seen = {r.lower(): r for r in rooms}
        for d in self.get_ir_devices():
            for part in str(d.get('room') or '').split(','):
                p = part.strip()
                if p and p.lower() not in seen:
                    seen[p.lower()] = p
                    rooms.append(p)
        return sorted(rooms, key=lambda s: s.lower())

    def add_ir_room(self, room_name: str):
        import json
        clean = (room_name or "").strip()
        if not clean:
            return
        rooms = self.get_ir_rooms()
        if not any(r.lower() == clean.lower() for r in rooms):
            rooms.append(clean)
            rooms.sort(key=lambda s: s.lower())
            self.set_setting('ir_rooms', json.dumps(rooms))

    def rename_ir_room(self, old_name: str, new_name: str):
        import json
        old_c, new_c = (old_name or "").strip(), (new_name or "").strip()
        if not old_c or not new_c:
            return
        rooms = [new_c if r.lower() == old_c.lower() else r for r in self.get_ir_rooms()]
        dedup = []
        seen = set()
        for r in rooms:
            if r.lower() not in seen:
                seen.add(r.lower())
                dedup.append(r)
        dedup.sort(key=lambda s: s.lower())
        self.set_setting('ir_rooms', json.dumps(dedup))
        with self._get_connection() as conn:
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()
            cur.execute("SELECT id, room FROM ir_devices WHERE room IS NOT NULL AND room != ''")
            for row in cur.fetchall():
                parts = [p.strip() for p in str(row['room']).split(',') if p.strip()]
                updated = [new_c if p.lower() == old_c.lower() else p for p in parts]
                if updated != parts:
                    cur.execute("UPDATE ir_devices SET room = ? WHERE id = ?", (", ".join(updated), row['id']))
            conn.commit()

    def delete_ir_room(self, room_name: str):
        import json
        clean = (room_name or "").strip()
        if not clean:
            return
        rooms = [r for r in self.get_ir_rooms() if r.lower() != clean.lower()]
        self.set_setting('ir_rooms', json.dumps(rooms))
        with self._get_connection() as conn:
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()
            cur.execute("SELECT id, room FROM ir_devices WHERE room IS NOT NULL AND room != ''")
            for row in cur.fetchall():
                parts = [p.strip() for p in str(row['room']).split(',') if p.strip()]
                updated = [p for p in parts if p.lower() != clean.lower()]
                if updated != parts:
                    cur.execute("UPDATE ir_devices SET room = ? WHERE id = ?", (", ".join(updated), row['id']))
            conn.commit()

    def _set_ir_tag_devices(self, column: str, tag_value: str, selected_device_names: list):
        """DRY bulk-assigns or removes a single comma-separated tag (room or wifi_ssid) across all ir_devices."""
        if column not in ('room', 'wifi_ssid'):
            return
        clean_tag = (tag_value or "").strip()
        if not clean_tag:
            return
        selected_set = {str(n).strip().lower() for n in (selected_device_names or []) if str(n).strip()}
        with self._get_connection() as conn:
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()
            cur.execute(f"SELECT id, name, {column} FROM ir_devices")
            for row in cur.fetchall():
                parts = [p.strip() for p in str(row[column] or '').split(',') if p.strip()]
                has_tag = any(p.lower() == clean_tag.lower() for p in parts)
                want_tag = row['name'].strip().lower() in selected_set
                if want_tag and not has_tag:
                    parts.append(clean_tag)
                    cur.execute(f"UPDATE ir_devices SET {column} = ? WHERE id = ?", (", ".join(parts), row['id']))
                elif not want_tag and has_tag:
                    parts = [p for p in parts if p.lower() != clean_tag.lower()]
                    cur.execute(f"UPDATE ir_devices SET {column} = ? WHERE id = ?", (", ".join(parts), row['id']))
            conn.commit()

    def set_ir_room_devices(self, room_name: str, selected_device_names: list):
        self.add_ir_room(room_name)
        self._set_ir_tag_devices('room', room_name, selected_device_names)

    def set_ir_wifi_devices(self, ssid: str, selected_device_names: list):
        self._set_ir_tag_devices('wifi_ssid', ssid, selected_device_names)

    def delete_ir_command(self, command_id: int):
        """Removes a specific key slot."""
        with self._get_connection() as conn:
            conn.cursor().execute("DELETE FROM ir_commands WHERE id = ?", (command_id,))
            conn.commit()

    # --- BLUETOOTH BLACKLIST API ---

    def is_device_blocked(self, mac: str) -> bool:
        """Checks if a MAC address is on the auto-reject blacklist."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT 1 FROM bt_blacklist WHERE mac = ?", (mac,))
            return cursor.fetchone() is not None

    def add_blocked_device(self, mac: str, name: str):
        """Adds a device to the blacklist (ignoring if it already exists)."""
        with self._get_connection() as conn:
            conn.cursor().execute(
                "INSERT OR IGNORE INTO bt_blacklist (mac, name) VALUES (?, ?)",
                (mac, name)
            )
            conn.commit()

    def get_blocked_devices(self) -> list:
        """Fetches all blacklisted devices for the UI."""
        with self._get_connection() as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM bt_blacklist ORDER BY created_at DESC")
            return [dict(row) for row in cursor.fetchall()]

    def remove_blocked_device(self, mac: str):
        """Unblocks a device by removing it from the blacklist."""
        with self._get_connection() as conn:
            conn.cursor().execute("DELETE FROM bt_blacklist WHERE mac = ?", (mac,))
            conn.commit()

    # --- MUSIC API ---

    def _get_connection(self):
        """Returns a thread-local SQLite connection configured with WAL mode, NORMAL sync, and foreign keys."""
        local = getattr(self, "_local", None)
        if local is None:
            local = threading.local()
            self._local = local
        conn = getattr(local, "conn", None)
        if conn is None or getattr(local, "db_path", None) != self.db_path:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
            conn = sqlite3.connect(self.db_path, timeout=10.0)
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA synchronous = NORMAL")
            conn.execute("PRAGMA temp_store = MEMORY")
            conn.execute("PRAGMA foreign_keys = ON")
            local.conn = conn
            local.db_path = self.db_path
        conn.row_factory = None
        return conn

    def get_music_sessions(self):
        with self._get_connection() as conn:
            return conn.execute("SELECT id, name, source_path, track_index, position FROM music_sessions ORDER BY updated_at DESC").fetchall()

    def get_session_by_name(self, name):
        with self._get_connection() as conn:
            return conn.execute("SELECT id, name, source_path, track_index, position FROM music_sessions WHERE name=?", (name,)).fetchone()

    def upsert_music_session(self, name, source_path, track_index=0, position=0.0):
        with self._get_connection() as conn:
            conn.execute("""
                INSERT INTO music_sessions (name, source_path, track_index, position) 
                VALUES (?, ?, ?, ?)
                ON CONFLICT(name) DO UPDATE SET 
                source_path=excluded.source_path, 
                track_index=excluded.track_index, 
                position=excluded.position,
                updated_at=CURRENT_TIMESTAMP
            """, (name, source_path, track_index, position))

    def rename_music_session(self, s_id, new_name):
        try:
            with self._get_connection() as conn:
                conn.execute(
                    "UPDATE music_sessions SET name=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                    (new_name, s_id)
                )
        except sqlite3.IntegrityError:
            pass

    def delete_music_session(self, s_id):
        with self._get_connection() as conn:
            conn.execute("DELETE FROM music_sessions WHERE id=?", (s_id,))
