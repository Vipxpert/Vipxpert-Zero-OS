// /vipxpert_minimal_os/rust_workers/scenes_fast/src/lib.rs
// Native Rust 1-bit & 8-bit grayscale rasterizers + physics engines for Lock Screen saver scenes (N005, N006).

#[inline]
fn set_px_1bit(buf: &mut [u8], x: i32, y: i32) {
    if (0..128).contains(&x) && (0..64).contains(&y) {
        let ux = x as usize;
        let uy = y as usize;
        buf[uy * 16 + (ux >> 3)] |= 0x80u8 >> (ux & 7);
    }
}

fn draw_line_1bit(buf: &mut [u8], mut x0: i32, mut y0: i32, x1: i32, y1: i32) {
    let dx = (x1 - x0).abs();
    let sx = if x0 < x1 { 1 } else { -1 };
    let dy = -(y1 - y0).abs();
    let sy = if y0 < y1 { 1 } else { -1 };
    let mut err = dx + dy;
    loop {
        set_px_1bit(buf, x0, y0);
        if x0 == x1 && y0 == y1 {
            break;
        }
        let e2 = err << 1;
        if e2 >= dy {
            err += dy;
            x0 += sx;
        }
        if e2 <= dx {
            err += dx;
            y0 += sy;
        }
    }
}

fn draw_rect_1bit(buf: &mut [u8], x0: i32, y0: i32, x1: i32, y1: i32) {
    let xa = x0.max(0);
    let xb = x1.min(127);
    let ya = y0.max(0);
    let yb = y1.min(63);
    for y in ya..=yb {
        for x in xa..=xb {
            set_px_1bit(buf, x, y);
        }
    }
}

#[inline]
fn set_px_l8(buf: &mut [u8], x: i32, y: i32, val: u8) {
    if (0..128).contains(&x) && (0..64).contains(&y) {
        buf[(y as usize) * 128 + (x as usize)] = val;
    }
}

fn draw_line_l8(buf: &mut [u8], mut x0: i32, mut y0: i32, x1: i32, y1: i32, val: u8) {
    let dx = (x1 - x0).abs();
    let sx = if x0 < x1 { 1 } else { -1 };
    let dy = -(y1 - y0).abs();
    let sy = if y0 < y1 { 1 } else { -1 };
    let mut err = dx + dy;
    loop {
        set_px_l8(buf, x0, y0, val);
        if x0 == x1 && y0 == y1 {
            break;
        }
        let e2 = err << 1;
        if e2 >= dy {
            err += dy;
            x0 += sx;
        }
        if e2 <= dx {
            err += dx;
            y0 += sy;
        }
    }
}

// Comment (invariant): Match Pillow 12.3 libImaging Draw.c Alois Zingl integer midpoint ellipse scanline & outline rasterization on truncated `(x0 as i32 .. x1 as i32)` bbox coordinates for 0-pixel parity with Python ImageDraw.ellipse.
fn fill_ellipse_pil_l8(buf: &mut [u8], x0_f: f64, y0_f: f64, x1_f: f64, y1_f: f64, val: u8) {
    let mut x0 = x0_f as i64;
    let mut y0 = y0_f as i64;
    let mut x1 = x1_f as i64;
    let mut y1 = y1_f as i64;
    let mut a = (x1 - x0).abs();
    let b = (y1 - y0).abs();
    let mut b1 = b & 1;
    let mut dx = 4 * (1 - a) * b * b;
    let mut dy = 4 * (b1 + 1) * a * a;
    let mut err = dx + dy + b1 * a * a;
    if x0 > x1 {
        x0 = x1;
        x1 += a;
    }
    if y0 > y1 {
        y0 = y1;
    }
    y0 += (b + 1) / 2;
    y1 = y0 - b1;
    a = 8 * a * a;
    b1 = 8 * b * b;

    let mut hline = |xa: i64, xb: i64, py: i64| {
        if (0..64).contains(&py) {
            let ca = xa.max(0) as usize;
            let cb = xb.min(127) as usize;
            if cb >= ca {
                let roff = (py as usize) * 128;
                buf[roff + ca..=roff + cb].fill(val);
            }
        }
    };

    loop {
        hline(x0, x1, y0);
        hline(x0, x1, y1);
        let e2 = 2 * err;
        if e2 <= dy {
            y0 += 1;
            y1 -= 1;
            dy += a;
            err += dy;
        }
        if e2 >= dx || 2 * err > dy {
            x0 += 1;
            x1 -= 1;
            dx += b1;
            err += dx;
        }
        if x0 > x1 {
            break;
        }
    }
    while y0 - y1 <= b {
        hline(x0 - 1, x1 + 1, y0);
        hline(x0 - 1, x1 + 1, y1);
        y0 += 1;
        y1 -= 1;
    }
}

fn outline_ellipse_pil_l8(buf: &mut [u8], mut x0: i64, mut y0: i64, mut x1: i64, mut y1: i64, val: u8) {
    let mut a = (x1 - x0).abs();
    let b = (y1 - y0).abs();
    let mut b1 = b & 1;
    let mut dx = 4 * (1 - a) * b * b;
    let mut dy = 4 * (b1 + 1) * a * a;
    let mut err = dx + dy + b1 * a * a;
    if x0 > x1 {
        x0 = x1;
        x1 += a;
    }
    if y0 > y1 {
        y0 = y1;
    }
    y0 += (b + 1) / 2;
    y1 = y0 - b1;
    a = 8 * a * a;
    b1 = 8 * b * b;

    loop {
        set_px_l8(buf, x1 as i32, y0 as i32, val);
        set_px_l8(buf, x0 as i32, y0 as i32, val);
        set_px_l8(buf, x0 as i32, y1 as i32, val);
        set_px_l8(buf, x1 as i32, y1 as i32, val);
        let e2 = 2 * err;
        if e2 <= dy {
            y0 += 1;
            y1 -= 1;
            dy += a;
            err += dy;
        }
        if e2 >= dx || 2 * err > dy {
            x0 += 1;
            x1 -= 1;
            dx += b1;
            err += dx;
        }
        if x0 > x1 {
            break;
        }
    }
    while y0 - y1 <= b {
        set_px_l8(buf, (x0 - 1) as i32, y0 as i32, val);
        set_px_l8(buf, (x1 + 1) as i32, y0 as i32, val);
        set_px_l8(buf, (x0 - 1) as i32, y1 as i32, val);
        set_px_l8(buf, (x1 + 1) as i32, y1 as i32, val);
        y0 += 1;
        y1 -= 1;
    }
}


fn stroke_ellipse_arc_l8(
    buf: &mut [u8],
    cx: f64,
    cy: f64,
    rx: f64,
    ry: f64,
    deg0: f64,
    deg1: f64,
    val: u8,
) {
    if rx <= 0.2 || ry <= 0.2 || deg1 <= deg0 {
        return;
    }
    let span_rad = (deg1 - deg0).to_radians();
    let r_max = rx.max(ry);
    let steps = ((r_max * span_rad * 1.45).ceil() as usize).max(4);
    let mut prev_x = (cx + rx * deg0.to_radians().cos()).round() as i32;
    let mut prev_y = (cy + ry * deg0.to_radians().sin()).round() as i32;
    for s in 1..=steps {
        let a = (deg0 + (deg1 - deg0) * (s as f64) / (steps as f64)).to_radians();
        let nx = (cx + rx * a.cos()).round() as i32;
        let ny = (cy + ry * a.sin()).round() as i32;
        draw_line_l8(buf, prev_x, prev_y, nx, ny, val);
        prev_x = nx;
        prev_y = ny;
    }
}

#[derive(Clone, Copy)]
struct XorShift64(u64);

impl XorShift64 {
    fn new(seed: u64) -> Self {
        Self(if seed == 0 { 0x9E37_79B9_7F4A_7C15 } else { seed })
    }
    #[inline]
    fn next_u64(&mut self) -> u64 {
        let mut x = self.0;
        x ^= x << 13;
        x ^= x >> 7;
        x ^= x << 17;
        self.0 = x;
        x
    }
    #[inline]
    fn next_f64(&mut self) -> f64 {
        ((self.next_u64() >> 11) as f64) * (1.0 / ((1u64 << 53) as f64))
    }
    #[inline]
    fn uniform(&mut self, lo: f64, hi: f64) -> f64 {
        lo + (hi - lo) * self.next_f64()
    }
}

#[no_mangle]
pub unsafe extern "C" fn render_cube3d_1bit(
    mesh_type: i32,
    ax: f64,
    ay: f64,
    scale: f64,
    use_shade: u8,
    out_1bit_1024: *mut u8,
) {
    if out_1bit_1024.is_null() {
        return;
    }
    let out = std::slice::from_raw_parts_mut(out_1bit_1024, 1024);
    out.fill(0);

    let cx = 64.0f64;
    let cy = 31.0f64;
    let sc = scale.max(8.0);
    let dist = 3.5f64;
    let (sx_a, cx_a) = ax.sin_cos();
    let (sy_a, cy_a) = ay.sin_cos();

    let cube_verts: [(f64, f64, f64); 8] = [
        (-1.0, -1.0, -1.0),
        (1.0, -1.0, -1.0),
        (1.0, 1.0, -1.0),
        (-1.0, 1.0, -1.0),
        (-1.0, -1.0, 1.0),
        (1.0, -1.0, 1.0),
        (1.0, 1.0, 1.0),
        (-1.0, 1.0, 1.0),
    ];
    let oct_verts: [(f64, f64, f64); 6] = [
        (0.0, 1.3, 0.0),
        (0.0, -1.3, 0.0),
        (1.3, 0.0, 0.0),
        (-1.3, 0.0, 0.0),
        (0.0, 0.0, 1.3),
        (0.0, 0.0, -1.3),
    ];
    let verts: &[(f64, f64, f64)] = if mesh_type == 0 { &cube_verts } else { &oct_verts };

    let mut rot_v = [(0.0f64, 0.0f64, 0.0f64); 8];
    let mut proj = [(0i32, 0i32); 8];
    for (idx, &(vx, vy, vz)) in verts.iter().enumerate() {
        let y1 = vy * cx_a - vz * sx_a;
        let z1 = vy * sx_a + vz * cx_a;
        let x2 = vx * cy_a + z1 * sy_a;
        let z2 = -vx * sy_a + z1 * cy_a;
        rot_v[idx] = (x2, y1, z2);
        let fov = dist / (dist - z2 * 0.45).max(1.8);
        proj[idx] = (
            (cx + x2 * sc * fov).round() as i32,
            (cy + y1 * sc * fov).round() as i32,
        );
    }

    const BAYER: [[u8; 4]; 4] = [
        [0, 8, 2, 10],
        [12, 4, 14, 6],
        [3, 11, 1, 9],
        [15, 7, 13, 5],
    ];

    let cube_faces: [([usize; 4], usize); 6] = [
        ([4, 5, 6, 7], 4),
        ([1, 0, 3, 2], 4),
        ([0, 4, 7, 3], 4),
        ([5, 1, 2, 6], 4),
        ([3, 7, 6, 2], 4),
        ([0, 1, 5, 4], 4),
    ];
    let oct_faces: [([usize; 4], usize); 8] = [
        ([0, 4, 2, 0], 3),
        ([0, 3, 4, 0], 3),
        ([0, 5, 3, 0], 3),
        ([0, 2, 5, 0], 3),
        ([1, 2, 4, 0], 3),
        ([1, 4, 3, 0], 3),
        ([1, 3, 5, 0], 3),
        ([1, 5, 2, 0], 3),
    ];
    let faces: &[([usize; 4], usize)] = if mesh_type == 0 { &cube_faces } else { &oct_faces };

    let mut vis = [(0.0f64, [0usize; 4], 0usize, 0u8); 8];
    let mut n_vis = 0usize;
    for &(fv, fn_len) in faces {
        let p0 = proj[fv[0]];
        let p1 = proj[fv[1]];
        let p2 = proj[fv[2]];
        if (p1.0 - p0.0) * (p2.1 - p0.1) - (p1.1 - p0.1) * (p2.0 - p0.0) <= 0 {
            continue;
        }
        let v0 = rot_v[fv[0]];
        let v1 = rot_v[fv[1]];
        let v2 = rot_v[fv[2]];
        let (ux, uy, uz) = (v1.0 - v0.0, v1.1 - v0.1, v1.2 - v0.2);
        let (wx, wy, wz) = (v2.0 - v0.0, v2.1 - v0.1, v2.2 - v0.2);
        let (nx, ny, nz) = (uy * wz - uz * wy, uz * wx - ux * wz, ux * wy - uy * wx);
        let nl = (nx * nx + ny * ny + nz * nz).sqrt().max(1e-6);
        let lum = ((nx * -0.35 + ny * -0.45 + nz * 0.82) / nl).max(0.0);
        let mut z_sum = 0.0;
        for &vi in &fv[..fn_len] {
            z_sum += rot_v[vi].2;
        }
        let avg_z = z_sum / (fn_len as f64);
        let thresh = (1.0 + lum * 10.0).clamp(1.0, 11.0) as u8;
        vis[n_vis] = (avg_z, fv, fn_len, thresh);
        n_vis += 1;
    }

    vis[..n_vis].sort_by(|a, b| a.0.partial_cmp(&b.0).unwrap_or(std::cmp::Ordering::Equal));

    for &( _, fv, fn_len, thresh ) in &vis[..n_vis] {
        let mut min_y = 63i32;
        let mut max_y = 0i32;
        for &vi in &fv[..fn_len] {
            let py = proj[vi].1;
            if py < min_y {
                min_y = py;
            }
            if py > max_y {
                max_y = py;
            }
        }
        min_y = min_y.max(0);
        max_y = max_y.min(63);
        for y in min_y..=max_y {
            let mut nodes = [0i32; 8];
            let mut nn = 0usize;
            let mut j = fn_len - 1;
            for i in 0..fn_len {
                let (xi, yi) = proj[fv[i]];
                let (xj, yj) = proj[fv[j]];
                if ((yi < y && y <= yj) || (yj < y && y <= yi)) && nn < 8 {
                    nodes[nn] = xi + (((y - yi) * (xj - xi)) as f64 / ((yj - yi) as f64)) as i32;
                    nn += 1;
                }
                j = i;
            }
            nodes[..nn].sort_unstable();
            let brow = BAYER[(y as usize) & 3];
            let mut k = 0usize;
            while k + 1 < nn {
                let sx0 = nodes[k].max(0);
                let sx1 = nodes[k + 1].min(127);
                for x in sx0..=sx1 {
                    let ux = x as usize;
                    let uy = y as usize;
                    let byte_idx = uy * 16 + (ux >> 3);
                    let mask = 0x80u8 >> (ux & 7);
                    if use_shade != 0 && brow[ux & 3] < thresh {
                        out[byte_idx] |= mask;
                    } else {
                        out[byte_idx] &= !mask;
                    }
                }
                k += 2;
            }
        }
        for i in 0..fn_len {
            let p_a = proj[fv[i]];
            let p_b = proj[fv[(i + 1) % fn_len]];
            draw_line_1bit(out, p_a.0, p_a.1, p_b.0, p_b.1);
        }
    }

    if n_vis == 0 {
        let edges: [(usize, usize); 12] = if mesh_type == 0 {
            [
                (0, 1), (1, 2), (2, 3), (3, 0),
                (4, 5), (5, 6), (6, 7), (7, 4),
                (0, 4), (1, 5), (2, 6), (3, 7),
            ]
        } else {
            [
                (0, 2), (0, 3), (0, 4), (0, 5),
                (1, 2), (1, 3), (1, 4), (1, 5),
                (2, 4), (4, 3), (3, 5), (5, 2),
            ]
        };
        for &(i, j) in &edges {
            draw_line_1bit(out, proj[i].0, proj[i].1, proj[j].0, proj[j].1);
        }
    }
}

#[no_mangle]
pub unsafe extern "C" fn render_windy_grass_1bit(
    ph: f64,
    grass_wind: f64,
    h_base: i32,
    fireflies: *mut f64,
    n_fireflies: usize,
    dt: f64,
    out_1bit_1024: *mut u8,
) {
    if out_1bit_1024.is_null() {
        return;
    }
    let out = std::slice::from_raw_parts_mut(out_1bit_1024, 1024);
    out.fill(0);
    out[62 * 16..64 * 16].fill(0xFF);

    for i in 0..32i32 {
        let gx = 2 + i * 4;
        let b_h = (h_base + ((i * 7) % 7) - 3).max(7);
        let fi = i as f64;
        let gust = (ph * 0.21 + fi * 0.38).sin() * 3.8
            + (ph * 0.37 + fi * 0.8).sin() * 1.4
            + grass_wind * 4.8;
        let mx = (gx as f64 + gust * 0.45) as i32;
        let my = 62 - (b_h / 2);
        let tx = (gx as f64 + gust) as i32;
        let ty = (62 - b_h + (gust.abs() * 0.22) as i32).max(4);
        draw_line_1bit(out, gx, 62, mx, my);
        draw_line_1bit(out, mx, my, tx, ty);
    }

    if !fireflies.is_null() && n_fireflies > 0 {
        let ff = std::slice::from_raw_parts_mut(fireflies, n_fireflies * 3);
        let ph_i = ph as i32;
        for idx in 0..n_fireflies {
            let base = idx * 3;
            let phase = ff[base + 2];
            ff[base] = (ff[base] + (grass_wind * 0.6 + (ph * 0.08 + phase).cos() * 0.5) * dt)
                .rem_euclid(128.0);
            ff[base + 1] = 6.0
                + (ff[base + 1] - 6.0 + (ph * 0.10 + phase).sin() * 0.4 * dt).rem_euclid(36.0);
            let fx = ff[base] as i32;
            let fy = ff[base + 1] as i32;
            if (ph_i + (phase * 10.0) as i32).rem_euclid(6) != 0 {
                draw_rect_1bit(out, fx, fy, fx + 1, fy + 1);
            }
        }
    }
}

#[allow(clippy::too_many_arguments)]
#[no_mangle]
pub unsafe extern "C" fn render_starfield_1bit(
    stars: *mut f64,
    n_stars: usize,
    cx: f64,
    cy: f64,
    spd: f64,
    meteors: *mut f64,
    n_meteors: *mut usize,
    max_meteors: usize,
    spawn_prob: f64,
    dt: f64,
    rng_seed: u64,
    out_1bit_1024: *mut u8,
) {
    if out_1bit_1024.is_null() {
        return;
    }
    let out = std::slice::from_raw_parts_mut(out_1bit_1024, 1024);
    out.fill(0);
    let mut rng = XorShift64::new(rng_seed);

    if !stars.is_null() && n_stars > 0 {
        let st = std::slice::from_raw_parts_mut(stars, n_stars * 3);
        for i in 0..n_stars {
            let b = i * 3;
            st[b + 2] -= spd;
            if st[b + 2] <= 1.5 {
                st[b] = rng.uniform(-60.0, 60.0);
                st[b + 1] = rng.uniform(-32.0, 32.0);
                st[b + 2] = 64.0;
            }
            let inv_z = 42.0 / st[b + 2];
            let sx = (cx + st[b] * inv_z) as i32;
            let sy = (cy + st[b + 1] * inv_z) as i32;
            if (0..128).contains(&sx) && (0..64).contains(&sy) {
                if st[b + 2] < 20.0 {
                    draw_rect_1bit(out, sx, sy, sx + 1, sy + 1);
                } else {
                    set_px_1bit(out, sx, sy);
                }
            }
        }
    }

    if !meteors.is_null() && !n_meteors.is_null() && max_meteors > 0 {
        let mut nm = (*n_meteors).min(max_meteors);
        let met = std::slice::from_raw_parts_mut(meteors, max_meteors * 5);
        if rng.next_f64() < spawn_prob && nm < max_meteors {
            let b = nm * 5;
            met[b] = rng.uniform(34.0, 124.0);
            met[b + 1] = rng.uniform(2.0, 20.0);
            met[b + 2] = -2.4;
            met[b + 3] = 1.35;
            met[b + 4] = 16.0;
            nm += 1;
        }
        let mut write_idx = 0usize;
        for read_idx in 0..nm {
            let rb = read_idx * 5;
            let mx = met[rb];
            let my = met[rb + 1];
            let vx = met[rb + 2];
            let vy = met[rb + 3];
            let life = met[rb + 4];
            let tail_k = if life > 5.0 { 2.6 } else { (life * 0.5).max(0.8) };
            draw_line_1bit(
                out,
                mx as i32,
                my as i32,
                (mx - vx * tail_k) as i32,
                (my - vy * tail_k) as i32,
            );
            let nx = mx + vx * dt;
            let ny = my + vy * dt;
            let nlife = life - dt;
            if nlife > 0.0 && (0.0..128.0).contains(&nx) && (0.0..64.0).contains(&ny) {
                let wb = write_idx * 5;
                met[wb] = nx;
                met[wb + 1] = ny;
                met[wb + 2] = vx;
                met[wb + 3] = vy;
                met[wb + 4] = nlife;
                write_idx += 1;
            }
        }
        *n_meteors = write_idx;
    }
}

#[allow(clippy::too_many_arguments)]
#[no_mangle]
pub unsafe extern "C" fn render_rain_pond_l8(
    koi: *mut f64,
    n_koi: usize,
    show_koi: u8,
    ripples: *mut f64,
    n_ripples: *mut usize,
    max_ripples: usize,
    r_spd: f64,
    pads: *mut f64,
    n_pads: usize,
    show_leaves: u8,
    pebbles: *mut f64,
    n_pebbles: *mut usize,
    max_pebbles: usize,
    dangers: *mut f64,
    n_dangers: *mut usize,
    max_dangers: usize,
    drops: *mut f64,
    n_drops: usize,
    show_rain: u8,
    wind_ptr: *mut f64,
    wind_t_ptr: *mut f64,
    wind_cd_ptr: *mut f64,
    dt: f64,
    dt_sec: f64,
    rng_seed: u64,
    out_l8_8192: *mut u8,
) {
    if out_l8_8192.is_null() {
        return;
    }
    let out = std::slice::from_raw_parts_mut(out_l8_8192, 8192);
    out.fill(0);
    let mut rng = XorShift64::new(rng_seed);
    const Y_SQUASH: f64 = 0.72;
    const TWO_PI: f64 = std::f64::consts::TAU;
    const PI: f64 = std::f64::consts::PI;

    let mut nr = if !n_ripples.is_null() { (*n_ripples).min(max_ripples) } else { 0 };
    let mut np = if !n_pebbles.is_null() { (*n_pebbles).min(max_pebbles) } else { 0 };
    let mut nd = if !n_dangers.is_null() { (*n_dangers).min(max_dangers) } else { 0 };

    let rip_sl = if !ripples.is_null() && max_ripples > 0 {
        std::slice::from_raw_parts_mut(ripples, max_ripples * 5)
    } else {
        &mut []
    };
    let peb_sl = if !pebbles.is_null() && max_pebbles > 0 {
        std::slice::from_raw_parts_mut(pebbles, max_pebbles * 5)
    } else {
        &mut []
    };
    let dng_sl = if !dangers.is_null() && max_dangers > 0 {
        std::slice::from_raw_parts_mut(dangers, max_dangers * 4)
    } else {
        &mut []
    };
    let koi_sl = if !koi.is_null() && n_koi > 0 {
        std::slice::from_raw_parts_mut(koi, n_koi * 12)
    } else {
        &mut []
    };
    let pad_sl = if !pads.is_null() && n_pads > 0 {
        std::slice::from_raw_parts_mut(pads, n_pads * 10)
    } else {
        &mut []
    };

    let push_ripple = |rip_s: &mut [f64], cnt: &mut usize, cap: usize, cx: f64, cy: f64, r: f64, mr: f64, en: f64| {
        if cap == 0 || rip_s.is_empty() {
            return;
        }
        if *cnt >= cap {
            rip_s.copy_within(5..(cap * 5), 0);
            *cnt = cap - 1;
        }
        let b = (*cnt) * 5;
        rip_s[b] = cx;
        rip_s[b + 1] = cy;
        rip_s[b + 2] = r;
        rip_s[b + 3] = mr;
        rip_s[b + 4] = en;
        *cnt += 1;
    };

    let push_danger = |dng_s: &mut [f64], cnt: &mut usize, cap: usize, x: f64, y: f64, ttl: f64, bias: f64| {
        if cap == 0 || dng_s.is_empty() {
            return;
        }
        if *cnt >= cap {
            dng_s.copy_within(4..(cap * 4), 0);
            *cnt = cap - 1;
        }
        let b = (*cnt) * 4;
        dng_s[b] = x;
        dng_s[b + 1] = y;
        dng_s[b + 2] = ttl;
        dng_s[b + 3] = bias;
        *cnt += 1;
    };

    // 1. Advance thrown pebbles & trigger splash impulses
    let mut w_peb = 0usize;
    for r_peb in 0..np {
        let rb = r_peb * 5;
        let sx0 = peb_sl[rb];
        let sy0 = peb_sl[rb + 1];
        let tx = peb_sl[rb + 2];
        let ty = peb_sl[rb + 3];
        let u_fl = (peb_sl[rb + 4] + dt_sec / 0.22).min(1.0);
        if u_fl < 1.0 {
            let wb = w_peb * 5;
            peb_sl[wb] = sx0;
            peb_sl[wb + 1] = sy0;
            peb_sl[wb + 2] = tx;
            peb_sl[wb + 3] = ty;
            peb_sl[wb + 4] = u_fl;
            w_peb += 1;
        } else {
            push_ripple(rip_sl, &mut nr, max_ripples, tx, ty, 2.0, 28.0, 1.15);
            let bias = if rng.next_f64() < 0.5 { -1.0 } else { 1.0 };
            push_danger(dng_sl, &mut nd, max_dangers, tx, ty, 1.35, bias);
            for pi in 0..n_pads {
                let pb = pi * 10;
                let ddx_p = pad_sl[pb] - tx;
                let ddy_p = (pad_sl[pb + 1] - ty) / Y_SQUASH;
                let dist_p = ddx_p.hypot(ddy_p);
                if dist_p < 34.0 {
                    let (nx_p, ny_p) = if dist_p > 0.5 {
                        (ddx_p / dist_p, ddy_p / dist_p)
                    } else {
                        (1.0, 0.0)
                    };
                    let imp_p = 2.4 * (-dist_p / 16.0).exp();
                    pad_sl[pb + 9] = (pad_sl[pb + 9] + nx_p * imp_p).clamp(-2.2, 2.2);
                    pad_sl[pb + 8] = (pad_sl[pb + 8] + ny_p * imp_p * Y_SQUASH).clamp(-1.8, 1.8);
                }
            }
            for ki in 0..n_koi {
                let kb = ki * 12;
                let ddx = koi_sl[kb] - tx;
                let ddy_w = (koi_sl[kb + 1] - ty) / Y_SQUASH;
                if ddx.hypot(ddy_w) < 26.0 {
                    koi_sl[kb + 9] = koi_sl[kb + 9].max(0.95);
                    koi_sl[kb + 10] = tx;
                    koi_sl[kb + 11] = ty;
                }
            }
        }
    }
    np = w_peb;

    // 2. Decay active danger zones
    let mut w_dng = 0usize;
    for r_dng in 0..nd {
        let rb = r_dng * 4;
        let ttl = dng_sl[rb + 2] - dt_sec;
        if ttl > 0.0 {
            let wb = w_dng * 4;
            dng_sl[wb] = dng_sl[rb];
            dng_sl[wb + 1] = dng_sl[rb + 1];
            dng_sl[wb + 2] = ttl;
            dng_sl[wb + 3] = dng_sl[rb + 3];
            w_dng += 1;
        }
    }
    nd = w_dng;

    // 3. Koi physics & solid geometry rendering
    if show_koi != 0 {
        for ki in 0..n_koi {
            let kb = ki * 12;
            let mut kx = koi_sl[kb];
            let mut ky = koi_sl[kb + 1];
            let mut ang = koi_sl[kb + 2];
            let mut omega = koi_sl[kb + 3];
            let mut spd = koi_sl[kb + 4];
            let mut tph = koi_sl[kb + 5];
            let mut tcd = koi_sl[kb + 6];
            let bluma = (koi_sl[kb + 7].round() as i32).clamp(0, 255) as u8;
            let sc = koi_sl[kb + 8];
            let mut flee_t = koi_sl[kb + 9];
            let mut flee_x = koi_sl[kb + 10];
            let mut flee_y = koi_sl[kb + 11];

            let (mut rep_x, mut rep_y, mut max_threat) = (0.0f64, 0.0f64, 0.0f64);
            for di in 0..nd {
                let db = di * 4;
                let (dz_x, dz_y, dz_ttl, dz_bias) = (dng_sl[db], dng_sl[db + 1], dng_sl[db + 2], dng_sl[db + 3]);
                let ddx = kx - dz_x;
                let ddy_w = (ky - dz_y) / Y_SQUASH;
                let dist_d = ddx.hypot(ddy_w);
                if dist_d < 34.0 {
                    let w = (1.0 - dist_d / 34.0) * (dz_ttl / 0.6).min(1.0);
                    if w > max_threat {
                        max_threat = w;
                        flee_x = dz_x;
                        flee_y = dz_y;
                    }
                    let (nx_d, ny_d) = if dist_d > 0.5 {
                        (ddx / dist_d, ddy_w / dist_d)
                    } else {
                        (-ang.cos(), -ang.sin())
                    };
                    rep_x += (nx_d - ny_d * 0.28 * dz_bias) * w;
                    rep_y += (ny_d + nx_d * 0.28 * dz_bias) * w;
                }
            }

            if flee_t > 0.0 || max_threat > 0.15 {
                flee_t = (flee_t - dt_sec).max(0.0);
                let mut goal_a = if rep_x.hypot(rep_y) > 1e-4 {
                    rep_y.atan2(rep_x)
                } else {
                    let ddx = kx - flee_x;
                    let ddy_w = (ky - flee_y) / Y_SQUASH;
                    if ddx.hypot(ddy_w) > 0.5 {
                        ddy_w.atan2(ddx)
                    } else {
                        ang
                    }
                };
                if !(15.0..=113.0).contains(&kx) || !(12.0..=52.0).contains(&ky) {
                    let in_x = if kx < 15.0 { 1.0 } else if kx > 113.0 { -1.0 } else { 0.0 };
                    let in_y = if ky < 12.0 { 1.0 } else if ky > 52.0 { -1.0 } else { 0.0 };
                    let (mut ty_w, mut tx_w) = goal_a.sin_cos();
                    let dot_in = tx_w * in_x + ty_w * in_y;
                    if dot_in < 0.0 {
                        tx_w -= in_x * dot_in;
                        ty_w -= in_y * dot_in;
                    }
                    goal_a = (ty_w + in_y * 0.35).atan2(tx_w + in_x * 0.35);
                }
                let ang_err = (goal_a - ang + PI).rem_euclid(TWO_PI) - PI;
                let omega_t = (ang_err * 6.0).clamp(-5.4, 5.4);
                omega += (omega_t - omega) * (dt_sec * 9.0).min(1.0);
                let c_err = ang_err.cos().max(0.0);
                let align_thr = 0.22 + 0.78 * c_err * c_err;
                let peak_escape = if flee_t > 0.25 || max_threat > 0.25 { 42.0 } else { 24.0 };
                let target_spd = (peak_escape * align_thr).max(11.0);
                spd += (target_spd - spd) * (dt_sec * 6.5).min(1.0);
            } else {
                tcd -= dt_sec;
                let mut omega_t = if tcd <= 0.0 {
                    tcd = rng.uniform(2.2, 5.0);
                    rng.uniform(-0.55, 0.55)
                } else {
                    omega * 0.96
                };
                if !(18.0..=110.0).contains(&kx) || !(14.0..=50.0).contains(&ky) {
                    let goal_a = (32.0 - ky).atan2(64.0 - kx);
                    let ang_err = (goal_a - ang + PI).rem_euclid(TWO_PI) - PI;
                    omega_t = (ang_err * 1.45).clamp(-1.35, 1.35);
                }
                omega += (omega_t - omega) * (dt_sec * 2.4).min(1.0);
                let cruise = 13.0 * sc;
                spd += (cruise - spd) * (dt_sec * 1.4).min(1.0);
            }

            ang = (ang + omega * dt_sec).rem_euclid(TWO_PI);
            kx = (kx + ang.cos() * spd * dt_sec).clamp(8.0, 120.0);
            ky = (ky + ang.sin() * spd * 0.78 * dt_sec).clamp(8.0, 56.0);
            tph += dt_sec * (4.8 + spd * 0.22);

            koi_sl[kb] = kx;
            koi_sl[kb + 1] = ky;
            koi_sl[kb + 2] = ang;
            koi_sl[kb + 3] = omega;
            koi_sl[kb + 4] = spd;
            koi_sl[kb + 5] = tph;
            koi_sl[kb + 6] = tcd;
            koi_sl[kb + 9] = flee_t;
            koi_sl[kb + 10] = flee_x;
            koi_sl[kb + 11] = flee_y;

            // Comment (invariant): Exact 1:1 port of commit 8abca37 Python koi spine, radii, `(omega * 0.35).clamp(-1.8, 1.8)` bend, fins, and tail rendered via Alois Zingl `fill_ellipse_pil_l8` for 0-LSB parity with PIL ImageDraw.
            const RADII: [f64; 10] = [1.28, 1.92, 2.22, 2.15, 1.82, 1.45, 1.15, 0.90, 0.72, 0.58];
            const STEPS: [f64; 10] = [0.0, 2.0, 2.1, 2.2, 2.2, 2.1, 2.0, 1.9, 1.8, 1.7];
            let mut spine = [(0.0f64, 0.0f64, 0.0f64, 0.0f64); 10];
            let (mut cx_s, mut cy_s) = (kx, ky);
            let om_cl = (omega * 0.35).clamp(-1.8, 1.8);
            for idx in 0..10usize {
                let fi = idx as f64;
                let sway = (tph - fi * 0.44).sin() * (0.025 + 0.052 * fi);
                let loc_a = ang - om_cl * (fi * 0.085) + sway;
                if idx > 0 {
                    cx_s -= loc_a.cos() * STEPS[idx] * sc;
                    cy_s -= loc_a.sin() * STEPS[idx] * sc * 0.78;
                }
                spine[idx] = (cx_s, cy_s, loc_a, RADII[idx] * sc);
            }

            let (sx2, sy2, la2, r2) = spine[2];
            let (sin2, cos2) = la2.sin_cos();
            let (nx2, ny2) = (-sin2, cos2);
            for sgn in [-1.0f64, 1.0f64] {
                let fx = sx2 + nx2 * sgn * (r2 + 1.3) - cos2 * 1.4;
                let fy = sy2 + (ny2 * sgn * (r2 + 1.3) - sin2 * 1.4) * 0.78;
                fill_ellipse_pil_l8(out, fx - 1.2, fy - 0.95, fx + 1.2, fy + 0.95, 85);
            }

            let (tx_e, ty_e, la_e, _) = spine[9];
            let (sine, cose) = la_e.sin_cos();
            let (nxe, nye) = (-sine, cose);
            for sgn in [-1.0f64, 1.0f64] {
                let lx = tx_e - cose * 4.8 * sc + nxe * sgn * 2.2 * sc;
                let ly = ty_e + (-sine * 4.8 * sc + nye * sgn * 2.2 * sc) * 0.78;
                draw_line_l8(out, tx_e as i32, ty_e as i32, lx as i32, ly as i32, 85);
            }

            for idx in (0..10usize).rev() {
                let (bx, by, _, br) = spine[idx];
                let rx_b = br.max(0.65);
                let ry_b = (br * 0.78).max(0.55);
                fill_ellipse_pil_l8(out, bx - rx_b, by - ry_b, bx + rx_b, by + ry_b, bluma);
            }
            let accent_luma = if bluma == 255 { 170 } else { 255 };
            for &(bx, by, _, _) in &spine[2..7] {
                set_px_l8(out, bx.round() as i32, by.round() as i32, accent_luma);
            }
        }
    }

    // 4. Concentric ripples (exact 8abca37 thresholds + Alois Zingl PIL midpoint outline)
    let mut w_rip = 0usize;
    for r_rip in 0..nr {
        let rb = r_rip * 5;
        let cx = rip_sl[rb];
        let cy = rip_sl[rb + 1];
        let mut r = rip_sl[rb + 2];
        let max_r = rip_sl[rb + 3];
        let energy = rip_sl[rb + 4];
        let life_u = r / max_r.max(1.0);
        let icx = cx.round() as i64;
        let icy = cy.round() as i64;
        let rx = r.round() as i64;
        let ry = ((r * Y_SQUASH).round() as i64).max(1);
        let rot = ((cx * 11.0 + cy * 17.0) as i32).rem_euclid(360) as f64;
        let outer_luma = if life_u < 0.20 { 255 } else if life_u < 0.46 { 170 } else { 85 };
        if life_u < 0.56 {
            outline_ellipse_pil_l8(out, icx - rx, icy - ry, icx + rx, icy + ry, outer_luma);
        } else {
            let fade_u = ((life_u - 0.56) / 0.44).min(1.0);
            let arc_span = (24.0 * (1.0 - fade_u).powf(1.25)).round().max(2.0);
            let mut a0 = rot;
            while a0 < rot + 360.0 {
                stroke_ellipse_arc_l8(out, icx as f64, icy as f64, rx as f64, ry as f64, a0, a0 + arc_span, 85);
                a0 += 36.0;
            }
        }
        if energy >= 0.85 && r > 5.5 && r < max_r * 0.66 {
            let rx2 = (r * 0.58).round() as i64;
            let ry2 = ((r * 0.58 * Y_SQUASH).round() as i64).max(1);
            if life_u < 0.44 {
                outline_ellipse_pil_l8(out, icx - rx2, icy - ry2, icx + rx2, icy + ry2, if life_u < 0.28 { 170 } else { 85 });
            } else {
                let in_u = ((life_u - 0.44) / 0.22).min(1.0);
                let in_span = (20.0 * (1.0 - in_u)).round().max(2.0);
                let mut a0 = rot + 18.0;
                while a0 < rot + 378.0 {
                    stroke_ellipse_arc_l8(out, icx as f64, icy as f64, rx2 as f64, ry2 as f64, a0, a0 + in_span, 85);
                    a0 += 45.0;
                }
            }
        }
        r += r_spd * (1.0 - 0.22 * life_u);
        if r < max_r {
            let wb = w_rip * 5;
            rip_sl[wb] = cx;
            rip_sl[wb + 1] = cy;
            rip_sl[wb + 2] = r;
            rip_sl[wb + 3] = max_r;
            rip_sl[wb + 4] = energy;
            w_rip += 1;
        }
    }
    nr = w_rip;

    // 5. Sub-pixel drifting lily pads with 3x3 BOX AA and viscous-spring collision
    if show_leaves != 0 && n_pads > 0 {
        let damp = (1.0 - dt_sec * 1.9).max(0.0);
        for pi in 0..n_pads {
            let pb = pi * 10;
            let rad_w = pad_sl[pb + 2];
            let rot_spd = pad_sl[pb + 4];
            let vx_p = pad_sl[pb + 5];
            let vph = pad_sl[pb + 6] + dt_sec * 0.65;
            let vy_b = pad_sl[pb + 8] * damp;
            let vx_b = pad_sl[pb + 9] * damp;
            let mut px_f = pad_sl[pb] + (vx_p + vx_b) * dt_sec;
            let mut py_f = pad_sl[pb + 1] + (vph.cos() * 0.72 + vy_b) * dt_sec;
            for ri in 0..nr {
                let rb = ri * 5;
                let ddx = px_f - rip_sl[rb];
                let ddy = (py_f - rip_sl[rb + 1]) / Y_SQUASH;
                let dist_r = ddx.hypot(ddy);
                if (dist_r - rip_sl[rb + 2]).abs() < 3.0 && dist_r > 1.0 {
                    px_f += (ddx / dist_r) * 0.55 * dt_sec;
                    py_f += (ddy / dist_r) * Y_SQUASH * 0.55 * dt_sec;
                }
            }
            let wrap_margin = rad_w + 4.0;
            if px_f > 128.0 + wrap_margin {
                px_f = -wrap_margin;
            } else if px_f < -wrap_margin {
                px_f = 128.0 + wrap_margin;
            }
            let ry_w = rad_w * Y_SQUASH;
            py_f = py_f.clamp(ry_w + 2.0, 62.0 - ry_w);
            pad_sl[pb] = px_f;
            pad_sl[pb + 1] = py_f;
            pad_sl[pb + 3] = (pad_sl[pb + 3] + rot_spd * dt_sec).rem_euclid(TWO_PI);
            pad_sl[pb + 6] = vph;
            pad_sl[pb + 8] = vy_b;
            pad_sl[pb + 9] = vx_b;
        }

        for _ in 0..2 {
            for i in 0..n_pads {
                for j in (i + 1)..n_pads {
                    let b1 = i * 10;
                    let b2 = j * 10;
                    let dx = pad_sl[b1] - pad_sl[b2];
                    let dy_w = (pad_sl[b1 + 1] - pad_sl[b2 + 1]) / Y_SQUASH;
                    let min_d = pad_sl[b1 + 2] + pad_sl[b2 + 2] + 1.2;
                    let dist = dx.hypot(dy_w);
                    if dist < min_d {
                        let (nx, ny_w) = if dist > 1e-4 { (dx / dist, dy_w / dist) } else { (1.0, 0.0) };
                        let push = (min_d - dist) * 0.52;
                        pad_sl[b1] += nx * push;
                        pad_sl[b2] -= nx * push;
                        pad_sl[b1 + 1] += ny_w * push * Y_SQUASH;
                        pad_sl[b2 + 1] -= ny_w * push * Y_SQUASH;

                        let vy1_w = (pad_sl[b1 + 6].cos() * 0.72 + pad_sl[b1 + 8]) / Y_SQUASH;
                        let vy2_w = (pad_sl[b2 + 6].cos() * 0.72 + pad_sl[b2 + 8]) / Y_SQUASH;
                        let rel_vn = (pad_sl[b1 + 5] - pad_sl[b2 + 5]) * nx + (vy1_w - vy2_w) * ny_w;
                        if rel_vn < 0.0 {
                            let imp = -0.68 * rel_vn;
                            pad_sl[b1 + 5] = (pad_sl[b1 + 5] + nx * imp).clamp(1.1, 3.8);
                            pad_sl[b2 + 5] = (pad_sl[b2 + 5] - nx * imp).clamp(1.1, 3.8);
                            let slide_dir = if ny_w >= 0.0 { 1.0 } else { -1.0 };
                            pad_sl[b1 + 8] = (pad_sl[b1 + 8] + (ny_w * imp + slide_dir * rel_vn.abs() * 0.25) * Y_SQUASH).clamp(-2.4, 2.4);
                            pad_sl[b2 + 8] = (pad_sl[b2 + 8] - (ny_w * imp + slide_dir * rel_vn.abs() * 0.25) * Y_SQUASH).clamp(-2.4, 2.4);
                            pad_sl[b1 + 4] = (pad_sl[b1 + 4] + nx * ny_w * 0.0025).clamp(-0.015, 0.015);
                            pad_sl[b2 + 4] = (pad_sl[b2 + 4] - nx * ny_w * 0.0025).clamp(-0.015, 0.015);
                        }
                        for &bc in &[b1, b2] {
                            let ry_c = pad_sl[bc + 2] * Y_SQUASH;
                            pad_sl[bc + 1] = pad_sl[bc + 1].clamp(ry_c + 2.0, 62.0 - ry_c);
                        }
                    }
                }
            }
        }

        // Comment (optimization): Analytic unit-ellipse + V-notch 3x3 BOX-AA test eliminates 172k f64 divisions/frame vs 20-vertex polygon ray-casting (~25x faster).
        const NOTCH_SLOPE: f64 = 0.442_613_23; // sin(0.36) / (cos(0.36) - 0.14)
        const SUB_OFF: [f64; 3] = [1.0 / 6.0, 0.5, 5.0 / 6.0];
        for pi in 0..n_pads {
            let pb = pi * 10;
            let px_f = pad_sl[pb];
            let py_f = pad_sl[pb + 1];
            let rad_w = pad_sl[pb + 2];
            let rot_rad = pad_sl[pb + 3];
            let has_flower = pad_sl[pb + 7] > 0.5;
            let ry_w = rad_w * Y_SQUASH;
            let inv_rw = 1.0 / rad_w;
            let inv_ry = 1.0 / ry_w;
            let (sin_r, cos_r) = rot_rad.sin_cos();

            let pad_rx = (rad_w.ceil() as i32) + 2;
            let pad_ry = (ry_w.ceil() as i32) + 2;
            let xa = ((px_f.floor() as i32) - pad_rx).max(0);
            let xb = ((px_f.floor() as i32) + pad_rx).min(127);
            let ya = ((py_f.floor() as i32) - pad_ry).max(0);
            let yb = ((py_f.floor() as i32) + pad_ry).min(63);

            for y in ya..=yb {
                let yf = y as f64;
                for x in xa..=xb {
                    let xf = x as f64;
                    let mut sum_v = 0u32;
                    for &oy in &SUB_OFF {
                        let py_s = yf + oy;
                        let dy = py_s - py_f;
                        let uy = dy * inv_ry;
                        let uy2 = uy * uy;
                        if uy2 > 1.05 {
                            continue;
                        }
                        let fdy = dy * (1.0 / 0.933333);
                        let fdy2 = fdy * fdy;
                        for &ox in &SUB_OFF {
                            let px_s = xf + ox;
                            let dx = px_s - px_f;
                            if has_flower {
                                let fdx = dx * (1.0 / 1.2);
                                if fdx * fdx + fdy2 <= 1.0 {
                                    sum_v += 255;
                                    continue;
                                }
                            }
                            let ux = dx * inv_rw;
                            if ux * ux + uy2 <= 1.0 {
                                let lx = ux * cos_r + uy * sin_r;
                                let dx_n = lx - 0.14;
                                if dx_n <= 0.0 || (-ux * sin_r + uy * cos_r).abs() >= dx_n * NOTCH_SLOPE {
                                    sum_v += 85;
                                }
                            }
                        }
                    }
                    let avg_v = (sum_v / 9) as u8;
                    if avg_v >= 40 {
                        out[(y as usize) * 128 + (x as usize)] = avg_v;
                    }
                }
            }
        }
    }

    // 6. Airborne thrown pebbles (exact 8abca37 r=1 PIL circle)
    for pi in 0..np {
        let pb = pi * 5;
        let (sx0, sy0, tx, ty, u_fl) = (peb_sl[pb], peb_sl[pb + 1], peb_sl[pb + 2], peb_sl[pb + 3], peb_sl[pb + 4]);
        let cur_x = sx0 + (tx - sx0) * u_fl;
        let sh_y = sy0 + (ty - sy0) * u_fl;
        let cur_y = sh_y - (u_fl * PI).sin() * 10.0;
        set_px_l8(out, cur_x.round() as i32, sh_y.round() as i32, 85);
        let px = cur_x.round();
        let py = cur_y.round();
        fill_ellipse_pil_l8(out, px - 1.0, py - 1.0, px + 1.0, py + 1.0, 255);
    }

    // 7. Sparse natural raindrops (exact 8abca37 streak, splash radius & quiet cadence)
    if show_rain != 0 && !drops.is_null() && n_drops > 0 {
        let mut wind = if !wind_ptr.is_null() { *wind_ptr } else { 0.12 };
        let mut wind_t = if !wind_t_ptr.is_null() { *wind_t_ptr } else { 0.12 };
        let mut wind_cd = if !wind_cd_ptr.is_null() { *wind_cd_ptr - dt_sec } else { 0.0 };
        if wind_cd <= 0.0 {
            wind_t = rng.uniform(-0.22, 0.22);
            wind_cd = rng.uniform(4.5, 9.0);
        }
        wind += (wind_t - wind) * (dt_sec * 0.4).min(1.0);
        if !wind_ptr.is_null() { *wind_ptr = wind; }
        if !wind_t_ptr.is_null() { *wind_t_ptr = wind_t; }
        if !wind_cd_ptr.is_null() { *wind_cd_ptr = wind_cd; }

        let drp_sl = std::slice::from_raw_parts_mut(drops, n_drops * 7);
        for di in 0..n_drops {
            let db = di * 7;
            if drp_sl[db + 3] > 0.0 {
                drp_sl[db + 3] = (drp_sl[db + 3] - dt_sec).max(0.0);
                continue;
            }
            let vx_r = drp_sl[db + 5];
            let energy = drp_sl[db + 6];
            drp_sl[db] += drp_sl[db + 4] * vx_r * dt;
            drp_sl[db + 1] += drp_sl[db + 4] * dt;
            let dx = drp_sl[db].round() as i32;
            let dy = drp_sl[db + 1].round() as i32;
            if dy >= 0 {
                let tx_d = (drp_sl[db] - vx_r * 3.0).round() as i32;
                let ty_d = (drp_sl[db + 1] - 3.0).round().max(0.0) as i32;
                draw_line_l8(out, tx_d, ty_d, dx, dy.min(63), 170);
                set_px_l8(out, dx, dy, 255);
            }
            if drp_sl[db + 1] >= drp_sl[db + 2] {
                let cx_r = drp_sl[db].clamp(12.0, 116.0);
                let cy_r = drp_sl[db + 2];
                let max_r_splash = (rng.uniform(22.0, 35.0).floor()).clamp(22.0, 34.0);
                push_ripple(rip_sl, &mut nr, max_ripples, cx_r, cy_r, 2.0, max_r_splash, energy);
                for pi in 0..n_pads {
                    let pb = pi * 10;
                    let ddx_r = pad_sl[pb] - cx_r;
                    let ddy_r = (pad_sl[pb + 1] - cy_r) / Y_SQUASH;
                    let dist_r = ddx_r.hypot(ddy_r);
                    if dist_r < 30.0 {
                        let (nx_r, ny_r) = if dist_r > 0.5 {
                            (ddx_r / dist_r, ddy_r / dist_r)
                        } else {
                            (1.0, 0.0)
                        };
                        let imp_r = 0.60 * energy * (-dist_r / 15.0).exp();
                        pad_sl[pb + 9] = (pad_sl[pb + 9] + nx_r * imp_r).clamp(-2.2, 2.2);
                        pad_sl[pb + 8] = (pad_sl[pb + 8] + ny_r * imp_r * Y_SQUASH).clamp(-1.8, 1.8);
                    }
                }
                let r_roll = rng.next_f64();
                let quiet_s = if r_roll < 0.30 {
                    rng.uniform(0.18, 0.48)
                } else if r_roll < 0.75 {
                    rng.uniform(1.1, 2.4)
                } else {
                    rng.uniform(2.8, 4.8)
                };
                let nxt_ty = rng.uniform(16.0, 53.0).floor().clamp(16.0, 52.0);
                let nxt_tx = rng.uniform(20.0, 109.0).floor().clamp(20.0, 108.0);
                let nxt_y0 = rng.uniform(-12.0, -2.0).floor().clamp(-12.0, -3.0);
                let nxt_vx = wind + rng.uniform(-0.06, 0.06);
                let nxt_e = rng.uniform(0.65, 1.15);
                drp_sl[db] = nxt_tx - (nxt_ty - nxt_y0) * nxt_vx;
                drp_sl[db + 1] = nxt_y0;
                drp_sl[db + 2] = nxt_ty;
                drp_sl[db + 3] = quiet_s;
                drp_sl[db + 4] = rng.uniform(8.8, 11.2);
                drp_sl[db + 5] = nxt_vx;
                drp_sl[db + 6] = nxt_e;
            }
        }
    }

    if !n_ripples.is_null() { *n_ripples = nr; }
    if !n_pebbles.is_null() { *n_pebbles = np; }
    if !n_dangers.is_null() { *n_dangers = nd; }
}

#[no_mangle]
pub unsafe extern "C" fn dock_downsample_24x18_to_16x12(
    src_432: *const u8,
    dst_192: *mut u8,
) {
    if src_432.is_null() || dst_192.is_null() {
        return;
    }
    let src = std::slice::from_raw_parts(src_432, 24 * 18);
    let dst = std::slice::from_raw_parts_mut(dst_192, 16 * 12);
    for dy in 0..12usize {
        let sy = (((dy as f64) + 0.5) * 1.5 - 0.5).clamp(0.0, 17.0);
        let y0 = sy.floor() as usize;
        let y1 = (y0 + 1).min(17);
        let fy = sy - (y0 as f64);
        for dx in 0..16usize {
            let sx = (((dx as f64) + 0.5) * 1.5 - 0.5).clamp(0.0, 23.0);
            let x0 = sx.floor() as usize;
            let x1 = (x0 + 1).min(23);
            let fx = sx - (x0 as f64);
            let v00 = src[y0 * 24 + x0] as f64;
            let v10 = src[y0 * 24 + x1] as f64;
            let v01 = src[y1 * 24 + x0] as f64;
            let v11 = src[y1 * 24 + x1] as f64;
            let top = v00 * (1.0 - fx) + v10 * fx;
            let bot = v01 * (1.0 - fx) + v11 * fx;
            let interp = (top * (1.0 - fy) + bot * fy).round();
            dst[dy * 16 + dx] = ((interp * 0.58) as i32).clamp(0, 255) as u8;
        }
    }
}

#[no_mangle]
pub unsafe extern "C" fn dock_begin_gray_l8(
    side_boxes_i32: *const i32,
    n_side: usize,
    out_l8_8192: *mut u8,
) {
    if out_l8_8192.is_null() {
        return;
    }
    let out = std::slice::from_raw_parts_mut(out_l8_8192, 8192);
    out.fill(0);
    if !side_boxes_i32.is_null() && n_side > 0 {
        let sb = std::slice::from_raw_parts(side_boxes_i32, n_side * 4);
        for i in 0..n_side {
            let b = i * 4;
            let x0 = sb[b].clamp(0, 127) as usize;
            let y0 = sb[b + 1].clamp(0, 63) as usize;
            let x1 = sb[b + 2].clamp(0, 127) as usize;
            let y1 = sb[b + 3].clamp(0, 63) as usize;
            if x1 >= x0 && y1 >= y0 {
                out[y0 * 128 + x0..=y0 * 128 + x1].fill(89);
                out[y1 * 128 + x0..=y1 * 128 + x1].fill(89);
                for ry in (y0 + 1)..y1 {
                    let r_off = ry * 128;
                    out[r_off + x0] = 89;
                    out[r_off + x1] = 89;
                }
            }
        }
    }
}

#[no_mangle]
pub unsafe extern "C" fn dock_blit_patch_l8(
    gx: i32,
    gy: i32,
    gw: i32,
    gh: i32,
    patch_ptr: *const u8,
    out_l8_8192: *mut u8,
) {
    if patch_ptr.is_null() || out_l8_8192.is_null() || gw <= 0 || gh <= 0 {
        return;
    }
    let cx0 = gx.max(0);
    let cy0 = gy.max(0);
    let cx1 = (gx + gw).min(128);
    let cy1 = (gy + gh).min(64);
    let cw = cx1 - cx0;
    if cw <= 0 || cy1 <= cy0 {
        return;
    }
    let out = std::slice::from_raw_parts_mut(out_l8_8192, 8192);
    let patch = std::slice::from_raw_parts(patch_ptr, (gw * gh) as usize);
    let sx0 = (cx0 - gx) as usize;
    let uw = gw as usize;
    let ucw = cw as usize;
    for ry in cy0..cy1 {
        let s_off = ((ry - gy) as usize) * uw + sx0;
        let d_off = (ry as usize) * 128 + (cx0 as usize);
        out[d_off..d_off + ucw].copy_from_slice(&patch[s_off..s_off + ucw]);
    }
}

#[inline]
fn get_px_1bit(buf: &[u8], x: i32, y: i32) -> bool {
    if (0..128).contains(&x) && (0..64).contains(&y) {
        let ux = x as usize;
        let uy = y as usize;
        (buf[uy * 16 + (ux >> 3)] & (0x80u8 >> (ux & 7))) != 0
    } else {
        false
    }
}

fn draw_rect_outline_1bit(buf: &mut [u8], x0: i32, y0: i32, x1: i32, y1: i32) {
    draw_line_1bit(buf, x0, y0, x1, y0);
    draw_line_1bit(buf, x0, y1, x1, y1);
    draw_line_1bit(buf, x0, y0, x0, y1);
    draw_line_1bit(buf, x1, y0, x1, y1);
}

#[no_mangle]
pub unsafe extern "C" fn blend_transition_1bit(
    kind_id: i32,
    p_tr: f64,
    cur_1024: *const u8,
    prev_1024: *const u8,
    out_1024: *mut u8,
) {
    if cur_1024.is_null() || prev_1024.is_null() || out_1024.is_null() {
        return;
    }
    let cur = std::slice::from_raw_parts(cur_1024, 1024);
    let prev = std::slice::from_raw_parts(prev_1024, 1024);
    let out = std::slice::from_raw_parts_mut(out_1024, 1024);
    let p = p_tr.clamp(0.0, 1.0);

    match kind_id {
        1 => {
            // Comment (optimization): Byte-wise 4x4 Bayer mask blend processes 8 pixels per CPU op (128 ops total vs 8,192 Python pixel-access calls).
            const BAYER: [[u8; 4]; 4] = [
                [0, 8, 2, 10],
                [12, 4, 14, 6],
                [3, 11, 1, 9],
                [15, 7, 13, 5],
            ];
            let thresh = (p * 16.0).round().clamp(0.0, 16.0) as u8;
            for y in 0..64usize {
                let brow = BAYER[y & 3];
                let mut prev_mask = 0u8;
                for bit in 0..8usize {
                    if brow[bit & 3] >= thresh {
                        prev_mask |= 0x80u8 >> bit;
                    }
                }
                let row_off = y * 16;
                for bx in 0..16usize {
                    let idx = row_off + bx;
                    out[idx] = (prev[idx] & prev_mask) | (cur[idx] & !prev_mask);
                }
            }
        }
        2 => {
            // 'curtain': top-down wipe with crisp 1px horizontal divider
            let split_y = (p * 64.0).round().clamp(0.0, 64.0) as usize;
            let split_b = split_y * 16;
            out[..split_b].copy_from_slice(&cur[..split_b]);
            if split_b < 1024 {
                out[split_b..].copy_from_slice(&prev[split_b..]);
            }
            if (1..63).contains(&split_y) {
                out[split_b..split_b + 16].fill(0xFF);
            }
        }
        3 => {
            // 'zoom': RecentApp 72x36 center card expanding smoothly to 128x64
            out.copy_from_slice(prev);
            let cw = ((72.0 + (128.0 - 72.0) * p).round() as i32).clamp(72, 128);
            let ch = ((36.0 + (64.0 - 36.0) * p).round() as i32).clamp(36, 64);
            let cx0 = ((128 - cw) / 2).max(0);
            let cy0 = ((15.0 * (1.0 - p)).round() as i32).max(0);
            for dy in 0..ch {
                let dst_y = cy0 + dy;
                if !(0..64).contains(&dst_y) {
                    continue;
                }
                let src_y = (((dy * 2 + 1) * 64) / (ch * 2)).clamp(0, 63);
                for dx in 0..cw {
                    let dst_x = cx0 + dx;
                    if !(0..128).contains(&dst_x) {
                        continue;
                    }
                    let src_x = (((dx * 2 + 1) * 128) / (cw * 2)).clamp(0, 127);
                    let ux = dst_x as usize;
                    let uy = dst_y as usize;
                    let mask = 0x80u8 >> (ux & 7);
                    if get_px_1bit(cur, src_x, src_y) {
                        out[uy * 16 + (ux >> 3)] |= mask;
                    } else {
                        out[uy * 16 + (ux >> 3)] &= !mask;
                    }
                }
            }
            if cw < 126 || ch < 62 {
                draw_rect_outline_1bit(out, cx0, cy0, (cx0 + cw - 1).min(127), (cy0 + ch - 1).min(63));
            }
        }
        _ => {
            // 'iris': center-expanding rectangular portal frame
            out.copy_from_slice(prev);
            let hw = (p * 64.0).round() as i32;
            let hh = (p * 32.0).round() as i32;
            let ix0 = 64 - hw;
            let ix1 = 64 + hw;
            let iy0 = 32 - hh;
            let iy1 = 32 + hh;
            let xa = ix0.max(0);
            let xb = ix1.min(128);
            let ya = iy0.max(0);
            let yb = iy1.min(64);
            for y in ya..yb {
                let uy = y as usize;
                for x in xa..xb {
                    let ux = x as usize;
                    let mask = 0x80u8 >> (ux & 7);
                    if (cur[uy * 16 + (ux >> 3)] & mask) != 0 {
                        out[uy * 16 + (ux >> 3)] |= mask;
                    } else {
                        out[uy * 16 + (ux >> 3)] &= !mask;
                    }
                }
            }
            if (3..63).contains(&hw) && (3..31).contains(&hh) {
                draw_rect_outline_1bit(out, ix0, iy0, ix1 - 1, iy1 - 1);
            }
        }
    }
}

#[no_mangle]
pub unsafe extern "C" fn resize_l8_box(
    src_ptr: *const u8,
    src_w: usize,
    src_h: usize,
    dst_w: usize,
    dst_h: usize,
    out_ptr: *mut u8,
) {
    if src_ptr.is_null() || out_ptr.is_null() || src_w == 0 || src_h == 0 || dst_w == 0 || dst_h == 0 {
        return;
    }
    let src = std::slice::from_raw_parts(src_ptr, src_w * src_h);
    let out = std::slice::from_raw_parts_mut(out_ptr, dst_w * dst_h);
    for dy in 0..dst_h {
        let sy0 = (dy * src_h) / dst_h;
        let sy1 = (((dy + 1) * src_h + dst_h - 1) / dst_h).min(src_h).max(sy0 + 1);
        for dx in 0..dst_w {
            let sx0 = (dx * src_w) / dst_w;
            let sx1 = (((dx + 1) * src_w + dst_w - 1) / dst_w).min(src_w).max(sx0 + 1);
            let mut sum = 0u32;
            let mut cnt = 0u32;
            for sy in sy0..sy1 {
                let roff = sy * src_w;
                for sx in sx0..sx1 {
                    sum += src[roff + sx] as u32;
                    cnt += 1;
                }
            }
            out[dy * dst_w + dx] = ((sum + (cnt >> 1)) / cnt.max(1)) as u8;
        }
    }
}

#[no_mangle]
pub unsafe extern "C" fn render_analog_clock_1bit(
    hr_a: f64,
    min_a: f64,
    sec_a: f64,
    show_sec_hand: u8,
    out_1bit_1024: *mut u8,
) {
    if out_1bit_1024.is_null() {
        return;
    }
    let out = std::slice::from_raw_parts_mut(out_1bit_1024, 1024);
    out.fill(0);
    let (cx, cy, r) = (32i32, 25i32, 22i32);

    // Midpoint 1px circle outline at (32, 25), r=22
    let mut x = r;
    let mut y = 0i32;
    let mut err = 1 - r;
    while x >= y {
        for &(px, py) in &[
            (cx + x, cy + y), (cx + y, cy + x), (cx - y, cy + x), (cx - x, cy + y),
            (cx - x, cy - y), (cx - y, cy - x), (cx + y, cy - x), (cx + x, cy - y),
        ] {
            set_px_1bit(out, px, py);
        }
        y += 1;
        if err < 0 {
            err += 2 * y + 1;
        } else {
            x -= 1;
            err += 2 * (y - x) + 1;
        }
    }

    // 12 radial hour ticks
    for tick in 0..12 {
        let ang = (tick as f64) * (std::f64::consts::PI / 6.0);
        let (sa, ca) = ang.sin_cos();
        let x0 = (32.0 + sa * 19.0) as i32;
        let y0 = (25.0 - ca * 19.0) as i32;
        let x1 = (32.0 + sa * 22.0) as i32;
        let y1 = (25.0 - ca * 22.0) as i32;
        draw_line_1bit(out, x0, y0, x1, y1);
    }

    // 2px-wide hour hand + 1px minute/second hands
    let hx = (32.0 + hr_a.sin() * 11.0) as i32;
    let hy = (25.0 - hr_a.cos() * 11.0) as i32;
    draw_line_1bit(out, cx, cy, hx, hy);
    if (hx - cx).abs() < (hy - cy).abs() {
        draw_line_1bit(out, cx + 1, cy, hx + 1, hy);
    } else {
        draw_line_1bit(out, cx, cy + 1, hx, hy + 1);
    }
    draw_line_1bit(out, cx, cy, (32.0 + min_a.sin() * 16.0) as i32, (25.0 - min_a.cos() * 16.0) as i32);
    if show_sec_hand != 0 {
        draw_line_1bit(out, cx, cy, (32.0 + sec_a.sin() * 19.0) as i32, (25.0 - sec_a.cos() * 19.0) as i32);
    }
}

#[inline]
fn fill_rect_1bit(buf: &mut [u8], x0: i32, y0: i32, x1: i32, y1: i32) {
    let xa = x0.min(x1).max(0);
    let xb = x0.max(x1).min(127);
    let ya = y0.min(y1).max(0);
    let yb = y0.max(y1).min(63);
    for y in ya..=yb {
        for x in xa..=xb {
            set_px_1bit(buf, x, y);
        }
    }
}

#[inline]
fn outline_rect_1bit(buf: &mut [u8], x0: i32, y0: i32, x1: i32, y1: i32) {
    draw_line_1bit(buf, x0, y0, x1, y0);
    draw_line_1bit(buf, x1, y0, x1, y1);
    draw_line_1bit(buf, x1, y1, x0, y1);
    draw_line_1bit(buf, x0, y1, x0, y0);
}

fn outline_ellipse_pil_1bit(buf: &mut [u8], mut x0: i64, mut y0: i64, mut x1: i64, mut y1: i64) {
    let mut a = (x1 - x0).abs();
    let b = (y1 - y0).abs();
    let mut b1 = b & 1;
    let mut dx = 4 * (1 - a) * b * b;
    let mut dy = 4 * (b1 + 1) * a * a;
    let mut err = dx + dy + b1 * a * a;
    if x0 > x1 {
        x0 = x1;
        x1 += a;
    }
    if y0 > y1 {
        y0 = y1;
    }
    y0 += (b + 1) / 2;
    y1 = y0 - b1;
    a = 8 * a * a;
    b1 = 8 * b * b;
    loop {
        set_px_1bit(buf, x1 as i32, y0 as i32);
        set_px_1bit(buf, x0 as i32, y0 as i32);
        set_px_1bit(buf, x0 as i32, y1 as i32);
        set_px_1bit(buf, x1 as i32, y1 as i32);
        let e2 = 2 * err;
        if e2 <= dy {
            y0 += 1;
            y1 -= 1;
            dy += a;
            err += dy;
        }
        if e2 >= dx || 2 * err > dy {
            x0 += 1;
            x1 -= 1;
            dx += b1;
            err += dx;
        }
        if x0 > x1 {
            break;
        }
    }
    while y0 - y1 <= b {
        set_px_1bit(buf, (x0 - 1) as i32, y0 as i32);
        set_px_1bit(buf, (x1 + 1) as i32, y0 as i32);
        set_px_1bit(buf, (x0 - 1) as i32, y1 as i32);
        set_px_1bit(buf, (x1 + 1) as i32, y1 as i32);
        y0 += 1;
        y1 -= 1;
    }
}

#[allow(clippy::too_many_arguments)]
#[no_mangle]
pub unsafe extern "C" fn step_bounce_1bit(
    x_ptr: *mut f64,
    y_ptr: *mut f64,
    vx_ptr: *mut f64,
    vy_ptr: *mut f64,
    bw: i32,
    bh: i32,
    shape_ptr: *mut i32,
    flash_ptr: *mut f64,
    corners_ptr: *mut i32,
    walls_ptr: *mut i32,
    dt: f64,
    out_1bit_1024: *mut u8,
) -> i32 {
    if x_ptr.is_null()
        || y_ptr.is_null()
        || vx_ptr.is_null()
        || vy_ptr.is_null()
        || shape_ptr.is_null()
        || flash_ptr.is_null()
        || corners_ptr.is_null()
        || walls_ptr.is_null()
        || out_1bit_1024.is_null()
    {
        return 0;
    }
    let out = std::slice::from_raw_parts_mut(out_1bit_1024, 1024);
    out.fill(0);

    let mut x = *x_ptr + (*vx_ptr) * dt;
    let mut y = *y_ptr + (*vy_ptr) * dt;
    let mut vx = *vx_ptr;
    let mut vy = *vy_ptr;
    let max_x = (127 - bw) as f64;
    let max_y = (63 - bh) as f64;
    let mut hit_x = false;
    let mut hit_y = false;
    if x <= 0.0 {
        x = 0.0;
        vx = vx.abs();
        hit_x = true;
    } else if x >= max_x {
        x = max_x;
        vx = -vx.abs();
        hit_x = true;
    }
    if y <= 0.0 {
        y = 0.0;
        vy = vy.abs();
        hit_y = true;
    } else if y >= max_y {
        y = max_y;
        vy = -vy.abs();
        hit_y = true;
    }

    let mut shape = *shape_ptr;
    let mut flash = *flash_ptr;
    if hit_x && hit_y {
        *corners_ptr += 1;
        *walls_ptr += 1;
        shape = (shape + 1).rem_euclid(3);
        flash = 4.0;
    } else if hit_x || hit_y {
        *walls_ptr += 1;
        if (x <= 1.5 || x >= max_x - 1.5) && (y <= 1.5 || y >= max_y - 1.5) {
            *corners_ptr += 1;
            flash = 4.0;
        }
    }

    *x_ptr = x;
    *y_ptr = y;
    *vx_ptr = vx;
    *vy_ptr = vy;
    *shape_ptr = shape;

    let bx = x as i32;
    let by = y as i32;
    if flash > 0.0 {
        *flash_ptr = (flash - dt).max(0.0);
        fill_rect_1bit(out, bx, by, bx + bw, by + bh);
        return 1; // caller stamps cached "HIT!" text mask at (bx+3, by+1)
    }
    *flash_ptr = 0.0;
    if shape == 0 {
        outline_rect_1bit(out, bx, by, bx + bw, by + bh);
        return 2; // caller stamps cached "VIP" text mask at (bx+4, by+1)
    } else if shape == 1 {
        let mx = bx + bw / 2;
        let my = by + bh / 2;
        draw_line_1bit(out, mx, by, bx + bw, my);
        draw_line_1bit(out, bx + bw, my, mx, by + bh);
        draw_line_1bit(out, mx, by + bh, bx, my);
        draw_line_1bit(out, bx, my, mx, by);
    } else {
        outline_ellipse_pil_1bit(out, bx as i64, by as i64, (bx + bw) as i64, (by + bh) as i64);
        set_px_1bit(out, bx + bw / 2, by + bh / 2);
    }
    0
}

#[no_mangle]
pub unsafe extern "C" fn render_power_wave_1bit(
    c_vals: *const f64,
    n_vals: usize,
    out_1bit_1024: *mut u8,
) {
    if out_1bit_1024.is_null() {
        return;
    }
    let out = std::slice::from_raw_parts_mut(out_1bit_1024, 1024);
    out.fill(0);
    fill_rect_1bit(out, 0, 0, 127, 11);
    let (gx1, gy1, gx2, gy2) = (2i32, 13i32, 125i32, 50i32);
    outline_rect_1bit(out, gx1, gy1, gx2, gy2);
    if c_vals.is_null() || n_vals < 2 {
        return;
    }
    let vals = std::slice::from_raw_parts(c_vals, n_vals);
    let mut c_lo = vals[0];
    let mut c_hi = vals[0];
    for &v in &vals[1..] {
        if v < c_lo {
            c_lo = v;
        }
        if v > c_hi {
            c_hi = v;
        }
    }
    let span = (c_hi - c_lo).max(40.0);
    let mid = (c_hi + c_lo) * 0.5;
    let lo_b = mid - span * 0.55;
    let hi_b = mid + span * 0.55;
    let denom = (hi_b - lo_b).max(1.0);
    let w_px = (gx2 - gx1 - 2) as f64;
    let h_px = (gy2 - gy1 - 2) as f64;
    let inv_n = 1.0 / ((n_vals - 1).max(1) as f64);

    let mut prev_x = 0i32;
    let mut prev_y = 0i32;
    for (idx, &c_val) in vals.iter().enumerate() {
        let px = gx1 + 1 + ((idx as f64) * inv_n * w_px) as i32;
        let norm = ((c_val - lo_b) / denom).clamp(0.0, 1.0);
        let py = gy2 - 1 - (norm * h_px) as i32;
        if idx > 0 {
            draw_line_1bit(out, prev_x, prev_y, px, py);
        }
        prev_x = px;
        prev_y = py;
    }
}

#[no_mangle]
pub unsafe extern "C" fn render_mic_bins_1bit(
    bins: *const i32,
    n_bins: usize,
    max_h: i32,
    draw_vu: u8,
    vu_l: f64,
    vu_r: f64,
    out_1bit_1024: *mut u8,
) {
    if out_1bit_1024.is_null() {
        return;
    }
    let out = std::slice::from_raw_parts_mut(out_1bit_1024, 1024);
    out.fill(0);
    fill_rect_1bit(out, 0, 0, 127, 11);
    if draw_vu != 0 {
        let lw = ((vu_l * 54.0).max(1.0) as i32).min(58);
        let rw = ((vu_r * 54.0).max(1.0) as i32).min(58);
        fill_rect_1bit(out, 2, 13, 2 + lw, 15);
        fill_rect_1bit(out, 66, 13, 66 + rw, 15);
    }
    if !bins.is_null() && n_bins > 0 {
        let b_sl = std::slice::from_raw_parts(bins, n_bins);
        for (i, &bh_raw) in b_sl.iter().enumerate() {
            let bx = 3 + (i as i32) * 6;
            if bx > 123 {
                break;
            }
            let bh = if max_h > 0 { bh_raw.min(max_h).max(0) } else { bh_raw.max(0) };
            fill_rect_1bit(out, bx, 49 - bh, bx + 4, 49);
        }
    }
}

#[no_mangle]
pub unsafe extern "C" fn render_ir_logic_1bit(
    pulses: *const i32,
    n_pulses: usize,
    pan_us: i32,
    zoom_us: i32,
    out_1bit_1024: *mut u8,
) {
    if out_1bit_1024.is_null() {
        return;
    }
    let out = std::slice::from_raw_parts_mut(out_1bit_1024, 1024);
    out.fill(0);
    fill_rect_1bit(out, 0, 0, 127, 11);
    let (x1, y_hi, x2, y_lo) = (2i32, 16i32, 125i32, 44i32);
    outline_rect_1bit(out, x1 - 1, y_hi - 3, x2 + 1, y_lo + 4);
    if pulses.is_null() || n_pulses == 0 {
        return;
    }
    let p_sl = std::slice::from_raw_parts(pulses, n_pulses);
    let w_px = (x2 - x1) as f64;
    let t_start = pan_us as i64;
    let span = zoom_us.max(1000) as i64;
    let t_end = t_start + span;
    let inv_span = 1.0 / (span as f64);
    let mut t_cur = 0i64;
    let mut prev_y = y_lo;
    for &p in p_sl {
        let dur = (p.unsigned_abs().min(15000)) as i64;
        let seg_s = t_cur;
        let seg_e = t_cur + dur;
        t_cur = seg_e;
        let y_lvl = if p > 0 { y_hi } else { y_lo };
        if seg_e <= t_start {
            prev_y = y_lvl;
            continue;
        }
        if seg_s >= t_end {
            break;
        }
        let u0 = (((seg_s - t_start) as f64) * inv_span).clamp(0.0, 1.0);
        let u1 = (((seg_e - t_start) as f64) * inv_span).clamp(0.0, 1.0);
        let px0 = x1 + (u0 * w_px) as i32;
        let px1 = x1 + (u1 * w_px) as i32;
        if y_lvl != prev_y {
            draw_line_1bit(out, px0, prev_y, px0, y_lvl);
        }
        draw_line_1bit(out, px0, y_lvl, px1.max(px0), y_lvl);
        prev_y = y_lvl;
    }
}

#[no_mangle]
pub unsafe extern "C" fn render_ble_radar_1bit(
    rssi: i32,
    ang: f64,
    hist: *const f64,
    n_hist: usize,
    out_1bit_1024: *mut u8,
) {
    if out_1bit_1024.is_null() {
        return;
    }
    let out = std::slice::from_raw_parts_mut(out_1bit_1024, 1024);
    out.fill(0);
    fill_rect_1bit(out, 0, 0, 127, 11);
    let (cx, cy) = (24i64, 31i64);
    for r in [6i64, 12, 17] {
        outline_ellipse_pil_1bit(out, cx - r, cy - r, cx + r, cy + r);
    }
    let blip_r = (((rssi.abs() as f64) - 38.0) * 0.35).clamp(1.0, 16.0) as i32;
    let bx = (cx as f64 + ang.cos() * (blip_r as f64)) as i32;
    let by = (cy as f64 + ang.sin() * (blip_r as f64)) as i32;
    fill_rect_1bit(out, bx - 1, by - 1, bx + 1, by + 1);
    if !hist.is_null() && n_hist >= 2 {
        let h_sl = std::slice::from_raw_parts(hist, n_hist);
        for hi in 0..(n_hist - 1) {
            let x0 = 46 + (hi as i32) * 2;
            if x0 + 2 > 125 {
                break;
            }
            let y0 = 48 - ((((h_sl[hi] + 95.0) / 55.0).clamp(0.0, 1.0)) * 11.0) as i32;
            let y1 = 48 - ((((h_sl[hi + 1] + 95.0) / 55.0).clamp(0.0, 1.0)) * 11.0) as i32;
            draw_line_1bit(out, x0, y0, x0 + 2, y1);
        }
    }
}

#[allow(clippy::too_many_arguments)]
#[no_mangle]
pub unsafe extern "C" fn render_pitch_silk_1bit(
    in_out_1bit_1024: *mut u8,
    bins20: *const f64,
    f0_hz: f64,
    ph: f64,
    harmonics: i32,
    show_live: u8,
    x1: i32,
    y_top: i32,
    x2: i32,
    y_bot: i32,
    bar_style_id: i32, // 0=solid, 1=led, 2=hollow, 3=shaded
    out_rects_i32: *mut i32,
    max_rects: usize,
) -> usize {
    if in_out_1bit_1024.is_null() {
        return 0;
    }
    let fb = std::slice::from_raw_parts_mut(in_out_1bit_1024, 1024);
    let mid_y = ((y_top + y_bot) as f64) * 0.5;
    let half_h = (((y_bot - y_top) as f64) * 0.48).max(3.0);
    let w_cols = (x2 - x1).max(12);
    let mid_yi = mid_y.round() as i32;

    let mut b = [0.0f64; 20];
    if !bins20.is_null() {
        let sl = std::slice::from_raw_parts(bins20, 20);
        b.copy_from_slice(sl);
    }
    let mut pk_all = 0.0f64;
    let mut pk_i = 0usize;
    if show_live != 0 {
        for (i, &v) in b.iter().enumerate() {
            if v > pk_all {
                pk_all = v;
                pk_i = i;
            }
        }
    }

    let mut cyc_f0 = 0.0f64;
    let mut max_cyc = 3.5f64;
    let mut hi_e = 0.0f64;
    let mut amp_env = 0.0f64;
    let is_active = show_live != 0 && pk_all > 0.008;
    if is_active {
        let h_scale = ((harmonics as f64) / 12.0).clamp(0.75, 1.15);
        max_cyc = (((w_cols as f64) / 5.2) * h_scale).clamp(3.5, 25.0);
        let mut pk_2_20 = 0.0f64;
        for &v in &b[2..20] {
            if v > pk_2_20 {
                pk_2_20 = v;
            }
        }
        if f0_hz > 15.0 {
            cyc_f0 = (f0_hz * 0.0367 * h_scale).clamp(0.30, max_cyc);
        } else if b[0] > 0.10 && pk_2_20 < 0.05 {
            cyc_f0 = 0.24;
        } else {
            cyc_f0 = 0.85 + (max_cyc - 0.85) * (((pk_i as f64) / 19.0).powf(1.35));
        }
        for &v in &b[13..20] {
            if v > hi_e {
                hi_e = v;
            }
        }
        amp_env = (pk_all * 1.05).min(1.0);
    }

    let two_pi = 2.0 * std::f64::consts::PI;
    let inv_w = 1.0 / (w_cols as f64);
    let mut prev_hi: Option<i32> = None;
    let mut prev_lo: Option<i32> = None;
    let mut n_rects = 0usize;

    for col_i in 0..=w_cols {
        let rv = if !is_active {
            0.0
        } else {
            let u = (col_i as f64) * inv_w;
            let mut v = (two_pi * cyc_f0 * u - ph * 0.65).sin();
            if hi_e > 0.15 && cyc_f0 < max_cyc * 0.65 {
                v = v * 0.72 + 0.35 * hi_e * (two_pi * max_cyc * u + ph * 1.1).sin();
            }
            v * amp_env
        };
        let px = x1 + col_i;
        let sig = rv.clamp(-1.0, 1.0);
        let y_up = (mid_y - sig * half_h).clamp(y_top as f64, y_bot as f64).round() as i32;
        let y_dn = (mid_y + sig * half_h * 0.62).clamp(y_top as f64, y_bot as f64).round() as i32;

        if bar_style_id == 3 && (col_i & 1) == 0 {
            let (ya, yb) = if y_up <= mid_yi { (y_up, mid_yi) } else { (mid_yi, y_up) };
            if yb - ya >= 2 && !out_rects_i32.is_null() && n_rects < max_rects {
                let ro = n_rects * 5;
                *out_rects_i32.add(ro) = px;
                *out_rects_i32.add(ro + 1) = ya;
                *out_rects_i32.add(ro + 2) = x2.min(px + 1);
                *out_rects_i32.add(ro + 3) = yb;
                *out_rects_i32.add(ro + 4) = col_i;
                n_rects += 1;
            }
        }

        if bar_style_id == 1 {
            if (col_i & 1) == 0 {
                set_px_1bit(fb, px, y_up);
            }
        } else {
            if let Some(p_hi) = prev_hi {
                draw_line_1bit(fb, px - 1, p_hi, px, y_up);
            } else {
                set_px_1bit(fb, px, y_up);
            }
            if bar_style_id == 2 || bar_style_id == 3 {
                if let Some(p_lo) = prev_lo {
                    draw_line_1bit(fb, px - 1, p_lo, px, y_dn);
                } else {
                    set_px_1bit(fb, px, y_dn);
                }
            }
        }
        prev_hi = Some(y_up);
        prev_lo = Some(y_dn);
    }
    n_rects
}

fn parse_ir_raw_bytes(raw: &[u8], out: &mut Vec<i32>) {
    let n = raw.len();
    let mut i = 0usize;
    while i < n {
        while i < n && raw[i].is_ascii_whitespace() {
            i += 1;
        }
        if i >= n {
            break;
        }
        let s = i;
        while i < n && !raw[i].is_ascii_whitespace() {
            i += 1;
        }
        let tok = &raw[s..i];
        if (tok.eq_ignore_ascii_case(b"pulse") || tok.eq_ignore_ascii_case(b"space")) && i < n {
            let sign = if tok[0] == b'p' || tok[0] == b'P' { 1i32 } else { -1i32 };
            while i < n && raw[i].is_ascii_whitespace() {
                i += 1;
            }
            let ns = i;
            while i < n && !raw[i].is_ascii_whitespace() {
                i += 1;
            }
            let ntok = &raw[ns..i];
            if !ntok.is_empty() && ntok.iter().all(|c| c.is_ascii_digit()) {
                if let Ok(st) = std::str::from_utf8(ntok) {
                    if let Ok(v) = st.parse::<i32>() {
                        out.push(sign * v);
                    }
                }
            }
        } else if tok.len() >= 2 && (tok[0] == b'+' || tok[0] == b'-') && tok[1..].iter().all(|c| c.is_ascii_digit()) {
            let sign = if tok[0] == b'+' { 1i32 } else { -1i32 };
            if let Ok(st) = std::str::from_utf8(&tok[1..]) {
                if let Ok(v) = st.parse::<i32>() {
                    out.push(sign * v);
                }
            }
        }
    }
}

fn clean_ir_slice(pulses: &[i32]) -> Vec<i32> {
    let mut v: Vec<i32> = pulses.to_vec();
    while !v.is_empty() {
        if v[0] < 0 {
            v.remove(0);
        } else if v[0] < 280 {
            v.remove(0);
            if !v.is_empty() && v[0] < 0 {
                v.remove(0);
            }
        } else {
            break;
        }
    }
    while !v.is_empty() {
        let last = *v.last().unwrap();
        if last < 0 {
            v.pop();
        } else if last < 280 {
            v.pop();
            if !v.is_empty() && *v.last().unwrap() < 0 {
                v.pop();
            }
        } else {
            break;
        }
    }
    v
}

fn ir_slices_match(a: &[i32], b: &[i32], tol: f64, min_abs_us: i32) -> bool {
    if a.is_empty() || a.len() != b.len() {
        return false;
    }
    for (&x, &y) in a.iter().zip(b.iter()) {
        if (x >= 0) != (y >= 0) {
            return false;
        }
        let vx = x.abs();
        let vy = y.abs();
        let allowed = (min_abs_us as f64).max((vx.max(vy) as f64) * tol);
        if ((vx - vy).abs() as f64) > allowed {
            return false;
        }
    }
    true
}

#[no_mangle]
pub unsafe extern "C" fn ir_parse_pulses(
    raw_ptr: *const u8,
    raw_len: usize,
    out_i32: *mut i32,
    max_out: usize,
) -> usize {
    if raw_ptr.is_null() || out_i32.is_null() || raw_len == 0 || max_out == 0 {
        return 0;
    }
    let raw = std::slice::from_raw_parts(raw_ptr, raw_len);
    let mut vec = Vec::with_capacity(128);
    parse_ir_raw_bytes(raw, &mut vec);
    let n = vec.len().min(max_out);
    std::ptr::copy_nonoverlapping(vec.as_ptr(), out_i32, n);
    n
}

#[no_mangle]
pub unsafe extern "C" fn ir_decode_protocol(
    pulses_ptr: *const i32,
    n_pulses: usize,
    out_ascii: *mut u8,
    out_cap: usize,
) -> usize {
    if out_ascii.is_null() || out_cap == 0 {
        return 0;
    }
    let write_str = |s: &str| -> usize {
        let bytes = s.as_bytes();
        let n = bytes.len().min(out_cap);
        std::ptr::copy_nonoverlapping(bytes.as_ptr(), out_ascii, n);
        n
    };
    if pulses_ptr.is_null() || n_pulses == 0 {
        return write_str("WAITING...");
    }
    let pulses = std::slice::from_raw_parts(pulses_ptr, n_pulses);
    let mut pairs: Vec<(i32, i32)> = Vec::with_capacity(n_pulses / 2 + 1);
    let mut i = 0usize;
    while i < n_pulses {
        if pulses[i] > 0 {
            let mk = pulses[i];
            let sp = if i + 1 < n_pulses && pulses[i + 1] < 0 {
                pulses[i + 1].abs()
            } else {
                25000
            };
            pairs.push((mk, sp));
            i += 2;
        } else {
            i += 1;
        }
    }
    if pairs.is_empty() {
        return write_str("WAITING...");
    }
    let (h_mk, h_sp) = pairs[0];
    if (7500..=10500).contains(&h_mk) && (1700..=2800).contains(&h_sp) && pairs.len() <= 3 {
        return write_str("NEC REPEAT");
    }
    if (7500..=10500).contains(&h_mk) && (3600..=5400).contains(&h_sp) && pairs.len() >= 33 {
        let mut bits = 0u32;
        for idx in 1..33 {
            if pairs[idx].1 > 1100 {
                bits |= 1u32 << (idx - 1);
            }
        }
        let addr = bits & 0xFFFF;
        let cmd = (bits >> 16) & 0xFF;
        return write_str(&format!("NEC {:04X}:{:02X}", addr, cmd));
    }
    if (3600..=5400).contains(&h_mk) && (3600..=5400).contains(&h_sp) && pairs.len() >= 33 {
        let mut bits = 0u32;
        for idx in 1..33 {
            if pairs[idx].1 > 1100 {
                bits |= 1u32 << (idx - 1);
            }
        }
        let addr = bits & 0xFFFF;
        let cmd = (bits >> 16) & 0xFF;
        return write_str(&format!("SAM {:04X}:{:02X}", addr, cmd));
    }
    if (1900..=2900).contains(&h_mk) && (350..=950).contains(&h_sp) && pairs.len() >= 12 {
        let nbits = 20usize.min(pairs.len() - 1);
        let mut bits = 0u32;
        for idx in 1..=nbits {
            if pairs[idx].0 > 900 {
                bits |= 1u32 << (idx - 1);
            }
        }
        let cmd = bits & 0x7F;
        let addr = bits >> 7;
        return write_str(&format!("SIRC {:02X}:{:02X} ({}b)", addr, cmd, nbits));
    }
    if (2100..=3200).contains(&h_mk) && (600..=1250).contains(&h_sp) && pairs.len() >= 10 {
        let mut sig = 0u32;
        for (idx, &(mk, sp)) in pairs[1..pairs.len().min(17)].iter().enumerate() {
            if mk > 650 || sp > 650 {
                sig |= 1u32 << idx;
            }
        }
        return write_str(&format!("RC6 0x{:04X} ({}p)", sig, pairs.len()));
    }
    if (600..=1950).contains(&h_mk)
        && pairs.len() >= 6
        && pairs[..6].iter().all(|&(m, _)| (450..=2200).contains(&m))
    {
        let mut sig = 0u32;
        for (idx, &(mk, sp)) in pairs[..pairs.len().min(14)].iter().enumerate() {
            if mk > 1300 || sp > 1300 {
                sig |= 1u32 << idx;
            }
        }
        return write_str(&format!("RC5 0x{:04X} ({}p)", sig, pairs.len()));
    }
    let tot_us: i64 = pairs.iter().map(|&(m, s)| (m as i64) + (s.min(10000) as i64)).sum();
    write_str(&format!("RAW {}p ({:.1}ms)", pairs.len(), (tot_us as f64) / 1000.0))
}

#[no_mangle]
pub unsafe extern "C" fn ir_clean_and_normalize(
    in_ptr: *const i32,
    n_in: usize,
    repeat_count: usize,
    out_i32: *mut i32,
    max_out: usize,
) -> usize {
    if in_ptr.is_null() || out_i32.is_null() || n_in == 0 || max_out == 0 {
        return 0;
    }
    let raw = std::slice::from_raw_parts(in_ptr, n_in);
    let cleaned = clean_ir_slice(raw);
    if repeat_count == 0 {
        let n = cleaned.len().min(max_out);
        std::ptr::copy_nonoverlapping(cleaned.as_ptr(), out_i32, n);
        return n;
    }
    let mut subframes: Vec<Vec<i32>> = Vec::new();
    let mut gaps: Vec<i32> = Vec::new();
    let mut cur: Vec<i32> = Vec::new();
    for &t in &cleaned {
        if t < 0 && (-t) >= 5500 {
            if !cur.is_empty() {
                subframes.push(clean_ir_slice(&cur));
                gaps.push(-t);
                cur.clear();
            }
        } else {
            cur.push(t);
        }
    }
    if !cur.is_empty() {
        subframes.push(clean_ir_slice(&cur));
    }
    let valid_subs: Vec<&Vec<i32>> = subframes
        .iter()
        .filter(|sf| sf.iter().filter(|&&x| x > 0).count() >= 8)
        .collect();
    if valid_subs.len() < 2 {
        let n = cleaned.len().min(max_out);
        std::ptr::copy_nonoverlapping(cleaned.as_ptr(), out_i32, n);
        return n;
    }
    let mut best_idx = 0usize;
    let mut best_len = 0usize;
    for (ci, &cand) in valid_subs.iter().enumerate() {
        let cnt = valid_subs
            .iter()
            .filter(|&&sf| ir_slices_match(cand, sf, 0.25, 200))
            .count();
        if cnt > best_len {
            best_len = cnt;
            best_idx = ci;
        }
    }
    if best_len < 2 {
        let n = cleaned.len().min(max_out);
        std::ptr::copy_nonoverlapping(cleaned.as_ptr(), out_i32, n);
        return n;
    }
    let rep = valid_subs[best_idx];
    gaps.sort_unstable();
    let med_gap = if gaps.is_empty() { 8000 } else { gaps[gaps.len() / 2] };
    let mut out_v: Vec<i32> = Vec::with_capacity(rep.len() * repeat_count + repeat_count);
    for r_i in 0..repeat_count {
        if r_i > 0 {
            out_v.push(-med_gap);
        }
        out_v.extend_from_slice(rep);
    }
    let n = out_v.len().min(max_out);
    std::ptr::copy_nonoverlapping(out_v.as_ptr(), out_i32, n);
    n
}

#[no_mangle]
pub unsafe extern "C" fn ir_tokens_fuzzy_match(
    a_ptr: *const i32,
    n_a: usize,
    b_ptr: *const i32,
    n_b: usize,
    tolerance: f64,
    min_abs_us: i32,
) -> u8 {
    if a_ptr.is_null() || b_ptr.is_null() || n_a == 0 || n_a != n_b {
        return 0;
    }
    let a = std::slice::from_raw_parts(a_ptr, n_a);
    let b = std::slice::from_raw_parts(b_ptr, n_b);
    if ir_slices_match(a, b, tolerance, min_abs_us) { 1 } else { 0 }
}

#[no_mangle]
pub unsafe extern "C" fn apply_bayer_pill_dissolve_1bit(
    in_out_1bit_1024: *mut u8,
    x0: i32,
    y0: i32,
    x1: i32,
    y1: i32,
    thresh: i32,
) {
    if in_out_1bit_1024.is_null() {
        return;
    }
    const BAYER4: [[i32; 4]; 4] = [
        [0, 8, 2, 10],
        [12, 4, 14, 6],
        [3, 11, 1, 9],
        [15, 7, 13, 5],
    ];
    let fb = std::slice::from_raw_parts_mut(in_out_1bit_1024, 1024);
    let xa = x0.min(x1).max(0);
    let xb = x0.max(x1).min(127);
    let ya = y0.min(y1).max(0);
    let yb = y0.max(y1).min(63);
    for y in ya..=yb {
        let brow = &BAYER4[(y & 3) as usize];
        let roff = (y as usize) * 16;
        for x in xa..=xb {
            if brow[(x & 3) as usize] >= thresh {
                fb[roff + ((x as usize) >> 3)] &= !(0x80u8 >> ((x as usize) & 7));
            }
        }
    }
}

#[no_mangle]
pub unsafe extern "C" fn reconstruct_pwm_luma_l8(
    p0_1bit_1024: *const u8,
    p1_1bit_1024: *const u8,
    p2_1bit_1024: *const u8,
    out_l8_8192: *mut u8,
) {
    if p0_1bit_1024.is_null() || p1_1bit_1024.is_null() || p2_1bit_1024.is_null() || out_l8_8192.is_null() {
        return;
    }
    let p0 = std::slice::from_raw_parts(p0_1bit_1024, 1024);
    let p1 = std::slice::from_raw_parts(p1_1bit_1024, 1024);
    let p2 = std::slice::from_raw_parts(p2_1bit_1024, 1024);
    let out = std::slice::from_raw_parts_mut(out_l8_8192, 8192);
    for bi in 0..1024usize {
        let b0 = p0[bi];
        let b1 = p1[bi];
        let b2 = p2[bi];
        let base = bi * 8;
        for bit in 0..8usize {
            let mask = 0x80u8 >> bit;
            let sum = ((b0 & mask) != 0) as u8 + ((b1 & mask) != 0) as u8 + ((b2 & mask) != 0) as u8;
            out[base + bit] = sum * 85;
        }
    }
}

#[no_mangle]
pub unsafe extern "C" fn scroll_v_transition_1bit(
    dir_sign: i32,
    shift_rows: i32,
    new_1bit_1024: *const u8,
    prev_1bit_1024: *const u8,
    out_1bit_1024: *mut u8,
) {
    if new_1bit_1024.is_null() || prev_1bit_1024.is_null() || out_1bit_1024.is_null() {
        return;
    }
    let new_b = std::slice::from_raw_parts(new_1bit_1024, 1024);
    let prev_b = std::slice::from_raw_parts(prev_1bit_1024, 1024);
    let out = std::slice::from_raw_parts_mut(out_1bit_1024, 1024);
    let s = shift_rows.clamp(0, 64) as usize;
    let s_bytes = s * 16;
    let rem_bytes = 1024 - s_bytes;
    if dir_sign >= 0 {
        if s_bytes > 0 {
            out[..s_bytes].copy_from_slice(&new_b[rem_bytes..1024]);
        }
        if rem_bytes > 0 {
            out[s_bytes..1024].copy_from_slice(&prev_b[..rem_bytes]);
        }
    } else {
        if rem_bytes > 0 {
            out[..rem_bytes].copy_from_slice(&prev_b[s_bytes..1024]);
        }
        if s_bytes > 0 {
            out[rem_bytes..1024].copy_from_slice(&new_b[..s_bytes]);
        }
    }
}
