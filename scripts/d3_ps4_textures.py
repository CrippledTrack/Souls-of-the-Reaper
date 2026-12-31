#!/usr/bin/env python3
"""Build a compact binary index mapping Xbox 360 textures to higher-res PS4 CPK entries.

Scans the player's Xbox 360 CPKs and base PS4 CPKs (e.g. CUSA00242-app/CPKs),
matches .tex files by name, and records every 2D BC-compressed texture where the
PS4 version has strictly higher resolution (same format). Nothing of the game
ships with the port; Shadow streams the PS4 .tex directly out of the PS4 CPK
at runtime.

Binary index format (little-endian, "S4TX" v1):
  Header:
    4s  "S4TX"
    u32 version (1)
    u32 cpk_count
    u32 entry_count
  CPK table (cpk_count items):
    u16 name_len, char[name_len]  (filename inside the PS4 CPKs directory)
  Entry table (entry_count items, 24 bytes each, sorted by x360_crc32):
    u32 x360_crc32       (CRC32 of Xbox 360 mip0 tiled guest bytes)
    u16 x360_w
    u16 x360_h
    u16 ps4_w
    u16 ps4_h
    u8  bpb              (8 for BC1 0x09/0x0a, 16 for BC2/BC3 0x0b/0x0c)
    u8  ps4_mips         (total mip levels to upload, 1..15)
    u16 cpk_index        (index into CPK table)
    u32 ps4_entry_index  (entry index inside that PS4 CPK)
    u32 ps4_mip0_offset  (byte offset of mip0 inside the PS4 .tex file)
"""
import argparse
import json
from pathlib import Path
import re
import struct
import sys
import zlib

import d3_cpk

MAGIC = b"S4TX"
VERSION = 1

# D3 .tex format -> (bytes per 4x4 block, bc_override code: 1=BC1, 2=BC2, 3=BC3)
BC_FORMAT_INFO = {
    0x09: (8, 1),   # DXT1 (BC1)
    0x0A: (8, 1),   # DXT1a (BC1)
    0x0B: (16, 2),  # DXT3 (BC2)
    0x0C: (16, 3),  # DXT5 (BC3)
}
BC_FORMAT_BPB = {fmt: info[0] for fmt, info in BC_FORMAT_INFO.items()}

# Strip console/low-detail suffixes for non-scene-mask textures (skip _Lastgen/_scn_autoLM
# lightmaps and terrain masks whose UV atlases differ between 360 and PS4).
_LOW_VARIANT_RE = re.compile(r"(_low|_con)(?=[._\\]|$)", re.IGNORECASE)
_SKIP_LOW_SUBSTRINGS = ("autolm", "cluttermask", "pmamask", "worldmask")


def _cpk_list(cpk_dir: Path, include_localized: bool = False):
    """Return non-cutscene CPKs in deterministic order (Cache* after base)."""
    files = []
    for p in sorted(cpk_dir.glob("*.cpk")):
        name = p.name
        if "Cutscene" in name or name.startswith("esMX_"):
            continue
        if not include_localized and "_" in name and not name.startswith("enUS_"):
            continue
        files.append(p)
    return files


def _x360_mip0_guest_bytes(w: int, h: int, bpb: int) -> int:
    bw = (w + 3) // 4
    bh = (h + 3) // 4
    aligned = ((bw + 31) & ~31) * ((bh + 31) & ~31) * bpb
    return (aligned + 4095) & ~4095


def _ps4_mip_chain_bytes(w: int, h: int, bpb: int, mips: int) -> int:
    total = 0
    for level in range(mips):
        lw = max(1, w >> level)
        lh = max(1, h >> level)
        bw = (lw + 3) // 4
        bh = (lh + 3) // 4
        pbw = (bw + 7) & ~7
        pbh = (bh + 7) & ~7
        total += pbw * pbh * bpb
    return total


def _ps4_usable_mips(w: int, h: int, bpb: int, max_mips: int, avail_bytes: int) -> int:
    """Count how many mip levels fit in avail_bytes (starting from mip 0)."""
    used = 0
    count = 0
    for level in range(min(max_mips, 15)):
        lw = max(1, w >> level)
        lh = max(1, h >> level)
        bw = (lw + 3) // 4
        bh = (lh + 3) // 4
        pbw = (bw + 7) & ~7
        pbh = (bh + 7) & ~7
        need = pbw * pbh * bpb
        if used + need > avail_bytes:
            break
        used += need
        count += 1
        if lw == 1 and lh == 1:
            break
    return count


def _resolve_ps4_cpk_dir(path: Path) -> Path:
    if (path / "CPKs").is_dir():
        return path / "CPKs"
    if (path / "CUSA00242-app" / "CPKs").is_dir():
        return path / "CUSA00242-app" / "CPKs"
    return path


def _cache_stamp(x360_cpk_dir: Path, ps4_cpk_dir: Path) -> dict:
    def sig(d: Path):
        return sorted([p.name, p.stat().st_size] for p in _cpk_list(d))
    return {
        "version": VERSION,
        "x360_dir": str(x360_cpk_dir.resolve()),
        "ps4_dir": str(ps4_cpk_dir.resolve()),
        "x360": sig(x360_cpk_dir),
        "ps4": sig(ps4_cpk_dir),
    }


def build_index(x360_cpk_dir: Path, ps4_cpk_dir: Path, out_path: Path, verbose: bool = False) -> int:
    """Build the S4TX index file and return the number of indexed textures."""
    x360_cpk_dir = Path(x360_cpk_dir)
    ps4_cpk_dir = _resolve_ps4_cpk_dir(Path(ps4_cpk_dir))

    # 1. Inventory PS4 .tex entries across all base PS4 CPKs.
    ps4_cpk_paths = _cpk_list(ps4_cpk_dir)
    if not ps4_cpk_paths:
        raise FileNotFoundError(f"No PS4 .cpk files found in {ps4_cpk_dir}")

    ps4_tex: dict[str, tuple[int, int, str]] = {}  # lower_name -> (cpk_idx, entry_idx, exact_name)
    ps4_cpk_names = [p.name for p in ps4_cpk_paths]
    ps4_archives: list[d3_cpk.Archive] = []
    try:
        for cpk_idx, p in enumerate(ps4_cpk_paths):
            arch = d3_cpk.Archive(p)
            ps4_archives.append(arch)
            for name, entry_idx in arch.names.items():
                if name.lower().endswith(".tex"):
                    ps4_tex.setdefault(name.lower(), (cpk_idx, entry_idx, name))

        # 2. Scan Xbox 360 CPKs and match against PS4.
        x360_cpk_paths = _cpk_list(x360_cpk_dir)
        if not x360_cpk_paths:
            raise FileNotFoundError(f"No Xbox 360 .cpk files found in {x360_cpk_dir}")

        seen_names: set[str] = set()
        entries: list[tuple[int, int, int, int, int, int, int, int, int, int]] = []
        seen_keys: set[tuple[int, int, int, int]] = set()

        for xp in x360_cpk_paths:
            with d3_cpk.Archive(xp) as xa:
                # Filter matching .tex names in this CPK (exact match + _Low/_con -> full-res)
                matched = []
                for xname in xa.names:
                    key = xname.lower()
                    if not key.endswith(".tex") or key in seen_names:
                        continue
                    candidates = []
                    if not any(s in key for s in _SKIP_LOW_SUBSTRINGS):
                        full_key = _LOW_VARIANT_RE.sub("", key)
                        if full_key != key and full_key in ps4_tex:
                            candidates.append(ps4_tex[full_key])
                    if key in ps4_tex:
                        candidates.append(ps4_tex[key])
                    if candidates:
                        seen_names.add(key)
                        matched.append((xname, candidates))
                if not matched:
                    continue
                matched.sort(key=lambda item: xa.locations[xa.entries[xa.names[item[0]]][2]])
                if verbose:
                    print(f"Scanning {xp.name}: {len(matched)} matching .tex files...", flush=True)
                for xname, candidates in matched:
                    # Peek headers first (0x224 bytes to include SNO frame_count at 0x220).
                    xhdr = xa.read(xname, max_bytes=0x224)
                    if len(xhdr) < 0x50:
                        continue
                    xfmt, xw, xh, xdepth, _ = struct.unpack_from(">5I", xhdr, 0x20)
                    if xdepth != 1 or xfmt not in BC_FORMAT_INFO:
                        continue
                    # Skip packed-mip-tail base levels (min dim <= 16) where X360 mip0 has tail offset
                    if xw <= 16 or xh <= 16 or xw > 8192 or xh > 8192:
                        continue
                    xframes = struct.unpack_from(">I", xhdr, 0x220)[0] if len(xhdr) >= 0x224 else 0
                    xbpb = BC_FORMAT_INFO[xfmt][0]

                    best = None
                    for p_cpk_idx, p_entry_idx, pname in candidates:
                        parch = ps4_archives[p_cpk_idx]
                        ps4_total_len = parch.entries[p_entry_idx][1]
                        phdr = parch.read(pname, max_bytes=0x224)
                        if len(phdr) < 0x50:
                            continue
                        pfmt, pw, ph, pdepth, _ = struct.unpack_from("<5I", phdr, 0x20)
                        if pfmt not in BC_FORMAT_INFO or pdepth != 1:
                            continue
                        if pw <= xw and ph <= xh:
                            continue
                        if pw > 8192 or ph > 8192:
                            continue
                        # Skip repacked sprite atlases whose aspect ratio or frame count changed
                        # (e.g. 2DUIConsoleTextFX2.tex: 1024x512 4 frames -> 2048x2048 14 frames).
                        if pw * xh != ph * xw:
                            continue
                        pframes = struct.unpack_from("<I", phdr, 0x220)[0] if len(phdr) >= 0x224 else 0
                        if xframes != pframes:
                            continue
                        pbpb, pbc_code = BC_FORMAT_INFO[pfmt]
                        pmips_hdr = struct.unpack_from("<I", phdr, 0x3C)[0]
                        poff, psz = struct.unpack_from("<2I", phdr, 0x40)
                        poff += 0x10
                        if poff >= ps4_total_len:
                            continue
                        avail = min(psz, ps4_total_len - poff) if psz > 0 else (ps4_total_len - poff)
                        usable_mips = _ps4_usable_mips(pw, ph, pbpb, pmips_hdr + 1, avail)
                        if usable_mips < 1:
                            continue
                        bc_override = 0 if pfmt == xfmt else pbc_code
                        cand = (pw * ph, pw, ph, usable_mips, bc_override, p_cpk_idx, p_entry_idx, poff)
                        if best is None or cand[0] > best[0]:
                            best = cand

                    if best is None:
                        continue
                    _, pw, ph, usable_mips, bc_override, p_cpk_idx, p_entry_idx, poff = best

                    xoff, _ = struct.unpack_from(">2I", xhdr, 0x40)
                    xoff += 0x10
                    guest_bytes = _x360_mip0_guest_bytes(xw, xh, xbpb)
                    xd = xa.read(xname, max_bytes=xoff + guest_bytes)
                    if len(xd) < xoff + guest_bytes:
                        continue

                    crc = zlib.crc32(xd[xoff:xoff + guest_bytes]) & 0xFFFFFFFF
                    dedup_key = (crc, xw, xh, xbpb)
                    if dedup_key in seen_keys:
                        continue
                    seen_keys.add(dedup_key)
                    mips_and_fmt = (usable_mips & 0x0F) | ((bc_override & 0x0F) << 4)
                    entries.append((crc, xw, xh, pw, ph, xbpb, mips_and_fmt, p_cpk_idx, p_entry_idx, poff))
    finally:
        for arch in ps4_archives:
            arch.close()

    entries.sort(key=lambda e: (e[0], e[1], e[2], e[5]))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    buf = bytearray()
    buf += struct.pack("<4s3I", MAGIC, VERSION, len(ps4_cpk_names), len(entries))
    for cname in ps4_cpk_names:
        raw = cname.encode("utf-8")
        buf += struct.pack("<H", len(raw)) + raw
    for e in entries:
        buf += struct.pack("<I4H2BH2I", *e)

    tmp = out_path.with_suffix(out_path.suffix + ".tmp")
    tmp.write_bytes(buf)
    tmp.replace(out_path)
    if verbose:
        print(f"Wrote {out_path} ({len(entries)} higher-res PS4 textures, {len(buf):,} bytes)", flush=True)
    return len(entries)


def ensure_index(x360_cpk_dir: Path, ps4_dir: Path, cache_dir: Path, verbose: bool = True) -> tuple[Path, Path]:
    """Ensure ps4_textures.idx is up to date in cache_dir; return (index_path, ps4_cpk_dir)."""
    ps4_cpk_dir = _resolve_ps4_cpk_dir(Path(ps4_dir))
    index_path = Path(cache_dir) / "ps4_textures.idx"
    stamp_path = Path(cache_dir) / ".ps4_textures.json"
    want = _cache_stamp(Path(x360_cpk_dir), ps4_cpk_dir)
    if index_path.is_file() and stamp_path.is_file():
        try:
            if json.loads(stamp_path.read_text(encoding="utf-8")) == want:
                return index_path, ps4_cpk_dir
        except (OSError, ValueError):
            pass
    build_index(Path(x360_cpk_dir), ps4_cpk_dir, index_path, verbose=verbose)
    stamp_path.write_text(json.dumps(want, indent=2), encoding="utf-8")
    return index_path, ps4_cpk_dir


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Build PS4 higher-res texture index for Shadow")
    parser.add_argument("--x360-cpks", required=True, type=Path, help="Xbox 360 game/CPKs directory")
    parser.add_argument("--ps4-dir", required=True, type=Path, help="PS4 game or CPKs directory")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--out", type=Path, help="Output .idx file path")
    group.add_argument("--cache-dir", type=Path, help="Cache dir for cached ps4_textures.idx (prints idx|cpks)")
    parser.add_argument("-q", "--quiet", action="store_true")
    args = parser.parse_args(argv)
    if args.cache_dir:
        idx_path, ps4_cpks = ensure_index(args.x360_cpks, args.ps4_dir, args.cache_dir, verbose=not args.quiet)
        print(f"{idx_path}|{ps4_cpks}")
    else:
        build_index(args.x360_cpks, args.ps4_dir, args.out, verbose=not args.quiet)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
