#!/usr/bin/env python3
"""Build the Linux game with RexGlue 0.16.0."""
import argparse
import pathlib
import shutil
import subprocess

import rexglue_basic
import shader_converter

ROOT = pathlib.Path(__file__).resolve().parents[1]


def run(*args):
    subprocess.run([str(arg) for arg in args], cwd=ROOT, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--build-sdk", action="store_true", help="Build and install the pinned SDK")
    parser.add_argument("--sdk-source", type=pathlib.Path, default=rexglue_basic.SOURCE)
    parser.add_argument("--sdk-prefix", type=pathlib.Path, default=rexglue_basic.PREFIX)
    parser.add_argument("--game-dir", type=pathlib.Path, default=ROOT / "game")
    parser.add_argument("--title-update", choices=["usa"], help="Build the verified USA update executable separately")
    parser.add_argument("--basic", "--no-extra-features", action="store_true",
                        help="Build without optional PC features or Shadow")
    parser.add_argument("--shadow", action="store_true", help="Build the experimental RexGlue 0.16 Vulkan host")
    parser.add_argument("--codegen-only", action="store_true", help="Only generate the 0.16 SDK guest sources")
    parser.add_argument("--regenerate", action="store_true", help="Force RexGlue 0.16.0 codegen")
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--cmake", default="cmake")
    args = parser.parse_args()
    if args.shadow:
        if args.basic or args.codegen_only:
            parser.error("--shadow needs a normal game host")
        if shader_converter.state() != "current":
            parser.error("Build XenosRecomp first with scripts/build_client.py --shadow")
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    for name in ("sdk_source", "sdk_prefix", "game_dir"):
        setattr(args, name, getattr(args, name).resolve())
    cmake = shutil.which(args.cmake)
    if not cmake:
        parser.error("CMake 3.25+ is required; use --cmake /path/to/cmake")
    try:
        if args.build_sdk:
            rexglue_basic.build_sdk(args, cmake, run)
        if not (args.sdk_prefix / "bin/rexglue").is_file():
            raise ValueError("SDK not installed; use --build-sdk or --sdk-prefix /path/to/installed/sdk")
        if not rexglue_basic.install_current(args.sdk_prefix):
            raise ValueError("RexGlue revision or patches changed. Rebuild with --build-sdk.")
        args.cmake = cmake
        rexglue_basic.build_single(args, run, args.game_dir, bool(args.title_update), args.basic)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Linux build failed: {error}\n")


if __name__ == "__main__":
    main()
