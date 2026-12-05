// /vipxpert_minimal_os/rust_workers/src/bin/cart_libretro.rs
// Zero-dependency Universal Libretro SHM+IPC Adapter (NES/GB/GBC/GBA/Arduboy) for Vipxpert Zero OS.
// Usage: cart_libretro <core_libretro.so> <rom_path> <shm_path>

use std::env;
use std::ffi::{c_char, c_void, CStr, CString};
use std::fs::OpenOptions;
use std::io::{Read, Seek, SeekFrom, Write};
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicU32, Ordering};
use std::sync::{Arc, Mutex, OnceLock};
use std::thread;
use std::time::{Duration, Instant};

const SHM_HEADER_SIZE: usize = 64;
const OLED_W: usize = 128;
const OLED_H: usize = 64;

const RTLD_NOW: i32 = 2;
const RTLD_LOCAL: i32 = 0;

const RETRO_ENVIRONMENT_GET_CAN_DUPE: u32 = 3;
const RETRO_ENVIRONMENT_SHUTDOWN: u32 = 7;
const RETRO_ENVIRONMENT_GET_SYSTEM_DIRECTORY: u32 = 9;
const RETRO_ENVIRONMENT_SET_PIXEL_FORMAT: u32 = 10;
const RETRO_ENVIRONMENT_GET_VARIABLE: u32 = 15;
const RETRO_ENVIRONMENT_SET_VARIABLES: u32 = 16;
const RETRO_ENVIRONMENT_GET_VARIABLE_UPDATE: u32 = 17;
const RETRO_ENVIRONMENT_GET_RUMBLE_INTERFACE: u32 = 23;
const RETRO_ENVIRONMENT_GET_LOG_INTERFACE: u32 = 27;
const RETRO_ENVIRONMENT_GET_SAVE_DIRECTORY: u32 = 31;
const RETRO_ENVIRONMENT_SET_SYSTEM_AV_INFO: u32 = 32;
const RETRO_ENVIRONMENT_SET_GEOMETRY: u32 = 37;
const RETRO_ENVIRONMENT_GET_CORE_OPTIONS_VERSION: u32 = 52;

const RETRO_PIXEL_FORMAT_0RGB1555: u32 = 0;
const RETRO_PIXEL_FORMAT_XRGB8888: u32 = 1;
const RETRO_PIXEL_FORMAT_RGB565: u32 = 2;

const RETRO_DEVICE_JOYPAD: u32 = 1;
const RETRO_DEVICE_ANALOG: u32 = 5;
const SIGSTOP: i32 = 19;
const SIGCONT: i32 = 18;

extern "C" {
    fn dlopen(filename: *const c_char, flags: i32) -> *mut c_void;
    fn dlsym(handle: *mut c_void, symbol: *const c_char) -> *mut c_void;
    fn dlclose(handle: *mut c_void) -> i32;
    fn dlerror() -> *const c_char;
    fn kill(pid: i32, sig: i32) -> i32;
}

#[repr(C)]
struct RetroVariable {
    key: *const c_char,
    value: *const c_char,
}

#[repr(C)]
struct RetroRumbleInterface {
    set_rumble_state: extern "C" fn(u32, u32, u16) -> bool,
}

extern "C" fn cb_set_rumble_state(_port: u32, _effect: u32, _strength: u16) -> bool {
    false
}

#[repr(C)]
struct RetroGameInfo {
    path: *const c_char,
    data: *const c_void,
    size: usize,
    meta: *const c_char,
}

#[repr(C)]
#[derive(Default, Copy, Clone)]
struct RetroGameGeometry {
    base_width: u32,
    base_height: u32,
    max_width: u32,
    max_height: u32,
    aspect_ratio: f32,
}

#[repr(C)]
#[derive(Default, Copy, Clone)]
struct RetroSystemTiming {
    fps: f64,
    sample_rate: f64,
}

#[repr(C)]
#[derive(Default, Copy, Clone)]
struct RetroSystemAvInfo {
    geometry: RetroGameGeometry,
    timing: RetroSystemTiming,
}

struct CoreRuntime {
    pixel_format: AtomicU32,
    scale_mode: AtomicU32,
    zoom_pct: AtomicU32,
    rot: AtomicU32,
    pan_x: std::sync::atomic::AtomicI32,
    pan_y: std::sync::atomic::AtomicI32,
    buttons_down: AtomicU32,
    audio_muted: AtomicBool,
    shutdown_req: AtomicBool,
    j2me_var_dirty: AtomicBool,
    src_dims: AtomicU32,
    is_j2me: bool,
    j2me_res: Mutex<CString>,
    j2me_sound: CString,
    j2me_fps: CString,
    j2me_noalpha: CString,
    sys_dir: CString,
    save_dir: CString,
    oled_fb: Mutex<[u8; OLED_W * OLED_H]>,
    audio_buf: Mutex<Vec<u8>>,
}

fn signal_child_processes(sig: i32) {
    let my_pid = std::process::id();
    let task_children = format!("/proc/{}/task/{}/children", my_pid, my_pid);
    if let Ok(txt) = std::fs::read_to_string(&task_children) {
        for tok in txt.split_whitespace() {
            if let Ok(cpid) = tok.parse::<i32>() {
                if cpid > 1 {
                    unsafe {
                        let _ = kill(cpid, sig);
                    }
                }
            }
        }
    } else if let Ok(entries) = std::fs::read_dir("/proc") {
        let ppid_needle = format!("PPid:\t{}", my_pid);
        for ent in entries.flatten() {
            if let Ok(cpid) = ent.file_name().to_string_lossy().parse::<i32>() {
                if cpid > 1 {
                    if let Ok(st) = std::fs::read_to_string(ent.path().join("status")) {
                        if st.lines().any(|l| l.trim() == ppid_needle.trim()) {
                            unsafe {
                                let _ = kill(cpid, sig);
                            }
                        }
                    }
                }
            }
        }
    }
}

static RT: OnceLock<CoreRuntime> = OnceLock::new();

fn rt() -> &'static CoreRuntime {
    RT.get().expect("CoreRuntime initialized")
}

#[inline]
fn read_u32_le(buf: &[u8], off: usize) -> u32 {
    u32::from_le_bytes([buf[off], buf[off + 1], buf[off + 2], buf[off + 3]])
}


#[inline]
unsafe fn extract_row_luma(data: *const u8, pitch: usize, fmt: u32, sy: usize, w: usize, out: &mut [u8]) {
    let row = data.add(sy * pitch);
    match fmt {
        RETRO_PIXEL_FORMAT_XRGB8888 => {
            let p32 = row as *const u32;
            for x in 0..w {
                let p = p32.add(x).read_unaligned();
                let r = (p >> 16) & 0xFF;
                let g = (p >> 8) & 0xFF;
                let b = p & 0xFF;
                out[x] = ((r * 77 + g * 150 + b * 29) >> 8) as u8;
            }
        }
        RETRO_PIXEL_FORMAT_RGB565 => {
            let p16 = row as *const u16;
            for x in 0..w {
                let p = p16.add(x).read_unaligned() as u32;
                let r5 = (p >> 11) & 0x1F;
                let g6 = (p >> 5) & 0x3F;
                let b5 = p & 0x1F;
                let r = (r5 << 3) | (r5 >> 2);
                let g = (g6 << 2) | (g6 >> 4);
                let b = (b5 << 3) | (b5 >> 2);
                out[x] = ((r * 77 + g * 150 + b * 29) >> 8) as u8;
            }
        }
        _ => {
            let p16 = row as *const u16;
            for x in 0..w {
                let p = p16.add(x).read_unaligned() as u32;
                let r5 = (p >> 10) & 0x1F;
                let g5 = (p >> 5) & 0x1F;
                let b5 = p & 0x1F;
                let r = (r5 << 3) | (r5 >> 2);
                let g = (g5 << 3) | (g5 >> 2);
                let b = (b5 << 3) | (b5 >> 2);
                out[x] = ((r * 77 + g * 150 + b * 29) >> 8) as u8;
            }
        }
    }
}

#[inline]
fn sample_luma(data: *const u8, pitch: usize, fmt: u32, sx: usize, sy: usize) -> u8 {
    unsafe {
        let row = data.add(sy * pitch);
        let (r, g, b) = match fmt {
            RETRO_PIXEL_FORMAT_XRGB8888 => {
                let p = (row as *const u32).add(sx).read_unaligned();
                (((p >> 16) & 0xFF) as u32, ((p >> 8) & 0xFF) as u32, (p & 0xFF) as u32)
            }
            RETRO_PIXEL_FORMAT_RGB565 => {
                let p = (row as *const u16).add(sx).read_unaligned() as u32;
                let r5 = (p >> 11) & 0x1F;
                let g6 = (p >> 5) & 0x3F;
                let b5 = p & 0x1F;
                ((r5 << 3) | (r5 >> 2), (g6 << 2) | (g6 >> 4), (b5 << 3) | (b5 >> 2))
            }
            _ => {
                // 0RGB1555
                let p = (row as *const u16).add(sx).read_unaligned() as u32;
                let r5 = (p >> 10) & 0x1F;
                let g5 = (p >> 5) & 0x1F;
                let b5 = p & 0x1F;
                ((r5 << 3) | (r5 >> 2), (g5 << 3) | (g5 >> 2), (b5 << 3) | (b5 >> 2))
            }
        };
        ((r * 77 + g * 150 + b * 29) >> 8) as u8
    }
}

// Comment (decision): Universal RGB->8-bit-luma zero-stretch aspect-preserving scaler for any Libretro core (NES/GB/GBC/GBA/Arduboy).
// scale_mode 0 = Fill/Cover (uniform width=128, center vertical crop), 1 = Fit (uniform height=64, centered letterbox), 2 = 1:1 Native Crop.
unsafe extern "C" fn cb_video_refresh(data: *const c_void, width: u32, height: u32, pitch: usize) {
    if data.is_null() || width == 0 || height == 0 {
        return;
    }
    let state = rt();
    let fmt = state.pixel_format.load(Ordering::Relaxed);
    let scale_mode = state.scale_mode.load(Ordering::Relaxed);
    let w = width as usize;
    let h = height as usize;
    state
        .src_dims
        .store(((width & 0xFFFF) << 16) | (height & 0xFFFF), Ordering::Relaxed);
    let ptr = data as *const u8;

    let mut fb = state.oled_fb.lock().unwrap();
    match scale_mode {
        1 => {
            // Fit: preserve aspect inside 128x64 with black pillar/letterbox
            fb.fill(0);
            let (dw, dh) = if w * OLED_H >= h * OLED_W {
                (OLED_W, ((h * OLED_W) / w).clamp(1, OLED_H))
            } else {
                (((w * OLED_H) / h).clamp(1, OLED_W), OLED_H)
            };
            let ox = (OLED_W - dw) / 2;
            let oy = (OLED_H - dh) / 2;
            for y in 0..dh {
                let sy = (y * h) / dh;
                for x in 0..dw {
                    let sx = (x * w) / dw;
                    fb[(oy + y) * OLED_W + (ox + x)] = sample_luma(ptr, pitch, fmt, sx, sy);
                }
            }
        }
        2 => {
            // 1:1 Native Crop centered
            fb.fill(0);
            let cw = w.min(OLED_W);
            let ch = h.min(OLED_H);
            let sx0 = (w - cw) / 2;
            let sy0 = (h - ch) / 2;
            let dx0 = (OLED_W - cw) / 2;
            let dy0 = (OLED_H - ch) / 2;
            for y in 0..ch {
                for x in 0..cw {
                    fb[(dy0 + y) * OLED_W + (dx0 + x)] = sample_luma(ptr, pitch, fmt, sx0 + x, sy0 + y);
                }
            }
        }
        3 => {
            // Custom Zoom, Pan, and Rotation (0=0, 1=90CW, 2=180, 3=270CW) with strict 1:1 uniform aspect ratio (never stretched)
            let raw_zoom = state.zoom_pct.load(Ordering::Relaxed);
            let pan_x = state.pan_x.load(Ordering::Relaxed).clamp(-1000, 1000) as f32 / 1000.0;
            let pan_y = state.pan_y.load(Ordering::Relaxed).clamp(-1000, 1000) as f32 / 1000.0;
            let rot = state.rot.load(Ordering::Relaxed) & 0x3;
            // Comment (decision): Swap logical display dimensions to 64x128 when rotated 90/270 so Fit/Zoom preserve exact 1:1 aspect ratio on the vertical OLED.
            let (disp_w, disp_h) = if (rot & 1) != 0 { (OLED_H, OLED_W) } else { (OLED_W, OLED_H) };
            let wf = w as f32;
            let hf = h as f32;
            let fit_w = 100.0f32;
            let fit_h = 100.0f32 * (wf / hf) / ((disp_w as f32) / (disp_h as f32));
            let min_fit = fit_w.min(fit_h);
            let max_fit = fit_w.max(fit_h);
            // Comment (invariant): Fit Screen (4) must use min_fit (not fit_h) so rotating to 64x128 vertical never over-zooms/crops games wider than 1:2; Fill (3) uses max_fit to cover both axes.
            let zoom = match raw_zoom {
                3 => max_fit,
                4 => min_fit,
                z => (z.clamp(15, 400) as f32).max((min_fit * 0.5).max(15.0)),
            };
            let vw = wf * 100.0 / zoom;
            let vh = vw * (disp_h as f32) / (disp_w as f32);
            // Comment (decision): Keep pan direction non-inverting whether zoomed in (vw <= wf shifts source crop right/down) or shrunk/pillarboxed (vw > wf shifts game window right/down).
            let sx_shift = if vw <= wf {
                pan_x * ((wf - vw) * 0.5)
            } else {
                -pan_x * ((vw - wf) * 0.5)
            };
            let sy_shift = if vh <= hf {
                pan_y * ((hf - vh) * 0.5)
            } else {
                -pan_y * ((vh - hf) * 0.5)
            };
            let cx = wf * 0.5 + sx_shift;
            let cy = hf * 0.5 + sy_shift;
            let x0 = cx - vw * 0.5;
            let y0 = cy - vh * 0.5;
            // Comment (quality): Use exact fractional area-weighted box resampling when downscaling (step > 1.0) so 1px/2px NES checkerboard/dither tiles average into steady gray instead of aliasing into scrolling black/white moire bands; use bilinear only when magnifying.
            let step_x = vw / disp_w as f32;
            let step_y = vh / disp_h as f32;
            let use_area = step_x > 1.0 || step_y > 1.0;
            let write_px = |fb: &mut [u8; OLED_W * OLED_H], dx: usize, dy: usize, val: u8| {
                let (ox, oy) = match rot {
                    1 => (OLED_W - 1 - dy, dx),
                    2 => (OLED_W - 1 - dx, OLED_H - 1 - dy),
                    3 => (dy, OLED_H - 1 - dx),
                    _ => (dx, dy),
                };
                fb[oy * OLED_W + ox] = val;
            };
            // Comment (performance): Precompute Q8 X-spans once per frame and run separable row-luma extraction (match fmt hoisted out of pixel loop) so downscaling runs zero f32 and zero format branches per source pixel.
            let mut x_spans = [(0usize, 0usize, 0u32, 0u32, 0u32); OLED_W];
            if use_area && w <= 1024 {
                for dx in 0..disp_w {
                    let fx0 = x0 + (dx as f32) * step_x;
                    let fx1 = fx0 + step_x;
                    if fx1 <= 0.0 || fx0 >= wf {
                        continue;
                    }
                    let cx0 = fx0.max(0.0);
                    let cx1 = fx1.min(wf);
                    let ix0 = (cx0.floor() as usize).min(w - 1);
                    let ix1 = (cx1.ceil() as usize).clamp(ix0 + 1, w);
                    let w_first = ((cx1.min((ix0 + 1) as f32) - cx0.max(ix0 as f32)).max(0.0) * 256.0 + 0.5) as u32;
                    let (w_last, x_wsum) = if ix1 - ix0 == 1 {
                        (0u32, w_first)
                    } else {
                        let last = ix1 - 1;
                        let wl = ((cx1.min((last + 1) as f32) - cx0.max(last as f32)).max(0.0) * 256.0 + 0.5) as u32;
                        let mid = ((ix1 - ix0 - 2) as u32) << 8;
                        (wl, w_first + mid + wl)
                    };
                    x_spans[dx] = (ix0, ix1, w_first, w_last, x_wsum);
                }
            }
            let mut row_luma = [0u8; 1024];
            let mut last_extracted_sy = usize::MAX;
            let mut acc_row = [0u64; OLED_W];
            for dy in 0..disp_h {
                let fy0 = y0 + (dy as f32) * step_y;
                let fy1 = fy0 + step_y;
                if fy1 <= 0.0 || fy0 >= hf {
                    for dx in 0..disp_w {
                        write_px(&mut fb, dx, dy, 0);
                    }
                    continue;
                }
                if use_area && w <= 1024 {
                    let cy0 = fy0.max(0.0);
                    let cy1 = fy1.min(hf);
                    let iy0 = (cy0.floor() as usize).min(h - 1);
                    let iy1 = (cy1.ceil() as usize).clamp(iy0 + 1, h);
                    acc_row[..disp_w].fill(0);
                    let mut y_wsum: u64 = 0;
                    for sy in iy0..iy1 {
                        let wy_q = ((cy1.min((sy + 1) as f32) - cy0.max(sy as f32)).max(0.0) * 256.0 + 0.5) as u64;
                        if wy_q == 0 {
                            continue;
                        }
                        y_wsum += wy_q;
                        if sy != last_extracted_sy {
                            extract_row_luma(ptr, pitch, fmt, sy, w, &mut row_luma);
                            last_extracted_sy = sy;
                        }
                        for dx in 0..disp_w {
                            let (ix0, ix1, w_first, w_last, x_wsum) = x_spans[dx];
                            if x_wsum == 0 {
                                continue;
                            }
                            let mut h_sum: u32 = row_luma[ix0] as u32 * w_first;
                            if ix1 - ix0 > 1 {
                                let last = ix1 - 1;
                                let mut mid_sum: u32 = 0;
                                for sx in (ix0 + 1)..last {
                                    mid_sum += row_luma[sx] as u32;
                                }
                                h_sum += (mid_sum << 8) + row_luma[last] as u32 * w_last;
                            }
                            acc_row[dx] += (h_sum as u64) * wy_q;
                        }
                    }
                    for dx in 0..disp_w {
                        let acc = acc_row[dx];
                        let v = if acc == 0 {
                            0
                        } else {
                            let denom = (x_spans[dx].4 as u64) * y_wsum;
                            if denom > 0 { ((acc + (denom >> 1)) / denom).min(255) as u8 } else { 0 }
                        };
                        write_px(&mut fb, dx, dy, v);
                    }
                } else if use_area {
                    // Fallback for >1024px wide sources
                    let cy0 = fy0.max(0.0);
                    let cy1 = fy1.min(hf);
                    let iy0 = (cy0.floor() as usize).min(h - 1);
                    let iy1 = (cy1.ceil() as usize).clamp(iy0 + 1, h);
                    for dx in 0..disp_w {
                        let fx0 = x0 + (dx as f32) * step_x;
                        let fx1 = fx0 + step_x;
                        if fx1 <= 0.0 || fx0 >= wf {
                            write_px(&mut fb, dx, dy, 0);
                            continue;
                        }
                        let cx0 = fx0.max(0.0);
                        let cx1 = fx1.min(wf);
                        let ix0 = (cx0.floor() as usize).min(w - 1);
                        let ix1 = (cx1.ceil() as usize).clamp(ix0 + 1, w);
                        let mut sum: u32 = 0;
                        let mut wsum: u32 = 0;
                        for sy in iy0..iy1 {
                            let wy_q = ((cy1.min((sy + 1) as f32) - cy0.max(sy as f32)).max(0.0) * 256.0 + 0.5) as u32;
                            if wy_q == 0 {
                                continue;
                            }
                            for sx in ix0..ix1 {
                                let wx_q = ((cx1.min((sx + 1) as f32) - cx0.max(sx as f32)).max(0.0) * 256.0 + 0.5) as u32;
                                let wt = (wx_q * wy_q) >> 8;
                                if wt > 0 {
                                    sum += sample_luma(ptr, pitch, fmt, sx, sy) as u32 * wt;
                                    wsum += wt;
                                }
                            }
                        }
                        let v = if wsum > 0 { ((sum + (wsum >> 1)) / wsum).min(255) as u8 } else { 0 };
                        write_px(&mut fb, dx, dy, v);
                    }
                } else {
                    let yc = (fy0 + 0.5 * step_y - 0.5).clamp(0.0, (h - 1) as f32);
                    let y_a = yc.floor() as usize;
                    let y_b = (y_a + 1).min(h - 1);
                    let ty = yc - y_a as f32;
                    for dx in 0..disp_w {
                        let fx0 = x0 + (dx as f32) * step_x;
                        let fx1 = fx0 + step_x;
                        if fx1 <= 0.0 || fx0 >= wf {
                            write_px(&mut fb, dx, dy, 0);
                            continue;
                        }
                        let xc = (fx0 + 0.5 * step_x - 0.5).clamp(0.0, (w - 1) as f32);
                        let x_a = xc.floor() as usize;
                        let x_b = (x_a + 1).min(w - 1);
                        let tx = xc - x_a as f32;
                        let p00 = sample_luma(ptr, pitch, fmt, x_a, y_a) as f32;
                        let p10 = sample_luma(ptr, pitch, fmt, x_b, y_a) as f32;
                        let p01 = sample_luma(ptr, pitch, fmt, x_a, y_b) as f32;
                        let p11 = sample_luma(ptr, pitch, fmt, x_b, y_b) as f32;
                        let top = p00 + (p10 - p00) * tx;
                        let bot = p01 + (p11 - p01) * tx;
                        let v = (top + (bot - top) * ty).round().clamp(0.0, 255.0) as u8;
                        write_px(&mut fb, dx, dy, v);
                    }
                }
            }
        }
        _ => {
            // Fill (Cover): uniform aspect-preserving scale filling 128x64, cropping excess axis
            if w * OLED_H <= h * OLED_W {
                // Taller than 2:1 (NES 256x240, GB 160x144, GBA 240x160): fit width=128, crop height uniformly
                let crop_h = ((w * OLED_H) / OLED_W).clamp(1, h);
                let sy0 = (h - crop_h) / 2;
                for y in 0..OLED_H {
                    let sy = sy0 + (y * crop_h) / OLED_H;
                    for x in 0..OLED_W {
                        let sx = (x * w) / OLED_W;
                        fb[y * OLED_W + x] = sample_luma(ptr, pitch, fmt, sx, sy);
                    }
                }
            } else {
                // Wider than 2:1: fit height=64, crop width uniformly
                let crop_w = ((h * OLED_W) / OLED_H).clamp(1, w);
                let sx0 = (w - crop_w) / 2;
                for y in 0..OLED_H {
                    let sy = (y * h) / OLED_H;
                    for x in 0..OLED_W {
                        let sx = sx0 + (x * crop_w) / OLED_W;
                        fb[y * OLED_W + x] = sample_luma(ptr, pitch, fmt, sx, sy);
                    }
                }
            }
        }
    }
}

extern "C" fn cb_audio_sample(left: i16, right: i16) {
    let state = rt();
    if state.audio_muted.load(Ordering::Relaxed) {
        return;
    }
    if let Ok(mut buf) = state.audio_buf.lock() {
        buf.extend_from_slice(&left.to_le_bytes());
        buf.extend_from_slice(&right.to_le_bytes());
    }
}

unsafe extern "C" fn cb_audio_sample_batch(data: *const i16, frames: usize) -> usize {
    let state = rt();
    if !data.is_null() && frames > 0 && !state.audio_muted.load(Ordering::Relaxed) {
        let samples = std::slice::from_raw_parts(data, frames * 2);
        let mut has_l = false;
        let mut has_r = false;
        for f in 0..frames {
            if samples[f * 2] != 0 { has_l = true; }
            if samples[f * 2 + 1] != 0 { has_r = true; }
            if has_l && has_r { break; }
        }
        if let Ok(mut buf) = state.audio_buf.lock() {
            if has_l && !has_r {
                for f in 0..frames {
                    let b = samples[f * 2].to_le_bytes();
                    buf.extend_from_slice(&b);
                    buf.extend_from_slice(&b);
                }
            } else {
                let bytes = std::slice::from_raw_parts(data as *const u8, frames * 4);
                buf.extend_from_slice(bytes);
            }
        }
    }
    frames
}

extern "C" fn cb_input_poll() {}

// 16-key bitmask (KEY_TO_BIT in cartridge_app.py):
// 0:0, 1:1(SELECT), 2:2(UP), 3:3(START), 4:4(LEFT), 5:5(A/JUMP), 6:6(RIGHT),
// 7:7(L), 8:8(DOWN), 9:9(R), 10:A(B), 11:B(B), 12:C(A/JUMP)
extern "C" fn cb_input_state(port: u32, device: u32, _index: u32, id: u32) -> i16 {
    if port != 0 {
        return 0;
    }
    let state = rt();
    let raw_mask = state.buttons_down.load(Ordering::Relaxed);
    let rot = state.rot.load(Ordering::Relaxed) & 0x3;
    // Comment (decision): Rotate physical 2/4/6/8 D-Pad directions to match vertical (90/270) or 180 OLED orientation so controls stay natural.
    let mask = if rot == 0 {
        raw_mask
    } else {
        let p_up = (raw_mask & (1 << 2)) != 0;
        let p_dn = (raw_mask & (1 << 8)) != 0;
        let p_lt = (raw_mask & (1 << 4)) != 0;
        let p_rt = (raw_mask & (1 << 6)) != 0;
        let (g_up, g_dn, g_lt, g_rt) = match rot {
            1 => (p_rt, p_lt, p_up, p_dn),
            2 => (p_dn, p_up, p_rt, p_lt),
            3 => (p_lt, p_rt, p_dn, p_up),
            _ => (p_up, p_dn, p_lt, p_rt),
        };
        let mut m = raw_mask & !((1 << 2) | (1 << 4) | (1 << 6) | (1 << 8));
        if g_up { m |= 1 << 2; }
        if g_dn { m |= 1 << 8; }
        if g_lt { m |= 1 << 4; }
        if g_rt { m |= 1 << 6; }
        m
    };
    let dev = device & 0xFF;

    if state.is_j2me {
        if dev != RETRO_DEVICE_JOYPAD {
            return 0;
        }
        let mut joy: u16 = 0;
        if (mask & (1 << 7)) != 0 { joy |= 1 << 0; }                 // B (0)      -> Num 7
        // Comment (constraint): Map C to Fire/OK and 5 to Num 5 separately so D-Pad 2/4/6/8 and 5 never emit duplicate key events.
        if (mask & (1 << 12)) != 0 { joy |= 1 << 1; }                // Y (1)      -> OK/Fire (Key C)
        if (mask & (1 << 10)) != 0 { joy |= 1 << 2; }                // SELECT (2) -> Left Softkey (Key A)
        if (mask & (1 << 11)) != 0 { joy |= 1 << 3; }                // START (3)  -> Right Softkey (Key B)
        if (mask & (1 << 2)) != 0 { joy |= 1 << 4; }                 // UP (4)     -> Up (Key 2)
        if (mask & (1 << 8)) != 0 { joy |= 1 << 5; }                 // DOWN (5)   -> Down (Key 8)
        if (mask & (1 << 4)) != 0 { joy |= 1 << 6; }                 // LEFT (6)   -> Left (Key 4)
        if (mask & (1 << 6)) != 0 { joy |= 1 << 7; }                 // RIGHT (7)  -> Right (Key 6)
        if (mask & (1 << 9)) != 0 { joy |= 1 << 8; }                 // A (8)      -> Num 9
        if (mask & (1 << 0)) != 0 { joy |= 1 << 9; }                 // X (9)      -> Num 0
        if (mask & (1 << 1)) != 0 { joy |= 1 << 10; }                // L (10)     -> Num 1
        if (mask & (1 << 3)) != 0 { joy |= 1 << 11; }                // R (11)     -> Num 3
        if (mask & (1 << 14)) != 0 { joy |= 1 << 12; }               // L2 (12)    -> Star (*)
        if (mask & (1 << 5)) != 0 { joy |= 1 << 14; }                // L3 (14)    -> Num 5
        if id == 256 {
            return joy as i16;
        }
        return if id < 16 && (joy & (1u16 << id)) != 0 { 1 } else { 0 };
    }

    if dev != RETRO_DEVICE_JOYPAD {
        return 0;
    }
    // Comment (compatibility): Support both RETRO_DEVICE_ID_JOYPAD_MASK (256) and per-button id queries for Nestopia/libretro cores.
    let mut joy: u16 = 0;
    if (mask & ((1 << 10) | (1 << 11))) != 0 { joy |= 1 << 0; }  // B <- keys A/B
    if (mask & (1 << 1)) != 0 { joy |= 1 << 2; }                 // SELECT <- key 1
    if (mask & (1 << 3)) != 0 { joy |= 1 << 3; }                 // START <- key 3
    if (mask & (1 << 2)) != 0 { joy |= 1 << 4; }                 // UP <- key 2
    if (mask & (1 << 8)) != 0 { joy |= 1 << 5; }                 // DOWN <- key 8
    if (mask & (1 << 4)) != 0 { joy |= 1 << 6; }                 // LEFT <- key 4
    if (mask & (1 << 6)) != 0 { joy |= 1 << 7; }                 // RIGHT <- key 6
    if (mask & ((1 << 5) | (1 << 12))) != 0 { joy |= 1 << 8; }   // A (Jump) <- keys 5/C
    if (mask & (1 << 7)) != 0 { joy |= 1 << 10; }                // L <- key 7
    if (mask & (1 << 9)) != 0 { joy |= 1 << 11; }                // R <- key 9
    if id == 256 {
        return joy as i16;
    }
    if id < 16 && (joy & (1u16 << id)) != 0 { 1 } else { 0 }
}

unsafe extern "C" fn cb_environment(cmd: u32, data: *mut c_void) -> bool {
    let state = rt();
    match cmd {
        RETRO_ENVIRONMENT_GET_CAN_DUPE => {
            if !data.is_null() {
                *(data as *mut bool) = true;
            }
            true
        }
        RETRO_ENVIRONMENT_SHUTDOWN => {
            state.shutdown_req.store(true, Ordering::Relaxed);
            true
        }
        RETRO_ENVIRONMENT_SET_PIXEL_FORMAT => {
            if !data.is_null() {
                let fmt = *(data as *const u32);
                if fmt <= RETRO_PIXEL_FORMAT_RGB565 {
                    state.pixel_format.store(fmt, Ordering::Relaxed);
                    return true;
                }
            }
            false
        }
        RETRO_ENVIRONMENT_GET_SYSTEM_DIRECTORY => {
            if !data.is_null() {
                *(data as *mut *const c_char) = state.sys_dir.as_ptr();
            }
            true
        }
        RETRO_ENVIRONMENT_GET_SAVE_DIRECTORY => {
            if !data.is_null() {
                *(data as *mut *const c_char) = state.save_dir.as_ptr();
            }
            true
        }
        RETRO_ENVIRONMENT_GET_RUMBLE_INTERFACE => {
            // Comment (workaround): freej2me_libretro.c:1032 invokes rumble.set_rumble_state() unconditionally without a NULL check; always supply a valid no-op callback.
            if !data.is_null() {
                (*(data as *mut RetroRumbleInterface)).set_rumble_state = cb_set_rumble_state;
            }
            true
        }
        RETRO_ENVIRONMENT_GET_CORE_OPTIONS_VERSION => {
            if !data.is_null() {
                *(data as *mut u32) = 0;
            }
            true
        }
        RETRO_ENVIRONMENT_GET_LOG_INTERFACE => false,
        RETRO_ENVIRONMENT_GET_VARIABLE => {
            if data.is_null() {
                return false;
            }
            let var = &mut *(data as *mut RetroVariable);
            if var.key.is_null() {
                return false;
            }
            let k = CStr::from_ptr(var.key).to_string_lossy();
            // Comment (performance): Cap FreeJ2ME-Plus at 30 FPS (matching our 30 Hz SHM loop instead of burning 2x CPU at 60 FPS) and enable spdhacknoalpha software fast-path so Java2D + PipeWire audio never starve on Cortex-A53.
            var.value = match k.as_ref() {
                "freej2me_resolution" => state.j2me_res.lock().unwrap().as_ptr(),
                "freej2me_sound" => state.j2me_sound.as_ptr(),
                "freej2me_fps" => state.j2me_fps.as_ptr(),
                "freej2me_spdhacknoalpha" => state.j2me_noalpha.as_ptr(),
                _ => std::ptr::null(),
            };
            !var.value.is_null()
        }
        // Comment (invariant): RETRO_ENVIRONMENT_SET_VARIABLES (16) passes a const retro_variable* in .rodata; never write to *data on cmd 16 (GET_VARIABLE_UPDATE is 17).
        RETRO_ENVIRONMENT_SET_VARIABLES => true,
        RETRO_ENVIRONMENT_GET_VARIABLE_UPDATE => {
            let dirty = state.j2me_var_dirty.swap(false, Ordering::Relaxed);
            if !data.is_null() {
                *(data as *mut bool) = dirty;
            }
            true
        }
        RETRO_ENVIRONMENT_SET_SYSTEM_AV_INFO | RETRO_ENVIRONMENT_SET_GEOMETRY => true,
        _ => false,
    }
}

unsafe fn load_sym<T>(handle: *mut c_void, name: &str) -> T {
    let c_name = CString::new(name).unwrap();
    let ptr = dlsym(handle, c_name.as_ptr());
    if ptr.is_null() {
        eprintln!("[cart_libretro] Missing symbol: {}", name);
        std::process::exit(1);
    }
    std::mem::transmute_copy(&ptr)
}

fn main() {
    let args: Vec<String> = env::args().collect();
    if args.len() < 4 {
        eprintln!("Usage: cart_libretro <core_libretro.so> <rom_path> <shm_path>");
        std::process::exit(2);
    }
    let core_path = PathBuf::from(&args[1]);
    let rom_path = PathBuf::from(&args[2]);
    let shm_path = PathBuf::from(&args[3]);

    let rom_bytes = match std::fs::read(&rom_path) {
        Ok(b) => b,
        Err(e) => {
            eprintln!("[cart_libretro] Failed to read ROM {}: {}", rom_path.display(), e);
            std::process::exit(1);
        }
    };

    let mut shm_file = match OpenOptions::new().read(true).write(true).open(&shm_path) {
        Ok(f) => f,
        Err(e) => {
            eprintln!("[cart_libretro] Failed to open SHM {}: {}", shm_path.display(), e);
            std::process::exit(1);
        }
    };

    let is_j2me = core_path
        .file_name()
        .map(|s| s.to_string_lossy().contains("freej2me"))
        .unwrap_or(false);
    if is_j2me {
        if let Some(bin_root) = core_path.parent().and_then(|p| p.parent()) {
            let jre_bin = bin_root.join("jre").join("bin");
            if jre_bin.is_dir() {
                let prev_path = env::var("PATH").unwrap_or_default();
                env::set_var("PATH", format!("{}:{}", jre_bin.display(), prev_path));
            }
        }
        // Comment (constraint): Force headless AWT for systemd multi-user.target and use C1 fast JIT (-XX:TieredStopAtLevel=1) so C2 background compilation never stalls J2ME frames or javax.sound MIDI.
        let prev_jopts = env::var("JAVA_TOOL_OPTIONS").unwrap_or_default();
        if !prev_jopts.contains("java.awt.headless") {
            let flags = "-Djava.awt.headless=true -Xmx128m -XX:+TieredCompilation -XX:TieredStopAtLevel=1";
            let next_jopts = if prev_jopts.is_empty() {
                flags.to_string()
            } else {
                format!("{} {}", prev_jopts, flags)
            };
            env::set_var("JAVA_TOOL_OPTIONS", next_jopts);
        }
    }
    let parent_dir = rom_path.parent().unwrap_or_else(|| std::path::Path::new("/tmp"));
    let save_c = CString::new(parent_dir.to_string_lossy().as_ref()).unwrap();
    let sys_dir_path = core_path
        .parent()
        .map(|p| p.join("system"))
        .filter(|p| p.is_dir())
        .unwrap_or_else(|| parent_dir.to_path_buf());
    let sys_c = CString::new(sys_dir_path.to_string_lossy().as_ref()).unwrap();
    let j2me_res_str = env::var("VCRT_J2ME_RES").unwrap_or_else(|_| "128x128".to_string());
    let j2me_snd_str = env::var("VCRT_J2ME_SOUND").unwrap_or_else(|_| "on".to_string());
    // Comment (audio): Keep freej2me_fps=Auto (limitFPS=0) so FreeJ2ME-Plus does not alter MIDI/WAV pitch or tempo via forced frametime clamping.
    let j2me_fps_str = env::var("VCRT_J2ME_FPS").unwrap_or_else(|_| "Auto".to_string());
    let j2me_noalpha_str = env::var("VCRT_J2ME_NOALPHA").unwrap_or_else(|_| "on".to_string());
    let _ = RT.set(CoreRuntime {
        pixel_format: AtomicU32::new(RETRO_PIXEL_FORMAT_0RGB1555),
        scale_mode: AtomicU32::new(0),
        zoom_pct: AtomicU32::new(100),
        rot: AtomicU32::new(0),
        pan_x: std::sync::atomic::AtomicI32::new(0),
        pan_y: std::sync::atomic::AtomicI32::new(0),
        buttons_down: AtomicU32::new(0),
        audio_muted: AtomicBool::new(false),
        shutdown_req: AtomicBool::new(false),
        j2me_var_dirty: AtomicBool::new(false),
        src_dims: AtomicU32::new(0),
        is_j2me,
        j2me_res: Mutex::new(CString::new(j2me_res_str).unwrap_or_else(|_| CString::new("128x64").unwrap())),
        j2me_sound: CString::new(j2me_snd_str).unwrap_or_else(|_| CString::new("on").unwrap()),
        j2me_fps: CString::new(j2me_fps_str).unwrap_or_else(|_| CString::new("Auto").unwrap()),
        j2me_noalpha: CString::new(j2me_noalpha_str).unwrap_or_else(|_| CString::new("on").unwrap()),
        sys_dir: sys_c,
        save_dir: save_c,
        oled_fb: Mutex::new([0u8; OLED_W * OLED_H]),
        audio_buf: Mutex::new(Vec::with_capacity(8192)),
    });

    // Parent-death guard: exit cleanly if host closes stdin pipe.
    let quit_flag = Arc::new(AtomicBool::new(false));
    let quit_stdin = Arc::clone(&quit_flag);
    thread::spawn(move || {
        let mut tmp = [0u8; 16];
        let mut stdin = std::io::stdin();
        loop {
            match stdin.read(&mut tmp) {
                Ok(0) | Err(_) => {
                    quit_stdin.store(true, Ordering::Relaxed);
                    break;
                }
                Ok(_) => {}
            }
        }
    });

    // Comment (invariant): Pin cart_libretro to Cores {0,2} BEFORE dlopen/retro_init/retro_load_game so the spawned FreeJ2ME-Plus JVM inherits the mask and never touches Core 1 OLED_Compositor or Core 3 SCHED_FIFO 88 PipeWire audio.
    unsafe {
        extern "C" {
            fn sched_setaffinity(pid: i32, cpusetsize: usize, mask: *const usize) -> i32;
        }
        let mask: usize = (1usize << 0) | (1usize << 2);
        let _ = sched_setaffinity(0, std::mem::size_of::<usize>(), &mask as *const usize);
    }

    let core_c = CString::new(core_path.to_string_lossy().as_ref()).unwrap();
    let handle = unsafe { dlopen(core_c.as_ptr(), RTLD_NOW | RTLD_LOCAL) };
    if handle.is_null() {
        let err = unsafe {
            let e = dlerror();
            if e.is_null() { "unknown".to_string() } else { CStr::from_ptr(e).to_string_lossy().into_owned() }
        };
        eprintln!("[cart_libretro] dlopen failed for {}: {}", core_path.display(), err);
        std::process::exit(1);
    }

    unsafe {
        let retro_set_environment: extern "C" fn(unsafe extern "C" fn(u32, *mut c_void) -> bool) = load_sym(handle, "retro_set_environment");
        let retro_set_video_refresh: extern "C" fn(unsafe extern "C" fn(*const c_void, u32, u32, usize)) = load_sym(handle, "retro_set_video_refresh");
        let retro_set_audio_sample: extern "C" fn(extern "C" fn(i16, i16)) = load_sym(handle, "retro_set_audio_sample");
        let retro_set_audio_sample_batch: extern "C" fn(unsafe extern "C" fn(*const i16, usize) -> usize) = load_sym(handle, "retro_set_audio_sample_batch");
        let retro_set_input_poll: extern "C" fn(extern "C" fn()) = load_sym(handle, "retro_set_input_poll");
        let retro_set_input_state: extern "C" fn(extern "C" fn(u32, u32, u32, u32) -> i16) = load_sym(handle, "retro_set_input_state");
        let retro_init: extern "C" fn() = load_sym(handle, "retro_init");
        let retro_deinit: extern "C" fn() = load_sym(handle, "retro_deinit");
        let retro_load_game: extern "C" fn(*const RetroGameInfo) -> bool = load_sym(handle, "retro_load_game");
        let retro_unload_game: extern "C" fn() = load_sym(handle, "retro_unload_game");
        let retro_get_system_av_info: extern "C" fn(*mut RetroSystemAvInfo) = load_sym(handle, "retro_get_system_av_info");
        let retro_run: extern "C" fn() = load_sym(handle, "retro_run");
        let retro_set_controller_port_device: extern "C" fn(u32, u32) = load_sym(handle, "retro_set_controller_port_device");

        retro_set_environment(cb_environment);
        retro_set_video_refresh(cb_video_refresh);
        retro_set_audio_sample(cb_audio_sample);
        retro_set_audio_sample_batch(cb_audio_sample_batch);
        retro_set_input_poll(cb_input_poll);
        retro_set_input_state(cb_input_state);
        retro_init();

        let rom_c = CString::new(rom_path.to_string_lossy().as_ref()).unwrap();
        let game_info = RetroGameInfo {
            path: rom_c.as_ptr(),
            data: rom_bytes.as_ptr() as *const c_void,
            size: rom_bytes.len(),
            meta: std::ptr::null(),
        };
        if !retro_load_game(&game_info) {
            eprintln!("[cart_libretro] retro_load_game rejected {}", rom_path.display());
            retro_deinit();
            dlclose(handle);
            std::process::exit(1);
        }

        // Comment (invariant): Nestopia/libretro cores require explicit Port 0 joypad attachment after retro_load_game, otherwise controller input is ignored.
        retro_set_controller_port_device(0, RETRO_DEVICE_JOYPAD);

        let mut av = RetroSystemAvInfo::default();
        retro_get_system_av_info(&mut av);
        let core_fps = if av.timing.fps >= 20.0 && av.timing.fps <= 120.0 { av.timing.fps } else { 60.0 };
        let sample_rate = if av.timing.sample_rate >= 8000.0 && av.timing.sample_rate <= 192000.0 {
            av.timing.sample_rate.round() as u32
        } else {
            44100
        };
        let sr_str = sample_rate.to_string();

        extern "C" {
            fn mmap(addr: *mut c_void, len: usize, prot: i32, flags: i32, fd: i32, offset: isize) -> *mut c_void;
        }

        use std::os::unix::io::AsRawFd;
        let shm_ptr: *mut u8 = {
            let p = mmap(std::ptr::null_mut(), SHM_HEADER_SIZE + OLED_W * OLED_H, 3 /* PROT_READ|PROT_WRITE */, 1 /* MAP_SHARED */, shm_file.as_raw_fd(), 0);
            if p == (!0usize as *mut c_void) {
                std::ptr::null_mut()
            } else {
                p as *mut u8
            }
        };

        let mut pw_child: Option<Child> = None;
        let mut children_stopped = false;
        let mut hdr = [0u8; SHM_HEADER_SIZE];
        let mut pcm_chunk: Vec<u8> = Vec::with_capacity(8192);
        let mut frame_seq: u32 = 0;
        let mut last_req_res: u32 = {
            let cur = rt().j2me_res.lock().unwrap().to_string_lossy().into_owned();
            let mut it = cur.split('x');
            let iw = it.next().and_then(|s| s.parse::<u32>().ok()).unwrap_or(0);
            let ih = it.next().and_then(|s| s.parse::<u32>().ok()).unwrap_or(0);
            if iw > 0 && ih > 0 { ((iw & 0xFFFF) << 16) | (ih & 0xFFFF) } else { 0 }
        };
        let period = Duration::from_secs_f64(1.0 / core_fps);
        let mut next_frame = Instant::now();

        while !quit_flag.load(Ordering::Relaxed) && !rt().shutdown_req.load(Ordering::Relaxed) {
            if !shm_ptr.is_null() {
                std::ptr::copy_nonoverlapping(shm_ptr, hdr.as_mut_ptr(), SHM_HEADER_SIZE);
            } else if shm_file.seek(SeekFrom::Start(0)).is_err() || shm_file.read_exact(&mut hdr).is_err() {
                break;
            }
            let flags = read_u32_le(&hdr, 12);
            if (flags & 1) != 0 {
                break;
            }
            if is_j2me {
                let req_res = read_u32_le(&hdr, 48);
                if req_res != 0 && req_res != last_req_res {
                    let rw = (req_res >> 16) & 0xFFFF;
                    let rh = req_res & 0xFFFF;
                    if (64..=480).contains(&rw) && (48..=854).contains(&rh) {
                        if let Ok(cs) = CString::new(format!("{}x{}", rw, rh)) {
                            *rt().j2me_res.lock().unwrap() = cs;
                            rt().j2me_var_dirty.store(true, Ordering::Relaxed);
                            last_req_res = req_res;
                        }
                    }
                }
            }
            if (flags & 0x10) != 0 {
                // Comment (invariant): Freeze core execution, drop PipeWire pw-cat stream, and SIGSTOP any child JVM (FreeJ2ME-Plus) while backgrounded so zero game audio or CPU leaks.
                if let Some(mut c) = pw_child.take() {
                    let _ = c.kill();
                    let _ = c.wait();
                }
                if is_j2me && !children_stopped {
                    signal_child_processes(SIGSTOP);
                    children_stopped = true;
                }
                rt().audio_buf.lock().unwrap().clear();
                rt().buttons_down.store(0, Ordering::Relaxed);
                thread::sleep(Duration::from_millis(25));
                next_frame = Instant::now();
                continue;
            }
            if children_stopped {
                signal_child_processes(SIGCONT);
                children_stopped = false;
            }
            let muted = (flags & 2) != 0;
            let scale_mode = (flags >> 2) & 0x3;
            let rot = (flags >> 5) & 0x3;
            let buttons = read_u32_le(&hdr, 16);
            // Comment (invariant): Offset 28 is worker status (1=running, 2=exited); host zoom/pan lives at offsets 32, 36, 40.
            let zoom_pct = read_u32_le(&hdr, 32);
            let pan_x = i32::from_le_bytes([hdr[36], hdr[37], hdr[38], hdr[39]]);
            let pan_y = i32::from_le_bytes([hdr[40], hdr[41], hdr[42], hdr[43]]);

            let state = rt();
            state.audio_muted.store(muted, Ordering::Relaxed);
            state.scale_mode.store(scale_mode, Ordering::Relaxed);
            state.rot.store(rot, Ordering::Relaxed);
            state.zoom_pct.store(if zoom_pct == 0 { 100 } else { zoom_pct }, Ordering::Relaxed);
            state.pan_x.store(pan_x, Ordering::Relaxed);
            state.pan_y.store(pan_y, Ordering::Relaxed);
            state.buttons_down.store(buttons, Ordering::Relaxed);

            retro_run();

            // Flush PipeWire audio chunk (zero-allocation Vec swap)
            pcm_chunk.clear();
            {
                let mut ab = state.audio_buf.lock().unwrap();
                std::mem::swap(&mut *ab, &mut pcm_chunk);
            }
            if !muted && !pcm_chunk.is_empty() {
                if pw_child.is_none() {
                    // Comment (audio): Use sudo -u vipxpert env XDG_RUNTIME_DIR=/run/user/1000 pw-cat matching working OS audio playback patterns in audio_settings_app.py and os_kernel.py.
                    let pw_bin = if std::path::Path::new("/usr/local/bin/pw-cat").exists() {
                        "/usr/local/bin/pw-cat"
                    } else {
                        "pw-cat"
                    };
                    if let Ok(c) = Command::new("sudo")
                        .args([
                            "-u", "vipxpert", "env", "XDG_RUNTIME_DIR=/run/user/1000",
                            pw_bin, "--playback", "--raw", "--rate", &sr_str, "--channels", "2", "--channel-map", "stereo",
                            "--format", "s16", "--latency", "80ms", "--media-role", "Game", "-",
                        ])
                        .stdin(Stdio::piped())
                        .stdout(Stdio::null())
                        .stderr(Stdio::null())
                        .spawn()
                    {
                        pw_child = Some(c);
                    }
                }
                if let Some(ref mut c) = pw_child {
                    if let Some(ref mut stdin) = c.stdin {
                        if stdin.write_all(&pcm_chunk).is_err() {
                            let _ = c.kill();
                            let _ = c.wait();
                            pw_child = None;
                        }
                    }
                }
            } else if muted {
                if let Some(mut c) = pw_child.take() {
                    let _ = c.kill();
                    let _ = c.wait();
                }
            }

            if state.shutdown_req.load(Ordering::Relaxed) {
                break;
            }
            frame_seq = frame_seq.wrapping_add(1);
            let cur_dims = state.src_dims.load(Ordering::Relaxed);
            // Comment (invariant): Never write back host-owned control bytes (12..28, 32..44, 48..52) or concurrent keypad/zoom/res updates will be clobbered.
            if !shm_ptr.is_null() {
                let fb = state.oled_fb.lock().unwrap();
                std::ptr::copy_nonoverlapping(fb.as_ptr(), shm_ptr.add(SHM_HEADER_SIZE), OLED_W * OLED_H);
                if cur_dims != 0 {
                    std::ptr::copy_nonoverlapping(cur_dims.to_le_bytes().as_ptr(), shm_ptr.add(44), 4);
                }
                std::ptr::copy_nonoverlapping(1u32.to_le_bytes().as_ptr(), shm_ptr.add(28), 4);
                std::sync::atomic::fence(Ordering::Release);
                std::ptr::copy_nonoverlapping(frame_seq.to_le_bytes().as_ptr(), shm_ptr.add(8), 4);
            } else {
                let fb_copy = {
                    let fb = state.oled_fb.lock().unwrap();
                    *fb
                };
                if shm_file.seek(SeekFrom::Start(SHM_HEADER_SIZE as u64)).is_err()
                    || shm_file.write_all(&fb_copy).is_err()
                    || (cur_dims != 0 && (shm_file.seek(SeekFrom::Start(44)).is_err() || shm_file.write_all(&cur_dims.to_le_bytes()).is_err()))
                    || shm_file.seek(SeekFrom::Start(28)).is_err()
                    || shm_file.write_all(&1u32.to_le_bytes()).is_err()
                    || shm_file.seek(SeekFrom::Start(8)).is_err()
                    || shm_file.write_all(&frame_seq.to_le_bytes()).is_err()
                {
                    break;
                }
            }

            next_frame += period;
            let now = Instant::now();
            if next_frame > now {
                thread::sleep(next_frame - now);
            } else if now.duration_since(next_frame) > period * 3 {
                next_frame = now;
            }
        }

        if children_stopped {
            signal_child_processes(SIGCONT);
        }
        if let Some(mut c) = pw_child.take() {
            let _ = c.kill();
            let _ = c.wait();
        }
        if is_j2me {
            signal_child_processes(15);
        }
        retro_unload_game();
        retro_deinit();
        if is_j2me {
            signal_child_processes(9);
        }
        dlclose(handle);
    }

    if shm_file.seek(SeekFrom::Start(28)).is_ok() {
        let _ = shm_file.write_all(&2u32.to_le_bytes());
    }
}
