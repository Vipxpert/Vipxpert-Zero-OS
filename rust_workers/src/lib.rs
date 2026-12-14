// /vipxpert_minimal_os/rust_workers/src/lib.rs
// Zero-IPC native Rust SH1106/SSD1306 vertical-page bit-packer loaded via ctypes in Display.

#[inline]
fn pack_1bit_slice(src: &[u8; 1024], dst: &mut [u8]) {
    for p in 0..8usize {
        let p_dst = &mut dst[p * 128..(p + 1) * 128];
        let y_base = p * 8;
        for bx in 0..16usize {
            let x_base = bx * 8;
            let mut cols = [0u8; 8];
            for bit in 0..8usize {
                let b = src[(y_base + bit) * 16 + bx];
                if b != 0 {
                    let m = 1u8 << bit;
                    if (b & 0x80) != 0 { cols[0] |= m; }
                    if (b & 0x40) != 0 { cols[1] |= m; }
                    if (b & 0x20) != 0 { cols[2] |= m; }
                    if (b & 0x10) != 0 { cols[3] |= m; }
                    if (b & 0x08) != 0 { cols[4] |= m; }
                    if (b & 0x04) != 0 { cols[5] |= m; }
                    if (b & 0x02) != 0 { cols[6] |= m; }
                    if (b & 0x01) != 0 { cols[7] |= m; }
                }
            }
            p_dst[x_base..x_base + 8].copy_from_slice(&cols);
        }
    }
}

#[no_mangle]
pub unsafe extern "C" fn pack_1bit_pages(raw_1bit: *const u8, out_pages: *mut u8) {
    if raw_1bit.is_null() || out_pages.is_null() {
        return;
    }
    let src = &*(raw_1bit as *const [u8; 1024]);
    let dst = std::slice::from_raw_parts_mut(out_pages, 1024);
    pack_1bit_slice(src, dst);
}

#[no_mangle]
pub unsafe extern "C" fn pack_gray_3phase(
    gray: *const u8,
    t0: u8,
    t1: u8,
    t2: u8,
    invert: u8,
    out_hi: *mut u8,
    out_ph1: *mut u8,
    out_lo: *mut u8,
) {
    if gray.is_null() || out_hi.is_null() || out_ph1.is_null() || out_lo.is_null() {
        return;
    }
    let src = std::slice::from_raw_parts(gray, 128 * 64);
    let hi = std::slice::from_raw_parts_mut(out_hi, 1024);
    let ph1 = std::slice::from_raw_parts_mut(out_ph1, 1024);
    let lo = std::slice::from_raw_parts_mut(out_lo, 1024);
    let inv = invert != 0;
    for p in 0..8usize {
        let y_base = p * 8;
        let off = p * 128;
        for x in 0..128usize {
            let mut b_hi = 0u8;
            let mut b_ph1 = 0u8;
            let mut b_lo = 0u8;
            for bit in 0..8usize {
                let mut v = src[(y_base + bit) * 128 + x];
                if inv {
                    v = 255 - v;
                }
                let m = 1u8 << bit;
                if v >= t0 { b_hi |= m; }
                if v >= t1 { b_ph1 |= m; }
                if v >= t2 { b_lo |= m; }
            }
            hi[off + x] = b_hi;
            ph1[off + x] = b_ph1;
            lo[off + x] = b_lo;
        }
    }
}

#[inline]
fn overlay_bit(ov: Option<&[u8]>, x: usize, y: usize) -> bool {
    if let Some(buf) = ov {
        (buf[y * 16 + (x >> 3)] & (0x80u8 >> (x & 7))) != 0
    } else {
        false
    }
}

fn pack_dither_pages(
    gray: &[u8],
    ov: Option<&[u8]>,
    inv: bool,
    algo: u8,
    d_lut: &[u8],
    tile: Option<&[u8]>,
    out_pages: &mut [u8; 1024],
) {
    let mut bits = [0u8; 128 * 64];
    match algo {
        1 => {
            // Atkinson error diffusion (6/8)
            let mut buf = [0i32; 128 * 64];
            for i in 0..8192 {
                let v = if inv { 255 - gray[i] } else { gray[i] };
                buf[i] = d_lut[v as usize] as i32;
            }
            for y in 0..64usize {
                let row = y * 128;
                let n1 = row + 128;
                let n2 = n1 + 128;
                for x in 0..128usize {
                    let idx = row + x;
                    let v = buf[idx];
                    let err = if v >= 128 {
                        bits[idx] = 1;
                        v - 255
                    } else {
                        v
                    };
                    let e = err >> 3;
                    if e != 0 {
                        if x < 127 {
                            buf[idx + 1] += e;
                            if x < 126 { buf[idx + 2] += e; }
                        }
                        if y < 63 {
                            if x > 0 { buf[n1 + x - 1] += e; }
                            buf[n1 + x] += e;
                            if x < 127 { buf[n1 + x + 1] += e; }
                        }
                        if y < 62 { buf[n2 + x] += e; }
                    }
                }
            }
        }
        2 => {
            // Serpentine Sierra Lite ([2/4, 1/4, 1/4])
            let mut buf = [0i32; 128 * 64];
            for i in 0..8192 {
                let v = if inv { 255 - gray[i] } else { gray[i] };
                buf[i] = d_lut[v as usize] as i32;
            }
            for y in 0..64usize {
                let row = y * 128;
                let n1 = row + 128;
                if (y & 1) == 0 {
                    for x in 0..128usize {
                        let idx = row + x;
                        let v = buf[idx];
                        let err = if v >= 128 { bits[idx] = 1; v - 255 } else { v };
                        let e1 = err >> 2;
                        if e1 != 0 {
                            if x < 127 { buf[idx + 1] += err >> 1; }
                            if y < 63 {
                                if x > 0 { buf[n1 + x - 1] += e1; }
                                buf[n1 + x] += e1;
                            }
                        }
                    }
                } else {
                    for x in (0..128usize).rev() {
                        let idx = row + x;
                        let v = buf[idx];
                        let err = if v >= 128 { bits[idx] = 1; v - 255 } else { v };
                        let e1 = err >> 2;
                        if e1 != 0 {
                            if x > 0 { buf[idx - 1] += err >> 1; }
                            if y < 63 {
                                if x < 127 { buf[n1 + x + 1] += e1; }
                                buf[n1 + x] += e1;
                            }
                        }
                    }
                }
            }
        }
        3 => {
            // Floyd-Steinberg (7/16, 3/16, 5/16, 1/16)
            let mut buf = [0i32; 128 * 64];
            for i in 0..8192 {
                let v = if inv { 255 - gray[i] } else { gray[i] };
                buf[i] = d_lut[v as usize] as i32;
            }
            for y in 0..64usize {
                let row = y * 128;
                let n1 = row + 128;
                for x in 0..128usize {
                    let idx = row + x;
                    let v = buf[idx];
                    let err = if v >= 128 { bits[idx] = 1; v - 255 } else { v };
                    if err != 0 {
                        if x < 127 { buf[idx + 1] += (err * 7) >> 4; }
                        if y < 63 {
                            if x > 0 { buf[n1 + x - 1] += (err * 3) >> 4; }
                            buf[n1 + x] += (err * 5) >> 4;
                            if x < 127 { buf[n1 + x + 1] += err >> 4; }
                        }
                    }
                }
            }
        }
        _ => {
            // Matrix threshold tile (Bayer2/4/8, Cluster, IGN, Temporal, BlueNoise)
            if let Some(t) = tile {
                for i in 0..8192 {
                    let v = if inv { 255 - gray[i] } else { gray[i] };
                    if d_lut[v as usize] > t[i] {
                        bits[i] = 1;
                    }
                }
            } else {
                for i in 0..8192 {
                    let v = if inv { 255 - gray[i] } else { gray[i] };
                    if v >= 128 {
                        bits[i] = 1;
                    }
                }
            }
        }
    }

    for p in 0..8usize {
        let y_base = p * 8;
        let off = p * 128;
        for x in 0..128usize {
            let mut b = 0u8;
            for bit in 0..8usize {
                let y = y_base + bit;
                let on = if overlay_bit(ov, x, y) {
                    !inv
                } else {
                    bits[y * 128 + x] != 0
                };
                if on {
                    b |= 1u8 << bit;
                }
            }
            out_pages[off + x] = b;
        }
    }
}

/// Zero-PIL full-screen grayscale -> SH1106 3-phase PWM / Hybrid-Dither page compiler.
/// Single-source-of-truth 4-level narrow-band PWM+Dither quantizer (0=Black, 1=PWM Lo, 2=PWM Hi, 3=White).
/// Pixels inside [lo0..lo1] stay pure PWM Lo (1) and inside [hi0..hi1] stay pure PWM Hi (2);
/// pixels in the 3 transition gaps (0..lo0, lo1..hi0, hi1..255) dither smoothly between adjacent levels.
#[allow(clippy::too_many_arguments)]
fn quantize_4level_pwm_dither(
    gray: &[u8],
    w: usize,
    h: usize,
    x_off: i32,
    y_off: i32,
    lo0: u8,
    lo1: u8,
    hi0: u8,
    hi1: u8,
    algo: u8,
    d_lut: Option<&[u8]>,
    tile: Option<&[u8]>,
    out_levels: &mut [u8],
) {
    let mut tone_lut = [0u16; 256];
    let mut is_pure = [false; 256];
    let l0 = (lo0 as u32).max(1);
    let l1 = (lo1 as u32).max(l0);
    let h0 = (hi0 as u32).max(l1);
    let h1 = (hi1 as u32).max(h0).min(254);
    // Fixed Gray-Sync anchor densities: d_lut[85] == lo_v (PWM Lo), d_lut[170] == hi_v (PWM Hi)
    let lo_v = d_lut.map(|l| (l[85] as u32).max(1).min(253)).unwrap_or(85);
    let hi_v = d_lut.map(|l| (l[170] as u32).max(lo_v + 1).min(254)).unwrap_or(170);
    for v in 0..=255u32 {
        if v == 0 {
            tone_lut[v as usize] = 0;
            is_pure[v as usize] = true;
        } else if v == 255 {
            tone_lut[v as usize] = 765;
            is_pure[v as usize] = true;
        } else if v >= l0 && v <= l1 {
            tone_lut[v as usize] = 255;
            is_pure[v as usize] = true;
        } else if v >= h0 && v <= h1 {
            tone_lut[v as usize] = 510;
            is_pure[v as usize] = true;
        } else {
            // Outside the narrow PWM bands, use the fixed Gray-Sync luminance d_lut[v] (no warping when bounds move)
            let d = d_lut.map(|l| l[v as usize] as u32).unwrap_or(v);
            if d <= lo_v {
                tone_lut[v as usize] = ((d * 255 + (lo_v >> 1)) / lo_v) as u16;
            } else if d <= hi_v {
                let span = hi_v - lo_v;
                tone_lut[v as usize] = (255 + ((d - lo_v) * 255 + (span >> 1)) / span) as u16;
            } else {
                let span = 255 - hi_v;
                tone_lut[v as usize] = (510 + ((d - hi_v) * 255 + (span >> 1)) / span) as u16;
            }
        }
    }

    let n = w * h;
    match algo {
        1 | 2 | 3 => {
            let mut buf = vec![0i32; n];
            for i in 0..n {
                buf[i] = tone_lut[gray[i] as usize] as i32;
            }
            for y in 0..h {
                let row = y * w;
                let n1 = row + w;
                let n2 = n1 + w;
                let rev = algo == 2 && (y & 1) == 1;
                for step_x in 0..w {
                    let x = if rev { w - 1 - step_x } else { step_x };
                    let idx = row + x;
                    let gv = gray[idx] as usize;
                    if is_pure[gv] {
                        out_levels[idx] = (tone_lut[gv] / 255) as u8;
                        continue;
                    }
                    let val = buf[idx].clamp(0, 765);
                    let lvl = ((val + 127) / 255).clamp(0, 3) as u8;
                    out_levels[idx] = lvl;
                    let err = val - (lvl as i32) * 255;
                    if err == 0 {
                        continue;
                    }
                    if algo == 1 {
                        let e = err >> 3;
                        if e != 0 {
                            if x + 1 < w {
                                buf[idx + 1] += e;
                                if x + 2 < w { buf[idx + 2] += e; }
                            }
                            if y + 1 < h {
                                if x > 0 { buf[n1 + x - 1] += e; }
                                buf[n1 + x] += e;
                                if x + 1 < w { buf[n1 + x + 1] += e; }
                            }
                            if y + 2 < h { buf[n2 + x] += e; }
                        }
                    } else if algo == 2 {
                        let e1 = err >> 2;
                        if e1 != 0 {
                            if !rev {
                                if x + 1 < w { buf[idx + 1] += err >> 1; }
                                if y + 1 < h {
                                    if x > 0 { buf[n1 + x - 1] += e1; }
                                    buf[n1 + x] += e1;
                                }
                            } else {
                                if x > 0 { buf[idx - 1] += err >> 1; }
                                if y + 1 < h {
                                    if x + 1 < w { buf[n1 + x + 1] += e1; }
                                    buf[n1 + x] += e1;
                                }
                            }
                        }
                    } else {
                        if x + 1 < w { buf[idx + 1] += (err * 7) >> 4; }
                        if y + 1 < h {
                            if x > 0 { buf[n1 + x - 1] += (err * 3) >> 4; }
                            buf[n1 + x] += (err * 5) >> 4;
                            if x + 1 < w { buf[n1 + x + 1] += err >> 4; }
                        }
                    }
                }
            }
        }
        _ => {
            for y in 0..h {
                let gy = ((y_off + y as i32) & 63) as usize;
                let row = y * w;
                let trow = gy * 128;
                for x in 0..w {
                    let idx = row + x;
                    let tone = tone_lut[gray[idx] as usize];
                    let base = (tone / 255) as u8;
                    let rem = (tone % 255) as u8;
                    if rem == 0 {
                        out_levels[idx] = base;
                    } else if let Some(t) = tile {
                        let gx = ((x_off + x as i32) & 127) as usize;
                        out_levels[idx] = if rem > t[trow + gx] { base + 1 } else { base };
                    } else {
                        out_levels[idx] = if rem >= 128 { base + 1 } else { base };
                    }
                }
            }
        }
    }
}

/// mode: 0=off, 1=dithering, 2=pwm, 3=hybrid (whole-page), 4=hybrid1 (H-1 smooth tiles), 5=hybrid2 (H-2 page-spread tiles), 6=hybrid3 (H-3 checkerboard tiles)
/// algo: 0=matrix tile (tile_ptr), 1=atkinson, 2=sierra, 3=floyd
/// Returns: 0 (static 1-plane in out_hi), 2 (3-phase PWM in out_hi/out_ph1/out_lo),
///          or 0x100 (static dither in out_hi + Hybrid kept_gray==0 hold trigger).
#[no_mangle]
pub unsafe extern "C" fn compile_gray_fullscreen(
    gray_ptr: *const u8,
    overlay_ptr: *const u8,
    lo0: u8,
    lo1: u8,
    hi0: u8,
    hi1: u8,
    invert: u8,
    mode: u8,
    algo: u8,
    d_lut_ptr: *const u8,
    tile_ptr: *const u8,
    pwm_budget: u32,
    in_dither: u8,
    out_hi: *mut u8,
    out_ph1: *mut u8,
    out_lo: *mut u8,
) -> u32 {
    if gray_ptr.is_null() || out_hi.is_null() || out_ph1.is_null() || out_lo.is_null() {
        return 0;
    }
    let gray = std::slice::from_raw_parts(gray_ptr, 8192);
    let ov = if overlay_ptr.is_null() { None } else { Some(std::slice::from_raw_parts(overlay_ptr, 1024)) };
    let d_lut = if d_lut_ptr.is_null() { None } else { Some(std::slice::from_raw_parts(d_lut_ptr, 256)) };
    let tile = if tile_ptr.is_null() { None } else { Some(std::slice::from_raw_parts(tile_ptr, 8192)) };
    let hi = std::slice::from_raw_parts_mut(out_hi, 1024);
    let ph1 = std::slice::from_raw_parts_mut(out_ph1, 1024);
    let lo = std::slice::from_raw_parts_mut(out_lo, 1024);
    let inv = invert != 0;

    if mode == 0 {
        for p in 0..8usize {
            let y_base = p * 8;
            let off = p * 128;
            for x in 0..128usize {
                let mut b = 0u8;
                for bit in 0..8usize {
                    let y = y_base + bit;
                    let on = if overlay_bit(ov, x, y) { !inv } else { (gray[y * 128 + x] >= 128) ^ inv };
                    if on { b |= 1u8 << bit; }
                }
                hi[off + x] = b;
            }
        }
        return 0;
    }

    let is_hybrid = matches!(mode, 3 | 4 | 5 | 6);
    if mode == 1 || (is_hybrid && in_dither != 0) {
        let mut dith = [0u8; 1024];
        if let Some(lut) = d_lut {
            pack_dither_pages(gray, ov, inv, algo, lut, tile, &mut dith);
        }
        hi.copy_from_slice(&dith);
        return 0;
    }

    // Mode 2 (Pure PWM) or Modes 3..6 (Hybrid): quantize narrow-band 4-level PWM+Dither and pack 3-phase planes
    let mut levels = [0u8; 8192];
    quantize_4level_pwm_dither(gray, 128, 64, 0, 0, lo0, lo1, hi0, hi1, algo, d_lut, tile, &mut levels);
    let mut page_costs = [0u32; 8];
    let mut total_cost: u32 = 0;
    for p in 0..8usize {
        let y_base = p * 8;
        let off = p * 128;
        let mut p_cost: u32 = 0;
        for x in 0..128usize {
            let mut b_hi = 0u8;
            let mut b_ph1 = 0u8;
            let mut b_lo = 0u8;
            for bit in 0..8usize {
                let y = y_base + bit;
                let m = 1u8 << bit;
                if overlay_bit(ov, x, y) {
                    if !inv {
                        b_hi |= m;
                        b_ph1 |= m;
                        b_lo |= m;
                    }
                } else {
                    let raw_lvl = levels[y * 128 + x];
                    let lvl = if inv { 3 - raw_lvl } else { raw_lvl };
                    if lvl >= 1 { b_hi |= m; }
                    if lvl >= 2 { b_ph1 |= m; }
                    if lvl >= 3 { b_lo |= m; }
                }
            }
            hi[off + x] = b_hi;
            ph1[off + x] = b_ph1;
            lo[off + x] = b_lo;
            if (b_hi ^ b_lo) != 0 {
                p_cost += 1;
            }
        }
        page_costs[p] = p_cost;
        total_cost += p_cost;
    }

    // Comment (optimization): Pure 100% black/white frames have zero PWM delta columns; drop cleanly to static 1-bit (shm_pwm=0) so OSKernel and Core-1 avoid 51.73Hz/155Hz PWM overhead.
    if total_cost == 0 {
        return 0;
    }

    apply_hybrid_tile_budget(
        hi,
        ph1,
        lo,
        &page_costs,
        total_cost,
        gray,
        ov,
        lo0,
        hi1,
        inv,
        mode,
        algo,
        d_lut,
        tile,
        pwm_budget,
    )
}

#[allow(clippy::too_many_arguments)]
fn apply_hybrid_tile_budget(
    hi: &mut [u8],
    ph1: &mut [u8],
    lo: &mut [u8],
    page_costs: &[u32; 8],
    total_cost: u32,
    gray: &[u8],
    ov: Option<&[u8]>,
    t0: u8,
    t2: u8,
    inv: bool,
    mode: u8,
    algo: u8,
    d_lut: Option<&[u8]>,
    tile: Option<&[u8]>,
    pwm_budget: u32,
) -> u32 {
    if mode == 2 || d_lut.is_none() || (mode != 6 && total_cost <= pwm_budget) {
        return 2;
    }

    const SPAN_OVH: i32 = 10;
    if mode == 3 {
        let mut order = [0usize, 1, 2, 3, 4, 5, 6, 7];
        order.sort_by_key(|&p| page_costs[p]);
        let mut used_b: u32 = 0;
        let mut kept_gray: u32 = 0;
        let mut overflow = [false; 8];
        for &p in &order {
            let cost = page_costs[p];
            if cost == 0 {
                continue;
            }
            let wire_c = cost + (SPAN_OVH as u32);
            if used_b + wire_c <= pwm_budget {
                used_b += wire_c;
                kept_gray += 1;
            } else {
                overflow[p] = true;
            }
        }

        let lut = d_lut.unwrap();
        if kept_gray == 0 {
            let mut dith = [0u8; 1024];
            pack_dither_pages(gray, ov, inv, algo, lut, tile, &mut dith);
            hi.copy_from_slice(&dith);
            return 0x100;
        }

        if algo == 0 {
            // Comment (optimization): Ordered/matrix dithers are pixel-independent; pack only overflowed pages directly into hi/ph1/lo without dithering kept PWM pages.
            for p in 0..8usize {
                if overflow[p] {
                    pack_matrix_dither_cols(gray, ov, inv, lut, tile, p, 0, 128, hi, ph1, lo);
                }
            }
        } else {
            let mut dith = [0u8; 1024];
            pack_dither_pages(gray, ov, inv, algo, lut, tile, &mut dith);
            for p in 0..8usize {
                if overflow[p] {
                    let off = p * 128;
                    hi[off..off + 128].copy_from_slice(&dith[off..off + 128]);
                    ph1[off..off + 128].copy_from_slice(&dith[off..off + 128]);
                    lo[off..off + 128].copy_from_slice(&dith[off..off + 128]);
                }
            }
        }
        return 2;
    }

    // Comment (decision): Modes 4..6 distribute PWM vs dither on 16x8 tiles (16 cols > 10B span-coalescing gap in find_dirty_spans_1bit) so dithered tiles transmit 0 PWM delta bytes without horizontal page banding.
    let mut tile_costs = [0u32; 64];
    let mut tile_mid = [0u32; 64];
    let mut tile_grad = [0u32; 64];
    for p in 0..8usize {
        let y_base = p * 8;
        let off = p * 128;
        for tx in 0..8usize {
            let idx = p * 8 + tx;
            let x0 = tx * 16;
            let mut c = 0u32;
            let mut mid = 0u32;
            let mut grad = 0u32;
            for dx in 0..16usize {
                let x = x0 + dx;
                if (hi[off + x] ^ lo[off + x]) != 0 {
                    c += 1;
                }
                for bit in 0..8usize {
                    let y = y_base + bit;
                    let v = gray[y * 128 + x];
                    if !overlay_bit(ov, x, y) && v >= t0 && v < t2 {
                        mid += 1;
                    }
                    if x > 0 {
                        grad += v.abs_diff(gray[y * 128 + x - 1]) as u32;
                    }
                    if y > 0 {
                        grad += v.abs_diff(gray[(y - 1) * 128 + x]) as u32;
                    }
                }
            }
            tile_costs[idx] = c;
            tile_mid[idx] = mid;
            tile_grad[idx] = grad;
        }
    }

    // Comment (invariant): Each disjoint SH1106 span costs ~10B of command/ioctl overhead (matched in Display._hardware_render_loop eff_b); cap disjoint PWM spans at 6 (<=12 I2C msgs = <=2 8-msg ioctls) so H-1/H-2/H-3 hold 154.9Hz without I2C bus overruns.
    use std::sync::atomic::{AtomicU64, AtomicU8, Ordering};
    static LAST_HYBRID_MASK: AtomicU64 = AtomicU64::new(0);
    static LAST_HYBRID_MODE: AtomicU8 = AtomicU8::new(0);
    let prev_mask = if LAST_HYBRID_MODE.load(Ordering::Relaxed) == mode {
        LAST_HYBRID_MASK.load(Ordering::Relaxed)
    } else {
        0u64
    };
    const MAX_SPANS: u32 = 6;
    let mut kept = [false; 64];
    let mut used_wire: u32 = 0;
    let mut active_spans: u32 = 0;
    let mut kept_tiles: u32 = 0;

    let try_keep = |idx: usize, kept: &mut [bool; 64], used_wire: &mut u32, active_spans: &mut u32, kept_tiles: &mut u32| -> bool {
        let c = tile_costs[idx];
        if c == 0 || kept[idx] {
            return false;
        }
        let p = idx >> 3;
        let tx = idx & 7;
        let lk = tx > 0 && kept[p * 8 + tx - 1];
        let rk = tx < 7 && kept[p * 8 + tx + 1];
        let dsp: i32 = match (lk, rk) {
            (false, false) => 1,
            (true, true) => -1,
            _ => 0,
        };
        let nsp = (*active_spans as i32 + dsp) as u32;
        let nw = (*used_wire as i32 + c as i32 + dsp * SPAN_OVH).max(0) as u32;
        if nsp <= MAX_SPANS && nw <= pwm_budget {
            kept[idx] = true;
            *active_spans = nsp;
            *used_wire = nw;
            *kept_tiles += 1;
            true
        } else {
            false
        }
    };

    if mode == 4 {
        let mut base_score = [0u32; 64];
        for i in 0..64usize {
            if tile_costs[i] > 0 {
                let mut sc = ((tile_mid[i] + 1) * 256) / (16 + (tile_grad[i] >> 6));
                if (prev_mask & (1u64 << i)) != 0 {
                    sc = sc.saturating_add(sc >> 3);
                }
                base_score[i] = sc;
            }
        }
        for _step in 0..64usize {
            let mut best_idx = 64usize;
            let mut best_sc = 0u32;
            for idx in 0..64usize {
                let c = tile_costs[idx];
                if c == 0 || kept[idx] { continue; }
                let p = idx >> 3;
                let tx = idx & 7;
                let lk = tx > 0 && kept[p * 8 + tx - 1];
                let rk = tx < 7 && kept[p * 8 + tx + 1];
                let dsp: i32 = match (lk, rk) { (false, false) => 1, (true, true) => -1, _ => 0 };
                let nsp = (active_spans as i32 + dsp) as u32;
                let nw = (used_wire as i32 + c as i32 + dsp * SPAN_OVH).max(0) as u32;
                if nsp > MAX_SPANS || nw > pwm_budget { continue; }
                let sc = if lk || rk { base_score[idx] * 2 } else { base_score[idx] };
                if sc > best_sc {
                    best_sc = sc;
                    best_idx = idx;
                }
            }
            if best_idx >= 64 { break; }
            try_keep(best_idx, &mut kept, &mut used_wire, &mut active_spans, &mut kept_tiles);
        }
    } else if mode == 5 {
        let mut eff_mid = [0u32; 64];
        for i in 0..64usize {
            let m = tile_mid[i];
            eff_mid[i] = if (prev_mask & (1u64 << i)) != 0 { m + (m >> 3) + 1 } else { m };
        }
        let mut pages = [0usize; 8];
        let mut page_mid = [0u32; 8];
        for p in 0..8usize {
            pages[p] = p;
            for tx in 0..8usize { page_mid[p] += eff_mid[p * 8 + tx]; }
        }
        pages.sort_by(|&a, &b| page_mid[b].cmp(&page_mid[a]).then_with(|| a.cmp(&b)));
        for &p in &pages {
            if page_costs[p] == 0 { continue; }
            let mut best_tx = 8usize;
            let mut best_m = 0u32;
            for tx in 0..8usize {
                let idx = p * 8 + tx;
                if tile_costs[idx] > 0 && eff_mid[idx] >= best_m {
                    best_m = eff_mid[idx];
                    best_tx = tx;
                }
            }
            if best_tx < 8 {
                try_keep(p * 8 + best_tx, &mut kept, &mut used_wire, &mut active_spans, &mut kept_tiles);
            }
        }
        let mut rem = [0usize; 64];
        for i in 0..64 { rem[i] = i; }
        rem.sort_by(|&a, &b| eff_mid[b].cmp(&eff_mid[a]).then_with(|| a.cmp(&b)));
        for &idx in &rem {
            try_keep(idx, &mut kept, &mut used_wire, &mut active_spans, &mut kept_tiles);
        }
    } else {
        let mut cand = [0usize; 32];
        let mut n_cand = 0usize;
        for p in 0..8usize {
            for tx in 0..8usize {
                let idx = p * 8 + tx;
                if tile_costs[idx] > 0 && ((p + (tx >> 1)) & 1) == 0 {
                    cand[n_cand] = idx;
                    n_cand += 1;
                }
            }
        }
        cand[..n_cand].sort_by(|&a, &b| tile_mid[b].cmp(&tile_mid[a]).then_with(|| a.cmp(&b)));
        for &idx in &cand[..n_cand] {
            try_keep(idx, &mut kept, &mut used_wire, &mut active_spans, &mut kept_tiles);
        }
    }

    let mut new_mask = 0u64;
    let mut dither_tile = [false; 64];
    for idx in 0..64usize {
        if kept[idx] {
            new_mask |= 1u64 << idx;
        } else if tile_costs[idx] > 0 {
            dither_tile[idx] = true;
        }
    }
    LAST_HYBRID_MODE.store(mode, Ordering::Relaxed);
    LAST_HYBRID_MASK.store(new_mask, Ordering::Relaxed);

    if !dither_tile.iter().any(|&d| d) {
        return 2;
    }

    let lut = d_lut.unwrap();
    if kept_tiles == 0 && total_cost > pwm_budget {
        let mut dith = [0u8; 1024];
        pack_dither_pages(gray, ov, inv, algo, lut, tile, &mut dith);
        hi.copy_from_slice(&dith);
        return 0x100;
    }

    if algo == 0 {
        for p in 0..8usize {
            for tx in 0..8usize {
                if dither_tile[p * 8 + tx] {
                    let x0 = tx * 16;
                    pack_matrix_dither_cols(gray, ov, inv, lut, tile, p, x0, x0 + 16, hi, ph1, lo);
                }
            }
        }
    } else {
        let mut dith = [0u8; 1024];
        pack_dither_pages(gray, ov, inv, algo, lut, tile, &mut dith);
        for p in 0..8usize {
            let off = p * 128;
            for tx in 0..8usize {
                if dither_tile[p * 8 + tx] {
                    let s = off + tx * 16;
                    hi[s..s + 16].copy_from_slice(&dith[s..s + 16]);
                    ph1[s..s + 16].copy_from_slice(&dith[s..s + 16]);
                    lo[s..s + 16].copy_from_slice(&dith[s..s + 16]);
                }
            }
        }
    }
    2
}

#[inline]
#[allow(clippy::too_many_arguments)]
fn pack_matrix_dither_cols(
    gray: &[u8],
    ov: Option<&[u8]>,
    inv: bool,
    d_lut: &[u8],
    tile: Option<&[u8]>,
    p: usize,
    x0: usize,
    x1: usize,
    hi: &mut [u8],
    ph1: &mut [u8],
    lo: &mut [u8],
) {
    let y_base = p * 8;
    let off = p * 128;
    for x in x0..x1 {
        let mut b = 0u8;
        for bit in 0..8usize {
            let y = y_base + bit;
            let on = if overlay_bit(ov, x, y) {
                !inv
            } else {
                let idx = y * 128 + x;
                let v = if inv { 255 - gray[idx] } else { gray[idx] };
                if let Some(t) = tile {
                    d_lut[v as usize] > t[idx]
                } else {
                    v >= 128
                }
            };
            if on {
                b |= 1u8 << bit;
            }
        }
        hi[off + x] = b;
        ph1[off + x] = b;
        lo[off + x] = b;
    }
}

#[inline]
fn draw_line_1bit_buf(fb: &mut [u8; 1024], mut x0: i32, mut y0: i32, x1: i32, y1: i32) {
    let dx = (x1 - x0).abs();
    let sx = if x0 < x1 { 1 } else { -1 };
    let dy = -(y1 - y0).abs();
    let sy = if y0 < y1 { 1 } else { -1 };
    let mut err = dx + dy;
    loop {
        if (0..128).contains(&x0) && (0..64).contains(&y0) {
            let xu = x0 as usize;
            fb[(y0 as usize) * 16 + (xu >> 3)] |= 0x80u8 >> (xu & 7);
        }
        if x0 == x1 && y0 == y1 {
            break;
        }
        let e2 = err * 2;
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

/// Zero-PIL 3D wireframe + Lambertian 3-phase multi-shade polygon rasterizer in Rust (N006).
/// dither_mode: 0=off/wireframe, 1=pwm, 2=spatial, 3=temporal.
#[allow(clippy::too_many_arguments)]
#[no_mangle]
pub unsafe extern "C" fn rasterize_wireframe_3d_1bit(
    in_base_1bit: *const u8,
    verts: *const f32,
    n_verts: u32,
    edges: *const u16,
    n_edges: u32,
    faces: *const i16,
    n_faces: u32,
    angle_x: f32,
    angle_y: f32,
    angle_z: f32,
    scale: f32,
    cx: i32,
    cy: i32,
    dist: f32,
    dither_mode: u8,
    parity: u8,
    out_hi_1bit: *mut u8,
    out_ph1_1bit: *mut u8,
    out_lo_1bit: *mut u8,
) -> u8 {
    if out_hi_1bit.is_null() {
        return 0;
    }
    let hi = &mut *(out_hi_1bit as *mut [u8; 1024]);
    if !in_base_1bit.is_null() {
        hi.copy_from_slice(std::slice::from_raw_parts(in_base_1bit, 1024));
    } else {
        hi.fill(0);
    }
    let has_pwm_out = dither_mode == 1 && !out_ph1_1bit.is_null() && !out_lo_1bit.is_null();
    if has_pwm_out {
        (&mut *(out_ph1_1bit as *mut [u8; 1024])).copy_from_slice(hi);
        (&mut *(out_lo_1bit as *mut [u8; 1024])).copy_from_slice(hi);
    }
    let nv = (n_verts as usize).min(64);
    if verts.is_null() || nv == 0 {
        return 0;
    }
    let v_in = std::slice::from_raw_parts(verts, nv * 3);
    let (sx_a, cx_a) = angle_x.sin_cos();
    let (sy_a, cy_a) = angle_y.sin_cos();
    let (sz_a, cz_a) = angle_z.sin_cos();
    let mut rot_v = [(0.0f32, 0.0f32, 0.0f32); 64];
    let mut proj = [(0i32, 0i32); 64];
    for i in 0..nv {
        let (vx, vy, vz) = (v_in[i * 3], v_in[i * 3 + 1], v_in[i * 3 + 2]);
        let y1 = vy * cx_a - vz * sx_a;
        let z1 = vy * sx_a + vz * cx_a;
        let x2 = vx * cy_a + z1 * sy_a;
        let z2 = -vx * sy_a + z1 * cy_a;
        let x3 = x2 * cz_a - y1 * sz_a;
        let y3 = x2 * sz_a + y1 * cz_a;
        rot_v[i] = (x3, y3, z2);
        let fov = dist / (dist - z2 * 0.45).max(1.8);
        proj[i] = ((cx as f32 + x3 * scale * fov).round() as i32, (cy as f32 + y3 * scale * fov).round() as i32);
    }

    let nf = (n_faces as usize).min(64);
    let mut drew_pwm = 0u8;
    if !faces.is_null() && nf > 0 && matches!(dither_mode, 1 | 2 | 3) {
        let f_in = std::slice::from_raw_parts(faces, nf * 4);
        let mut vis = [(0.0f32, 0usize, 0usize, [0usize; 4], 0.5f32); 64];
        let mut n_vis = 0usize;
        for f_idx in 0..nf {
            let a = f_in[f_idx * 4];
            let b = f_in[f_idx * 4 + 1];
            let c = f_in[f_idx * 4 + 2];
            let d = f_in[f_idx * 4 + 3];
            if a < 0 || b < 0 || c < 0 { continue; }
            let (i0, i1, i2) = (a as usize, b as usize, c as usize);
            if i0 >= nv || i1 >= nv || i2 >= nv { continue; }
            let (x0, y0) = proj[i0];
            let (x1, y1) = proj[i1];
            let (x2, y2) = proj[i2];
            if (x1 - x0) * (y2 - y0) - (y1 - y0) * (x2 - x0) >= 0 {
                continue;
            }
            let (cnt, i3) = if d >= 0 && (d as usize) < nv { (4usize, d as usize) } else { (3usize, 0usize) };
            let avg_z = if cnt == 4 {
                (rot_v[i0].2 + rot_v[i1].2 + rot_v[i2].2 + rot_v[i3].2) * 0.25
            } else {
                (rot_v[i0].2 + rot_v[i1].2 + rot_v[i2].2) / 3.0
            };
            let (ux, uy, uz) = (rot_v[i1].0 - rot_v[i0].0, rot_v[i1].1 - rot_v[i0].1, rot_v[i1].2 - rot_v[i0].2);
            let (wx, wy, wz) = (rot_v[i2].0 - rot_v[i0].0, rot_v[i2].1 - rot_v[i0].1, rot_v[i2].2 - rot_v[i0].2);
            let (nx, ny, nz) = (uy * wz - uz * wy, uz * wx - ux * wz, ux * wy - uy * wx);
            let n_len = (nx * nx + ny * ny + nz * nz).sqrt().max(1e-6);
            let lambert = ((nx / n_len) * -0.38 + (ny / n_len) * -0.48 + (nz / n_len) * 0.79).max(0.0);
            let shade = (0.48 + 0.42 * lambert).clamp(0.48, 0.90);
            vis[n_vis] = (avg_z, f_idx, cnt, [i0, i1, i2, i3], shade);
            n_vis += 1;
        }
        vis[..n_vis].sort_by(|a, b| a.0.total_cmp(&b.0));
        const BAYER4: [[u8; 4]; 4] = [[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]];
        for vi in 0..n_vis {
            let (_, f_idx, cnt, fv, shade) = vis[vi];
            let mut poly = [(0i32, 0i32); 4];
            let mut min_y = 63i32;
            let mut max_y = 0i32;
            for k in 0..cnt {
                poly[k] = proj[fv[k]];
                min_y = min_y.min(poly[k].1);
                max_y = max_y.max(poly[k].1);
            }
            min_y = min_y.max(0);
            max_y = max_y.min(63);
            let t_eff = (shade * 16.0).round().clamp(2.0, 14.0) as u8;
            let on_ph1 = shade >= 0.66;
            let on_lo = shade >= 0.84;
            for y in min_y..=max_y {
                let mut nodes = [0i32; 4];
                let mut nn = 0usize;
                let mut j = cnt - 1;
                for i in 0..cnt {
                    let (xi, yi) = poly[i];
                    let (xj, yj) = poly[j];
                    if (yi < y && y <= yj) || (yj < y && y <= yi) {
                        nodes[nn] = xi + (((y - yi) as f32) * ((xj - xi) as f32) / ((yj - yi) as f32)) as i32;
                        nn += 1;
                    }
                    j = i;
                }
                nodes[..nn].sort_unstable();
                let row = (y as usize) * 16;
                let mut k = 0usize;
                while k + 1 < nn {
                    let sx0 = nodes[k].max(0) as usize;
                    let sx1 = nodes[k + 1].min(127) as usize;
                    for x in sx0..=sx1 {
                        let byte_i = row + (x >> 3);
                        let bit_m = 0x80u8 >> (x & 7);
                        if dither_mode == 1 {
                            hi[byte_i] |= bit_m;
                            if has_pwm_out {
                                let ph1 = &mut *(out_ph1_1bit as *mut [u8; 1024]);
                                let lo = &mut *(out_lo_1bit as *mut [u8; 1024]);
                                if on_ph1 { ph1[byte_i] |= bit_m; } else { ph1[byte_i] &= !bit_m; }
                                if on_lo { lo[byte_i] |= bit_m; } else { lo[byte_i] &= !bit_m; }
                            }
                        } else if dither_mode == 2 {
                            if BAYER4[(y as usize) & 3][x & 3] < t_eff { hi[byte_i] |= bit_m; } else { hi[byte_i] &= !bit_m; }
                        } else if ((x as usize + y as usize + parity as usize + f_idx) & 1) == 0 {
                            hi[byte_i] |= bit_m;
                        } else {
                            hi[byte_i] &= !bit_m;
                        }
                    }
                    k += 2;
                }
            }
        }
        if dither_mode == 1 && has_pwm_out {
            drew_pwm = 1;
        }
    }

    let ne = (n_edges as usize).min(128);
    if !edges.is_null() && ne > 0 {
        let e_in = std::slice::from_raw_parts(edges, ne * 2);
        for ei in 0..ne {
            let i = e_in[ei * 2] as usize;
            let j = e_in[ei * 2 + 1] as usize;
            if i < nv && j < nv {
                let (x0, y0) = proj[i];
                let (x1, y1) = proj[j];
                draw_line_1bit_buf(hi, x0, y0, x1, y1);
                if drew_pwm != 0 {
                    draw_line_1bit_buf(&mut *(out_ph1_1bit as *mut [u8; 1024]), x0, y0, x1, y1);
                    draw_line_1bit_buf(&mut *(out_lo_1bit as *mut [u8; 1024]), x0, y0, x1, y1);
                }
            }
        }
    }
    drew_pwm
}

/// Zero-PIL mixed 1-bit + 3-phase PWM + Hybrid tile-dither SH1106 plane compiler in Rust (N006).
/// Returns: 0 (static 1-plane), 1 (UI/rect 3-phase PWM), 2 (gray/hybrid 3-phase PWM), or 0x100 (dither hold trigger).
#[allow(clippy::too_many_arguments)]
#[no_mangle]
pub unsafe extern "C" fn compile_mixed_hybrid_planes(
    base_1bit: *const u8,
    ph1_1bit: *const u8,
    lo_1bit: *const u8,
    src_gray: *const u8,
    rects: *const i16,
    n_rects: u32,
    t0: u8,
    t2: u8,
    invert: u8,
    mode: u8,
    algo: u8,
    d_lut_ptr: *const u8,
    tile_ptr: *const u8,
    pwm_budget: u32,
    in_dither: u8,
    out_hi: *mut u8,
    out_ph1: *mut u8,
    out_lo: *mut u8,
) -> u32 {
    if base_1bit.is_null() || out_hi.is_null() || out_ph1.is_null() || out_lo.is_null() {
        return 0;
    }
    let src_b = std::slice::from_raw_parts(base_1bit, 1024);
    let mut hi_bits = [0u8; 1024];
    let mut ph1_bits = [0u8; 1024];
    let mut lo_bits = [0u8; 1024];
    hi_bits.copy_from_slice(src_b);
    let has_gray_planes = !ph1_1bit.is_null() && !lo_1bit.is_null();
    if has_gray_planes {
        ph1_bits.copy_from_slice(std::slice::from_raw_parts(ph1_1bit, 1024));
        lo_bits.copy_from_slice(std::slice::from_raw_parts(lo_1bit, 1024));
    } else {
        ph1_bits.copy_from_slice(src_b);
        lo_bits.copy_from_slice(src_b);
    }

    if !rects.is_null() && n_rects > 0 {
        let r_slice = std::slice::from_raw_parts(rects, (n_rects as usize) * 5);
        for ri in 0..(n_rects as usize) {
            let base = ri * 5;
            let rx1 = r_slice[base] as i32;
            let ry1 = r_slice[base + 1] as i32;
            let rx2 = r_slice[base + 2] as i32;
            let ry2 = r_slice[base + 3] as i32;
            let sh_q100 = r_slice[base + 4];
            clear_rect_1bit_buf(&mut lo_bits, rx1, ry1, rx2, ry2);
            if sh_q100 <= 55 {
                clear_rect_1bit_buf(&mut ph1_bits, rx1, ry1, rx2, ry2);
            }
        }
    }

    let inv = invert != 0;
    if inv {
        for i in 0..1024usize {
            hi_bits[i] = !hi_bits[i];
            ph1_bits[i] = !ph1_bits[i];
            lo_bits[i] = !lo_bits[i];
        }
    }

    let hi = std::slice::from_raw_parts_mut(out_hi, 1024);
    let ph1 = std::slice::from_raw_parts_mut(out_ph1, 1024);
    let lo = std::slice::from_raw_parts_mut(out_lo, 1024);
    pack_1bit_slice(&hi_bits, hi);
    if !has_gray_planes && n_rects == 0 {
        return 0;
    }
    pack_1bit_slice(&ph1_bits, ph1);
    pack_1bit_slice(&lo_bits, lo);
    if !has_gray_planes {
        return 1;
    }

    let mut page_costs = [0u32; 8];
    let mut total_cost: u32 = 0;
    for p in 0..8usize {
        let off = p * 128;
        let mut pc = 0u32;
        for x in 0..128usize {
            if ((hi[off + x] ^ lo[off + x]) | (hi[off + x] ^ ph1[off + x])) != 0 {
                pc += 1;
            }
        }
        page_costs[p] = pc;
        total_cost += pc;
    }
    if total_cost == 0 {
        return 0;
    }

    let is_hybrid = matches!(mode, 3 | 4 | 5 | 6);
    let d_lut = if d_lut_ptr.is_null() { None } else { Some(std::slice::from_raw_parts(d_lut_ptr, 256)) };
    let tile = if tile_ptr.is_null() { None } else { Some(std::slice::from_raw_parts(tile_ptr, 8192)) };
    if !is_hybrid || d_lut.is_none() {
        return 2;
    }

    let mut synth_g = [0u8; 8192];
    if !src_gray.is_null() {
        synth_g.copy_from_slice(std::slice::from_raw_parts(src_gray, 8192));
    }
    for y in 0..64usize {
        let row1 = y * 16;
        let rowg = y * 128;
        for x in 0..128usize {
            let m = 0x80u8 >> (x & 7);
            let b_idx = row1 + (x >> 3);
            let h_on = (hi_bits[b_idx] & m) != 0;
            let p_on = (ph1_bits[b_idx] & m) != 0;
            let l_on = (lo_bits[b_idx] & m) != 0;
            if h_on != l_on {
                let cur_v = synth_g[rowg + x];
                if cur_v == 0 || cur_v == 255 {
                    synth_g[rowg + x] = if p_on { 170 } else { 85 };
                }
            } else if src_gray.is_null() {
                synth_g[rowg + x] = if h_on { 255 } else { 0 };
            }
        }
    }

    if in_dither != 0 {
        let mut dith = [0u8; 1024];
        pack_dither_pages(&synth_g, None, inv, algo, d_lut.unwrap(), tile, &mut dith);
        hi.copy_from_slice(&dith);
        return 0;
    }

    apply_hybrid_tile_budget(
        hi,
        ph1,
        lo,
        &page_costs,
        total_cost,
        &synth_g,
        None,
        t0,
        t2,
        inv,
        mode,
        algo,
        d_lut,
        tile,
        pwm_budget,
    )
}

// --- Zero-GIL Linux GPIO v2 ioctl 4x4 Matrix Keypad Scanner ---
// Exact ARM64 linux/gpio.h v2 ABI verified on Banana Pi M4 Zero:
// GPIO_V2_GET_LINE_IOCTL=0xc250b407 (592B), GET_VALUES=0xc010b40e (16B), SET_VALUES=0xc010b40f (16B).
const GPIO_V2_GET_LINE_IOCTL: usize = 0xc250b407;
const GPIO_V2_LINE_GET_VALUES_IOCTL: usize = 0xc010b40e;
const GPIO_V2_LINE_SET_VALUES_IOCTL: usize = 0xc010b40f;
const GPIO_V2_FLAG_INPUT: u64 = 0x4;
const GPIO_V2_FLAG_OUTPUT: u64 = 0x8;
const GPIO_V2_FLAG_OPEN_DRAIN: u64 = 0x40;
const GPIO_V2_FLAG_BIAS_PULL_UP: u64 = 0x100;

#[repr(C)]
struct GpioV2LineValues {
    bits: u64,
    mask: u64,
}

struct RustKeypad {
    rows_fd: i32,
    cols_fd: i32,
}

extern "C" {
    fn open(path: *const u8, flags: i32, ...) -> i32;
    fn close(fd: i32) -> i32;
    fn ioctl(fd: i32, req: usize, ...) -> i32;
}

unsafe fn gpio_v2_request_lines(chip_fd: i32, lines: &[u32; 4], flags: u64, consumer: &[u8]) -> i32 {
    let mut req = [0u8; 592];
    for (i, &line) in lines.iter().enumerate() {
        req[i * 4..i * 4 + 4].copy_from_slice(&line.to_le_bytes());
    }
    let clen = consumer.len().min(31);
    req[256..256 + clen].copy_from_slice(&consumer[..clen]);
    req[288..296].copy_from_slice(&flags.to_le_bytes());
    req[560..564].copy_from_slice(&4u32.to_le_bytes());
    if ioctl(chip_fd, GPIO_V2_GET_LINE_IOCTL, req.as_mut_ptr()) < 0 {
        return -1;
    }
    i32::from_le_bytes([req[588], req[589], req[590], req[591]])
}

#[no_mangle]
pub unsafe extern "C" fn keypad_open(
    chip_path: *const u8,
    r0: u32, r1: u32, r2: u32, r3: u32,
    c0: u32, c1: u32, c2: u32, c3: u32,
) -> *mut std::ffi::c_void {
    if chip_path.is_null() {
        return std::ptr::null_mut();
    }
    let chip_fd = open(chip_path, 2 /* O_RDWR */ | 0x80000 /* O_CLOEXEC */);
    if chip_fd < 0 {
        return std::ptr::null_mut();
    }
    let rows_fd = gpio_v2_request_lines(
        chip_fd,
        &[r0, r1, r2, r3],
        GPIO_V2_FLAG_OUTPUT | GPIO_V2_FLAG_OPEN_DRAIN | GPIO_V2_FLAG_BIAS_PULL_UP,
        b"os-keypad-rows",
    );
    if rows_fd < 0 {
        close(chip_fd);
        return std::ptr::null_mut();
    }
    let cols_fd = gpio_v2_request_lines(
        chip_fd,
        &[c0, c1, c2, c3],
        GPIO_V2_FLAG_INPUT | GPIO_V2_FLAG_BIAS_PULL_UP,
        b"os-keypad-cols",
    );
    close(chip_fd);
    if cols_fd < 0 {
        close(rows_fd);
        return std::ptr::null_mut();
    }
    let mut vals = GpioV2LineValues { bits: 0x0F, mask: 0x0F };
    let _ = ioctl(rows_fd, GPIO_V2_LINE_SET_VALUES_IOCTL, &mut vals as *mut GpioV2LineValues);
    Box::into_raw(Box::new(RustKeypad { rows_fd, cols_fd })) as *mut std::ffi::c_void
}

#[no_mangle]
pub unsafe extern "C" fn keypad_scan_mask(
    handle: *mut std::ffi::c_void,
    row0_us: u32,
    row_us: u32,
    sample_us: u32,
    min_hits: u32,
) -> u16 {
    if handle.is_null() {
        return 0;
    }
    let kp = &*(handle as *const RustKeypad);
    let mut mask: u16 = 0;
    let d_row0 = std::time::Duration::from_micros(row0_us as u64);
    let d_row = std::time::Duration::from_micros(row_us as u64);
    let d_samp = std::time::Duration::from_micros(sample_us as u64);
    let d_rel = std::time::Duration::from_micros(180);

    for r in 0..4usize {
        let mut set_lo = GpioV2LineValues { bits: 0x0Fu64 & !(1u64 << r), mask: 0x0F };
        if ioctl(kp.rows_fd, GPIO_V2_LINE_SET_VALUES_IOCTL, &mut set_lo as *mut GpioV2LineValues) < 0 {
            return 0;
        }
        std::thread::sleep(if r <= 1 { d_row0 } else { d_row });

        let mut v0 = GpioV2LineValues { bits: 0, mask: 0x0F };
        let mut v1 = GpioV2LineValues { bits: 0, mask: 0x0F };
        let mut v2 = GpioV2LineValues { bits: 0, mask: 0x0F };
        let ok0 = ioctl(kp.cols_fd, GPIO_V2_LINE_GET_VALUES_IOCTL, &mut v0 as *mut GpioV2LineValues) >= 0;
        std::thread::sleep(d_samp);
        let ok1 = ioctl(kp.cols_fd, GPIO_V2_LINE_GET_VALUES_IOCTL, &mut v1 as *mut GpioV2LineValues) >= 0;
        std::thread::sleep(d_samp);
        let ok2 = ioctl(kp.cols_fd, GPIO_V2_LINE_GET_VALUES_IOCTL, &mut v2 as *mut GpioV2LineValues) >= 0;

        let mut set_hi = GpioV2LineValues { bits: 0x0F, mask: 0x0F };
        let _ = ioctl(kp.rows_fd, GPIO_V2_LINE_SET_VALUES_IOCTL, &mut set_hi as *mut GpioV2LineValues);
        std::thread::sleep(d_rel);

        if !(ok0 && ok1 && ok2) {
            continue;
        }
        for c in 0..4usize {
            let bit = 1u64 << c;
            let low_cnt = ((v0.bits & bit) == 0) as u32
                + ((v1.bits & bit) == 0) as u32
                + ((v2.bits & bit) == 0) as u32;
            if low_cnt >= min_hits {
                mask |= 1u16 << (r * 4 + c);
            }
        }
    }
    mask
}

#[no_mangle]
pub unsafe extern "C" fn keypad_close(handle: *mut std::ffi::c_void) {
    if handle.is_null() {
        return;
    }
    let kp = Box::from_raw(handle as *mut RustKeypad);
    close(kp.rows_fd);
    close(kp.cols_fd);
}

#[inline]
fn set_1bit_px(fb: &mut [u8], x: i32, y: i32) {
    if (0..128).contains(&x) && (0..64).contains(&y) {
        let idx = (y as usize) * 16 + ((x as usize) >> 3);
        fb[idx] |= 0x80u8 >> ((x as usize) & 7);
    }
}

#[inline]
fn draw_vseg_1bit(fb: &mut [u8], x: i32, y0: i32, y1: i32) {
    let (ya, yb) = if y0 <= y1 { (y0, y1) } else { (y1, y0) };
    for y in ya..=yb {
        set_1bit_px(fb, x, y);
    }
}

// Comment (optimization): Native Rust 1:1 pixel-pitch oscilloscope phosphor filter + 1-bit MSB-first framebuffer rasterizer (N006) replacing Python per-column loops in LockScreenApp._draw_sine_visualizer.
#[no_mangle]
pub unsafe extern "C" fn render_dso_scope_1bit(
    fb_1bit: *mut u8,
    pts120: *const f32,
    disp120: *mut f32,
    init_disp: u8,
    a_atk: f32,
    a_rel: f32,
    x1: i32,
    y_top: i32,
    x2: i32,
    y_bot: i32,
    bar_style: u8,   // 0 = solid, 1 = led, 2 = shaded
    shade_mode: u8,  // 0 = pwm, 1 = temporal, 2 = spatial
    parity: u8,
    out_rects: *mut i16,
    max_rects: u32,
) -> u32 {
    if fb_1bit.is_null() || pts120.is_null() || disp120.is_null() {
        return 0;
    }
    let fb = std::slice::from_raw_parts_mut(fb_1bit, 1024);
    let pts = std::slice::from_raw_parts(pts120, 120);
    let disp = std::slice::from_raw_parts_mut(disp120, 120);

    let w_cols = (x2 - x1).max(12);
    let mid_y = (y_top + y_bot) as f32 * 0.5;
    let half_h = ((y_bot - y_top) as f32 * 0.48).max(3.0);
    let mid_yi = (mid_y + 0.5) as i32;

    let span_pts = (if w_cols >= 119 { 119 } else { w_cols }) as f32;
    let start_pt = (119.0f32 - span_pts) * 0.5;
    let i_lo = (start_pt as usize).min(119);
    let i_hi = ((start_pt + span_pts) as usize + 2).min(120);

    if init_disp != 0 {
        disp.copy_from_slice(pts);
    } else {
        for i in i_lo..i_hi {
            let pv = pts[i];
            let dv = disp[i];
            let a = if pv.abs() > dv.abs() { a_atk } else { a_rel };
            disp[i] = dv + (pv - dv) * a;
        }
    }

    const BAYER4: [[u8; 4]; 4] = [
        [0, 128, 32, 160],
        [192, 64, 224, 96],
        [48, 176, 16, 144],
        [240, 112, 208, 80],
    ];

    let inv_w = span_pts / (w_cols as f32);
    let mut rect_cnt = 0u32;
    let mut prev_y: Option<i32> = None;

    for col_i in 0..=w_cols {
        let pos = start_pt + (col_i as f32) * inv_w;
        let idx = (pos as i32).clamp(0, 118) as usize;
        let frac = pos - (idx as f32);
        let d0 = disp[idx];
        let sig = d0 + (disp[idx + 1] - d0) * frac;
        let px = x1 + col_i;
        let y_f = mid_y - sig * half_h;
        let y_cur = if y_f <= (y_top as f32) {
            y_top
        } else if y_f >= (y_bot as f32) {
            y_bot
        } else {
            (y_f + 0.5) as i32
        };

        if bar_style == 2 && (col_i & 1) == 0 {
            let (ya, yb) = if y_cur <= mid_yi { (y_cur, mid_yi) } else { (mid_yi, y_cur) };
            if yb - ya >= 2 {
                let rx1 = px.clamp(0, 127);
                let rx2 = (px + 1).min(x2).clamp(0, 127);
                let ry1 = ya.clamp(0, 63);
                let ry2 = yb.clamp(0, 63);
                if rx1 <= rx2 && ry1 <= ry2 {
                    match shade_mode {
                        0 => {
                            for sy in ry1..=ry2 {
                                for sx in rx1..=rx2 {
                                    set_1bit_px(fb, sx, sy);
                                }
                            }
                            if !out_rects.is_null() && rect_cnt < max_rects {
                                let base = (rect_cnt as usize) * 4;
                                *out_rects.add(base) = rx1 as i16;
                                *out_rects.add(base + 1) = ry1 as i16;
                                *out_rects.add(base + 2) = rx2 as i16;
                                *out_rects.add(base + 3) = ry2 as i16;
                                rect_cnt += 1;
                            }
                        }
                        1 => {
                            let par = (parity & 1) as i32;
                            for sy in ry1..=ry2 {
                                for sx in rx1..=rx2 {
                                    if ((sx + sy + par) & 1) == 0 {
                                        set_1bit_px(fb, sx, sy);
                                    }
                                }
                            }
                        }
                        _ => {
                            for sy in ry1..=ry2 {
                                let brow = &BAYER4[(sy as usize) & 3];
                                for sx in rx1..=rx2 {
                                    if 128u8 > brow[(sx as usize) & 3] {
                                        set_1bit_px(fb, sx, sy);
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        if bar_style == 1 {
            if (col_i & 1) == 0 {
                set_1bit_px(fb, px, y_cur);
            }
        } else if let Some(py) = prev_y {
            let dy = y_cur - py;
            if dy > 6 || dy < -6 {
                let ym = (py + y_cur) >> 1;
                draw_vseg_1bit(fb, px - 1, py, ym);
                draw_vseg_1bit(fb, px, ym, y_cur);
            } else if dy >= 0 {
                let hs = dy >> 1;
                draw_vseg_1bit(fb, px - 1, py, py + hs);
                draw_vseg_1bit(fb, px, py + hs + 1, y_cur);
            } else {
                let hs = (-dy) >> 1;
                draw_vseg_1bit(fb, px - 1, py - hs, py);
                draw_vseg_1bit(fb, px, y_cur, py - hs - 1);
            }
        } else {
            set_1bit_px(fb, px, y_cur);
        }
        prev_y = Some(y_cur);
    }

    rect_cnt
}

// Comment (optimization): Zero-alloc 8-page SH1106 dirty-span scanner with 10-byte gap coalescing (exact parity with regex [^\x00]+(?:\x00{1,9}[^\x00]+)*) for OLED_Compositor on Core 1.
#[no_mangle]
pub unsafe extern "C" fn find_dirty_spans_1bit(
    prev_pages: *const u8,
    curr_pages: *const u8,
    out_spans: *mut u8,
    max_spans: u32,
    out_dirty_mask: *mut u8,
    out_dirty_pages: *mut u32,
    out_bytes: *mut u32,
) -> u32 {
    if curr_pages.is_null() || out_spans.is_null() {
        return 0;
    }
    let curr = std::slice::from_raw_parts(curr_pages, 1024);
    let prev_opt = if prev_pages.is_null() {
        None
    } else {
        Some(std::slice::from_raw_parts(prev_pages, 1024))
    };

    const PAGE_ORDER: [usize; 8] = [3, 4, 5, 2, 0, 1, 6, 7];
    let mut span_cnt = 0u32;
    let mut dirty_mask = 0u8;
    let mut d_pages = 0u32;
    let mut total_bytes = 0u32;

    for &p in &PAGE_ORDER {
        let off = p * 128;
        let c_pg = &curr[off..off + 128];
        if let Some(prev) = prev_opt {
            let p_pg = &prev[off..off + 128];
            if c_pg == p_pg {
                continue;
            }
            dirty_mask |= 1u8 << p;
            d_pages += 1;
            let mut in_span = false;
            let mut x0 = 0usize;
            let mut last_nz = 0usize;
            for x in 0..128usize {
                if c_pg[x] != p_pg[x] {
                    if !in_span {
                        in_span = true;
                        x0 = x;
                        last_nz = x;
                    } else if x - last_nz <= 10 {
                        last_nz = x;
                    } else {
                        if span_cnt < max_spans {
                            let b = (span_cnt as usize) * 3;
                            *out_spans.add(b) = p as u8;
                            *out_spans.add(b + 1) = x0 as u8;
                            *out_spans.add(b + 2) = last_nz as u8;
                            span_cnt += 1;
                        }
                        total_bytes += (last_nz - x0 + 1) as u32;
                        x0 = x;
                        last_nz = x;
                    }
                }
            }
            if in_span {
                if span_cnt < max_spans {
                    let b = (span_cnt as usize) * 3;
                    *out_spans.add(b) = p as u8;
                    *out_spans.add(b + 1) = x0 as u8;
                    *out_spans.add(b + 2) = last_nz as u8;
                    span_cnt += 1;
                }
                total_bytes += (last_nz - x0 + 1) as u32;
            }
        } else {
            dirty_mask |= 1u8 << p;
            d_pages += 1;
            if span_cnt < max_spans {
                let b = (span_cnt as usize) * 3;
                *out_spans.add(b) = p as u8;
                *out_spans.add(b + 1) = 0u8;
                *out_spans.add(b + 2) = 127u8;
                span_cnt += 1;
            }
            total_bytes += 128;
        }
    }

    if !out_dirty_mask.is_null() {
        *out_dirty_mask = dirty_mask;
    }
    if !out_dirty_pages.is_null() {
        *out_dirty_pages = d_pages;
    }
    if !out_bytes.is_null() {
        *out_bytes = total_bytes;
    }
    span_cnt
}

#[inline]
fn fill_rect_1bit(fb: &mut [u8], x1: i32, y1: i32, x2: i32, y2: i32) {
    let xa = x1.max(0);
    let xb = x2.min(127);
    let ya = y1.max(0);
    let yb = y2.min(63);
    if xa > xb || ya > yb {
        return;
    }
    for y in ya..=yb {
        for x in xa..=xb {
            set_1bit_px(fb, x, y);
        }
    }
}

#[inline]
fn clear_hline_1bit(fb: &mut [u8], x1: i32, x2: i32, y: i32) {
    if !(0..64).contains(&y) {
        return;
    }
    let xa = x1.max(0);
    let xb = x2.min(127);
    if xa > xb {
        return;
    }
    let row = (y as usize) * 16;
    for x in xa..=xb {
        let xu = x as usize;
        fb[row + (xu >> 3)] &= !(0x80u8 >> (xu & 7));
    }
}

#[inline]
fn draw_rect_outline_1bit(fb: &mut [u8], x1: i32, y1: i32, x2: i32, y2: i32) {
    let xa = x1.max(0);
    let xb = x2.min(127);
    let ya = y1.max(0);
    let yb = y2.min(63);
    if xa > xb || ya > yb {
        return;
    }
    for x in xa..=xb {
        set_1bit_px(fb, x, ya);
        set_1bit_px(fb, x, yb);
    }
    for y in ya..=yb {
        set_1bit_px(fb, xa, y);
        set_1bit_px(fb, xb, y);
    }
}

#[allow(clippy::too_many_arguments)]
#[inline]
fn fill_shaded_rect_1bit(
    fb: &mut [u8],
    x1: i32,
    y1: i32,
    x2: i32,
    y2: i32,
    shade_code: i16, // 0=0.35, 1=0.45, 2=0.50, 3=0.65
    shade_mode: u8,  // 0=pwm, 1=temporal, 2=spatial
    parity: u8,
    out_rects: *mut i16,
    max_rects: u32,
    rect_cnt: &mut u32,
) {
    let rx1 = x1.max(0);
    let rx2 = x2.min(127);
    let ry1 = y1.max(0);
    let ry2 = y2.min(63);
    if rx1 > rx2 || ry1 > ry2 {
        return;
    }
    const BAYER4: [[u8; 4]; 4] = [
        [0, 128, 32, 160],
        [192, 64, 224, 96],
        [48, 176, 16, 144],
        [240, 112, 208, 80],
    ];
    match shade_mode {
        0 => {
            for sy in ry1..=ry2 {
                for sx in rx1..=rx2 {
                    set_1bit_px(fb, sx, sy);
                }
            }
            if !out_rects.is_null() && *rect_cnt < max_rects {
                let base = (*rect_cnt as usize) * 5;
                unsafe {
                    *out_rects.add(base) = rx1 as i16;
                    *out_rects.add(base + 1) = ry1 as i16;
                    *out_rects.add(base + 2) = rx2 as i16;
                    *out_rects.add(base + 3) = ry2 as i16;
                    *out_rects.add(base + 4) = shade_code;
                }
                *rect_cnt += 1;
            }
        }
        1 => {
            let par = (parity & 1) as i32;
            for sy in ry1..=ry2 {
                for sx in rx1..=rx2 {
                    if ((sx + sy + par) & 1) == 0 {
                        set_1bit_px(fb, sx, sy);
                    }
                }
            }
        }
        _ => {
            let thresh: u8 = match shade_code {
                0 => 89,
                1 => 115,
                2 => 128,
                _ => 166,
            };
            for sy in ry1..=ry2 {
                let brow = &BAYER4[(sy as usize) & 3];
                for sx in rx1..=rx2 {
                    if thresh > brow[(sx as usize) & 3] {
                        set_1bit_px(fb, sx, sy);
                    }
                }
            }
        }
    }
}

// Comment (optimization): Native Rust 20-band ballistic spectrum bar & peak-hold particle engine + 1-bit MSB-first framebuffer rasterizer (N006) replacing Python per-bar loops in LockScreenApp._draw_spectrum_bars.
#[allow(clippy::too_many_arguments)]
#[no_mangle]
pub unsafe extern "C" fn render_spectrum_bars_1bit(
    fb_1bit: *mut u8,
    live_bins: *const f32,
    bar_env: *mut f32,
    peaks: *mut f32,
    peak_holds: *mut f32,
    fall_ticks: *mut f32,
    init_state: u8,
    step_now: u8,
    show_live: u8,
    dt_ticks: f32,
    hold_frames: f32,
    exp_p: f32,
    v0_drift: f32,
    g_coeff: f32,
    x1: i32,
    y_top: i32,
    x2: i32,
    y_bot: i32,
    bars: i32,
    bar_style: u8,  // 0=solid, 1=led, 2=shaded, 3=hollow
    cap_style: u8,  // 0=off, 1=line, 2=pwm, 3=faint, 4=trail, 5=dot
    shade_mode: u8, // 0=pwm, 1=temporal, 2=spatial
    parity: u8,
    out_any_high: *mut u8,
    out_rects: *mut i16,
    max_rects: u32,
) -> u32 {
    if fb_1bit.is_null()
        || live_bins.is_null()
        || bar_env.is_null()
        || peaks.is_null()
        || peak_holds.is_null()
        || fall_ticks.is_null()
    {
        return 0;
    }
    let fb = std::slice::from_raw_parts_mut(fb_1bit, 1024);
    let live = std::slice::from_raw_parts(live_bins, 20);
    let env = std::slice::from_raw_parts_mut(bar_env, 20);
    let pks = std::slice::from_raw_parts_mut(peaks, 20);
    let holds = std::slice::from_raw_parts_mut(peak_holds, 20);
    let falls = std::slice::from_raw_parts_mut(fall_ticks, 20);

    if init_state != 0 {
        env.copy_from_slice(live);
        pks.fill(0.05);
        holds.fill(0.0);
        falls.fill(0.0);
    }

    let mut any_high = show_live != 0;
    if step_now != 0 {
        if show_live == 0 {
            any_high = false;
            let dec_k = 0.72f32.powf(dt_ticks);
            for idx in 0..20usize {
                let nv = (env[idx] * dec_k).max(0.05);
                env[idx] = nv;
                falls[idx] += dt_ticks;
                let t_norm = falls[idx] / 25.0;
                let grav = if exp_p > 0.0 { g_coeff * t_norm.powf(exp_p) } else { 0.0 };
                let step_d = (v0_drift + grav) * dt_ticks;
                pks[idx] = nv.max(pks[idx] - step_d);
                holds[idx] = 0.0;
                if nv > 0.06 || pks[idx] > 0.065 {
                    any_high = true;
                }
            }
        } else {
            any_high = true;
            let rel_k = 0.62f32.powf(dt_ticks);
            for idx in 0..20usize {
                let v = live[idx];
                let bv = if v >= env[idx] {
                    v
                } else {
                    (v + (env[idx] - v) * rel_k).max(0.05)
                };
                env[idx] = bv;
                if bv >= pks[idx] {
                    pks[idx] = bv;
                    holds[idx] = hold_frames;
                    falls[idx] = 0.0;
                } else if holds[idx] > 0.0 {
                    holds[idx] = (holds[idx] - dt_ticks).max(0.0);
                    falls[idx] = 0.0;
                } else {
                    falls[idx] += dt_ticks;
                    let t_norm = falls[idx] / 25.0;
                    let grav = if exp_p > 0.0 { g_coeff * t_norm.powf(exp_p) } else { 0.0 };
                    let step_d = (v0_drift + grav) * dt_ticks;
                    pks[idx] = bv.max(pks[idx] - step_d);
                }
            }
        }
    }

    if !out_any_high.is_null() {
        *out_any_high = if any_high { 1 } else { 0 };
    }

    let bars_n = bars.max(1);
    let span_w = (x2 - x1).max(1);
    let step_x = (span_w / bars_n).max(2);
    let bar_w = (step_x - 2).max(1);
    let used_w = (bars_n - 1) * step_x + (bar_w + 1);
    let start_x = x1 + ((span_w - used_w) / 2).max(0);
    let max_h = (y_bot - y_top).max(4);
    let mut rect_cnt = 0u32;

    for i in 0..bars_n {
        let bx = start_x + i * step_x;
        if bx + bar_w > x2 {
            break;
        }
        let b0 = ((i * 20) / bars_n).min(19) as usize;
        let mut b1 = (((((i + 1) * 20) as f32) / (bars_n as f32)).round() as usize)
            .max(b0 + 1)
            .min(20);
        if i == bars_n - 1 {
            b1 = 20;
        }
        let mut lvl = 0.0f32;
        let mut pk_lvl = 0.0f32;
        for b in b0..b1 {
            if env[b] > lvl {
                lvl = env[b];
            }
            if pks[b] > pk_lvl {
                pk_lvl = pks[b];
            }
        }
        let bh = if show_live != 0 || lvl > 0.06 {
            ((lvl * (max_h as f32)).round() as i32).max(2)
        } else {
            2
        };
        let pk_h = ((pk_lvl * (max_h as f32)).round() as i32).max(bh);
        let by0 = (y_bot - bh).max(y_top);

        match bar_style {
            1 => {
                fill_rect_1bit(fb, bx, by0, bx + bar_w, y_bot);
                let mut gy = y_bot - 2;
                while gy > by0 {
                    clear_hline_1bit(fb, bx, bx + bar_w, gy);
                    gy -= 3;
                }
            }
            2 => {
                if bh > 2 {
                    fill_shaded_rect_1bit(
                        fb, bx, by0 + 2, bx + bar_w, y_bot, 3, shade_mode, parity, out_rects, max_rects, &mut rect_cnt,
                    );
                }
                fill_rect_1bit(fb, bx, by0, bx + bar_w, y_bot.min(by0 + 1));
            }
            3 => {
                if bh <= 3 || bar_w < 2 {
                    fill_rect_1bit(fb, bx, by0, bx + bar_w, y_bot);
                } else {
                    draw_rect_outline_1bit(fb, bx, by0, bx + bar_w, y_bot);
                }
            }
            _ => {
                fill_rect_1bit(fb, bx, by0, bx + bar_w, y_bot);
            }
        }

        if cap_style != 0 {
            let eff_pk_h = if pk_h >= bh + 2 { pk_h } else { bh + 4 };
            let py = (y_bot - eff_pk_h - 1).max(y_top);
            if py < by0 - 1 {
                match cap_style {
                    2 => {
                        fill_shaded_rect_1bit(
                            fb, bx, py, bx + bar_w, py, 2, shade_mode, parity, out_rects, max_rects, &mut rect_cnt,
                        );
                    }
                    3 => {
                        fill_shaded_rect_1bit(
                            fb, bx, py, bx + bar_w, py, 0, shade_mode, parity, out_rects, max_rects, &mut rect_cnt,
                        );
                    }
                    4 => {
                        fill_shaded_rect_1bit(
                            fb, bx, py, bx + bar_w, py, 3, shade_mode, parity, out_rects, max_rects, &mut rect_cnt,
                        );
                        if py - 2 >= y_top {
                            fill_shaded_rect_1bit(
                                fb, bx, py - 2, bx + bar_w, py - 2, 0, shade_mode, parity, out_rects, max_rects, &mut rect_cnt,
                            );
                        }
                    }
                    5 => {
                        let mx = bx + ((bar_w - 1) >> 1).max(0);
                        fill_shaded_rect_1bit(
                            fb,
                            mx,
                            (py - 1).max(y_top),
                            (bx + bar_w).min(mx + 1),
                            py,
                            1,
                            shade_mode,
                            parity,
                            out_rects,
                            max_rects,
                            &mut rect_cnt,
                        );
                    }
                    _ => {
                        fill_rect_1bit(fb, bx, py, bx + bar_w, py);
                    }
                }
            }
        }
    }

    rect_cnt
}

#[inline]
fn clear_rect_1bit_buf(fb: &mut [u8; 1024], x1: i32, y1: i32, x2: i32, y2: i32) {
    let xa = x1.max(0);
    let xb = x2.min(127);
    let ya = y1.max(0);
    let yb = y2.min(63);
    if xa > xb || ya > yb {
        return;
    }
    for y in ya..=yb {
        let row = (y as usize) * 16;
        for x in xa..=xb {
            let xu = x as usize;
            fb[row + (xu >> 3)] &= !(0x80u8 >> (xu & 7));
        }
    }
}

// Comment (optimization): Zero-copy 3-phase UI/visualizer PWM plane compiler in Rust (N006), replacing 2x PIL image.copy(), 2x ImageDraw.Draw(), per-rect Python calls, and 2x pack_1bit_pages() roundtrips in Display.show().
#[no_mangle]
pub unsafe extern "C" fn compile_1bit_pwm_planes(
    raw_1bit: *const u8,
    invert: u8,
    rects: *const i16,
    n_rects: u32,
    out_hi: *mut u8,
    out_ph1: *mut u8,
    out_lo: *mut u8,
) {
    if raw_1bit.is_null() || out_hi.is_null() || out_ph1.is_null() || out_lo.is_null() {
        return;
    }
    let src = std::slice::from_raw_parts(raw_1bit, 1024);
    let mut hi_bits = [0u8; 1024];
    let mut ph1_bits = [0u8; 1024];
    let mut lo_bits = [0u8; 1024];
    hi_bits.copy_from_slice(src);
    ph1_bits.copy_from_slice(src);
    lo_bits.copy_from_slice(src);

    if !rects.is_null() && n_rects > 0 {
        let r_slice = std::slice::from_raw_parts(rects, (n_rects as usize) * 5);
        for ri in 0..(n_rects as usize) {
            let base = ri * 5;
            let rx1 = r_slice[base] as i32;
            let ry1 = r_slice[base + 1] as i32;
            let rx2 = r_slice[base + 2] as i32;
            let ry2 = r_slice[base + 3] as i32;
            let sh_q100 = r_slice[base + 4];
            clear_rect_1bit_buf(&mut lo_bits, rx1, ry1, rx2, ry2);
            if sh_q100 <= 55 {
                clear_rect_1bit_buf(&mut ph1_bits, rx1, ry1, rx2, ry2);
            }
        }
    }

    if invert != 0 {
        for i in 0..1024usize {
            hi_bits[i] = !hi_bits[i];
            ph1_bits[i] = !ph1_bits[i];
            lo_bits[i] = !lo_bits[i];
        }
    }

    let d_hi = std::slice::from_raw_parts_mut(out_hi, 1024);
    let d_ph1 = std::slice::from_raw_parts_mut(out_ph1, 1024);
    let d_lo = std::slice::from_raw_parts_mut(out_lo, 1024);
    pack_1bit_slice(&hi_bits, d_hi);
    pack_1bit_slice(&ph1_bits, d_ph1);
    pack_1bit_slice(&lo_bits, d_lo);
}

#[repr(C)]
struct MonoTimespec {
    tv_sec: i64,
    tv_nsec: i64,
}

#[repr(C)]
#[derive(Copy, Clone)]
struct LinuxI2cMsg {
    addr: u16,
    flags: u16,
    len: u16,
    buf: *mut u8,
}

#[repr(C)]
struct LinuxI2cRdwrData {
    msgs: *mut LinuxI2cMsg,
    nmsgs: u32,
}

extern "C" {
    fn clock_gettime(clk_id: i32, tp: *mut MonoTimespec) -> i32;
}

#[inline]
unsafe fn mono_now_sec() -> f64 {
    let mut ts = MonoTimespec { tv_sec: 0, tv_nsec: 0 };
    clock_gettime(1, &mut ts);
    (ts.tv_sec as f64) + (ts.tv_nsec as f64) * 1e-9
}

// Comment (optimization): Zero-copy 155.18Hz Core-1 SH1106/SSD1306 dirty-span scanner + CLOCK_MONOTONIC deadline spin + <=4-msg chunked I2C_RDWR (0x0707) burst executor in Rust (N001, N006).
#[allow(clippy::too_many_arguments)]
#[no_mangle]
pub unsafe extern "C" fn flush_i2c0_dirty_spans(
    i2c_fd: i32,
    addr: u16,
    col_base: u8,
    has_prev: u8,
    prev_1024: *mut u8,
    curr_1024: *const u8,
    dl_sec: f64,
    out_wake_sec: *mut f64,
    out_ioctl_ms: *mut f64,
    out_dirty_mask: *mut u8,
    out_dirty_pages: *mut u32,
    out_bytes: *mut u32,
    out_nmsgs: *mut u32,
) -> i32 {
    if prev_1024.is_null() || curr_1024.is_null() {
        return -1;
    }
    let prev = std::slice::from_raw_parts_mut(prev_1024, 1024);
    let curr = std::slice::from_raw_parts(curr_1024, 1024);

    const PAGE_ORDER: [usize; 8] = [3, 4, 5, 2, 0, 1, 6, 7];
    let mut spans = [(0u8, 0u8, 0u8); 64];
    let mut span_cnt = 0usize;
    let mut dirty_mask = 0u8;
    let mut d_pages = 0u32;
    let mut total_bytes = 0u32;

    if has_prev != 0 {
        for &p in &PAGE_ORDER {
            let off = p * 128;
            let c_pg = &curr[off..off + 128];
            let p_pg = &mut prev[off..off + 128];
            if c_pg == p_pg {
                continue;
            }
            dirty_mask |= 1u8 << p;
            d_pages += 1;
            let mut in_span = false;
            let mut x0 = 0usize;
            let mut last_nz = 0usize;
            for x in 0..128usize {
                if c_pg[x] != p_pg[x] {
                    if !in_span {
                        in_span = true;
                        x0 = x;
                        last_nz = x;
                    } else if x - last_nz <= 10 {
                        last_nz = x;
                    } else {
                        if span_cnt < 64 {
                            spans[span_cnt] = (p as u8, x0 as u8, last_nz as u8);
                            span_cnt += 1;
                        }
                        total_bytes += (last_nz - x0 + 1) as u32;
                        x0 = x;
                        last_nz = x;
                    }
                }
            }
            if in_span {
                if span_cnt < 64 {
                    spans[span_cnt] = (p as u8, x0 as u8, last_nz as u8);
                    span_cnt += 1;
                }
                total_bytes += (last_nz - x0 + 1) as u32;
            }
        }
    } else {
        for &p in &PAGE_ORDER {
            dirty_mask |= 1u8 << p;
            d_pages += 1;
            if span_cnt < 64 {
                spans[span_cnt] = (p as u8, 0u8, 127u8);
                span_cnt += 1;
            }
            total_bytes += 128;
        }
    }

    if dl_sec > 0.0 {
        while mono_now_sec() < dl_sec {
            std::hint::spin_loop();
        }
    }
    let t_wake = mono_now_sec();
    if !out_wake_sec.is_null() {
        *out_wake_sec = t_wake;
    }

    let mut ioctl_ms = 0.0f64;
    let mut nmsgs_total = 0u32;
    if i2c_fd >= 0 && span_cnt > 0 {
        let t_io0 = mono_now_sec();
        let mut cmd0: [u8; 4];
        let mut cmd1: [u8; 4];
        let mut dat0 = [0u8; 130];
        let mut dat1 = [0u8; 130];
        dat0[0] = 0x40;
        dat1[0] = 0x40;

        let mut idx = 0usize;
        while idx < span_cnt {
            let chunk_n = (span_cnt - idx).min(2);
            let mut msgs = [LinuxI2cMsg {
                addr,
                flags: 0,
                len: 0,
                buf: std::ptr::null_mut(),
            }; 4];

            for ci in 0..chunk_n {
                let (p, x0, x1) = spans[idx + ci];
                let col = col_base.wrapping_add(x0);
                let slen = (x1 as usize) - (x0 as usize) + 1;
                let src_off = (p as usize) * 128 + (x0 as usize);
                if ci == 0 {
                    cmd0 = [0x00, 0xB0 + p, col & 0x0F, 0x10 | ((col >> 4) & 0x0F)];
                    dat0[1..1 + slen].copy_from_slice(&curr[src_off..src_off + slen]);
                    msgs[0].len = 4;
                    msgs[0].buf = cmd0.as_mut_ptr();
                    msgs[1].len = (1 + slen) as u16;
                    msgs[1].buf = dat0.as_mut_ptr();
                } else {
                    cmd1 = [0x00, 0xB0 + p, col & 0x0F, 0x10 | ((col >> 4) & 0x0F)];
                    dat1[1..1 + slen].copy_from_slice(&curr[src_off..src_off + slen]);
                    msgs[2].len = 4;
                    msgs[2].buf = cmd1.as_mut_ptr();
                    msgs[3].len = (1 + slen) as u16;
                    msgs[3].buf = dat1.as_mut_ptr();
                }
            }

            let nm = (chunk_n * 2) as u32;
            let mut rdwr = LinuxI2cRdwrData {
                msgs: msgs.as_mut_ptr(),
                nmsgs: nm,
            };
            if ioctl(i2c_fd, 0x0707, &mut rdwr as *mut LinuxI2cRdwrData) < 0 {
                return -1;
            }
            nmsgs_total += nm;
            idx += chunk_n;
        }
        ioctl_ms = (mono_now_sec() - t_io0) * 1000.0;
    }

    if has_prev != 0 {
        for si in 0..span_cnt {
            let (p, x0, x1) = spans[si];
            let off = (p as usize) * 128;
            let xa = x0 as usize;
            let xb = x1 as usize;
            prev[off + xa..=off + xb].copy_from_slice(&curr[off + xa..=off + xb]);
        }
    } else {
        prev.copy_from_slice(curr);
    }

    if !out_ioctl_ms.is_null() {
        *out_ioctl_ms = ioctl_ms;
    }
    if !out_dirty_mask.is_null() {
        *out_dirty_mask = dirty_mask;
    }
    if !out_dirty_pages.is_null() {
        *out_dirty_pages = d_pages;
    }
    if !out_bytes.is_null() {
        *out_bytes = total_bytes;
    }
    if !out_nmsgs.is_null() {
        *out_nmsgs = nmsgs_total;
    }
    0
}
// Comment (optimization): Zero-alloc Core-1 155.18Hz full-screen PWM burst executor in Rust (N001, N006): linear 0..7 page order, 10B span split + <=12B coalescing when spans*2>16, and <=8-msg (4-span) chunked I2C_RDWR (0x0707) bursts.
#[allow(clippy::too_many_arguments)]
#[no_mangle]
pub unsafe extern "C" fn flush_i2c0_fs_pwm_spans(
    i2c_fd: i32, addr: u16, col_base: u8, has_prev: u8,
    prev_1024: *mut u8, curr_1024: *const u8,
    out_ioctl_ms: *mut f64, out_dirty_mask: *mut u8,
    out_dirty_pages: *mut u32, out_bytes: *mut u32, out_nmsgs: *mut u32,
) -> i32 {
    if prev_1024.is_null() || curr_1024.is_null() { return -1; }
    let prev = std::slice::from_raw_parts_mut(prev_1024, 1024);
    let curr = std::slice::from_raw_parts(curr_1024, 1024);
    let mut spans = [(0u8, 0u8, 0u8); 64];
    let mut span_cnt = 0usize;
    let mut dirty_mask = 0u8;
    let mut d_pages = 0u32;
    for p in 0..8usize {
        let off = p * 128;
        let c_pg = &curr[off..off + 128];
        if has_prev == 0 {
            dirty_mask |= 1u8 << p; d_pages += 1;
            if span_cnt < 64 { spans[span_cnt] = (p as u8, 0, 127); span_cnt += 1; }
            continue;
        }
        let p_pg = &prev[off..off + 128];
        if c_pg == p_pg { continue; }
        dirty_mask |= 1u8 << p; d_pages += 1;
        let (mut in_sp, mut x0, mut last_nz) = (false, 0usize, 0usize);
        for x in 0..128usize {
            if c_pg[x] != p_pg[x] {
                if !in_sp { in_sp = true; x0 = x; last_nz = x; }
                // Comment (optimization): On mv64xxx_i2c @ 800kHz, a new SH1106 span costs 7 wire bytes + 2 START/STOP IRQs (~13 byte-times); bridging <=13B gaps (and <=16B when >16 msgs) lowers avgM and peak ph0 io.
                else if x - last_nz <= 13 { last_nz = x; }
                else {
                    if span_cnt < 64 { spans[span_cnt] = (p as u8, x0 as u8, last_nz as u8); span_cnt += 1; }
                    x0 = x; last_nz = x;
                }
            }
        }
        if in_sp && span_cnt < 64 { spans[span_cnt] = (p as u8, x0 as u8, last_nz as u8); span_cnt += 1; }
    }
    while span_cnt * 2 > 16 {
        let (mut best_g, mut best_i) = (999i32, 64usize);
        for i in 0..span_cnt.saturating_sub(1) {
            if spans[i].0 == spans[i + 1].0 {
                let g = (spans[i + 1].1 as i32) - (spans[i].2 as i32) - 1;
                if g < best_g { best_g = g; best_i = i; }
            }
        }
        if best_i >= span_cnt || best_g > 16 { break; }
        spans[best_i].2 = spans[best_i + 1].2;
        for k in (best_i + 1)..(span_cnt - 1) { spans[k] = spans[k + 1]; }
        span_cnt -= 1;
    }
    let mut total_bytes = 0u32;
    for si in 0..span_cnt { total_bytes += (spans[si].2 as u32) - (spans[si].1 as u32) + 1; }
    let (mut ioctl_ms, mut nmsgs_total) = (0.0f64, 0u32);
    if i2c_fd >= 0 && span_cnt > 0 {
        let t0 = mono_now_sec();
        let mut cmds = [[0u8; 4]; 4];
        let mut dats = [[0u8; 130]; 4];
        for ci in 0..4 { dats[ci][0] = 0x40; }
        let mut idx = 0usize;
        while idx < span_cnt {
            let cn = (span_cnt - idx).min(4);
            let mut msgs = [LinuxI2cMsg { addr, flags: 0, len: 0, buf: std::ptr::null_mut() }; 8];
            for ci in 0..cn {
                let (p, x0, x1) = spans[idx + ci];
                let col = col_base.wrapping_add(x0);
                let slen = (x1 as usize) - (x0 as usize) + 1;
                let off = (p as usize) * 128 + (x0 as usize);
                cmds[ci] = [0x00, 0xB0 + p, col & 0x0F, 0x10 | ((col >> 4) & 0x0F)];
                dats[ci][1..1 + slen].copy_from_slice(&curr[off..off + slen]);
                msgs[ci * 2].len = 4; msgs[ci * 2].buf = cmds[ci].as_mut_ptr();
                msgs[ci * 2 + 1].len = (1 + slen) as u16; msgs[ci * 2 + 1].buf = dats[ci].as_mut_ptr();
            }
            let nm = (cn * 2) as u32;
            let mut rdwr = LinuxI2cRdwrData { msgs: msgs.as_mut_ptr(), nmsgs: nm };
            if ioctl(i2c_fd, 0x0707, &mut rdwr as *mut LinuxI2cRdwrData) < 0 { return -1; }
            nmsgs_total += nm; idx += cn;
        }
        ioctl_ms = (mono_now_sec() - t0) * 1000.0;
    }
    if has_prev != 0 {
        for si in 0..span_cnt {
            let (p, x0, x1) = spans[si];
            let off = (p as usize) * 128;
            prev[off + (x0 as usize)..=off + (x1 as usize)].copy_from_slice(&curr[off + (x0 as usize)..=off + (x1 as usize)]);
        }
    } else { prev.copy_from_slice(curr); }
    if !out_ioctl_ms.is_null() { *out_ioctl_ms = ioctl_ms; }
    if !out_dirty_mask.is_null() { *out_dirty_mask = dirty_mask; }
    if !out_dirty_pages.is_null() { *out_dirty_pages = d_pages; }
    if !out_bytes.is_null() { *out_bytes = total_bytes; }
    if !out_nmsgs.is_null() { *out_nmsgs = nmsgs_total; }
    0
}
// Comment (optimization): Zero-PIL sub-rect 3-phase PWM + L8 composite blitter for Display.draw_gray_frame() in Rust (N006).
// has_prev_planes: 0=init ph1/lo/src_gray from base_1bit; 1=ph1/lo/src_gray valid; 2=ph1/lo valid, init src_gray from base_1bit.
#[allow(clippy::too_many_arguments)]
#[no_mangle]
pub unsafe extern "C" fn blit_gray_patch_3phase(
    base_1bit: *mut u8,
    ph1_1bit: *mut u8,
    lo_1bit: *mut u8,
    src_gray: *mut u8,
    has_prev_planes: u8,
    x0: i32,
    y0: i32,
    w: i32,
    h: i32,
    patch_gray: *const u8,
    lo0: u8,
    lo1: u8,
    hi0: u8,
    hi1: u8,
    algo: u8,
    d_lut_ptr: *const u8,
    tile_ptr: *const u8,
) {
    if base_1bit.is_null() || ph1_1bit.is_null() || lo_1bit.is_null() || src_gray.is_null() || patch_gray.is_null() || w <= 0 || h <= 0 {
        return;
    }
    let base = std::slice::from_raw_parts_mut(base_1bit, 1024);
    let ph1 = std::slice::from_raw_parts_mut(ph1_1bit, 1024);
    let lo = std::slice::from_raw_parts_mut(lo_1bit, 1024);
    let src_g = std::slice::from_raw_parts_mut(src_gray, 8192);
    let wu = w as usize;
    let hu = h as usize;
    let patch = std::slice::from_raw_parts(patch_gray, wu * hu);
    let d_lut = if d_lut_ptr.is_null() { None } else { Some(std::slice::from_raw_parts(d_lut_ptr, 256)) };
    let tile = if tile_ptr.is_null() { None } else { Some(std::slice::from_raw_parts(tile_ptr, 8192)) };

    if has_prev_planes == 0 {
        ph1.copy_from_slice(base);
        lo.copy_from_slice(base);
    }
    if has_prev_planes == 0 || has_prev_planes == 2 {
        for y in 0..64usize {
            let row1 = y * 16;
            let rowg = y * 128;
            for x in 0..128usize {
                let on = (base[row1 + (x >> 3)] & (0x80u8 >> (x & 7))) != 0;
                src_g[rowg + x] = if on { 255 } else { 0 };
            }
        }
    }

    let mut levels = vec![0u8; wu * hu];
    quantize_4level_pwm_dither(patch, wu, hu, x0, y0, lo0, lo1, hi0, hi1, algo, d_lut, tile, &mut levels);

    for py in 0..hu {
        let dy = y0 + (py as i32);
        if !(0..64).contains(&dy) {
            continue;
        }
        let row1 = (dy as usize) * 16;
        let rowg = (dy as usize) * 128;
        let prow = py * wu;
        for px in 0..wu {
            let dx = x0 + (px as i32);
            if !(0..128).contains(&dx) {
                continue;
            }
            let idx = prow + px;
            let dxu = dx as usize;
            src_g[rowg + dxu] = patch[idx];
            let lvl = levels[idx];
            let bi = row1 + (dxu >> 3);
            let bm = 0x80u8 >> (dxu & 7);
            if lvl >= 1 { base[bi] |= bm; } else { base[bi] &= !bm; }
            if lvl >= 2 { ph1[bi] |= bm; } else { ph1[bi] &= !bm; }
            if lvl >= 3 { lo[bi] |= bm; } else { lo[bi] &= !bm; }
        }
    }
}
// Comment (optimization): Native CLOCK_MONOTONIC deadline spin-wait in Rust (N005) called before bus_lock so Core-1 avoids CPython bytecode loop jitter without holding I2C bus_lock during the wait.
#[no_mangle]
pub unsafe extern "C" fn spin_until_mono(dl_sec: f64) -> f64 {
    if dl_sec > 0.0 {
        while mono_now_sec() < dl_sec {
            std::hint::spin_loop();
        }
    }
    mono_now_sec()
}
