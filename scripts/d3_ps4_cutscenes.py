#!/usr/bin/env python3
"""Build a VFS-overlay Xbox 360 enUS_Cutscene.cpk populated with 1080p PS4 .ogv cutscenes.

Reads the entry hashes and filenames from the player's Xbox 360 CPKs/enUS_Cutscene.cpk
(layout=0 uncompressed big-endian CPK v7), pulls the matching 1080p .ogv streams from
the player's base PS4 CPKs/enUS_*Cutscene.cpk archives, and writes an overlay
CPKs/enUS_Cutscene.cpk that ReXGlue mounts via --title.game_vfs_overlay without
modifying any original Xbox 360 files.
"""
import argparse
import json
from pathlib import Path
import struct

import d3_cpk

VERSION = 1
HEADER_SIZE = 65536


def _pack_bits(values: list[int], width: int) -> bytes:
    bits = 0
    nbits = 0
    out = bytearray()
    mask = (1 << width) - 1
    for v in values:
        bits = (bits << width) | (v & mask)
        nbits += width
        while nbits >= 8:
            nbits -= 8
            out.append((bits >> nbits) & 0xFF)
    if nbits:
        out.append((bits << (8 - nbits)) & 0xFF)
    return bytes(out)


def _read_x360_cutscene_manifest(x360_cpk: Path):
    """Parse an uncompressed (layout=0) big-endian Xbox 360 CPK v7 header.

    Returns (header_tuple, [(hash64, orig_size, loc_idx, name), ...], orig_locations).
    """
    with open(x360_cpk, "rb") as f:
        head = f.read(72)
        if len(head) < 72:
            raise ValueError(f"{x360_cpk}: truncated CPK header")
        vals = struct.unpack(">IIQ14I", head)
        (magic, version, _decomp, layout, files, locations, hdr_sec,
         size_bits, count_bits, index_bits, loc_bits, _cs2do_bits, _ds2cs_bits,
         _crc, read_sec, _sec_sz, _reserved) = vals
        if magic != d3_cpk.MAGIC or version != 7 or layout != 0:
            raise ValueError(f"{x360_cpk}: expected uncompressed layout=0 CPK v7 (got v{version} layout={layout})")
        first = hdr_sec * read_sec
        f.seek(0)
        hdr = f.read(first)

    entry_bits = 64 + size_bits + count_bits + index_bits
    raw_entries, pos = d3_cpk._unpack(hdr, 72, files, entry_bits)
    orig_locs, pos = d3_cpk._unpack(hdr, pos, locations, loc_bits)
    offsets = struct.unpack_from(f">{files}I", hdr, pos)
    pos += 4 * files

    entries = []
    for i, val in enumerate(raw_entries):
        loc_idx = val & ((1 << index_bits) - 1)
        val >>= index_bits + count_bits
        size = val & ((1 << size_bits) - 1)
        name_hash = val >> size_bits
        end = hdr.index(b"\0", pos + offsets[i])
        name = hdr[pos + offsets[i]:end].decode("latin-1")
        entries.append((name_hash, size, loc_idx, name))
    return vals, first, entries, orig_locs


def _resolve_ps4_cpk_dir(path: Path) -> Path:
    if (path / "CPKs").is_dir():
        return path / "CPKs"
    if (path / "CUSA00242-app" / "CPKs").is_dir():
        return path / "CUSA00242-app" / "CPKs"
    return path


def _stream_cpk_entry(arch: d3_cpk.Archive, name: str, out_file) -> int:
    """Stream one entry from a compressed PS4 CPK directly into out_file."""
    _, size, index = arch.entries[arch.names[name]]
    offset = arch.locations[index]
    sector = arch.ds2cs[offset // arch.sector_size]
    while sector > 0 and arch.cs2do[sector] > offset:
        sector -= 1
    written = 0
    while written < size:
        sec_start = arch.cs2do[sector]
        sec_data = arch._sector(sector)
        sector += 1
        if sector < len(arch.cs2do):
            sec_data = sec_data[:arch.cs2do[sector] - sec_start]
        cur_off = offset + written
        rel = cur_off - sec_start
        if rel < len(sec_data):
            take = min(size - written, len(sec_data) - rel)
            out_file.write(sec_data[rel:rel + take])
            written += take
    return written


def build_cutscene_cpk(x360_cpk: Path, ps4_dir: Path, out_cpk: Path, verbose: bool = True) -> int:
    """Build an uncompressed Xbox 360 enUS_Cutscene.cpk with 1080p PS4 .ogv payloads."""
    x360_cpk = Path(x360_cpk)
    ps4_cpk_dir = _resolve_ps4_cpk_dir(Path(ps4_dir))
    vals, first, entries, orig_locs = _read_x360_cutscene_manifest(x360_cpk)

    # Index PS4 cutscene CPKs matching the same locale prefix (e.g. "enUS_")
    prefix = x360_cpk.name.split("_", 1)[0] + "_"
    ps4_cpks = sorted(p for p in ps4_cpk_dir.glob(f"{prefix}*Cutscene.cpk"))
    if not ps4_cpks:
        raise FileNotFoundError(f"No PS4 {prefix}*Cutscene.cpk files found in {ps4_cpk_dir}")

    ps4_archives: list[d3_cpk.Archive] = []
    ps4_map: dict[str, tuple[d3_cpk.Archive, str, int]] = {}
    try:
        for p in ps4_cpks:
            arch = d3_cpk.Archive(p)
            ps4_archives.append(arch)
            for name, idx in arch.names.items():
                ps4_map.setdefault(name.lower(), (arch, name, arch.entries[idx][1]))

        # Compute new sizes and sequential offsets for every entry
        new_sizes: list[int] = []
        new_locs: list[int] = [0] * len(orig_locs)
        sources: list[tuple[str, object]] = []
        cursor = 0
        swapped = 0
        for i, (name_hash, orig_size, loc_idx, name) in enumerate(entries):
            hit = ps4_map.get(name.lower())
            if hit is not None:
                arch, pname, psize = hit
                new_sizes.append(psize)
                new_locs[loc_idx] = cursor
                cursor += psize
                sources.append(("ps4", (arch, pname, psize)))
                swapped += 1
            else:
                new_sizes.append(orig_size)
                new_locs[loc_idx] = cursor
                cursor += orig_size
                sources.append(("x360", (first + orig_locs[loc_idx], orig_size)))

        decomp_size = cursor
        max_size = max(new_sizes) if new_sizes else 1
        max_loc = max(new_locs) if new_locs else 1
        size_bits = max(vals[7], max_size.bit_length())
        count_bits = vals[8]
        index_bits = vals[9]
        loc_bits = max(vals[10], max_loc.bit_length())
        entry_bits = 64 + size_bits + count_bits + index_bits

        entry_vals = []
        for (name_hash, _, loc_idx, _), sz in zip(entries, new_sizes):
            v = (name_hash << (size_bits + count_bits + index_bits))
            v |= (sz << (count_bits + index_bits))
            v |= (1 << index_bits)
            v |= loc_idx
            entry_vals.append(v)

        names_blob = bytearray()
        name_offs = []
        for _, _, _, name in entries:
            name_offs.append(len(names_blob))
            names_blob += name.encode("latin-1") + b"\0"

        body = bytearray()
        body += _pack_bits(entry_vals, entry_bits)
        body += _pack_bits(new_locs, loc_bits)
        body += struct.pack(f">{len(entries)}I", *name_offs)
        body += names_blob

        read_sec = vals[14] or HEADER_SIZE
        hdr_sec = (72 + len(body) + read_sec - 1) // read_sec
        out_first = hdr_sec * read_sec

        header = struct.pack(
            ">IIQ14I",
            d3_cpk.MAGIC, 7, decomp_size, 0,
            len(entries), len(new_locs), hdr_sec,
            size_bits, count_bits, index_bits, loc_bits,
            vals[11], vals[12], 0, read_sec, vals[15], 0,
        )
        full_hdr = (header + body).ljust(out_first, b"\0")

        out_cpk.parent.mkdir(parents=True, exist_ok=True)
        tmp = out_cpk.with_suffix(out_cpk.suffix + ".tmp")
        with open(tmp, "wb") as out_f, open(x360_cpk, "rb") as x_f:
            out_f.write(full_hdr)
            for idx, (kind, info) in enumerate(sources, 1):
                if kind == "ps4":
                    arch, pname, psize = info
                    if verbose:
                        short = pname.split("\\")[-1]
                        print(f"[{idx}/{len(sources)}] {short} ({psize / 1e6:.1f} MB)", flush=True)
                    got = _stream_cpk_entry(arch, pname, out_f)
                    if got != psize:
                        raise IOError(f"Short read for {pname}: {got} != {psize}")
                else:
                    src_off, src_sz = info
                    x_f.seek(src_off)
                    rem = src_sz
                    while rem > 0:
                        chunk = x_f.read(min(rem, 1 << 20))
                        if not chunk:
                            raise IOError(f"Unexpected EOF in {x360_cpk}")
                        out_f.write(chunk)
                        rem -= len(chunk)
        tmp.replace(out_cpk)
        if verbose:
            print(f"Wrote {out_cpk} ({swapped}/{len(entries)} PS4 1080p cutscenes, "
                  f"{out_cpk.stat().st_size / (1024**3):.2f} GiB)", flush=True)
        return swapped
    finally:
        for arch in ps4_archives:
            arch.close()


def ensure_overlay(x360_cpk_dir: Path, ps4_dir: Path, overlay_dir: Path, verbose: bool = True) -> Path:
    """Ensure <overlay_dir>/CPKs/enUS_Cutscene.cpk is built and up to date."""
    x360_cpk = Path(x360_cpk_dir) / "enUS_Cutscene.cpk"
    ps4_cpk_dir = _resolve_ps4_cpk_dir(Path(ps4_dir))
    out_cpk = Path(overlay_dir) / "CPKs" / x360_cpk.name
    stamp_path = Path(overlay_dir) / ".ps4_cutscenes.json"
    want = {
        "version": VERSION,
        "x360_cpk": [str(x360_cpk.resolve()), x360_cpk.stat().st_size],
        "ps4_cpks": sorted([p.name, p.stat().st_size] for p in ps4_cpk_dir.glob("enUS_*Cutscene.cpk")),
    }
    if out_cpk.is_file() and stamp_path.is_file():
        try:
            if json.loads(stamp_path.read_text(encoding="utf-8")) == want:
                return Path(overlay_dir)
        except (OSError, ValueError):
            pass
    build_cutscene_cpk(x360_cpk, ps4_cpk_dir, out_cpk, verbose=verbose)
    stamp_path.write_text(json.dumps(want, indent=2), encoding="utf-8")
    return Path(overlay_dir)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Build PS4 1080p cutscene CPK overlay")
    parser.add_argument("--x360-cpk", required=True, type=Path, help="Xbox 360 CPKs/enUS_Cutscene.cpk")
    parser.add_argument("--ps4-dir", required=True, type=Path, help="PS4 game or CPKs directory")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--out", type=Path, help="Output overlay CPK path")
    group.add_argument("--overlay-dir", type=Path, help="Cache overlay dir (prints overlay path)")
    parser.add_argument("-q", "--quiet", action="store_true")
    args = parser.parse_args(argv)
    if args.overlay_dir:
        overlay = ensure_overlay(args.x360_cpk.parent, args.ps4_dir, args.overlay_dir, verbose=not args.quiet)
        print(str(overlay))
    else:
        build_cutscene_cpk(args.x360_cpk, args.ps4_dir, args.out, verbose=not args.quiet)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
