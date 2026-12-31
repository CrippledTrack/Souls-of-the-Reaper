import pathlib
import struct
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import d3_cpk
import d3_ps4_cutscenes
from test_ps4_textures import _make_synthetic_ps4_cpk


def _make_x360_cutscene_cpk(path: pathlib.Path, files: list[tuple[int, str, bytes]]):
    """Create a minimal big-endian layout=0 uncompressed Xbox 360 CPK v7."""
    size_bits, count_bits, index_bits, loc_bits = 28, 1, 6, 32
    entry_bits = 64 + size_bits + count_bits + index_bits
    entry_vals = []
    locs = []
    names_blob = bytearray()
    name_offs = []
    cursor = 0
    for i, (h64, name, data) in enumerate(files):
        v = (h64 << (size_bits + count_bits + index_bits)) | (len(data) << (count_bits + index_bits)) | (1 << index_bits) | i
        entry_vals.append(v)
        locs.append(cursor)
        cursor += len(data)
        name_offs.append(len(names_blob))
        names_blob += name.encode("latin-1") + b"\0"

    body = bytearray()
    body += d3_ps4_cutscenes._pack_bits(entry_vals, entry_bits)
    body += d3_ps4_cutscenes._pack_bits(locs, loc_bits)
    body += struct.pack(f">{len(files)}I", *name_offs)
    body += names_blob

    read_sec = 65536
    head = struct.pack(
        ">IIQ14I",
        d3_cpk.MAGIC, 7, cursor, 0,
        len(files), len(locs), 1,
        size_bits, count_bits, index_bits, loc_bits,
        32, 0, 0, read_sec, 16384, 0,
    )
    full_hdr = (head + body).ljust(read_sec, b"\0")
    path.write_bytes(full_hdr + b"".join(d for _, _, d in files))


class Ps4CutscenesTest(unittest.TestCase):
    def test_build_cutscene_cpk_swaps_matching_ogvs_and_preserves_hashes(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = pathlib.Path(tmp)
            x360_cpk = tmp_path / "enUS_Cutscene.cpk"
            ps4_cpks = tmp_path / "ps4" / "CPKs"
            ps4_cpks.mkdir(parents=True)

            name_a = "Data_D3\\Locale\\enUS\\Cutscenes\\Intro.ogv"
            name_b = "Data_D3\\Locale\\enUS\\Cutscenes\\Only360.ogv"
            hash_a = 0x1122334455667788
            hash_b = 0x99AABBCCDDEEFF01
            x360_a = b"OggS_X360_720P_INTRO" * 10
            x360_b = b"OggS_X360_ONLY_FILE_" * 5
            ps4_a = b"OggS_PS4_1080P_INTRO_HIGHER_BITRATE!" * 20

            _make_x360_cutscene_cpk(x360_cpk, [(hash_a, name_a, x360_a), (hash_b, name_b, x360_b)])
            _make_synthetic_ps4_cpk(ps4_cpks / "enUS_CommonCutscene.cpk", [(name_a, ps4_a)])

            out_cpk = tmp_path / "overlay" / "CPKs" / "enUS_Cutscene.cpk"
            swapped = d3_ps4_cutscenes.build_cutscene_cpk(x360_cpk, ps4_cpks, out_cpk, verbose=False)
            self.assertEqual(swapped, 1)

            vals, first, entries, locs = d3_ps4_cutscenes._read_x360_cutscene_manifest(out_cpk)
            self.assertEqual(len(entries), 2)
            self.assertEqual(entries[0], (hash_a, len(ps4_a), 0, name_a))
            self.assertEqual(entries[1], (hash_b, len(x360_b), 1, name_b))
            self.assertEqual(locs, [0, len(ps4_a)])
            self.assertEqual(vals[2], len(ps4_a) + len(x360_b))

            raw = out_cpk.read_bytes()
            self.assertEqual(raw[first + locs[0]:first + locs[0] + len(ps4_a)], ps4_a)
            self.assertEqual(raw[first + locs[1]:first + locs[1] + len(x360_b)], x360_b)

    def test_ensure_overlay_reuses_cached_cpk(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = pathlib.Path(tmp)
            x360_dir = tmp_path / "x360" / "CPKs"
            x360_dir.mkdir(parents=True)
            ps4_dir = tmp_path / "ps4" / "CPKs"
            ps4_dir.mkdir(parents=True)
            overlay_dir = tmp_path / "overlay"

            name_a = "Data_D3\\Locale\\enUS\\Cutscenes\\Intro.ogv"
            _make_x360_cutscene_cpk(x360_dir / "enUS_Cutscene.cpk", [(0x1234, name_a, b"X360" * 10)])
            _make_synthetic_ps4_cpk(ps4_dir / "enUS_CommonCutscene.cpk", [(name_a, b"PS4_" * 20)])

            d3_ps4_cutscenes.ensure_overlay(x360_dir, ps4_dir, overlay_dir, verbose=False)
            out_cpk = overlay_dir / "CPKs" / "enUS_Cutscene.cpk"
            mtime_first = out_cpk.stat().st_mtime_ns

            # Second call must hit the cache and not rewrite out_cpk.
            orig_build = d3_ps4_cutscenes.build_cutscene_cpk
            try:
                def fail_build(*_a, **_kw):
                    raise AssertionError("build_cutscene_cpk should not be called on cache hit")
                d3_ps4_cutscenes.build_cutscene_cpk = fail_build
                d3_ps4_cutscenes.ensure_overlay(x360_dir, ps4_dir, overlay_dir, verbose=False)
            finally:
                d3_ps4_cutscenes.build_cutscene_cpk = orig_build
            self.assertEqual(out_cpk.stat().st_mtime_ns, mtime_first)


if __name__ == "__main__":
    unittest.main()
