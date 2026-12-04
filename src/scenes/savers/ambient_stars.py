# /vipxpert_minimal_os/src/scenes/savers/ambient_stars.py
import ctypes
import random
from src.scenes.savers import get_rust_scenes_lib
from src.ui.scene_manager import ScenePlugin


class AmbientStarsScene(ScenePlugin):
    # Interactive 3D starfield scene (Renders perspective star warp and meteor bursts)
    SCENE_ID = "ambient_stars"
    TITLE = "Star Shower"
    CATEGORY = "saver"
    ORDER = 30
    GUIDE_TEXT = "2/4/6/8:Steer  7/9:WarpSpd|5:Meteor Burst 0:Center"
    IS_INTERACTIVE = True
    IS_SAVER = True
    IS_PHYSICS = True

    def handle_key(self, action: str, key: str) -> bool:
        # Star Shower Key Handler (Steers vanishing point, adjusts warp speed, and spawns meteors)
        self.app._handle_ambient_physics_keys(self.SCENE_ID, action, key)
        return True

    def draw(self):
        # Star Shower Frame Render (Projects 3D star coordinates and animates wall-clock meteor streaks)
        self.app._ensure_ambient_physics()
        self.display.has_active_marquee = True
        dt = self.app.get_scene_dt(self.SCENE_ID, ref_fps=30.0)
        cx, cy, spd = self.app.star_cx, self.app.star_cy, self.app.star_speed * dt
        rlib = get_rust_scenes_lib()
        if rlib is not None:
            out_buf = getattr(self, "_rust_out_1bit", None)
            if out_buf is None:
                out_buf = ctypes.create_string_buffer(1024)
                self._rust_out_1bit = out_buf
                self._rust_met_arr = (ctypes.c_double * (3 * 5))()
                self._rust_n_met = ctypes.c_size_t(0)
            stars_l = self.app.stars_3d
            n_st = len(stars_l)
            need_st = max(3, n_st * 3)
            st_arr = getattr(self, "_rust_st_arr", None)
            if st_arr is None or len(st_arr) < need_st:
                st_arr = (ctypes.c_double * need_st)()
                self._rust_st_arr = st_arr
            for idx, st in enumerate(stars_l):
                st_arr[idx * 3] = st[0]
                st_arr[idx * 3 + 1] = st[1]
                st_arr[idx * 3 + 2] = st[2]
            met_l = self.app.meteors
            n_met = self._rust_n_met
            n_met.value = min(3, len(met_l))
            met_arr = self._rust_met_arr
            for idx in range(n_met.value):
                m = met_l[idx]
                for k in range(5):
                    met_arr[idx * 5 + k] = m[k]
            rlib.render_starfield_1bit(
                st_arr,
                n_st,
                float(cx),
                float(cy),
                float(spd),
                met_arr,
                ctypes.byref(n_met),
                3,
                float(0.026 * dt),
                float(dt),
                ctypes.c_uint64(random.getrandbits(64)),
                out_buf,
            )
            for idx in range(n_st):
                stars_l[idx][0] = st_arr[idx * 3]
                stars_l[idx][1] = st_arr[idx * 3 + 1]
                stars_l[idx][2] = st_arr[idx * 3 + 2]
            self.app.meteors = [
                [met_arr[idx * 5 + k] for k in range(5)]
                for idx in range(n_met.value)
            ]
            self.display.image.frombytes(out_buf.raw)
            return
        for st in self.app.stars_3d:
            st[2] -= spd
            if st[2] <= 1.5:
                st[0], st[1], st[2] = random.uniform(-60, 60), random.uniform(-32, 32), 64.0
            sx = int(cx + (st[0] / st[2]) * 42.0)
            sy = int(cy + (st[1] / st[2]) * 42.0)
            if 0 <= sx < 128 and 0 <= sy < 64:
                if st[2] < 20.0:
                    self.display.draw.rectangle((sx, sy, sx + 1, sy + 1), fill=1)
                else:
                    self.display.draw.point((sx, sy), fill=1)
        if random.random() < (0.026 * dt) and len(self.app.meteors) < 3:
            self.app.meteors.append([float(random.randint(34, 124)), float(random.randint(2, 20)), -2.4, 1.35, 16.0])
        m_alive = []
        for m in self.app.meteors:
            mx, my, vx, vy, life = m
            tail_k = 2.6 if life > 5.0 else max(0.8, life * 0.5)
            self.display.draw.line((int(mx), int(my), int(mx - vx * tail_k), int(my - vy * tail_k)), fill=1)
            m[0] += vx * dt
            m[1] += vy * dt
            m[4] -= dt
            if m[4] > 0.0 and 0 <= m[0] < 128 and 0 <= m[1] < 64:
                m_alive.append(m)
        self.app.meteors = m_alive
