# /vipxpert_minimal_os/src/scenes/savers/ambient_pond.py
import ctypes
import math
import random
from PIL import Image, ImageDraw
from src.scenes.savers import get_rust_scenes_lib
from src.ui.scene_manager import ScenePlugin


class AmbientPondScene(ScenePlugin):
    # Interactive rain pond scene (Renders falling droplets, expanding concentric ripples, and lightning storm)
    SCENE_ID = "ambient_pond"
    TITLE = "Rain Pond"
    CATEGORY = "saver"
    ORDER = 20
    GUIDE_TEXT = "1-6:Pebble 7:Leaf 8:Koi|9:Rain 0:Storm  A/B:Slot"
    IS_INTERACTIVE = True
    IS_SAVER = True
    IS_PHYSICS = True

    def handle_key(self, action: str, key: str) -> bool:
        # Rain Pond Key Handler (1-6 pebbles, 7 leaves, 8 koi, 9 rain, 0 storm)
        self.app._handle_ambient_physics_keys(self.SCENE_ID, action, key)
        return True

    def draw(self):
        # Minimalist Solid-Geometry Rain Pond (Native 1:1 128x64 crisp circles/ellipses/arcs in 100% dot-free 51.7Hz PWM)
        self.app._ensure_ambient_physics()
        self.display.has_active_marquee = True
        dt = self.app.get_scene_dt(self.SCENE_ID, ref_fps=30.0)
        if self.app.pond_storm > 0:
            self.app.pond_storm = max(0.0, self.app.pond_storm - dt)
            if int(round(self.app.pond_storm)) % 2 == 1:
                self.display.draw.rectangle((0, 0, 127, 63), fill=1)
                return

        # Comment (invariant): Never call draw_shaded_rect(0, 46, 127, 63, ...) here; in UI PWM mode (not is_fs_pwm), _flush_precompiled_pages skips Pages 6 & 7 (y=48..63) on ph0/ph1 and flushes lo_copy (solid 0) on ph2, permanently blacking out the bottom third of the pond!
        # Comment (invariant): Keep native 128x64 solid PWM gray columns strictly <= 180B (no supersampling blur, no noisy polygon outlines) so Display.show() stays 100% in dot-free 51.73Hz 3-phase PWM and never falls back to 20Hz stipple dithering.
        dt_sec = max(0.002, min(0.08, dt / 30.0))

        Y_SQUASH = 0.72
        if not hasattr(self.app, "pond_koi_solid"):
            # [x, y, heading, omega, speed, tail_ph, turn_cd, body_luma, scale, flee_t, flee_ang, commit_t]
            self.app.pond_koi_solid = [
                [44.0, 30.0, 0.25, 0.0, 13.5, 0.0, 2.8, 255, 1.00, 0.0, 0.25, 0.0],
                [84.0, 38.0, 3.35, 0.0, 11.5, 2.2, 3.8, 170, 0.88, 0.0, 3.35, 0.0],
            ]
        if not hasattr(self.app, "pond_pebbles"):
            self.app.pond_pebbles = []
        if not hasattr(self.app, "pond_danger_zones"):
            self.app.pond_danger_zones = []
        if not hasattr(self.app, "pond_pads_subpx"):
            self.app.pond_pads_subpx = [
                [22.0, 15.0, 8.2, random.uniform(0.0, 2.0 * math.pi), random.choice((-1.0, 1.0)) * random.uniform(0.004, 0.009), 2.55, 0.4, False, 0.0, 0.0],
                [96.0, 49.0, 9.0, random.uniform(0.0, 2.0 * math.pi), random.choice((-1.0, 1.0)) * random.uniform(0.004, 0.009), 2.15, 2.3, True, 0.0, 0.0],
                [64.0, 24.0, 6.6, random.uniform(0.0, 2.0 * math.pi), random.choice((-1.0, 1.0)) * random.uniform(0.004, 0.009), 2.85, 4.1, False, 0.0, 0.0],
            ]

        rlib = get_rust_scenes_lib()
        if rlib is not None:
            out_l8 = getattr(self, "_rust_out_l8", None)
            if out_l8 is None:
                out_l8 = ctypes.create_string_buffer(8192)
                self._rust_out_l8 = out_l8
                self._rust_r_arr = (ctypes.c_double * (3 * 5))()
                self._rust_pb_arr = (ctypes.c_double * (3 * 5))()
                self._rust_dg_arr = (ctypes.c_double * (4 * 4))()
                self._rust_n_r = ctypes.c_size_t(0)
                self._rust_n_pb = ctypes.c_size_t(0)
                self._rust_n_dg = ctypes.c_size_t(0)
                self._rust_w_c = ctypes.c_double(0.12)
                self._rust_wt_c = ctypes.c_double(0.12)
                self._rust_wcd_c = ctypes.c_double(0.0)
            wind_val = getattr(self.app, "pond_wind", 0.12)
            for d in self.app.pond_drops:
                if len(d) != 7 or not isinstance(d[0], (int, float)):
                    d[:] = [float(random.randint(20, 108)), -6.0, float(random.randint(18, 52)), 0.0, 9.5, wind_val, 1.0]

            koi_l = self.app.pond_koi_solid
            n_k = len(koi_l)
            k_arr = getattr(self, "_rust_k_arr", None)
            if k_arr is None or len(k_arr) < max(12, n_k * 12):
                k_arr = (ctypes.c_double * max(12, n_k * 12))()
                self._rust_k_arr = k_arr
            for idx, k in enumerate(koi_l):
                while len(k) < 12:
                    k.append(0.0)
                for j in range(12):
                    k_arr[idx * 12 + j] = float(k[j])

            raw_rips = self.app.pond_ripples
            r_arr = self._rust_r_arr
            r_cnt = 0
            start_r = max(0, len(raw_rips) - 3)
            for r_i in range(start_r, len(raw_rips)):
                rp = raw_rips[r_i]
                if rp and isinstance(rp[0], (int, float)):
                    base_r = r_cnt * 5
                    r_arr[base_r] = float(rp[0])
                    r_arr[base_r + 1] = float(rp[1])
                    r_arr[base_r + 2] = float(rp[2])
                    r_arr[base_r + 3] = float(rp[3])
                    r_arr[base_r + 4] = float(rp[4]) if len(rp) >= 5 else 1.0
                    r_cnt += 1
                    if r_cnt == 3:
                        break
            n_r = self._rust_n_r
            n_r.value = r_cnt

            pad_l = self.app.pond_pads_subpx
            n_p = len(pad_l)
            p_arr = getattr(self, "_rust_p_arr", None)
            if p_arr is None or len(p_arr) < max(10, n_p * 10):
                p_arr = (ctypes.c_double * max(10, n_p * 10))()
                self._rust_p_arr = p_arr
            for idx, lf in enumerate(pad_l):
                while len(lf) < 10:
                    lf.append(0.0)
                for j in range(10):
                    p_arr[idx * 10 + j] = float(1.0 if (j == 7 and lf[j]) else (0.0 if j == 7 else lf[j]))

            raw_pebs = self.app.pond_pebbles
            pb_arr = self._rust_pb_arr
            pb_cnt = 0
            start_pb = max(0, len(raw_pebs) - 3)
            for p_i in range(start_pb, len(raw_pebs)):
                pb = raw_pebs[p_i]
                if len(pb) == 5:
                    base_p = pb_cnt * 5
                    for j in range(5):
                        pb_arr[base_p + j] = float(pb[j])
                    pb_cnt += 1
                    if pb_cnt == 3:
                        break
            n_pb = self._rust_n_pb
            n_pb.value = pb_cnt

            raw_dngs = self.app.pond_danger_zones
            dg_arr = self._rust_dg_arr
            dg_cnt = 0
            start_dg = max(0, len(raw_dngs) - 4)
            for d_i in range(start_dg, len(raw_dngs)):
                dz = raw_dngs[d_i]
                if len(dz) >= 4:
                    base_d = dg_cnt * 4
                    for j in range(4):
                        dg_arr[base_d + j] = float(dz[j])
                    dg_cnt += 1
                    if dg_cnt == 4:
                        break
            n_dg = self._rust_n_dg
            n_dg.value = dg_cnt

            drp_l = self.app.pond_drops
            n_dr = len(drp_l)
            dr_arr = getattr(self, "_rust_dr_arr", None)
            if dr_arr is None or len(dr_arr) < max(7, n_dr * 7):
                dr_arr = (ctypes.c_double * max(7, n_dr * 7))()
                self._rust_dr_arr = dr_arr
            for idx, d in enumerate(drp_l):
                for j in range(7):
                    dr_arr[idx * 7 + j] = float(d[j])

            w_c = self._rust_w_c
            wt_c = self._rust_wt_c
            wcd_c = self._rust_wcd_c
            w_c.value = float(wind_val)
            wt_c.value = float(getattr(self.app, "pond_wind_target", 0.12))
            wcd_c.value = float(getattr(self.app, "pond_wind_cd", 0.0))
            r_spd = getattr(self.app, "pond_ripple_spd", 1.80) * 0.78 * dt

            rlib.render_rain_pond_l8(
                k_arr, n_k, 1 if getattr(self.app, "pond_show_koi", True) else 0,
                r_arr, ctypes.byref(n_r), 3, float(r_spd),
                p_arr, n_p, 1 if getattr(self.app, "pond_show_leaves", True) else 0,
                pb_arr, ctypes.byref(n_pb), 3,
                dg_arr, ctypes.byref(n_dg), 4,
                dr_arr, n_dr, 1 if getattr(self.app, "pond_show_rain", True) else 0,
                ctypes.byref(w_c), ctypes.byref(wt_c), ctypes.byref(wcd_c),
                float(dt), float(dt_sec), ctypes.c_uint64(random.getrandbits(64)),
                out_l8,
            )

            for idx in range(n_k):
                for j in range(12):
                    if j != 7:
                        koi_l[idx][j] = k_arr[idx * 12 + j]
            nr_out = n_r.value
            while len(raw_rips) > nr_out:
                raw_rips.pop()
            for idx in range(nr_out):
                base_r = idx * 5
                if idx < len(raw_rips) and isinstance(raw_rips[idx], list) and len(raw_rips[idx]) == 5:
                    rp_it = raw_rips[idx]
                    for j in range(5):
                        rp_it[j] = r_arr[base_r + j]
                elif idx < len(raw_rips):
                    raw_rips[idx] = [r_arr[base_r + j] for j in range(5)]
                else:
                    raw_rips.append([r_arr[base_r + j] for j in range(5)])
            for idx in range(n_p):
                for j in range(10):
                    if j != 7:
                        pad_l[idx][j] = p_arr[idx * 10 + j]
            npb_out = n_pb.value
            while len(raw_pebs) > npb_out:
                raw_pebs.pop()
            for idx in range(npb_out):
                base_p = idx * 5
                if idx < len(raw_pebs) and len(raw_pebs[idx]) == 5:
                    pb_it = raw_pebs[idx]
                    for j in range(5):
                        pb_it[j] = pb_arr[base_p + j]
                else:
                    raw_pebs.append([pb_arr[base_p + j] for j in range(5)])
            ndg_out = n_dg.value
            while len(raw_dngs) > ndg_out:
                raw_dngs.pop()
            for idx in range(ndg_out):
                base_d = idx * 4
                if idx < len(raw_dngs) and len(raw_dngs[idx]) == 4:
                    dz_it = raw_dngs[idx]
                    for j in range(4):
                        dz_it[j] = dg_arr[base_d + j]
                else:
                    raw_dngs.append([dg_arr[base_d + j] for j in range(4)])
            for idx in range(n_dr):
                for j in range(7):
                    drp_l[idx][j] = dr_arr[idx * 7 + j]
            self.app.pond_wind = w_c.value
            self.app.pond_wind_target = wt_c.value
            self.app.pond_wind_cd = wcd_c.value
            self.display.draw_gray_frame(0, 0, 128, 64, out_l8.raw)
            return

        pond_img = Image.new("L", (128, 64), 0)
        pdraw = ImageDraw.Draw(pond_img)

        # Normalize any legacy 3D ripple entries back to clean [cx, cy, r, max_r, energy]
        clean_ripples = []
        for rp in self.app.pond_ripples:
            if rp and isinstance(rp[0], (int, float)):
                clean_ripples.append(rp if len(rp) >= 5 else [float(rp[0]), float(rp[1]), float(rp[2]), float(rp[3]), 1.0])
        self.app.pond_ripples = clean_ripples

        if not hasattr(self.app, "pond_danger_zones"):
            # [x, y, ttl_sec, turn_bias]
            self.app.pond_danger_zones = []

        # Advance thrown pebbles ('1-6'), push lily pads slightly, and spawn localized splash danger zones
        live_pebbles = []
        for pb in self.app.pond_pebbles:
            if len(pb) != 5:
                continue
            sx0, sy0, tx, ty, u_fl = pb
            u_fl = min(1.0, u_fl + dt_sec / 0.22)
            pb[4] = u_fl
            if u_fl < 1.0:
                live_pebbles.append(pb)
            else:
                self.app.pond_ripples.append([tx, ty, 2.0, 28.0, 1.15])
                self.app.pond_danger_zones.append([tx, ty, 1.35, random.choice((-1.0, 1.0))])
                for lf_i in getattr(self.app, "pond_pads_subpx", ()):
                    while len(lf_i) < 10:
                        lf_i.append(0.0)
                    ddx_p = lf_i[0] - tx
                    ddy_p = (lf_i[1] - ty) / Y_SQUASH
                    dist_p = math.hypot(ddx_p, ddy_p)
                    if dist_p < 34.0:
                        nx_p, ny_p = (ddx_p / dist_p, ddy_p / dist_p) if dist_p > 0.5 else (1.0, 0.0)
                        imp_p = 2.4 * math.exp(-dist_p / 16.0)
                        lf_i[9] = max(-2.2, min(2.2, lf_i[9] + nx_p * imp_p))
                        lf_i[8] = max(-1.8, min(1.8, lf_i[8] + ny_p * imp_p * Y_SQUASH))
                for k in self.app.pond_koi_solid:
                    while len(k) < 12:
                        k.append(0.0)
                    ddx = k[0] - tx
                    ddy_w = (k[1] - ty) / Y_SQUASH
                    dist_k = math.hypot(ddx, ddy_w)
                    # Only scare fish within 26px of the splash; distant fish are already safe
                    if dist_k < 26.0:
                        k[9] = max(k[9], 0.95)
                        k[10] = tx
                        k[11] = ty
        self.app.pond_pebbles = live_pebbles[-3:]

        active_dangers = []
        for dz in self.app.pond_danger_zones:
            dz[2] -= dt_sec
            if dz[2] > 0.0:
                active_dangers.append(dz)
        self.app.pond_danger_zones = active_dangers[-4:]

        # 1. Clean Solid-Geometry Koi ('8' Toggle: smooth overlapping filled circles — zero polygon jaggies!)
        if getattr(self.app, "pond_show_koi", True):
            for k in self.app.pond_koi_solid:
                while len(k) < 12:
                    k.append(0.0)
                kx, ky, ang, omega, spd, tph, tcd, bluma, sc, flee_t, flee_x, flee_y = k
                # Repulsive vector field from active splash zones within 34px so fish genuinely steer clear of the splash area
                rep_x, rep_y, max_threat = 0.0, 0.0, 0.0
                for dz_x, dz_y, dz_ttl, dz_bias in self.app.pond_danger_zones:
                    ddx = kx - dz_x
                    ddy_w = (ky - dz_y) / Y_SQUASH
                    dist_d = math.hypot(ddx, ddy_w)
                    if dist_d < 34.0:
                        w = (1.0 - dist_d / 34.0) * min(1.0, dz_ttl / 0.6)
                        if w > max_threat:
                            max_threat = w
                            flee_x, flee_y = dz_x, dz_y
                        if dist_d > 0.5:
                            nx_d, ny_d = ddx / dist_d, ddy_w / dist_d
                        else:
                            nx_d, ny_d = -math.cos(ang), -math.sin(ang)
                        # Add slight perpendicular side-step bias so head-on splashes break cleanly left or right
                        rep_x += (nx_d - ny_d * 0.28 * dz_bias) * w
                        rep_y += (ny_d + nx_d * 0.28 * dz_bias) * w

                if flee_t > 0.0 or max_threat > 0.15:
                    flee_t = max(0.0, flee_t - dt_sec)
                    if math.hypot(rep_x, rep_y) > 1e-4:
                        goal_a = math.atan2(rep_y, rep_x)
                    else:
                        ddx = kx - flee_x
                        ddy_w = (ky - flee_y) / Y_SQUASH
                        goal_a = math.atan2(ddy_w, ddx) if math.hypot(ddx, ddy_w) > 0.5 else ang
                    # Near borders, slide tangentially away from splash rather than turning back into the pebble
                    if kx < 15.0 or kx > 113.0 or ky < 12.0 or ky > 52.0:
                        in_x = 1.0 if kx < 15.0 else (-1.0 if kx > 113.0 else 0.0)
                        in_y = 1.0 if ky < 12.0 else (-1.0 if ky > 52.0 else 0.0)
                        tx_w, ty_w = math.cos(goal_a), math.sin(goal_a)
                        dot_in = tx_w * in_x + ty_w * in_y
                        if dot_in < 0.0:
                            tx_w -= in_x * dot_in
                            ty_w -= in_y * dot_in
                        goal_a = math.atan2(ty_w + in_y * 0.35, tx_w + in_x * 0.35)
                    ang_err = (goal_a - ang + math.pi) % (2.0 * math.pi) - math.pi
                    omega_t = max(-5.4, min(5.4, ang_err * 6.0))
                    omega += (omega_t - omega) * min(1.0, dt_sec * 9.0)
                    # Turn-first thrust gating: pivot out of the splash before accelerating so koi never charge toward the pebble
                    align_thr = 0.22 + 0.78 * (max(0.0, math.cos(ang_err)) ** 2)
                    peak_escape = 42.0 if (flee_t > 0.25 or max_threat > 0.25) else 24.0
                    target_spd = max(11.0, peak_escape * align_thr)
                    spd += (target_spd - spd) * min(1.0, dt_sec * 6.5)
                else:
                    tcd -= dt_sec
                    if tcd <= 0.0:
                        omega_t = random.uniform(-0.55, 0.55)
                        tcd = random.uniform(2.2, 5.0)
                    else:
                        omega_t = omega * 0.96
                    if kx < 18.0 or kx > 110.0 or ky < 14.0 or ky > 50.0:
                        goal_a = math.atan2(32.0 - ky, 64.0 - kx)
                        ang_err = (goal_a - ang + math.pi) % (2.0 * math.pi) - math.pi
                        omega_t = max(-1.35, min(1.35, ang_err * 1.45))
                    omega += (omega_t - omega) * min(1.0, dt_sec * 2.4)
                    cruise = 13.0 * sc
                    spd += (cruise - spd) * min(1.0, dt_sec * 1.4)

                ang = (ang + omega * dt_sec) % (2.0 * math.pi)
                kx = max(8.0, min(120.0, kx + math.cos(ang) * spd * dt_sec))
                ky = max(8.0, min(56.0, ky + math.sin(ang) * spd * 0.78 * dt_sec))
                tph += dt_sec * (4.8 + spd * 0.22)
                k[:] = [kx, ky, ang, omega, spd, tph, tcd, bluma, sc, flee_t, flee_x, flee_y]

                # Build balanced 10-station koi spine (~18.5px body + ~4.8px tail: rounded belly, slim rear taper)
                cx_s, cy_s = kx, ky
                spine = []
                radii = (1.28, 1.92, 2.22, 2.15, 1.82, 1.45, 1.15, 0.90, 0.72, 0.58)
                steps = (0.0, 2.0, 2.1, 2.2, 2.2, 2.1, 2.0, 1.9, 1.8, 1.7)
                for idx, stp in enumerate(steps):
                    sway = math.sin(tph - idx * 0.44) * (0.025 + 0.052 * idx)
                    loc_a = ang - max(-1.8, min(1.8, omega * 0.35)) * (idx * 0.085) + sway
                    if idx > 0:
                        cx_s -= math.cos(loc_a) * stp * sc
                        cy_s -= math.sin(loc_a) * stp * sc * 0.78
                    spine.append((cx_s, cy_s, loc_a, radii[idx] * sc))

                # Swept solid dim-gray pectoral fins flanking the rounded belly (station 2)
                sx2, sy2, la2, r2 = spine[2]
                nx2, ny2 = -math.sin(la2), math.cos(la2)
                for sgn in (-1.0, 1.0):
                    fx = sx2 + nx2 * sgn * (r2 + 1.3) - math.cos(la2) * 1.4
                    fy = sy2 + (ny2 * sgn * (r2 + 1.3) - math.sin(la2) * 1.4) * 0.78
                    pdraw.ellipse((fx - 1.2, fy - 0.95, fx + 1.2, fy + 0.95), fill=85)

                # Forked 2-lobe tail behind station 9 in solid dim gray (85)
                tx_e, ty_e, la_e, _ = spine[9]
                nx_e, ny_e = -math.sin(la_e), math.cos(la_e)
                for sgn in (-1.0, 1.0):
                    lx = tx_e - math.cos(la_e) * 4.8 * sc + nx_e * sgn * 2.2 * sc
                    ly = ty_e + (-math.sin(la_e) * 4.8 * sc + ny_e * sgn * 2.2 * sc) * 0.78
                    pdraw.line((tx_e, ty_e, lx, ly), fill=85, width=1)

                # Overlapping solid foreshortened body ellipses (rounded belly tapering slimly toward tail)
                for bx, by, _, br in reversed(spine):
                    rx_b = max(0.65, br)
                    ry_b = max(0.55, br * 0.78)
                    pdraw.ellipse((bx - rx_b, by - ry_b, bx + rx_b, by + ry_b), fill=bluma)
                accent_luma = 170 if bluma == 255 else 255
                for bx, by, _, _ in spine[2:7]:
                    pdraw.point((int(round(bx)), int(round(by))), fill=accent_luma)

        # 2. Crisp Native Concentric Ripples (Solid 255 -> 170 -> 85 + Stationary Radial Dissolve)
        alive = []
        r_spd = getattr(self.app, "pond_ripple_spd", 1.80) * 0.78 * dt
        for rp in self.app.pond_ripples:
            cx, cy, r, max_r, energy = rp[0], rp[1], rp[2], rp[3], rp[4]
            life_u = r / max(1.0, max_r)
            rx = int(round(r))
            ry = max(1, int(round(r * 0.72)))
            icx, icy = int(round(cx)), int(round(cy))
            # Comment (quality): Lock dissolve arc angles to impact coordinates (never rotate with r) so fading segments expand strictly along fixed rays without jumping/teleporting on the 128x64 grid.
            rot = int(cx * 11.0 + cy * 17.0) % 360
            outer_luma = 255 if life_u < 0.20 else (170 if life_u < 0.46 else 85)
            if life_u < 0.56:
                pdraw.ellipse((icx - rx, icy - ry, icx + rx, icy + ry), outline=outer_luma)
            else:
                fade_u = min(1.0, (life_u - 0.56) / 0.44)
                arc_span = max(2, int(round(24.0 * ((1.0 - fade_u) ** 1.25))))
                for a0 in range(rot, rot + 360, 36):
                    pdraw.arc((icx - rx, icy - ry, icx + rx, icy + ry), a0, a0 + arc_span, fill=85)
            if energy >= 0.85 and 5.5 < r < max_r * 0.66:
                rx2, ry2 = int(round(r * 0.58)), max(1, int(round(r * 0.58 * 0.72)))
                if life_u < 0.44:
                    pdraw.ellipse((icx - rx2, icy - ry2, icx + rx2, icy + ry2), outline=170 if life_u < 0.28 else 85)
                else:
                    in_u = min(1.0, (life_u - 0.44) / 0.22)
                    in_span = max(2, int(round(20.0 * (1.0 - in_u))))
                    for a0 in range(rot + 18, rot + 378, 45):
                        pdraw.arc((icx - rx2, icy - ry2, icx + rx2, icy + ry2), a0, a0 + in_span, fill=85)
            rp[2] += r_spd * (1.0 - 0.22 * life_u)
            if rp[2] < max_r:
                alive.append(rp)
        self.app.pond_ripples = alive[-3:]

        # 3. Sub-Pixel Smooth Drifting Lily Pads ('7' Toggle: 3x local tile BOX AA, randomized angle, slight rotation, soft bump avoidance, and subtle outward impact push)
        if not hasattr(self.app, "pond_pads_subpx"):
            # [x, y, rad_w, rot_rad, rot_spd, vx, vy_phase, has_flower, vy_bump, vx_bump]
            self.app.pond_pads_subpx = [
                [22.0, 15.0, 8.2, random.uniform(0.0, 2.0 * math.pi), random.choice((-1.0, 1.0)) * random.uniform(0.004, 0.009), 2.55, 0.4, False, 0.0, 0.0],
                [96.0, 49.0, 9.0, random.uniform(0.0, 2.0 * math.pi), random.choice((-1.0, 1.0)) * random.uniform(0.004, 0.009), 2.15, 2.3, True, 0.0, 0.0],
                [64.0, 24.0, 6.6, random.uniform(0.0, 2.0 * math.pi), random.choice((-1.0, 1.0)) * random.uniform(0.004, 0.009), 2.85, 4.1, False, 0.0, 0.0],
            ]
        if getattr(self.app, "pond_show_leaves", True):
            pads = self.app.pond_pads_subpx
            for lf in pads:
                while len(lf) < 10:
                    lf.append(0.0)
                px_f, py_f, rad_w, rot_rad, rot_spd, vx_p, vph, has_flower, vy_b, vx_b = lf
                vph += dt_sec * 0.65
                damp = max(0.0, 1.0 - dt_sec * 1.9)
                vy_b *= damp
                vx_b *= damp
                px_f += (vx_p + vx_b) * dt_sec
                py_f += (math.cos(vph) * 0.72 + vy_b) * dt_sec
                for rp in self.app.pond_ripples:
                    ddx = px_f - rp[0]
                    ddy = (py_f - rp[1]) / Y_SQUASH
                    dist_r = math.hypot(ddx, ddy)
                    if abs(dist_r - rp[2]) < 3.0 and dist_r > 1.0:
                        px_f += (ddx / dist_r) * 0.55 * dt_sec
                        py_f += (ddy / dist_r) * Y_SQUASH * 0.55 * dt_sec
                wrap_margin = rad_w + 4.0
                if px_f > 128.0 + wrap_margin:
                    px_f = -wrap_margin
                elif px_f < -wrap_margin:
                    px_f = 128.0 + wrap_margin
                ry_w = rad_w * Y_SQUASH
                py_f = max(ry_w + 2.0, min(62.0 - ry_w, py_f))
                rot_rad = (rot_rad + rot_spd * dt_sec) % (2.0 * math.pi)
                lf[0], lf[1], lf[3], lf[6], lf[8], lf[9] = px_f, py_f, rot_rad, vph, vy_b, vx_b

            # Soft water-cushioned bump interaction in squeezed plane so two lily pads never ride over each other
            n_pads = len(pads)
            for _ in range(2):
                for i in range(n_pads):
                    for j in range(i + 1, n_pads):
                        p1, p2 = pads[i], pads[j]
                        dx = p1[0] - p2[0]
                        dy_w = (p1[1] - p2[1]) / Y_SQUASH
                        min_d = p1[2] + p2[2] + 1.2
                        dist = math.hypot(dx, dy_w)
                        if dist < min_d:
                            if dist > 1e-4:
                                nx, ny_w = dx / dist, dy_w / dist
                            else:
                                nx, ny_w = 1.0, 0.0
                            pen = min_d - dist
                            # Gentle viscous-spring separation so pads cushion apart and slide around each other
                            push = pen * 0.52
                            p1[0] += nx * push
                            p2[0] -= nx * push
                            p1[1] += ny_w * push * Y_SQUASH
                            p2[1] -= ny_w * push * Y_SQUASH

                            # Soft momentum exchange along collision normal + slight lateral slide & rotation nudge
                            vy1_w = (math.cos(p1[6]) * 0.72 + p1[8]) / Y_SQUASH
                            vy2_w = (math.cos(p2[6]) * 0.72 + p2[8]) / Y_SQUASH
                            rel_vn = (p1[5] - p2[5]) * nx + (vy1_w - vy2_w) * ny_w
                            if rel_vn < 0.0:
                                imp = -0.68 * rel_vn
                                p1[5] = max(1.1, min(3.8, p1[5] + nx * imp))
                                p2[5] = max(1.1, min(3.8, p2[5] - nx * imp))
                                # Subtle lateral deflection so faster pad glides smoothly past slower pad
                                slide_dir = 1.0 if ny_w >= 0.0 else -1.0
                                p1[8] = max(-2.4, min(2.4, p1[8] + (ny_w * imp + slide_dir * abs(rel_vn) * 0.25) * Y_SQUASH))
                                p2[8] = max(-2.4, min(2.4, p2[8] - (ny_w * imp + slide_dir * abs(rel_vn) * 0.25) * Y_SQUASH))
                                p1[4] = max(-0.015, min(0.015, p1[4] + nx * ny_w * 0.0025))
                                p2[4] = max(-0.015, min(0.015, p2[4] - nx * ny_w * 0.0025))

                            for p_clamp in (p1, p2):
                                ry_c = p_clamp[2] * Y_SQUASH
                                p_clamp[1] = max(ry_c + 2.0, min(62.0 - ry_c, p_clamp[1]))

            for lf in pads:
                px_f, py_f, rad_w, rot_rad, rot_spd, vx_p, vph, has_flower, _, _ = lf
                ry_w = rad_w * Y_SQUASH

                # Render notched pad in a local 3x sub-pixel tile so fractional motion & slight rotation advance smoothly at full 51.7 FPS
                pad_rx = int(math.ceil(rad_w)) + 2
                pad_ry = int(math.ceil(ry_w)) + 2
                x0 = int(math.floor(px_f)) - pad_rx
                y0 = int(math.floor(py_f)) - pad_ry
                tw = pad_rx * 2 + 1
                th = pad_ry * 2 + 1
                SS_P = 3
                tile_hi = Image.new("L", (tw * SS_P, th * SS_P), 0)
                tdraw = ImageDraw.Draw(tile_hi)
                lcx = (px_f - x0) * SS_P
                lcy = (py_f - y0) * SS_P
                poly_pts = [(lcx + math.cos(rot_rad) * rad_w * 0.14 * SS_P, lcy + math.sin(rot_rad) * ry_w * 0.14 * SS_P)]
                n_seg = 18
                for s_i in range(n_seg + 1):
                    ang_p = rot_rad + 0.36 + ((2.0 * math.pi - 0.72) * s_i) / n_seg
                    poly_pts.append((lcx + math.cos(ang_p) * rad_w * SS_P, lcy + math.sin(ang_p) * ry_w * SS_P))
                tdraw.polygon(poly_pts, fill=85)
                if has_flower:
                    tdraw.ellipse((lcx - 3.6, lcy - 2.8, lcx + 3.6, lcy + 2.8), fill=255)
                tile_lo = tile_hi.resize((tw, th), Image.Resampling.BOX)

                # Composite tile onto pond_img: single mask clears underwater koi beneath pad interior and pastes sub-pixel AA pad
                pad_mask = tile_lo.point(lambda v: 255 if v >= 40 else 0, mode="1")
                pond_img.paste(0, (x0, y0), pad_mask)
                pond_img.paste(tile_lo, (x0, y0), pad_mask)

        # 4. Airborne Thrown Pebbles ('1-6' Keys: crisp solid dot + water shadow)
        for sx0, sy0, tx, ty, u_fl in self.app.pond_pebbles:
            cur_x = sx0 + (tx - sx0) * u_fl
            cur_y = sy0 + (ty - sy0) * u_fl - math.sin(u_fl * math.pi) * 10.0
            sh_y = sy0 + (ty - sy0) * u_fl
            pdraw.point((int(round(cur_x)), int(round(sh_y))), fill=85)
            px, py = int(round(cur_x)), int(round(cur_y))
            pdraw.ellipse((px - 1, py - 1, px + 1, py + 1), fill=255)

        # 5. Sparse Natural Raindrops ('9' Toggle: quiet pauses + crisp slanted streak)
        if getattr(self.app, "pond_show_rain", True):
            wind = getattr(self.app, "pond_wind", 0.12)
            wind_t = getattr(self.app, "pond_wind_target", 0.12)
            wind_cd = getattr(self.app, "pond_wind_cd", 0.0) - dt_sec
            if wind_cd <= 0.0:
                wind_t = random.uniform(-0.22, 0.22)
                wind_cd = random.uniform(4.5, 9.0)
            wind += (wind_t - wind) * min(1.0, dt_sec * 0.4)
            self.app.pond_wind = wind
            self.app.pond_wind_target = wind_t
            self.app.pond_wind_cd = wind_cd

            for d in self.app.pond_drops:
                if len(d) != 7 or not isinstance(d[0], (int, float)):
                    d[:] = [float(random.randint(20, 108)), -6.0, float(random.randint(18, 52)), 0.0, 9.5, wind, 1.0]
                if d[3] > 0.0:
                    d[3] = max(0.0, d[3] - dt_sec)
                    continue
                vx_r, energy = d[5], d[6]
                d[0] += d[4] * vx_r * dt
                d[1] += d[4] * dt
                dx, dy = int(round(d[0])), int(round(d[1]))
                if dy >= 0:
                    tx_d = int(round(d[0] - vx_r * 3.0))
                    ty_d = max(0, int(round(d[1] - 3.0)))
                    pdraw.line((tx_d, ty_d, dx, min(63, dy)), fill=170)
                    if 0 <= dx <= 127 and 0 <= dy <= 63:
                        pdraw.point((dx, dy), fill=255)
                if d[1] >= d[2]:
                    cx_r = float(max(12.0, min(116.0, d[0])))
                    cy_r = float(d[2])
                    self.app.pond_ripples.append([cx_r, cy_r, 2.0, float(random.randint(22, 34)), energy])
                    for lf_i in getattr(self.app, "pond_pads_subpx", ()):
                        while len(lf_i) < 10:
                            lf_i.append(0.0)
                        ddx_r = lf_i[0] - cx_r
                        ddy_r = (lf_i[1] - cy_r) / Y_SQUASH
                        dist_r = math.hypot(ddx_r, ddy_r)
                        if dist_r < 30.0:
                            nx_r, ny_r = (ddx_r / dist_r, ddy_r / dist_r) if dist_r > 0.5 else (1.0, 0.0)
                            imp_r = 0.60 * energy * math.exp(-dist_r / 15.0)
                            lf_i[9] = max(-2.2, min(2.2, lf_i[9] + nx_r * imp_r))
                            lf_i[8] = max(-1.8, min(1.8, lf_i[8] + ny_r * imp_r * Y_SQUASH))
                    r_roll = random.random()
                    quiet_s = random.uniform(0.18, 0.48) if r_roll < 0.30 else (random.uniform(1.1, 2.4) if r_roll < 0.75 else random.uniform(2.8, 4.8))
                    nxt_ty = float(random.randint(16, 52))
                    nxt_tx = float(random.randint(20, 108))
                    nxt_y0 = float(random.randint(-12, -3))
                    nxt_vx = wind + random.uniform(-0.06, 0.06)
                    nxt_e = random.uniform(0.65, 1.15)
                    d[:] = [nxt_tx - (nxt_ty - nxt_y0) * nxt_vx, nxt_y0, nxt_ty, quiet_s, random.uniform(8.8, 11.2), nxt_vx, nxt_e]

        self.display.draw_gray_frame(0, 0, 128, 64, pond_img.tobytes())
