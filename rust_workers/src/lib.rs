// /vipxpert_minimal_os/rust_workers/src/lib.rs
// Zero-IPC native Rust SH1106/SSD1306 vertical-page bit-packer loaded via ctypes in Display.

#[no_mangle]
pub unsafe extern "C" fn pack_1bit_pages(raw_1bit: *const u8, out_pages: *mut u8) {
    if raw_1bit.is_null() || out_pages.is_null() {
        return;
    }
    let src = std::slice::from_raw_parts(raw_1bit, 1024);
    let dst = std::slice::from_raw_parts_mut(out_pages, 1024);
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
/// mode: 0=off, 1=dithering, 2=pwm, 3=hybrid
/// algo: 0=matrix tile (tile_ptr), 1=atkinson, 2=sierra, 3=floyd
/// Returns: 0 (static 1-plane in out_hi), 2 (3-phase PWM in out_hi/out_ph1/out_lo),
///          or 0x100 (static dither in out_hi + Hybrid kept_gray==0 hold trigger).
#[no_mangle]
pub unsafe extern "C" fn compile_gray_fullscreen(
    gray_ptr: *const u8,
    overlay_ptr: *const u8,
    t0: u8,
    t1: u8,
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

    if mode == 1 || (mode == 3 && in_dither != 0) {
        let mut dith = [0u8; 1024];
        if let Some(lut) = d_lut {
            pack_dither_pages(gray, ov, inv, algo, lut, tile, &mut dith);
        }
        hi.copy_from_slice(&dith);
        return 0;
    }

    // Mode 2 (Pure PWM) or Mode 3 (Hybrid): pack 3-phase planes directly from grayscale + overlay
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
                    let v = gray[y * 128 + x];
                    if (v >= t0) ^ inv { b_hi |= m; }
                    if (v >= t1) ^ inv { b_ph1 |= m; }
                    if (v >= t2) ^ inv { b_lo |= m; }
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

    if mode == 2 || total_cost <= pwm_budget || d_lut.is_none() {
        return 2;
    }

    // Mode 3 Hybrid overflow: keep lightest gray pages in PWM and dither only overflow pages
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
        if used_b + cost <= pwm_budget {
            used_b += cost;
            kept_gray += 1;
        } else {
            overflow[p] = true;
        }
    }

    let mut dith = [0u8; 1024];
    pack_dither_pages(gray, ov, inv, algo, d_lut.unwrap(), tile, &mut dith);

    if kept_gray == 0 {
        hi.copy_from_slice(&dith);
        return 0x100;
    }

    for p in 0..8usize {
        if overflow[p] {
            let off = p * 128;
            hi[off..off + 128].copy_from_slice(&dith[off..off + 128]);
            ph1[off..off + 128].copy_from_slice(&dith[off..off + 128]);
            lo[off..off + 128].copy_from_slice(&dith[off..off + 128]);
        }
    }
    2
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
