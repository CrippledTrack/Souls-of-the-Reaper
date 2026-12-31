"""Unit tests for scripts/d3_glyphs.py and port/src/experiments/glyph_atlas.h."""
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import d3_glyphs


def _make_fake_tex(width, height, frames, linear_blocks):
    """Build a minimal big-endian BC3 .tex blob with frame table and Xenos-tiled payload."""
    bw, bh = width // 4, height // 4
    raw = bytearray(bw * bh * 16)
    for by in range(bh):
        for bx in range(bw):
            src = (by * bw + bx) * 16
            blk = linear_blocks[src:src + 16]
            dst = d3_glyphs.tiled_offset_2d(bx, by, bw, 4)
            # Undo 8in16 swap to match Xbox 360 big-endian storage.
            raw[dst:dst + 16:2] = blk[1:16:2]
            raw[dst + 1:dst + 16:2] = blk[0:16:2]
    frame_off = 0x280
    hdr = bytearray(frame_off + 16 + len(frames) * 20)
    struct.pack_into(">5I", hdr, 0x20, 0x0C, width, height, 1, 1)
    struct.pack_into(">3I", hdr, 0x220, len(frames), frame_off, len(frames) * 20)
    for idx, (handle, (x0, y0, x1, y1)) in enumerate(frames.items()):
        struct.pack_into(">I4f", hdr, frame_off + 16 + idx * 20,
                         handle, x0 / width, y0 / height, x1 / width, y1 / height)
    return bytes(hdr) + bytes(raw)


class D3GlyphsTests(unittest.TestCase):
    def test_untile_round_trip_and_handle_matching(self):
        # 128x128 (32x32 blocks = 1 macro tile)
        w, h = 128, 128
        xbox_lin = bytearray(w * h)
        src_lin = bytearray(w * h)
        fb_lin = bytearray(w * h)
        # Distinct BC3 block patterns for two 64x64 sprites at (2..66, 2..66) and (70..134? use 32x32 at (2..34, 2..34) & (38..70, 2..34))
        for by in range(9):
            for bx in range(9):
                xbox_lin[(by * 32 + bx) * 16:(by * 32 + bx) * 16 + 16] = bytes([0x11] * 16)
                src_lin[(by * 32 + bx) * 16:(by * 32 + bx) * 16 + 16] = bytes([0x22] * 16)
                fb_lin[((by + 9) * 32 + bx) * 16:((by + 9) * 32 + bx) * 16 + 16] = bytes([0x33] * 16)

        xbox_tex = _make_fake_tex(w, h, {
            0xAAA: (2, 2, 34, 34),
            0xBBB: (38, 2, 70, 34),
        }, xbox_lin)
        # Source has 0xAAA at a different position, and omits 0xBBB (falls back to fb_tex)
        src_tex = _make_fake_tex(w, h, {
            0xAAA: (2, 2, 34, 34),
        }, src_lin)
        fb_tex = _make_fake_tex(w, h, {
            0xBBB: (2, 38, 34, 70),
        }, fb_lin)

        rw, rh, crc, cells = d3_glyphs.build_atlas_cells(xbox_tex, src_tex, fb_tex)
        self.assertEqual((rw, rh), (w, h))
        self.assertEqual(crc, zlib.crc32(xbox_tex[-w * h:]) & 0xFFFFFFFF)
        self.assertEqual(len(cells), 2)
        by_pos = {(x, y): (cw, ch, blocks) for _mip, x, y, cw, ch, blocks in cells}
        self.assertEqual(by_pos[(0, 0)][:2], (36, 36))
        self.assertEqual(by_pos[(0, 0)][2][:16], bytes([0x22] * 16))
        self.assertEqual(by_pos[(36, 0)][:2], (36, 36))
        self.assertEqual(by_pos[(36, 0)][2][:16], bytes([0x33] * 16))

        # Verify SPG2 binary format and C++ glyph_atlas.h PatchLinear round-trip when clang++ is present.
        with tempfile.TemporaryDirectory() as tmp:
            spg = Path(tmp) / "test.spg"
            d3_glyphs.write_spg2(spg, rw, rh, d3_glyphs.VK_FORMAT_BC3_UNORM_BLOCK, crc, cells)
            blob = spg.read_bytes()
            magic, sw, sh, fmt, scrc, count = struct.unpack_from("<4sIIIQI", blob, 0)
            self.assertEqual((magic, sw, sh, fmt, scrc, count),
                             (b"SPG2", w, h, 137, crc, 2))
            if shutil.which("clang++"):
                harness = Path(tmp) / "check.cpp"
                exe = Path(tmp) / "check"
                guest_file = Path(tmp) / "guest.bin"
                guest_file.write_bytes(xbox_tex[-w * h:])
                harness.write_text(
                    '#include "glyph_atlas.h"\n'
                    '#include <cassert>\n'
                    '#include <fstream>\n'
                    'int main(int argc, char** argv) {\n'
                    '  std::ifstream in(argv[1], std::ios::binary);\n'
                    '  std::vector<uint8_t> guest((std::istreambuf_iterator<char>(in)), {});\n'
                    '  std::vector<uint8_t> linear(128 * 128, 0x11);\n'
                    '  std::vector<uint32_t> offs{0};\n'
                    '  bool ok = d3::glyphs::PatchLinear(128, 128, 137, guest.data(), guest.size(), offs, linear, 1);\n'
                    '  assert(ok);\n'
                    '  assert(linear[0] == 0x22);\n'
                    '  assert(linear[9 * 16] == 0x33);\n'
                    '  assert(linear[(31 * 32) * 16] == 0x11);\n'
                    '  return 0;\n'
                    '}\n'
                )
                subprocess.run(
                    ["clang++", "-std=c++23", f"-I{ROOT / 'port/src/experiments'}", str(harness), "-o", str(exe)],
                    check=True,
                )
                subprocess.run([str(exe), str(guest_file)], check=True,
                               env={"SOTR_GLYPH_ATLAS": str(spg)})


if __name__ == "__main__":
    unittest.main()
