"""Stock RexGlue 0.15.0 for Linux builds, isolated from the patched SDK."""
import json
from pathlib import Path

import sdk_patches
from title_updates import update_layout

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / "port/basic"
SOURCE = ROOT / "tools/rexglue-sdk-015"
PREFIX = ROOT / "tools/rex015-install"
SHARED_BUILD = ROOT / "port/out/build/linux-shared-015"
SDK_BUILD = ROOT / "port/out/sdk-015"


def lock():
    return json.loads((PROJECT / "rexglue.lock.json").read_text())


def build_dir(update):
    return ROOT / "port/out/build" / ("linux-basic-update-015" if update else "linux-basic-015")


def host_dir(update, plain):
    build = build_dir(update)
    return build if plain else build / "normal"


def build_sdk(args, cmake, run):
    pinned = lock()
    sdk_patches.checkout_pinned(args.sdk_source, pinned["repository"], pinned["commit"],
                                run, clean=True, tags=True)
    run(cmake, "-S", args.sdk_source, "-B", SDK_BUILD, "-G", "Ninja",
        "-DCMAKE_BUILD_TYPE=Release", "-DCMAKE_C_COMPILER=clang", "-DCMAKE_CXX_COMPILER=clang++",
        f"-DCMAKE_C_FLAGS=-march={pinned['architecture']}",
        f"-DCMAKE_CXX_FLAGS=-march={pinned['architecture']}",
        "-DREXGLUE_ENABLE_TRACY=OFF", "-DREXGLUE_BUILD_TESTS=OFF",
        f"-DCMAKE_INSTALL_PREFIX={args.sdk_prefix}")
    run(cmake, "--build", SDK_BUILD, "--parallel", args.jobs)
    sdk_patches.clear_stamp(args.sdk_prefix)
    # Keep the SDK’s automatic CMake package registration local to this build.
    run(cmake, "-E", "env", f"HOME={SDK_BUILD}", cmake, "--install", SDK_BUILD)
    (args.sdk_prefix / sdk_patches.STAMP).write_text(json.dumps(pinned) + "\n")


def write_manifest(game, xex, update, force=False):
    variant = "update" if update else "base"
    hints = ROOT / ("port/title_updates/update/config" if update else "port/base/config")
    includes = [p.as_posix() for p in sorted(hints.glob("*.toml"))]
    includes.append(f"{variant}-switch.toml")
    # Have the SDK emit host setjmp in the caller's frame.
    save, restore = (0x83161AD0, 0x83161DA0) if update else (0x831583B0, 0x83158680)
    manifest = PROJECT / f"{variant}_manifest.toml"
    text = f'''[project]
name = "diablo3"
sdk_version = "0.15.0"
game_root = {json.dumps(game.as_posix(), ensure_ascii=False)}

[entrypoint]
file_path = {json.dumps(xex.as_posix(), ensure_ascii=False)}
out_directory_path = "generated/{variant}"
includes = {json.dumps(includes, ensure_ascii=False)}
setjmp_address = {save:#x}
longjmp_address = {restore:#x}
'''
    if force:
        (PROJECT / "generated" / variant / "codegen.stamp").unlink(missing_ok=True)
    if force or not manifest.exists() or manifest.read_text(encoding="utf-8") != text:
        manifest.write_text(text, encoding="utf-8")


def shared_host_dir(update, plain):
    build = SHARED_BUILD / ("update" if update else "base")
    return build if plain else build / "normal"


def build_shared(args, run):
    pc = any(not v.endswith("-plain") for v in args.variants)
    targets = [("game_" if v.endswith("-plain") else "pc_") + v.removesuffix("-plain")
               for v in args.variants]
    flags = ["-DSOULS_ENABLE_EXTRA_FEATURES=OFF"]
    if pc:
        update = update_layout(args.game_dir_update or args.game_dir)[2]
        flags = ["-DSOULS_ENABLE_EXTRA_FEATURES=ON", f"-DSOULS_XEX_base={args.game_dir / 'Default.xex'}",
                 f"-DSOULS_XEX_update={update}"]
    run(args.cmake, "-S", PROJECT / "shared", "-B", SHARED_BUILD, "-G", "Ninja",
        "-DCMAKE_BUILD_TYPE=RelWithDebInfo", "-DCMAKE_CXX_COMPILER=clang++",
        "-DCMAKE_CXX_FLAGS=-march=x86-64-v2", "-DCMAKE_EXE_LINKER_FLAGS=-fuse-ld=lld",
        "-DREXGLUE_RECOMP_OPTIMIZATION=O1", "-DREXGLUE_RECOMP_DEBUG_INFO=none",
        f"-Drexglue_DIR={args.sdk_prefix / 'lib/cmake/rexglue'}", f"-DCMAKE_PREFIX_PATH={args.sdk_prefix}", *flags)
    # Job count is a scheduling hint, not an input that invalidates the split.
    run(args.cmake, "-E", "env", f"SOULS_BUILD_JOBS={args.jobs}",
        args.cmake, "--build", SHARED_BUILD, "--parallel", args.jobs, "--target", *targets)
