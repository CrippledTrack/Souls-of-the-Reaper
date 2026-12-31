#!/usr/bin/env python3
"""Build .spg (SPG2) button-glyph overlay atlases from the player's Xbox 360 CPKs.

Reads the unused PlayStation / Xbox One button atlases and controller diagrams
from the player's own game/CPKs/Common.cpk and CacheCommon.cpk, matches every
sprite cell by its SNO frame handle, and writes SPG2 files keyed by the CRC32
of the Xbox 360 guest texture bytes. Nothing of the game ships with the port.

SPG2 format (little-endian, matching SanctuaryPort):
  4s "SPG2", u32 width, u32 height, u32 vk_format (137 = BC3_UNORM_BLOCK),
  u64 guest_crc32 (0 = any texture of that size & format), u32 cell_count;
  per cell: u32 mip, u32 x, u32 y, u32 w, u32 h, followed by linear BC3 blocks.
"""
import argparse
import json
from pathlib import Path
import struct
import zlib

import d3_cpk

VERSION = 1
VK_FORMAT_A1R5G5B5_UNORM_PACK16 = 22
VK_FORMAT_BC3_UNORM_BLOCK = 137
PROMPT_HANDLE = 0x912B706D  # Big A / Cross face button in 2DUIFontIcons_*.tex

STYLES = {
    "ps4": {
        "atlas": "Textures\\2DUIFontIcons_PS4.tex",
        "fallback": "Textures\\2DUIFontIcons_PS3.tex",
        "pad": "Textures\\2DUIConsoleController_PS4.tex",
    },
    "ps3": {
        "atlas": "Textures\\2DUIFontIcons_PS3.tex",
        "fallback": None,
        "pad": "Textures\\2DUIConsoleController_PS3.tex",
    },
    "xb1": {
        "atlas": "Textures\\2DUIFontIcons_XB1.tex",
        "fallback": None,
        "pad": "Textures\\2DUIConsoleController_XB1.tex",
    },
}

XBOX_ATLAS = "Textures\\2DUIFontIcons_XBOX.tex"
XBOX_PAD = "Textures\\2DUIConsoleController_XBOX.tex"
XBOX_PROMPT = "Textures\\Console_Abutton.tex"


def tiled_offset_2d(x, y, pitch, bpb_log2=4):
    """Byte offset of block (x, y) in a Xenos 2D-tiled surface (pitch in blocks)."""
    pitch = (pitch + 31) & ~31
    macro = ((x >> 5) + (y >> 5) * (pitch >> 5)) << (bpb_log2 + 7)
    micro = ((x & 7) + ((y & 0xE) << 2)) << bpb_log2
    offset = macro + ((micro & ~0xF) << 1) + (micro & 0xF) + ((y & 1) << 4)
    return (((offset & ~0x1FF) << 3) + ((y & 16) << 7) + ((offset & 0x1C0) << 2)
            + (((((y & 8) >> 2) + (x >> 3)) & 3) << 6) + (offset & 0x3F))


def untile_bc3(raw, width, height):
    """Untile a Xenos 2D-tiled, 8in16 big-endian BC3 surface into linear BC3 blocks."""
    bw, bh = width // 4, height // 4
    out = bytearray(bw * bh * 16)
    for by in range(bh):
        row_dst = by * bw * 16
        for bx in range(bw):
            src = tiled_offset_2d(bx, by, bw, 4)
            blk = raw[src:src + 16]
            dst = row_dst + bx * 16
            # 8in16 endian swap (standard Xbox 360 DXT4/5).
            out[dst:dst + 16:2] = blk[1:16:2]
            out[dst + 1:dst + 16:2] = blk[0:16:2]
    return bytes(out)


def parse_tex(blob):
    """Return (width, height, raw_guest_bytes, frames_by_handle) for a big-endian BC3 .tex."""
    fmt, width, height, _depth, _mips = struct.unpack_from(">5I", blob, 0x20)
    if fmt != 0x0C:
        raise ValueError(f"Unsupported .tex format {fmt:#x} (expected 0x0c BC3)")
    payload_size = width * height
    raw = blob[len(blob) - payload_size:]
    count, off, _size = struct.unpack_from(">3I", blob, 0x220)
    frames = {}
    base = off + 16  # SNO header is 16 bytes
    if count and base + count * 20 <= len(blob) - payload_size:
        for i in range(count):
            handle, u0, v0, u1, v1 = struct.unpack_from(">I4f", blob, base + i * 20)
            frames[handle] = (round(u0 * width), round(v0 * height), round(u1 * width), round(v1 * height))
    return width, height, raw, frames


def parse_prompt_tex(blob):
    """Return (width, height, raw_guest_bytes) for a 16-bit A1R5G5B5 .tex (e.g. Console_Abutton.tex)."""
    fmt, width, height, _depth, _mips = struct.unpack_from(">5I", blob, 0x20)
    if fmt != 0x04:
        raise ValueError(f"Unsupported prompt .tex format {fmt:#x} (expected 0x04 A1R5G5B5)")
    off0, sz0 = struct.unpack_from(">2I", blob, 0x40)
    return width, height, blob[off0 + 16:off0 + 16 + sz0]


def _decode_bc3_rect(linear, blocks_wide, x0, y0, x1, y1):
    """Decode a sub-rectangle of a linear BC3 surface into (w, h, rgba_bytes)."""
    rw, rh = x1 - x0, y1 - y0
    rgba = bytearray(rw * rh * 4)
    bx0, by0 = x0 // 4, y0 // 4
    bx1, by1 = (x1 + 3) // 4, (y1 + 3) // 4
    for by in range(by0, by1):
        for bx in range(bx0, bx1):
            blk = linear[(by * blocks_wide + bx) * 16:(by * blocks_wide + bx) * 16 + 16]
            a0, a1 = blk[0], blk[1]
            abits = int.from_bytes(blk[2:8], "little")
            atab = [a0, a1] + (
                [((6 - i) * a0 + (i + 1) * a1) // 7 for i in range(6)]
                if a0 > a1
                else [((4 - i) * a0 + (i + 1) * a1) // 5 for i in range(4)] + [0, 255]
            )
            c0, c1 = struct.unpack_from("<HH", blk, 8)
            cbits = struct.unpack_from("<I", blk, 12)[0]
            r0, g0, b0 = ((c0 >> 11) & 31) * 255 // 31, ((c0 >> 5) & 63) * 255 // 63, (c0 & 31) * 255 // 31
            r1, g1, b1 = ((c1 >> 11) & 31) * 255 // 31, ((c1 >> 5) & 63) * 255 // 63, (c1 & 31) * 255 // 31
            ctab = [
                (r0, g0, b0), (r1, g1, b1),
                ((2 * r0 + r1) // 3, (2 * g0 + g1) // 3, (2 * b0 + b1) // 3),
                ((r0 + 2 * r1) // 3, (g0 + 2 * g1) // 3, (b0 + 2 * b1) // 3),
            ]
            for py in range(4):
                gy = by * 4 + py
                if gy < y0 or gy >= y1:
                    continue
                for px in range(4):
                    gx = bx * 4 + px
                    if gx < x0 or gx >= x1:
                        continue
                    idx = py * 4 + px
                    r, g, b = ctab[(cbits >> (2 * idx)) & 3]
                    a = atab[(abits >> (3 * idx)) & 7]
                    dst = ((gy - y0) * rw + (gx - x0)) * 4
                    rgba[dst:dst + 4] = bytes((r, g, b, a))
    return rw, rh, bytes(rgba)


def build_prompt_a1r5g5b5(src_atlas_tex, dst_w, dst_h):
    """Decode the big Cross/A icon from src_atlas_tex and scale it into dst_w x dst_h A1R5G5B5."""
    sw, sh, sraw, sframes = parse_tex(src_atlas_tex)
    if PROMPT_HANDLE not in sframes:
        raise ValueError(f"Missing prompt handle {PROMPT_HANDLE:#010x} in source atlas")
    slin = untile_bc3(sraw, sw, sh)
    x0, y0, x1, y1 = sframes[PROMPT_HANDLE]
    rw, rh, rgba = _decode_bc3_rect(slin, sw // 4, x0, y0, x1, y1)
    out = bytearray(dst_w * dst_h * 2)
    for y in range(dst_h):
        sy = (y + 0.5) * rh / dst_h - 0.5
        iy0 = max(0, min(rh - 1, int(sy)))
        iy1 = min(rh - 1, iy0 + 1)
        fy = max(0.0, sy - iy0)
        for x in range(dst_w):
            sx = (x + 0.5) * rw / dst_w - 0.5
            ix0 = max(0, min(rw - 1, int(sx)))
            ix1 = min(rw - 1, ix0 + 1)
            fx = max(0.0, sx - ix0)
            p00 = (iy0 * rw + ix0) * 4
            p10 = (iy0 * rw + ix1) * 4
            p01 = (iy1 * rw + ix0) * 4
            p11 = (iy1 * rw + ix1) * 4
            w00, w10 = (1.0 - fx) * (1.0 - fy), fx * (1.0 - fy)
            w01, w11 = (1.0 - fx) * fy, fx * fy
            r = int(rgba[p00] * w00 + rgba[p10] * w10 + rgba[p01] * w01 + rgba[p11] * w11 + 0.5)
            g = int(rgba[p00 + 1] * w00 + rgba[p10 + 1] * w10 + rgba[p01 + 1] * w01 + rgba[p11 + 1] * w11 + 0.5)
            b = int(rgba[p00 + 2] * w00 + rgba[p10 + 2] * w10 + rgba[p01 + 2] * w01 + rgba[p11 + 2] * w11 + 0.5)
            a = int(rgba[p00 + 3] * w00 + rgba[p10 + 3] * w10 + rgba[p01 + 3] * w01 + rgba[p11 + 3] * w11 + 0.5)
            # Xenos k_1_5_5_5 is sampled with red/blue swapped relative to A1R5G5B5;
            # pack B into bits 10..14 and R into bits 0..4 so blue Cross stays blue.
            pixel = ((1 if a >= 128 else 0) << 15) | ((b * 31 // 255) << 10) | ((g * 31 // 255) << 5) | (r * 31 // 255)
            struct.pack_into("<H", out, (y * dst_w + x) * 2, pixel)
    return bytes(out)


def _copy_blocks(linear, blocks_wide, bx, by, bw, bh):
    out = bytearray(bw * bh * 16)
    row_bytes = bw * 16
    for row in range(bh):
        src = ((by + row) * blocks_wide + bx) * 16
        out[row * row_bytes:(row + 1) * row_bytes] = linear[src:src + row_bytes]
    return bytes(out)


def _cell_for_rect(x0, y0, x1, y1, width, height):
    """Snap a sprite rect to enclosing 4x4 block boundaries (2px gutter -> exact 4-aligned cell)."""
    cx0 = max(0, (x0 - 2) // 4 * 4)
    cy0 = max(0, (y0 - 2) // 4 * 4)
    cx1 = min(width, (x1 + 2 + 3) // 4 * 4)
    cy1 = min(height, (y1 + 2 + 3) // 4 * 4)
    return cx0, cy0, cx1 - cx0, cy1 - cy0


def build_atlas_cells(xbox_tex, src_tex, fallback_tex=None):
    """Remap matching sprite cells from src_tex (with optional fallback_tex) into xbox_tex's layout."""
    xw, xh, xraw, xframes = parse_tex(xbox_tex)
    sw, sh, sraw, sframes = parse_tex(src_tex)
    slin = untile_bc3(sraw, sw, sh)
    xlin = untile_bc3(xraw, xw, xh)
    flin = fframes = fw = fh = None
    if fallback_tex is not None:
        fw, fh, fraw, fframes = parse_tex(fallback_tex)
        flin = untile_bc3(fraw, fw, fh)

    cells = []
    for handle, xrect in sorted(xframes.items()):
        if handle in sframes:
            srect, lin, bw_src, sw_cur, sh_cur = sframes[handle], slin, sw // 4, sw, sh
        elif fframes and handle in fframes:
            srect, lin, bw_src, sw_cur, sh_cur = fframes[handle], flin, fw // 4, fw, fh
        else:
            continue
        # Only copy block-aligned cells whose sub-block offset and size match so no BC3 re-encoding is needed.
        if (xrect[2] - xrect[0] != srect[2] - srect[0]
                or xrect[3] - xrect[1] != srect[3] - srect[1]
                or (xrect[0] & 3) != (srect[0] & 3)
                or (xrect[1] & 3) != (srect[1] & 3)):
            continue
        dx, dy, dw, dh = _cell_for_rect(*xrect, xw, xh)
        sx, sy, sw_c, sh_c = _cell_for_rect(*srect, sw_cur, sh_cur)
        if dw != sw_c or dh != sh_c or dw == 0 or dh == 0:
            continue
        blocks = _copy_blocks(lin, bw_src, sx // 4, sy // 4, dw // 4, dh // 4)
        orig = _copy_blocks(xlin, xw // 4, dx // 4, dy // 4, dw // 4, dh // 4)
        if blocks != orig:
            cells.append((0, dx, dy, dw, dh, blocks))
    return xw, xh, zlib.crc32(xraw) & 0xFFFFFFFF, cells


def write_spg2(path, width, height, vk_format, guest_crc32, cells):
    """Write an SPG2 file atomically."""
    out = bytearray(struct.pack("<4sIIIQI", b"SPG2", width, height, vk_format, guest_crc32, len(cells)))
    for mip, x, y, w, h, blocks in cells:
        out += struct.pack("<5I", mip, x, y, w, h)
        out += blocks
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(out)
    tmp.replace(path)


def _archive_stamp(common, cache_common, style):
    def stat_info(p):
        st = p.stat()
        return {"size": st.st_size, "mtime_ns": st.st_mtime_ns}
    return {
        "version": VERSION,
        "style": style,
        "common": stat_info(common),
        "cache_common": stat_info(cache_common),
    }


def build(game_dir, out_dir, style="ps4", include_controller=True):
    """Generate cached .spg files for `style` (ps4, ps3, xb1). Returns list of .spg paths."""
    if style not in STYLES:
        raise ValueError(f"Unknown glyph style {style!r}; expected one of {sorted(STYLES)}")
    cpks = Path(game_dir) / "CPKs"
    common = cpks / "Common.cpk"
    cache_common = cpks / "CacheCommon.cpk"
    if not common.is_file() or not cache_common.is_file():
        raise FileNotFoundError(f"Missing Common.cpk or CacheCommon.cpk in {cpks}")

    out_dir = Path(out_dir)
    atlas_path = out_dir / f"d3_{style}_atlas.spg"
    prompt_path = out_dir / f"d3_{style}_prompt.spg"
    pad_path = out_dir / f"d3_{style}_controller.spg"
    stamp_path = out_dir / f"d3_{style}.json"
    want = _archive_stamp(common, cache_common, style)
    outputs = [atlas_path, prompt_path] + ([pad_path] if include_controller else [])
    if stamp_path.is_file() and all(p.is_file() for p in outputs):
        try:
            if json.loads(stamp_path.read_text()) == want:
                return outputs
        except (OSError, ValueError):
            pass

    spec = STYLES[style]
    with d3_cpk.Archive(common) as a_com, d3_cpk.Archive(cache_common) as a_cac:
        xbox_atlas = a_com.read(XBOX_ATLAS)
        src_atlas = a_cac.read(spec["atlas"])
        fb_atlas = a_cac.read(spec["fallback"]) if spec["fallback"] else None
        xw, xh, xcrc, cells = build_atlas_cells(xbox_atlas, src_atlas, fb_atlas)
        write_spg2(atlas_path, xw, xh, VK_FORMAT_BC3_UNORM_BLOCK, xcrc, cells)

        if XBOX_PROMPT in a_cac.names:
            prw, prh, pr_raw = parse_prompt_tex(a_cac.read(XBOX_PROMPT))
            prompt_pixels = build_prompt_a1r5g5b5(src_atlas, prw, prh)
            write_spg2(prompt_path, prw, prh, VK_FORMAT_A1R5G5B5_UNORM_PACK16,
                       zlib.crc32(pr_raw) & 0xFFFFFFFF, [(0, 0, 0, prw, prh, prompt_pixels)])
        else:
            outputs.remove(prompt_path)

        if include_controller:
            pw, ph, xpad_raw, _ = parse_tex(a_cac.read(XBOX_PAD))
            spw, sph, spad_raw, _ = parse_tex(a_cac.read(spec["pad"]))
            if (pw, ph) != (spw, sph):
                raise ValueError(f"Controller diagram size mismatch: {pw}x{ph} vs {spw}x{sph}")
            spad_lin = untile_bc3(spad_raw, spw, sph)
            write_spg2(pad_path, pw, ph, VK_FORMAT_BC3_UNORM_BLOCK,
                       zlib.crc32(xpad_raw) & 0xFFFFFFFF, [(0, 0, 0, pw, ph, spad_lin)])

    stamp_path.write_text(json.dumps(want, indent=2) + "\n")
    return outputs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game-dir", type=Path, required=True, help="Extracted Xbox 360 game directory")
    parser.add_argument("--out-dir", type=Path, required=True, help="Directory to cache .spg files")
    parser.add_argument("--style", choices=sorted(STYLES), default="ps4")
    parser.add_argument("--no-controller", action="store_true", help="Skip the controller layout diagram")
    args = parser.parse_args()
    paths = build(args.game_dir, args.out_dir, args.style, include_controller=not args.no_controller)
    for p in paths:
        print(p)


if __name__ == "__main__":
    main()
