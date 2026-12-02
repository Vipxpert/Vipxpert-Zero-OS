// /vipxpert_minimal_os/rust_workers/src/bin/hw_bench.rs
// Zero-dependency ARM64/ARM startup hardware capability micro-profiler (<12ms wall-clock).
// Measures online CPU cores, MemTotal MB, 4-tap Goertzel DSP quantum latency, and 3-plane OLED bit-pack latency
// to classify weak single/dual-core boards vs quad-core SBCs into Minimal / Balanced / Full tiers.
use std::f64::consts::PI;
use std::fs;
use std::hint::black_box;
use std::time::Instant;

fn read_mem_mb() -> usize {
    if let Ok(txt) = fs::read_to_string("/proc/meminfo") {
        for line in txt.lines() {
            if line.starts_with("MemTotal:") {
                let kb: usize = line
                    .split_whitespace()
                    .nth(1)
                    .and_then(|s| s.parse().ok())
                    .unwrap_or(512_000);
                return kb / 1024;
            }
        }
    }
    512
}

fn bench_goertzel_us() -> u64 {
    let mut w = [0.0f64; 128];
    for (i, sample) in w.iter_mut().enumerate() {
        *sample = ((i as f64) * 0.21).sin() * 12000.0;
    }
    let mut coeffs = [[0.0f64; 4]; 20];
    for (b, row) in coeffs.iter_mut().enumerate() {
        for (k, c) in row.iter_mut().enumerate() {
            let f = 50.0 * 1.35f64.powi(b as i32) + (k as f64) * 7.0;
            *c = 2.0 * (2.0 * PI * f / 48000.0).cos();
        }
    }
    let t0 = Instant::now();
    let mut acc = 0.0f64;
    for _iter in 0..8 {
        for row in coeffs.iter() {
            let (mut s1a, mut s2a, mut s1b, mut s2b) = (0.0, 0.0, 0.0, 0.0);
            let (c0, c1) = (row[0], row[1]);
            for &x in w.iter() {
                let s0a = x + c0 * s1a - s2a;
                s2a = s1a;
                s1a = s0a;
                let s0b = x + c1 * s1b - s2b;
                s2b = s1b;
                s1b = s0b;
            }
            acc += (s1a * s1a + s2a * s2a - c0 * s1a * s2a).abs();
            acc += (s1b * s1b + s2b * s2b - c1 * s1b * s2b).abs();
        }
    }
    black_box(acc);
    (t0.elapsed().as_nanos() as u64 / 8) / 1000
}

// Comment (invariant): Read /sys/devices/system/cpu/online before falling back to available_parallelism(); when invoked from an SSH shell confined to Core 0 by _wifi_policy_daemon, sched_getaffinity reports 1 core even on a 4-core SoC.
fn read_online_cores() -> usize {
    if let Ok(txt) = fs::read_to_string("/sys/devices/system/cpu/online") {
        let mut total = 0usize;
        for part in txt.trim().split(',') {
            if let Some((a, b)) = part.split_once('-') {
                if let (Ok(lo), Ok(hi)) = (a.parse::<usize>(), b.parse::<usize>()) {
                    if hi >= lo {
                        total += (hi - lo) + 1;
                    }
                }
            } else if part.parse::<usize>().is_ok() {
                total += 1;
            }
        }
        if total > 0 {
            return total;
        }
    }
    std::thread::available_parallelism()
        .map(|n| n.get())
        .unwrap_or(1)
}

fn bench_oled_pack_us() -> u64 {
    let mut src = [0xA5u8; 8192];
    let mut pages = [0u8; 3072];
    let t0 = Instant::now();
    for iter in 0..16u8 {
        src[(iter as usize) * 64] ^= iter.wrapping_mul(37);
        let src_ref = black_box(&src);
        for plane in 0..3usize {
            let p_off = plane * 1024;
            for page in 0..8usize {
                let row_base = page * 1024;
                let out_base = p_off + page * 128;
                for x in 0..128usize {
                    let mut byte = 0u8;
                    for bit in 0..8usize {
                        byte |= (src_ref[row_base + bit * 128 + x] & 1) << bit;
                    }
                    pages[out_base + x] = byte;
                }
            }
        }
        black_box(&mut pages);
    }
    (t0.elapsed().as_nanos() as u64 / 16) / 1000
}

fn main() {
    let cores = read_online_cores();
    let mem_mb = read_mem_mb();
    let dsp_us = bench_goertzel_us();
    let pack_us = bench_oled_pack_us();

    let (tier, rec_fps, rec_pwm, rec_dither, rec_bands, rec_caps, dsp_cores, bg_cores) =
        if cores >= 4 && mem_mb >= 420 && dsp_us < 900 && pack_us < 700 {
            ("full", 60, "max", "pwm", 20, "pwm", "0,2", "0")
        } else if cores >= 2 && mem_mb >= 256 && dsp_us < 2400 {
            ("balanced", 30, "normal", "spatial", 16, "solid", "0", "0")
        } else {
            ("minimal", 20, "off", "off", 10, "off", "0", "0")
        };

    println!(
        "{{\"tier\":\"{}\",\"cores\":{},\"mem_mb\":{},\"dsp_us\":{},\"pack_us\":{},\"rec_fps\":{},\"rec_pwm\":\"{}\",\"rec_dither\":\"{}\",\"rec_bands\":{},\"rec_caps\":\"{}\",\"dsp_cores\":\"{}\",\"bg_cores\":\"{}\"}}",
        tier, cores, mem_mb, dsp_us, pack_us, rec_fps, rec_pwm, rec_dither, rec_bands, rec_caps, dsp_cores, bg_cores
    );
}
