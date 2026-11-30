// /vipxpert_minimal_os/rust_workers/src/bin/cart_catalog.rs
// Zero-crate Cartridge & J2ME (.jar/.jad) Manifest + Embedded PNG Icon Scanner for Vipxpert Zero OS.
// Usage: cart_catalog <cartridges_dir> <icon_cache_dir>

use std::collections::{HashMap, HashSet};
use std::env;
use std::fs;
use std::path::{Path, PathBuf};
use std::time::UNIX_EPOCH;

const ICON_W: usize = 24;
const ICON_H: usize = 18;
const ICON_BYTES: usize = ICON_W * ICON_H;

struct BitReader<'a> {
    data: &'a [u8],
    byte_pos: usize,
    bit_buf: u32,
    bit_cnt: u8,
}

impl<'a> BitReader<'a> {
    fn new(data: &'a [u8]) -> Self {
        Self { data, byte_pos: 0, bit_buf: 0, bit_cnt: 0 }
    }

    fn ensure(&mut self, n: u8) -> bool {
        while self.bit_cnt < n {
            if self.byte_pos >= self.data.len() {
                return false;
            }
            self.bit_buf |= (self.data[self.byte_pos] as u32) << self.bit_cnt;
            self.byte_pos += 1;
            self.bit_cnt += 8;
        }
        true
    }

    fn read_bits(&mut self, n: u8) -> Option<u32> {
        if n == 0 {
            return Some(0);
        }
        if !self.ensure(n) {
            return None;
        }
        let val = self.bit_buf & ((1u32 << n) - 1);
        self.bit_buf >>= n;
        self.bit_cnt -= n;
        Some(val)
    }

    fn align_byte(&mut self) {
        let drop_b = self.bit_cnt & 7;
        self.bit_buf >>= drop_b;
        self.bit_cnt -= drop_b;
    }

    fn read_u16_le(&mut self) -> Option<u16> {
        let lo = self.read_bits(8)? as u16;
        let hi = self.read_bits(8)? as u16;
        Some(lo | (hi << 8))
    }
}

struct HuffTable {
    counts: [u16; 16],
    symbols: Vec<u16>,
}

impl HuffTable {
    fn from_lengths(lengths: &[u8]) -> Option<Self> {
        let mut counts = [0u16; 16];
        for &l in lengths {
            if l as usize >= 16 {
                return None;
            }
            if l > 0 {
                counts[l as usize] += 1;
            }
        }
        let mut offsets = [0u16; 16];
        let mut total = 0u16;
        for bits in 1..16 {
            offsets[bits] = total;
            total += counts[bits];
        }
        let mut symbols = vec![0u16; total as usize];
        for (sym, &l) in lengths.iter().enumerate() {
            if l > 0 {
                let idx = offsets[l as usize] as usize;
                offsets[l as usize] += 1;
                symbols[idx] = sym as u16;
            }
        }
        Some(Self { counts, symbols })
    }

    fn decode(&self, br: &mut BitReader) -> Option<u16> {
        let mut code = 0i32;
        let mut first = 0i32;
        let mut index = 0i32;
        for len in 1..16 {
            code |= br.read_bits(1)? as i32;
            let count = self.counts[len] as i32;
            if code - count < first {
                return self.symbols.get((index + (code - first)) as usize).copied();
            }
            index += count;
            first = (first + count) << 1;
            code <<= 1;
        }
        None
    }
}

fn inflate_raw(input: &[u8], max_out: usize) -> Option<Vec<u8>> {
    const LEN_BASE: [usize; 29] = [
        3, 4, 5, 6, 7, 8, 9, 10, 11, 13, 15, 17, 19, 23, 27, 31,
        35, 43, 51, 59, 67, 83, 99, 115, 131, 163, 195, 227, 258,
    ];
    const LEN_EXTRA: [u8; 29] = [
        0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2,
        3, 3, 3, 3, 4, 4, 4, 4, 5, 5, 5, 5, 0,
    ];
    const DIST_BASE: [usize; 30] = [
        1, 2, 3, 4, 5, 7, 9, 13, 17, 25, 33, 49, 65, 97, 129, 193,
        257, 385, 513, 769, 1025, 1537, 2049, 3073, 4097, 6145, 8193, 12289, 16385, 24577,
    ];
    const DIST_EXTRA: [u8; 30] = [
        0, 0, 0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6,
        7, 7, 8, 8, 9, 9, 10, 10, 11, 11, 12, 12, 13, 13,
    ];
    const CL_ORDER: [usize; 19] = [
        16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15,
    ];

    let mut br = BitReader::new(input);
    let mut out = Vec::new();
    loop {
        let bfinal = br.read_bits(1)?;
        let btype = br.read_bits(2)?;
        match btype {
            0 => {
                br.align_byte();
                let len = br.read_u16_le()? as usize;
                let nlen = br.read_u16_le()? as usize;
                if (len ^ 0xFFFF) != nlen || out.len() + len > max_out {
                    return None;
                }
                for _ in 0..len {
                    out.push(br.read_bits(8)? as u8);
                }
            }
            1 | 2 => {
                let (lit_ht, dist_ht) = if btype == 1 {
                    let mut ll = [0u8; 288];
                    ll[0..=143].fill(8);
                    ll[144..=255].fill(9);
                    ll[256..=279].fill(7);
                    ll[280..=287].fill(8);
                    let dl = [5u8; 32];
                    (HuffTable::from_lengths(&ll)?, HuffTable::from_lengths(&dl)?)
                } else {
                    let hlit = br.read_bits(5)? as usize + 257;
                    let hdist = br.read_bits(5)? as usize + 1;
                    let hclen = br.read_bits(4)? as usize + 4;
                    let mut cl_lens = [0u8; 19];
                    for i in 0..hclen {
                        cl_lens[CL_ORDER[i]] = br.read_bits(3)? as u8;
                    }
                    let cl_ht = HuffTable::from_lengths(&cl_lens)?;
                    let mut lens = Vec::with_capacity(hlit + hdist);
                    while lens.len() < hlit + hdist {
                        let sym = cl_ht.decode(&mut br)?;
                        match sym {
                            0..=15 => lens.push(sym as u8),
                            16 => {
                                let prev = *lens.last()?;
                                let rep = br.read_bits(2)? as usize + 3;
                                for _ in 0..rep {
                                    lens.push(prev);
                                }
                            }
                            17 => {
                                let rep = br.read_bits(3)? as usize + 3;
                                lens.resize(lens.len() + rep, 0);
                            }
                            18 => {
                                let rep = br.read_bits(7)? as usize + 11;
                                lens.resize(lens.len() + rep, 0);
                            }
                            _ => return None,
                        }
                    }
                    if lens.len() != hlit + hdist {
                        return None;
                    }
                    (
                        HuffTable::from_lengths(&lens[..hlit])?,
                        HuffTable::from_lengths(&lens[hlit..])?,
                    )
                };

                loop {
                    let sym = lit_ht.decode(&mut br)?;
                    if sym < 256 {
                        if out.len() >= max_out {
                            return None;
                        }
                        out.push(sym as u8);
                    } else if sym == 256 {
                        break;
                    } else {
                        let li = (sym as usize).checked_sub(257)?;
                        if li >= 29 {
                            return None;
                        }
                        let length = LEN_BASE[li] + br.read_bits(LEN_EXTRA[li])? as usize;
                        let di = dist_ht.decode(&mut br)? as usize;
                        if di >= 30 {
                            return None;
                        }
                        let dist = DIST_BASE[di] + br.read_bits(DIST_EXTRA[di])? as usize;
                        if dist == 0 || dist > out.len() || out.len() + length > max_out {
                            return None;
                        }
                        for _ in 0..length {
                            let b = out[out.len() - dist];
                            out.push(b);
                        }
                    }
                }
            }
            _ => return None,
        }
        if bfinal == 1 {
            break;
        }
    }
    Some(out)
}

fn inflate_zlib(zlib_bytes: &[u8], max_out: usize) -> Option<Vec<u8>> {
    if zlib_bytes.len() < 6 {
        return None;
    }
    let cmf = zlib_bytes[0];
    let flg = zlib_bytes[1];
    if (cmf & 0x0F) != 8 || (((cmf as u16) << 8 | flg as u16) % 31) != 0 {
        return None;
    }
    let start = if (flg & 0x20) != 0 { 6 } else { 2 };
    if zlib_bytes.len() <= start {
        return None;
    }
    inflate_raw(&zlib_bytes[start..], max_out)
}

fn rd_u16_le(b: &[u8], off: usize) -> u16 {
    u16::from_le_bytes([b[off], b[off + 1]])
}

fn rd_u32_le(b: &[u8], off: usize) -> u32 {
    u32::from_le_bytes([b[off], b[off + 1], b[off + 2], b[off + 3]])
}

fn rd_u32_be(b: &[u8], off: usize) -> u32 {
    u32::from_be_bytes([b[off], b[off + 1], b[off + 2], b[off + 3]])
}

struct ZipEntryMeta {
    name: String,
    method: u16,
    comp_size: usize,
    uncomp_size: usize,
    lfh_offset: usize,
}

// Comment (invariant): Read JAR entries via the EOF Central Directory rather than Local File Headers because javac/jar/ProGuard set ZIP General Purpose Bit 3 (streaming Data Descriptor), leaving Local Header sizes at 0.
fn list_zip_entries(archive: &[u8]) -> Option<Vec<ZipEntryMeta>> {
    if archive.len() < 22 {
        return None;
    }
    let min_pos = archive.len().saturating_sub(65557);
    let mut eocd_off = None;
    let mut pos = archive.len() - 22;
    loop {
        if archive[pos..pos + 4] == [0x50, 0x4B, 0x05, 0x06] {
            eocd_off = Some(pos);
            break;
        }
        if pos == min_pos {
            break;
        }
        pos -= 1;
    }
    let eocd = eocd_off?;
    let total_entries = rd_u16_le(archive, eocd + 10) as usize;
    let cd_offset = rd_u32_le(archive, eocd + 16) as usize;
    if cd_offset >= archive.len() {
        return None;
    }
    let mut cur = cd_offset;
    let mut out = Vec::with_capacity(total_entries.min(4096));
    for _ in 0..total_entries {
        if cur + 46 > archive.len() || archive[cur..cur + 4] != [0x50, 0x4B, 0x01, 0x02] {
            break;
        }
        let method = rd_u16_le(archive, cur + 10);
        let comp_size = rd_u32_le(archive, cur + 20) as usize;
        let uncomp_size = rd_u32_le(archive, cur + 24) as usize;
        let name_len = rd_u16_le(archive, cur + 28) as usize;
        let extra_len = rd_u16_le(archive, cur + 30) as usize;
        let comment_len = rd_u16_le(archive, cur + 32) as usize;
        let lfh_offset = rd_u32_le(archive, cur + 42) as usize;
        if cur + 46 + name_len > archive.len() {
            break;
        }
        let name = String::from_utf8_lossy(&archive[cur + 46..cur + 46 + name_len]).into_owned();
        out.push(ZipEntryMeta { name, method, comp_size, uncomp_size, lfh_offset });
        cur += 46 + name_len + extra_len + comment_len;
    }
    Some(out)
}

fn extract_zip_entry(archive: &[u8], ent: &ZipEntryMeta, max_out: usize) -> Option<Vec<u8>> {
    if ent.uncomp_size > max_out {
        return None;
    }
    let lfh = ent.lfh_offset;
    if lfh + 30 > archive.len() || archive[lfh..lfh + 4] != [0x50, 0x4B, 0x03, 0x04] {
        return None;
    }
    let nlen = rd_u16_le(archive, lfh + 26) as usize;
    let elen = rd_u16_le(archive, lfh + 28) as usize;
    let data_start = lfh + 30 + nlen + elen;
    let data_end = data_start.checked_add(ent.comp_size)?;
    if data_end > archive.len() {
        return None;
    }
    let slice = &archive[data_start..data_end];
    match ent.method {
        0 => Some(slice.to_vec()),
        8 => inflate_raw(slice, max_out),
        _ => None,
    }
}

fn paeth(a: u8, b: u8, c: u8) -> u8 {
    let p = a as i32 + b as i32 - c as i32;
    let pa = (p - a as i32).abs();
    let pb = (p - b as i32).abs();
    let pc = (p - c as i32).abs();
    if pa <= pb && pa <= pc {
        a
    } else if pb <= pc {
        b
    } else {
        c
    }
}

fn unfilter_pass(raw: &[u8], w: usize, h: usize, bpp_bits: usize) -> Option<Vec<u8>> {
    if w == 0 || h == 0 {
        return Some(Vec::new());
    }
    let row_bytes = (w * bpp_bits + 7) / 8;
    let stride = (bpp_bits + 7) / 8;
    let need = h.checked_mul(1 + row_bytes)?;
    if raw.len() < need {
        return None;
    }
    let mut out = vec![0u8; h * row_bytes];
    for y in 0..h {
        let ftype = raw[y * (1 + row_bytes)];
        let src = &raw[y * (1 + row_bytes) + 1..y * (1 + row_bytes) + 1 + row_bytes];
        let dst_off = y * row_bytes;
        for x in 0..row_bytes {
            let left = if x >= stride { out[dst_off + x - stride] } else { 0 };
            let up = if y > 0 { out[dst_off - row_bytes + x] } else { 0 };
            let up_left = if y > 0 && x >= stride { out[dst_off - row_bytes + x - stride] } else { 0 };
            let val = match ftype {
                0 => src[x],
                1 => src[x].wrapping_add(left),
                2 => src[x].wrapping_add(up),
                3 => src[x].wrapping_add(((left as u16 + up as u16) >> 1) as u8),
                4 => src[x].wrapping_add(paeth(left, up, up_left)),
                _ => return None,
            };
            out[dst_off + x] = val;
        }
    }
    Some(out)
}

fn decode_png_to_icon(png: &[u8]) -> Option<[u8; ICON_BYTES]> {
    if png.len() < 33 || png[0..8] != [137, 80, 78, 71, 13, 10, 26, 10] {
        return None;
    }
    let mut pos = 8usize;
    let mut width = 0usize;
    let mut height = 0usize;
    let mut bit_depth = 0u8;
    let mut color_type = 0u8;
    let mut interlace = 0u8;
    let mut plte: Vec<[u8; 3]> = Vec::new();
    let mut trns: Vec<u8> = Vec::new();
    let mut idat = Vec::new();

    while pos + 12 <= png.len() {
        let len = rd_u32_be(png, pos) as usize;
        let ctype = &png[pos + 4..pos + 8];
        let cstart = pos + 8;
        let cend = cstart.checked_add(len)?;
        if cend + 4 > png.len() {
            break;
        }
        let cdata = &png[cstart..cend];
        match ctype {
            b"IHDR" => {
                if len < 13 {
                    return None;
                }
                width = rd_u32_be(cdata, 0) as usize;
                height = rd_u32_be(cdata, 4) as usize;
                bit_depth = cdata[8];
                color_type = cdata[9];
                interlace = cdata[12];
                if width == 0 || height == 0 || width > 512 || height > 512 {
                    return None;
                }
            }
            b"PLTE" => {
                plte.clear();
                for ch in cdata.chunks_exact(3) {
                    plte.push([ch[0], ch[1], ch[2]]);
                }
            }
            b"tRNS" => {
                trns = cdata.to_vec();
            }
            b"IDAT" => {
                idat.extend_from_slice(cdata);
            }
            b"IEND" => break,
            _ => {}
        }
        pos = cend + 4;
    }

    let channels: usize = match color_type {
        0 => 1,
        2 => 3,
        3 => 1,
        4 => 2,
        6 => 4,
        _ => return None,
    };
    if !matches!(bit_depth, 1 | 2 | 4 | 8 | 16) {
        return None;
    }
    let bpp_bits = channels * (bit_depth as usize);
    let max_raw = (width * height * 8) + height * 16 + 4096;
    let decomp = inflate_zlib(&idat, max_raw)?;

    let mut rgba = vec![[0u8; 4]; width * height];
    let sample_row_to_rgba = |scan: &[u8], pw: usize, x0: usize, dx: usize, y: usize, dst: &mut [[u8; 4]]| {
        for px_i in 0..pw {
            let tx = x0 + px_i * dx;
            let out_px = match (color_type, bit_depth) {
                (3, 1 | 2 | 4 | 8) => {
                    let idx = if bit_depth == 8 {
                        scan[px_i] as usize
                    } else {
                        let ppb = (8 / bit_depth) as usize;
                        let byte = scan[px_i / ppb];
                        let shift = 8 - bit_depth as usize * ((px_i % ppb) + 1);
                        ((byte >> shift) & ((1u8 << bit_depth) - 1)) as usize
                    };
                    let rgb = plte.get(idx).copied().unwrap_or([0, 0, 0]);
                    let a = trns.get(idx).copied().unwrap_or(255);
                    [rgb[0], rgb[1], rgb[2], a]
                }
                (0, 1 | 2 | 4 | 8) => {
                    let v = if bit_depth == 8 {
                        scan[px_i]
                    } else {
                        let ppb = (8 / bit_depth) as usize;
                        let byte = scan[px_i / ppb];
                        let shift = 8 - bit_depth as usize * ((px_i % ppb) + 1);
                        let raw_v = (byte >> shift) & ((1u8 << bit_depth) - 1);
                        (raw_v as u16 * 255 / ((1u16 << bit_depth) - 1)) as u8
                    };
                    let a = if trns.len() >= 2 && (trns[1] == v) { 0 } else { 255 };
                    [v, v, v, a]
                }
                (0, 16) => {
                    let v = scan[px_i * 2];
                    [v, v, v, 255]
                }
                (2, 8) => {
                    let r = scan[px_i * 3];
                    let g = scan[px_i * 3 + 1];
                    let b = scan[px_i * 3 + 2];
                    let a = if trns.len() >= 6 && trns[1] == r && trns[3] == g && trns[5] == b { 0 } else { 255 };
                    [r, g, b, a]
                }
                (2, 16) => [scan[px_i * 6], scan[px_i * 6 + 2], scan[px_i * 6 + 4], 255],
                (4, 8) => {
                    let v = scan[px_i * 2];
                    [v, v, v, scan[px_i * 2 + 1]]
                }
                (4, 16) => {
                    let v = scan[px_i * 4];
                    [v, v, v, scan[px_i * 4 + 2]]
                }
                (6, 8) => [scan[px_i * 4], scan[px_i * 4 + 1], scan[px_i * 4 + 2], scan[px_i * 4 + 3]],
                (6, 16) => [scan[px_i * 8], scan[px_i * 8 + 2], scan[px_i * 8 + 4], scan[px_i * 8 + 6]],
                _ => [0, 0, 0, 0],
            };
            dst[y * width + tx] = out_px;
        }
    };

    if interlace == 0 {
        let unf = unfilter_pass(&decomp, width, height, bpp_bits)?;
        let row_bytes = (width * bpp_bits + 7) / 8;
        for y in 0..height {
            sample_row_to_rgba(&unf[y * row_bytes..(y + 1) * row_bytes], width, 0, 1, y, &mut rgba);
        }
    } else if interlace == 1 {
        const X0: [usize; 7] = [0, 4, 0, 2, 0, 1, 0];
        const Y0: [usize; 7] = [0, 0, 4, 0, 2, 0, 1];
        const DX: [usize; 7] = [8, 8, 4, 4, 2, 2, 1];
        const DY: [usize; 7] = [8, 8, 8, 4, 4, 2, 2];
        let mut raw_off = 0usize;
        for p in 0..7 {
            if width <= X0[p] || height <= Y0[p] {
                continue;
            }
            let pw = (width - X0[p] + DX[p] - 1) / DX[p];
            let ph = (height - Y0[p] + DY[p] - 1) / DY[p];
            let row_bytes = (pw * bpp_bits + 7) / 8;
            let pass_len = ph * (1 + row_bytes);
            if raw_off + pass_len > decomp.len() {
                return None;
            }
            let unf = unfilter_pass(&decomp[raw_off..raw_off + pass_len], pw, ph, bpp_bits)?;
            raw_off += pass_len;
            for py in 0..ph {
                sample_row_to_rgba(&unf[py * row_bytes..(py + 1) * row_bytes], pw, X0[p], DX[p], Y0[p] + py * DY[p], &mut rgba);
            }
        }
    } else {
        return None;
    }

    // Comment (quality): Normalize dim-palette J2ME sprites over black card backgrounds so dark-blue/maroon icons remain legible in 4-shade OLED gray while alpha<32 stays pure black (0).
    let mut luma = vec![0u8; width * height];
    let mut min_op = 255u8;
    let mut max_op = 0u8;
    let mut op_cnt = 0usize;
    for (i, &[r, g, b, a]) in rgba.iter().enumerate() {
        if a < 32 {
            luma[i] = 0;
            continue;
        }
        let y_raw = ((77u32 * r as u32 + 150u32 * g as u32 + 29u32 * b as u32 + 128) >> 8) as u8;
        if a >= 96 {
            min_op = min_op.min(y_raw);
            max_op = max_op.max(y_raw);
            op_cnt += 1;
        }
        luma[i] = ((y_raw as u32 * a as u32 + 127) / 255) as u8;
    }
    if op_cnt > 0 && max_op < 185 {
        for (i, &[_, _, _, a]) in rgba.iter().enumerate() {
            if a >= 48 {
                let v = luma[i];
                let norm = if max_op > min_op {
                    64u32 + ((v.saturating_sub(min_op)) as u32 * 191) / (max_op - min_op) as u32
                } else {
                    170u32
                };
                luma[i] = norm.min(255) as u8;
            }
        }
    }

    // Fit aspect-preserving inside 24x18
    let scale_x = ICON_W as f32 / width as f32;
    let scale_y = ICON_H as f32 / height as f32;
    let scale = scale_x.min(scale_y);
    let dst_w = ((width as f32 * scale).round() as usize).clamp(1, ICON_W);
    let dst_h = ((height as f32 * scale).round() as usize).clamp(1, ICON_H);
    let off_x = (ICON_W - dst_w) / 2;
    let off_y = (ICON_H - dst_h) / 2;

    let mut out = [0u8; ICON_BYTES];
    for dy in 0..dst_h {
        let sy0 = (dy as f32 * height as f32) / dst_h as f32;
        let sy1 = ((dy + 1) as f32 * height as f32) / dst_h as f32;
        for dx in 0..dst_w {
            let sx0 = (dx as f32 * width as f32) / dst_w as f32;
            let sx1 = ((dx + 1) as f32 * width as f32) / dst_w as f32;
            if width <= dst_w && height <= dst_h {
                let sx = ((sx0 + sx1) * 0.5).floor() as usize;
                let sy = ((sy0 + sy1) * 0.5).floor() as usize;
                out[(off_y + dy) * ICON_W + (off_x + dx)] = luma[sy.min(height - 1) * width + sx.min(width - 1)];
            } else {
                let iy0 = sy0.floor() as usize;
                let iy1 = sy1.ceil().min(height as f32) as usize;
                let ix0 = sx0.floor() as usize;
                let ix1 = sx1.ceil().min(width as f32) as usize;
                let mut acc = 0.0f32;
                let mut wsum = 0.0f32;
                for sy in iy0..iy1.max(iy0 + 1).min(height) {
                    let wy = (sy1.min((sy + 1) as f32) - sy0.max(sy as f32)).max(0.01);
                    for sx in ix0..ix1.max(ix0 + 1).min(width) {
                        let wx = (sx1.min((sx + 1) as f32) - sx0.max(sx as f32)).max(0.01);
                        let w = wx * wy;
                        acc += luma[sy * width + sx] as f32 * w;
                        wsum += w;
                    }
                }
                out[(off_y + dy) * ICON_W + (off_x + dx)] = if wsum > 0.0 {
                    (acc / wsum).round().clamp(0.0, 255.0) as u8
                } else {
                    0
                };
            }
        }
    }
    Some(out)
}

fn parse_manifest_kv(text: &str) -> HashMap<String, String> {
    let mut map: HashMap<String, String> = HashMap::new();
    let mut last_key: Option<String> = None;
    for raw in text.lines() {
        let line = raw.trim_end_matches('\r');
        if line.is_empty() {
            continue;
        }
        if let Some(rest) = line.strip_prefix(' ') {
            if let Some(ref k) = last_key {
                if let Some(v) = map.get_mut(k) {
                    v.push_str(rest);
                }
            }
        } else if let Some((k, v)) = line.split_once(':') {
            let key = k.trim().to_string();
            map.insert(key.clone(), v.trim().to_string());
            last_key = Some(key);
        }
    }
    map
}

fn infer_j2me_res_explicit(text: &str) -> Option<&'static str> {
    const RES_LIST: [&str; 20] = [
        "480x240", "400x200", "320x160", "256x128", "192x96", "128x64",
        "96x65", "101x64", "101x80", "128x128", "130x130", "120x160", "128x160",
        "160x128", "132x176", "176x208", "176x220", "208x208", "240x320", "320x240",
    ];
    let low = text.to_ascii_lowercase();
    for r in RES_LIST {
        if low.contains(r) {
            return Some(r);
        }
    }
    None
}

fn infer_res_from_jar_pngs(archive: &[u8], entries: &[ZipEntryMeta]) -> &'static str {
    let mut best_exact: Option<&'static str> = None;
    let mut max_w = 0usize;
    let mut max_h = 0usize;
    for ent in entries {
        if !ent.name.to_ascii_lowercase().ends_with(".png") || ent.uncomp_size > 262144 {
            continue;
        }
        if let Some(bytes) = extract_zip_entry(archive, ent, 262144) {
            if bytes.len() >= 24 && bytes[0..8] == [137, 80, 78, 71, 13, 10, 26, 10] && &bytes[12..16] == b"IHDR" {
                let w = rd_u32_be(&bytes, 16) as usize;
                let h = rd_u32_be(&bytes, 20) as usize;
                match (w, h) {
                    (320, 240) => best_exact = Some("320x240"),
                    (240, 320) if best_exact.is_none() => best_exact = Some("240x320"),
                    (176, 208) if best_exact.is_none() => best_exact = Some("176x208"),
                    (176, 220) if best_exact.is_none() => best_exact = Some("176x220"),
                    (128, 160) if best_exact.is_none() => best_exact = Some("128x160"),
                    (128, 128) if best_exact.is_none() => best_exact = Some("128x128"),
                    _ => {}
                }
                if w <= 480 && h <= 480 && w * h > max_w * max_h {
                    max_w = w;
                    max_h = h;
                }
            }
        }
    }
    if let Some(ex) = best_exact {
        return ex;
    }
    // Comment (decision): Multi-DPI widescreen J2ME archives (e.g. Bounce Tales with 422x208 assets and no hardcoded phone splash PNG) use 480x240; icon-only packed archives (e.g. Gameloft .f packs like diamondrus_lybcoaz8.jar) use their native 240x320 portrait canvas so they do not render half-white/left-aligned or bottom-cropped.
    if max_w >= 340 || (max_w >= 240 && max_h >= 200) {
        "480x240"
    } else if max_h >= 240 || (max_w <= 48 && max_h <= 48) {
        "240x320"
    } else if max_h >= 190 {
        "176x208"
    } else if max_h >= 145 {
        "128x160"
    } else {
        "128x128"
    }
}

fn fnv1a_64(s: &str) -> u64 {
    let mut h: u64 = 0xcbf29ce484222325;
    for &b in s.as_bytes() {
        h ^= b as u64;
        h = h.wrapping_mul(0x100000001b3);
    }
    h
}

fn to_hex(bytes: &[u8]) -> String {
    const HEX: &[u8; 16] = b"0123456789abcdef";
    let mut s = String::with_capacity(bytes.len() * 2);
    for &b in bytes {
        s.push(HEX[(b >> 4) as usize] as char);
        s.push(HEX[(b & 0x0F) as usize] as char);
    }
    s
}

fn json_esc(s: &str) -> String {
    let mut out = String::with_capacity(s.len() + 4);
    for ch in s.chars() {
        match ch {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => {}
            c => out.push(c),
        }
    }
    out
}

fn title_case_stem(stem: &str) -> String {
    stem.replace('_', " ")
        .replace('-', " ")
        .split_whitespace()
        .map(|w| {
            let mut chars = w.chars();
            match chars.next() {
                None => String::new(),
                Some(f) => f.to_uppercase().collect::<String>() + chars.as_str(),
            }
        })
        .collect::<Vec<_>>()
        .join(" ")
}

fn extract_midlet_icon_ref(meta: &HashMap<String, String>) -> Option<String> {
    if let Some(m1) = meta.get("MIDlet-1") {
        let parts: Vec<&str> = m1.split(',').collect();
        if parts.len() >= 2 {
            let ico = parts[1].trim().trim_start_matches('/');
            if !ico.is_empty() {
                return Some(ico.to_string());
            }
        }
    }
    if let Some(mi) = meta.get("MIDlet-Icon") {
        let ico = mi.trim().trim_start_matches('/');
        if !ico.is_empty() {
            return Some(ico.to_string());
        }
    }
    None
}

fn inspect_jar_and_icon(
    jar_path: &Path,
    jad_meta: Option<&HashMap<String, String>>,
    cache_dir: &Path,
) -> (Option<String>, String, Option<[u8; ICON_BYTES]>) {
    let md = fs::metadata(jar_path).ok();
    let mtime = md
        .as_ref()
        .and_then(|m| m.modified().ok())
        .and_then(|t| t.duration_since(UNIX_EPOCH).ok())
        .map(|d| d.as_secs())
        .unwrap_or(0);
    let fsize = md.as_ref().map(|m| m.len()).unwrap_or(0);
    let cache_key = format!("v7|{}|{}|{}", jar_path.display(), fsize, mtime);
    let cache_meta_path = cache_dir.join(format!("{:016x}.meta", fnv1a_64(&cache_key)));
    let cache_gray_path = cache_dir.join(format!("{:016x}.gray", fnv1a_64(&cache_key)));

    if let Ok(cached_txt) = fs::read_to_string(&cache_meta_path) {
        let mut lines = cached_txt.lines();
        let cname = lines.next().unwrap_or("").trim().to_string();
        let cres = lines.next().unwrap_or("480x240").trim().to_string();
        let icon_opt = if let Ok(gb) = fs::read(&cache_gray_path) {
            if gb.len() == ICON_BYTES {
                let mut arr = [0u8; ICON_BYTES];
                arr.copy_from_slice(&gb);
                Some(arr)
            } else {
                None
            }
        } else {
            None
        };
        let final_name = jad_meta
            .and_then(|m| m.get("MIDlet-Name"))
            .cloned()
            .or_else(|| if cname.is_empty() { None } else { Some(cname) });
        return (final_name, cres, icon_opt);
    }

    let archive = match fs::read(jar_path) {
        Ok(b) => b,
        Err(_) => return (None, "480x240".to_string(), None),
    };
    let entries = match list_zip_entries(&archive) {
        Some(e) => e,
        None => return (None, "480x240".to_string(), None),
    };

    let mut mf_meta = HashMap::new();
    for ent in &entries {
        if ent.name.eq_ignore_ascii_case("META-INF/MANIFEST.MF") {
            if let Some(bytes) = extract_zip_entry(&archive, ent, 256 * 1024) {
                mf_meta = parse_manifest_kv(&String::from_utf8_lossy(&bytes));
            }
            break;
        }
    }

    let midlet_name = jad_meta
        .and_then(|m| m.get("MIDlet-Name"))
        .or_else(|| mf_meta.get("MIDlet-Name"))
        .or_else(|| {
            mf_meta
                .get("MIDlet-1")
                .and_then(|s| s.split(',').next())
                .map(|s| s.trim())
                .filter(|s| !s.is_empty())
                .map(|_| mf_meta.get("MIDlet-1").unwrap())
        })
        .map(|s| s.split(',').next().unwrap_or(s).trim().to_string());

    let res_probe = format!(
        "{} {} {} {}",
        jar_path.file_name().map(|s| s.to_string_lossy()).unwrap_or_default(),
        jad_meta.and_then(|m| m.get("Nokia-MIDlet-Original-Display-Size")).cloned().unwrap_or_default(),
        mf_meta.get("Nokia-MIDlet-Original-Display-Size").cloned().unwrap_or_default(),
        mf_meta.get("MIDlet-Description").cloned().unwrap_or_default(),
    );
    let res_str = infer_j2me_res_explicit(&res_probe)
        .unwrap_or_else(|| infer_res_from_jar_pngs(&archive, &entries))
        .to_string();

    let wanted_ico = jad_meta
        .and_then(extract_midlet_icon_ref)
        .or_else(|| extract_midlet_icon_ref(&mf_meta));

    let mut chosen_ent: Option<&ZipEntryMeta> = None;
    if let Some(ref want) = wanted_ico {
        let want_base = Path::new(want).file_name().and_then(|s| s.to_str()).unwrap_or(want);
        chosen_ent = entries
            .iter()
            .find(|e| e.name.trim_start_matches('/').eq_ignore_ascii_case(want))
            .or_else(|| {
                entries.iter().find(|e| {
                    Path::new(&e.name)
                        .file_name()
                        .and_then(|s| s.to_str())
                        .map(|n| n.eq_ignore_ascii_case(want_base))
                        .unwrap_or(false)
                })
            });
    }
    if chosen_ent.is_none() {
        chosen_ent = entries
            .iter()
            .filter(|e| e.name.to_ascii_lowercase().ends_with(".png") && e.uncomp_size <= 65536)
            .min_by_key(|e| {
                let low = e.name.to_ascii_lowercase();
                let prio = if low.contains("icon") { 0usize } else { 1usize };
                (prio, e.uncomp_size)
            });
    }

    let icon_arr = chosen_ent
        .and_then(|ent| extract_zip_entry(&archive, ent, 512 * 1024))
        .and_then(|bytes| decode_png_to_icon(&bytes));

    let _ = fs::create_dir_all(cache_dir);
    let _ = fs::write(
        &cache_meta_path,
        format!("{}\n{}\n", midlet_name.clone().unwrap_or_default(), res_str),
    );
    if let Some(ref arr) = icon_arr {
        let _ = fs::write(&cache_gray_path, arr);
    }

    (midlet_name, res_str, icon_arr)
}

fn load_sidecar_png_icon(rom_path: &Path, cache_dir: &Path) -> Option<[u8; ICON_BYTES]> {
    let png_path = rom_path.with_extension("png");
    if !png_path.is_file() {
        return None;
    }
    let md = fs::metadata(&png_path).ok()?;
    let mtime = md.modified().ok()?.duration_since(UNIX_EPOCH).ok()?.as_secs();
    let cpath = cache_dir.join(format!(
        "{:016x}.gray",
        fnv1a_64(&format!("{}|{}|{}", png_path.display(), md.len(), mtime))
    ));
    if let Ok(gb) = fs::read(&cpath) {
        if gb.len() == ICON_BYTES {
            let mut arr = [0u8; ICON_BYTES];
            arr.copy_from_slice(&gb);
            return Some(arr);
        }
    }
    let bytes = fs::read(&png_path).ok()?;
    let arr = decode_png_to_icon(&bytes)?;
    let _ = fs::create_dir_all(cache_dir);
    let _ = fs::write(&cpath, arr);
    Some(arr)
}

fn ext_info(ext: &str) -> Option<(&'static str, &'static str, &'static str)> {
    match ext {
        ".wasm" => Some(("wasm4", "[W4]", "WASM-4")),
        ".nes" => Some(("libretro:nestopia", "[NES]", "NES")),
        ".gb" => Some(("libretro:gambatte", "[GB]", "Game Boy")),
        ".gbc" => Some(("libretro:gambatte", "[GBC]", "Game Boy")),
        ".gba" => Some(("libretro:mgba", "[GBA]", "GBA")),
        ".jar" | ".kjx" => Some(("libretro:freej2me_plus", "[J2ME]", "Java ME")),
        _ => None,
    }
}

fn scan_folder(folder: &Path, folder_cat: &str, cache_dir: &Path, out_json: &mut Vec<String>) {
    let mut entries: Vec<PathBuf> = match fs::read_dir(folder) {
        Ok(rd) => rd.flatten().map(|e| e.path()).collect(),
        Err(_) => return,
    };
    entries.sort();

    let mut paired_jars: HashSet<PathBuf> = HashSet::new();
    let mut jad_map: HashMap<PathBuf, (HashMap<String, String>, PathBuf)> = HashMap::new();

    for p in &entries {
        if p.is_file() {
            let ext = p.extension().and_then(|s| s.to_str()).unwrap_or("").to_ascii_lowercase();
            if ext == "jad" {
                if let Ok(txt) = fs::read_to_string(p) {
                    let meta = parse_manifest_kv(&txt);
                    let jar_url = meta.get("MIDlet-Jar-URL").map(|s| s.trim()).unwrap_or("");
                    let cand = if !jar_url.is_empty() && !jar_url.contains("://") {
                        folder.join(Path::new(jar_url).file_name().unwrap_or_default())
                    } else {
                        p.with_extension("jar")
                    };
                    if cand.is_file() {
                        if let Ok(canon) = fs::canonicalize(&cand) {
                            paired_jars.insert(canon.clone());
                            jad_map.insert(p.clone(), (meta, canon));
                        }
                    }
                }
            }
        }
    }

    for p in entries {
        let fname = match p.file_name().and_then(|s| s.to_str()) {
            Some(n) if !n.starts_with('.') => n.to_string(),
            _ => continue,
        };
        if p.is_file() {
            if let Ok(canon) = fs::canonicalize(&p) {
                if paired_jars.contains(&canon) {
                    continue;
                }
            }
            let stem = p.file_stem().and_then(|s| s.to_str()).unwrap_or(&fname);
            let ext_dot = format!(
                ".{}",
                p.extension().and_then(|s| s.to_str()).unwrap_or("").to_ascii_lowercase()
            );

            if ext_dot == ".jad" {
                if let Some((jmeta, jar_file)) = jad_map.get(&p) {
                    let (mname, jres, icon) = inspect_jar_and_icon(jar_file, Some(jmeta), cache_dir);
                    let name = mname.unwrap_or_else(|| title_case_stem(stem));
                    let cat = if folder_cat.is_empty() { "Java ME" } else { folder_cat };
                    let ico_hex = icon.as_ref().map(|a| to_hex(a)).unwrap_or_default();
                    out_json.push(format!(
                        "{{\"name\":\"{}\",\"runtime\":\"libretro:freej2me_plus\",\"tag\":\"[J2ME]\",\"category\":\"{}\",\"entry\":\"{}\",\"jad_path\":\"{}\",\"j2me_res\":\"{}\",\"fps\":30,\"icon_gray_hex\":\"{}\"}}",
                        json_esc(&name),
                        json_esc(cat),
                        json_esc(&jar_file.to_string_lossy()),
                        json_esc(&p.to_string_lossy()),
                        json_esc(&jres),
                        ico_hex
                    ));
                }
            } else if let Some((rt, tag, def_cat)) = ext_info(&ext_dot) {
                let cat = if folder_cat.is_empty() { def_cat } else { folder_cat };
                if rt == "libretro:freej2me_plus" {
                    let (mname, jres, icon) = inspect_jar_and_icon(&p, None, cache_dir);
                    let name = mname.unwrap_or_else(|| title_case_stem(stem));
                    let ico_hex = icon.as_ref().map(|a| to_hex(a)).unwrap_or_default();
                    out_json.push(format!(
                        "{{\"name\":\"{}\",\"runtime\":\"{}\",\"tag\":\"{}\",\"category\":\"{}\",\"entry\":\"{}\",\"j2me_res\":\"{}\",\"fps\":30,\"icon_gray_hex\":\"{}\"}}",
                        json_esc(&name),
                        rt,
                        tag,
                        json_esc(cat),
                        json_esc(&p.to_string_lossy()),
                        json_esc(&jres),
                        ico_hex
                    ));
                } else {
                    let icon = load_sidecar_png_icon(&p, cache_dir);
                    let ico_hex = icon.as_ref().map(|a| to_hex(a)).unwrap_or_default();
                    out_json.push(format!(
                        "{{\"name\":\"{}\",\"runtime\":\"{}\",\"tag\":\"{}\",\"category\":\"{}\",\"entry\":\"{}\",\"fps\":60,\"icon_gray_hex\":\"{}\"}}",
                        json_esc(&title_case_stem(stem)),
                        rt,
                        tag,
                        json_esc(cat),
                        json_esc(&p.to_string_lossy()),
                        ico_hex
                    ));
                }
            }
        } else if p.is_dir() {
            if fname.eq_ignore_ascii_case("freej2me") {
                continue;
            }
            let mf = p.join("manifest.json");
            if mf.is_file() {
                continue;
            }
            scan_folder(&p, &title_case_stem(&fname), cache_dir, out_json);
        }
    }
}

fn main() {
    let args: Vec<String> = env::args().collect();
    if args.len() < 3 {
        eprintln!("Usage: cart_catalog <cartridges_dir> <icon_cache_dir>");
        std::process::exit(2);
    }
    let cart_dir = PathBuf::from(&args[1]);
    let cache_dir = PathBuf::from(&args[2]);
    let mut rows = Vec::new();
    scan_folder(&cart_dir, "", &cache_dir, &mut rows);
    println!("[{}]", rows.join(",\n"));
}
