import pathlib
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import d3_ps4_textures


def _pack_bits(values, width):
    bits = 0
    nbits = 0
    out = bytearray()
    for v in values:
        bits = (bits << width) | (v & ((1 << width) - 1))
        nbits += width
        while nbits >= 8:
            nbits -= 8
            out.append((bits >> nbits) & 0xFF)
    if nbits:
        out.append((bits << (8 - nbits)) & 0xFF)
    return bytes(out)


def _encrypt_chunk(data: bytes) -> bytes:
    """Inverse of d3_cpk._decrypt (ciphertext-fed XOR stream)."""
    key = 0x873AE8E53C11D761
    out = bytearray(len(data))
    for i, plain in enumerate(data):
        cipher = plain ^ (key & 0xFF)
        out[i] = cipher
        key = (key >> 8) | (cipher << 56)
    return bytes(out)


def _make_synthetic_ps4_cpk(path: pathlib.Path, files: list[tuple[str, bytes]], encrypt: bool = False):
    """Create a minimal valid little-endian Diablo III CPK v7 archive."""
    sector_size = 4096
    payload = b"".join(data for _, data in files)
    comp = zlib.compress(payload, 6)
    stored_flag = 0x8000 if encrypt else 0
    if encrypt:
        comp = _encrypt_chunk(comp)
    assert len(comp) + 6 <= sector_size
    sector_blob = struct.pack("<3H", len(payload) & 0xFFFF, len(payload) >> 16, len(comp) | stored_flag) + comp
    sector_blob = sector_blob.ljust(sector_size, b"\0")

    size_bits, count_bits, index_bits = 24, 8, 8
    location_bits, cs2do_bits, ds2cs_bits = 24, 16, 8
    entry_bits = 64 + size_bits + count_bits + index_bits

    entries_vals = []
    locations = []
    off = 0
    for i, (_, data) in enumerate(files):
        val = (0 << (size_bits + count_bits + index_bits)) | (len(data) << (count_bits + index_bits)) | (1 << index_bits) | i
        entries_vals.append(val)
        locations.append(off)
        off += len(data)

    body = bytearray()
    body += _pack_bits(entries_vals, entry_bits)
    body += _pack_bits(locations, location_bits)
    body += _pack_bits([0], cs2do_bits)
    ds_count = max(1, (len(payload) + sector_size - 1) // sector_size)
    body += _pack_bits([0] * ds_count, ds2cs_bits)
    names_blob = bytearray()
    name_offs = []
    for name, _ in files:
        name_offs.append(len(names_blob))
        names_blob += name.encode("latin-1") + b"\0"
    body += struct.pack(f"<{len(files)}I", *name_offs) + names_blob

    first = ((72 + len(body) + 255) & ~255)
    head = struct.pack(
        "<IIQ14I",
        0xA1B2C3D4, 7, len(payload), 10,
        len(files), len(locations), first,
        size_bits, count_bits, index_bits, location_bits, cs2do_bits, ds2cs_bits,
        0, 2048, sector_size, 0,
    )
    hdr = (head + body).ljust(first, b"\0")
    path.write_bytes(hdr + sector_blob)


class Ps4TexturesTest(unittest.TestCase):
    def test_ps4_mip_size_math(self):
        # 256x256 BC3, 7 levels (0..6): 65536 + 16384 + 4096 + 1024 + 1024 + 1024 + 1024 = 90112
        self.assertEqual(d3_ps4_textures._ps4_mip_chain_bytes(256, 256, 16, 7), 90112)
        self.assertEqual(d3_ps4_textures._ps4_usable_mips(256, 256, 16, 7, 90112), 7)
        # 128x2048 BC1, 6 levels (0..5): 131072 + 32768 + 8192 + 4096 + 2048 + 1024 = 179200
        self.assertEqual(d3_ps4_textures._ps4_mip_chain_bytes(128, 2048, 8, 6), 179200)
        self.assertEqual(d3_ps4_textures._ps4_usable_mips(128, 2048, 8, 6, 179200), 6)

    def test_cpp_cpk_reader_and_detiler(self):
        compiler = shutil.which("clang++") or shutil.which("g++")
        if not compiler:
            self.skipTest("No C++ compiler available")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = pathlib.Path(tmp)
            # Build a 64x64 BC1 (16x16 blocks, 8 B/block) PS4 texture with 2 mips (64x64 + 32x32).
            # Fill each block (bx, by) with a unique pattern and tile into 8x8 Morton order.
            def morton(lx, ly):
                return (lx & 1) | ((ly & 1) << 1) | ((lx & 2) << 1) | ((ly & 2) << 2) | ((lx & 4) << 2) | ((ly & 4) << 3)

            def tile_mip(bw, bh, seed, bpb=8):
                pbw, pbh = (bw + 7) & ~7, (bh + 7) & ~7
                tw = pbw // 8
                tiled = bytearray(pbw * pbh * bpb)
                linear = bytearray(bw * bh * bpb)
                for by in range(bh):
                    for bx in range(bw):
                        blk = struct.pack("<4H", seed, bx, by, (bx * 31 + by * 17) & 0xFFFF)
                        if bpb == 16:
                            blk = b"\xFF" * 8 + blk
                        linear[(by * bw + bx) * bpb:(by * bw + bx + 1) * bpb] = blk
                        idx = ((by // 8) * tw + (bx // 8)) * 64 + morton(bx & 7, by & 7)
                        tiled[idx * bpb:(idx + 1) * bpb] = blk
                return bytes(tiled), bytes(linear)

            t0, l0 = tile_mip(16, 16, 1, bpb=8)
            t1, l1 = tile_mip(8, 8, 2, bpb=8)
            tex_file = bytes(0x60) + t0 + t1

            # Second texture: BC1 (8 B/blk) X360 -> BC3 (16 B/blk, override=3) PS4
            t2, l2 = tile_mip(8, 8, 3, bpb=16)
            tex_file_bc3 = bytes(0x60) + t2

            cpk_dir = tmp_path / "CPKs"
            cpk_dir.mkdir()
            _make_synthetic_ps4_cpk(
                cpk_dir / "Act1.cpk",
                [("Textures\\test.tex", tex_file), ("Textures\\test_bc3.tex", tex_file_bc3)],
                encrypt=True,
            )

            # Build S4TX v1 index with both entries sorted by crc32.
            guest1 = b"\xAB\xCD\xEF\x01" * 1024
            crc1 = zlib.crc32(guest1) & 0xFFFFFFFF
            guest2 = b"\x12\x34\x56\x78" * 1024
            crc2 = zlib.crc32(guest2) & 0xFFFFFFFF
            recs = sorted([
                (crc1, 32, 32, 64, 64, 8, 2, 0, 0, 0x60),
                (crc2, 16, 16, 32, 32, 8, (1 | (3 << 4)), 0, 1, 0x60),
            ], key=lambda r: r[0])

            idx_path = tmp_path / "ps4_textures.idx"
            idx_buf = bytearray()
            idx_buf += struct.pack("<4s3I", b"S4TX", 1, 1, len(recs))
            idx_buf += struct.pack("<H", len("Act1.cpk")) + b"Act1.cpk"
            for r in recs:
                idx_buf += struct.pack("<I4H2BH2I", *r)
            idx_path.write_bytes(idx_buf)
            (tmp_path / "expected1.bin").write_bytes(l0 + l1)
            (tmp_path / "guest1.bin").write_bytes(guest1)
            (tmp_path / "expected2.bin").write_bytes(l2)
            (tmp_path / "guest2.bin").write_bytes(guest2)

            harness = tmp_path / "test_ps4.cpp"
            harness.write_text(
                f'''#include "{(ROOT / "port/src/experiments/ps4_textures.h").as_posix()}"
#include <cassert>
#include <fstream>
#include <vector>

static std::vector<uint8_t> ReadAll(const char *p) {{
  std::ifstream f(p, std::ios::binary);
  return std::vector<uint8_t>((std::istreambuf_iterator<char>(f)), std::istreambuf_iterator<char>());
}}

int main() {{
  auto &store = d3::ps4tex::detail::Store::Instance();
  assert(store.Load("{(idx_path).as_posix()}", "{(cpk_dir).as_posix()}"));
  assert(store.EntryCount() == 2);
  auto guest1 = ReadAll("{(tmp_path / "guest1.bin").as_posix()}");
  auto expect1 = ReadAll("{(tmp_path / "expected1.bin").as_posix()}");
  uint32_t out_w = 0, out_h = 0, out_levels = 0;
  uint8_t bc_override = 99;
  std::vector<uint32_t> offsets;
  std::vector<uint8_t> data;
  assert(store.Swap(32, 32, 8, guest1.data(), guest1.size(), out_w, out_h, out_levels, bc_override, offsets, data));
  assert(out_w == 64 && out_h == 64 && out_levels == 2 && bc_override == 0);
  assert(offsets.size() == 2 && offsets[0] == 0 && offsets[1] == 16 * 16 * 8);
  assert(data == expect1);
  // Format upgrade: BC1 -> BC3 (override=3)
  auto guest2 = ReadAll("{(tmp_path / "guest2.bin").as_posix()}");
  auto expect2 = ReadAll("{(tmp_path / "expected2.bin").as_posix()}");
  assert(store.Swap(16, 16, 8, guest2.data(), guest2.size(), out_w, out_h, out_levels, bc_override, offsets, data));
  assert(out_w == 32 && out_h == 32 && out_levels == 1 && bc_override == 3);
  assert(data == expect2);
  // Miss on wrong dimensions
  assert(!store.Swap(64, 64, 8, guest1.data(), guest1.size(), out_w, out_h, out_levels, bc_override, offsets, data));
  return 0;
}}
''',
                encoding="utf-8",
            )
            exe = tmp_path / "test_ps4"
            subprocess.run([compiler, "-std=c++23", "-Wall", "-Wextra", "-O2", str(harness), "-o", str(exe)], check=True)
            subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    unittest.main()
