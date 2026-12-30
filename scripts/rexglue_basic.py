"""RexGlue 0.16.0 builds with project patches isolated from the upstream checkout."""
import hashlib
import json
import shutil
import sys
from pathlib import Path

import cross_windows
import game_bin
import isolated_patches
import sdk_patches
import shader_converter
from title_updates import DISC_SHA256, USA_UPDATE_SHA256, update_layout

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / "port/basic"
SUBMODULE = "third_party/rexglue-sdk"
SOURCE = ROOT / SUBMODULE
PREFIX = ROOT / "tools/rex016-install"
# Keep the existing x64 build directories. ARM64 trees must never reuse their objects.
HOST_DIR = game_bin.platform_dir()
NATIVE_PLATFORM = {"linux-x64": "linux", "windows-x64": "win"}.get(HOST_DIR, HOST_DIR)
ARM_BASELINES = {"macos-arm64": "apple-m1", "linux-arm64": "armv8-a"}
NATIVE_BUILD = ROOT / f"port/out/build/{NATIVE_PLATFORM}-native-016"
SHARED_BUILD = ROOT / f"port/out/build/{NATIVE_PLATFORM}-shared-016"
SDK_BUILD = ROOT / "port/out/sdk-016-patched"
PATCH_DIR = ROOT / "patches/rexglue-016"


def lock():
    return isolated_patches.lock(ROOT, SUBMODULE, PROJECT / "rexglue.lock.json")


def prepare_sdk(source, pinned, run):
    isolated_patches.prepare(ROOT, SUBMODULE, source, pinned, run, tags=True)


def cpu_flag(arch=None):
    arch = arch or ARM_BASELINES.get(NATIVE_PLATFORM, "x86-64-v2")
    return f"-mcpu={arch}" if arch == "apple-m1" else f"-march={arch}"


def build_identity():
    pinned = isolated_patches.identity(lock(), PATCH_DIR)
    if NATIVE_PLATFORM in ARM_BASELINES:
        pinned["architecture"] = ARM_BASELINES[NATIVE_PLATFORM]
    return pinned


def stage_sdk(source, workspace, patches):
    return isolated_patches.stage(source, workspace, PATCH_DIR, patches)


def build_dir(update, cross=False):
    platform = "cross-win" if cross else NATIVE_PLATFORM
    if cross == cross_windows.ARM64:
        platform += "-arm64"
    suffix = "-update" if update else ""
    return ROOT / "port/out/build" / f"{platform}-basic{suffix}-016"


def shadow_host_dir(update, native=False, shared=False, cross=False):
    if native:
        return native_build_dir(shared, cross) / "shadow"
    if shared:
        return shared_host_dir(update, True) / "shadow"
    return build_dir(update, cross) / "shadow"


def stage_shadow(host, cross=None):
    if not shader_converter.staged(host, cross=cross):
        shader_converter.stage(host, cross=cross)


def host_dir(update, plain, cross=None):
    build = build_dir(update, cross)
    return build if plain else build / "normal"


def host_ready():
    return (PREFIX / "bin/rexglue").is_file() and install_current(PREFIX.resolve())


def install_current(prefix):
    cross = next((name for name, path in cross_windows.PREFIXES.items() if path.resolve() == prefix), None)
    if not cross and prefix != PREFIX.resolve():
        return True  # Explicit external installs are managed by the caller.
    try:
        stamp = json.loads((prefix / sdk_patches.STAMP).read_text())
    except (OSError, ValueError):
        return False
    return stamp == sdk_identity(cross)


def sdk_identity(cross):
    pinned = build_identity()
    if cross:
        pinned.update(cross_windows.identity(cross))
        if cross == cross_windows.ARM64:
            pinned["architecture"] = "armv8-a"
            extra = isolated_patches.identity({}, PATCH_DIR / cross)["patches"]
            pinned["patches"].update({f"{cross}/{name}": digest for name, digest in extra.items()})
    return pinned


def build_sdk(args, cmake, run):
    cross = cross_windows.target_for(args)
    pinned = sdk_identity(cross)
    prepare_sdk(args.sdk_source, pinned, run)
    workspace = cross_windows.workspace(cross) if cross else SDK_BUILD
    if args.sdk_source != SOURCE:
        # CMake caches the absolute source path.
        suffix = hashlib.sha256(str(args.sdk_source).encode()).hexdigest()[:12]
        workspace = workspace.with_name(f"{workspace.name}-{suffix}")
    source = stage_sdk(args.sdk_source, workspace, pinned["patches"])
    if sys.platform == "win32":
        from windows_tools import restore_symlinks
        restore_symlinks(source, args.sdk_source)
    build = workspace / "build"
    cpu = cpu_flag(pinned["architecture"])
    cc, cxx = ("/usr/bin/clang", "/usr/bin/clang++") if sys.platform == "darwin" else ("clang", "clang++")
    toolchain = [f"-DCMAKE_C_COMPILER={cc}", f"-DCMAKE_CXX_COMPILER={cxx}",
                 f"-DCMAKE_C_FLAGS={cpu}", f"-DCMAKE_CXX_FLAGS={cpu}"]
    if cross:
        run = cross_windows.runner(run, cross)
        toolchain = [f"-DCMAKE_TOOLCHAIN_FILE={cross_windows.toolchain(args.target)}",
                     f"-Dfxc={ROOT / 'scripts/windows_fxc.py'}"]
    run(cmake, "-S", source, "-B", build, "-G", "Ninja",
        "-DCMAKE_BUILD_TYPE=Release", *toolchain,
        "-DREXGLUE_ENABLE_TRACY=OFF", "-DREXGLUE_BUILD_TESTS=OFF",
        f"-DCMAKE_INSTALL_PREFIX={args.sdk_prefix}")
    run(cmake, "--build", build, "--parallel", args.jobs)
    sdk_patches.clear_stamp(args.sdk_prefix)
    # Keep the SDK’s automatic CMake package registration local to this build.
    run(cmake, "-E", "env", f"HOME={build}", cmake, "--install", build)
    (args.sdk_prefix / sdk_patches.STAMP).write_text(json.dumps(pinned) + "\n")


def write_if_changed(path, text, force=False):
    if force or not path.exists() or path.read_text(encoding="utf-8") != text:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def entrypoint(xex, update, native=False):
    variant = "update" if update else "base"
    hints = ROOT / ("port/title_updates/update/config" if update else "port/base/config")
    includes = [p.as_posix() for p in sorted(hints.glob("*.toml"))]
    includes.append(f"{variant}-switch.toml")
    # Have the SDK emit host setjmp in the caller's frame.
    save, restore = (0x83161AD0, 0x83161DA0) if update else (0x831583B0, 0x83158680)
    section = f"variant.{variant}.entrypoint" if native else "entrypoint"
    lines = [f"[{section}]", f"file_path = {json.dumps(xex.as_posix(), ensure_ascii=False)}"]
    includes.append(f"generated/profiles/{variant}.toml")
    if not native:
        lines.append(f'out_directory_path = "generated/{variant}"')
    lines.extend([f"includes = {json.dumps(includes, ensure_ascii=False)}",
                  f"setjmp_address = {save:#x}", f"longjmp_address = {restore:#x}"])
    return "\n".join(lines) + "\n"


def project_header(game):
    return ('[project]\nname = "diablo3"\nsdk_version = "0.16.0"\n'
            f'game_root = {json.dumps(game.as_posix(), ensure_ascii=False)}\n\n')


def read_profile(variant):
    profiles = ROOT / "port/src/features/versions"
    profile = {"base": "base", "update": "update-usa"}[variant]
    return json.loads((profiles / f"{profile}.json").read_text())


def write_profile(variant, data):
    """Expose the same guest symbols in single-title and native SDK projects."""
    rows = ["[functions]"]
    for key, item in data["functions"].items():
        rows.append(f'0x{item["address"]} = {{ name = "D3_{key}" }}')
    rows.append("[addresses]")
    for key, item in data["data"].items():
        rows.append(f'D3_{key} = 0x{item["address"]}')
    write_if_changed(PROJECT / "generated/profiles" / f"{variant}.toml", "\n".join(rows) + "\n")


def write_manifest(game, xex, update, force=False):
    variant = "update" if update else "base"
    write_profile(variant, read_profile(variant))
    if force:
        (PROJECT / "generated" / variant / "codegen.stamp").unlink(missing_ok=True)
    write_if_changed(PROJECT / f"{variant}_manifest.toml",
                     project_header(game) + entrypoint(xex, update), force)


def write_native_manifest(game, update_game, force=False):
    # Derive stable SDK names from the same profiles as the PC build. Keep
    # local paths and generated includes out of the checked-in configuration.
    text = 'out_directory_path = "generated/native"\n\n' + project_header(game)
    names = None
    for variant, xex, expected in [
            ("base", game / "Default.xex", DISC_SHA256),
            ("update", update_layout(update_game)[2], USA_UPDATE_SHA256)]:
        data = read_profile(variant)
        if data["executable_sha256"] != expected or hashlib.sha256(xex.read_bytes()).hexdigest() != expected:
            raise ValueError(f"Default.xex or profile mismatch for {variant}")
        keys = (set(data["functions"]), set(data["data"]))
        if names is not None and names != keys:
            raise ValueError("Native variants require matching function and address names")
        names = keys
        write_profile(variant, data)
        if force:
            (PROJECT / "generated/native" / variant / "codegen.stamp").unlink(missing_ok=True)
        text += entrypoint(xex, variant == "update", native=True) + "\n"
    write_if_changed(PROJECT / "native_manifest.toml", text, force)


def configure_pair(args, run, source, build, *flags):
    compiler = "/usr/bin/clang++" if sys.platform == "darwin" else "clang++"
    toolchain = [f"-DCMAKE_CXX_COMPILER={compiler}", f"-DCMAKE_CXX_FLAGS={cpu_flag()}"]
    if cross_windows.target_for(args):
        toolchain = [f"-DCMAKE_TOOLCHAIN_FILE={cross_windows.toolchain(args.target)}",
                     f"-DSOULS_HOST_REXGLUE={PREFIX / 'bin/rexglue'}"]
    elif sys.platform == "linux":
        linker = "-fuse-ld=lld" if shutil.which("ld.lld") else ""
        toolchain.append(f"-DCMAKE_EXE_LINKER_FLAGS={linker}")
    run(args.cmake, "-S", source, "-B", build, "-G", "Ninja",
        "-DCMAKE_BUILD_TYPE=RelWithDebInfo", *toolchain,
        "-DREXGLUE_RECOMP_OPTIMIZATION=O1", "-DREXGLUE_RECOMP_DEBUG_INFO=none",
        f"-Drexglue_DIR={args.sdk_prefix / 'lib/cmake/rexglue'}", f"-DCMAKE_PREFIX_PATH={args.sdk_prefix}",
        *flags)


def build_single(args, run, game, update, plain):
    """Build one SDK 0.16 title directly, using the same CMake project on every platform."""
    title = "update" if update else "base"
    xex = update_layout(game)[2] if update else game / "Default.xex"
    expected = USA_UPDATE_SHA256 if update else DISC_SHA256
    if hashlib.sha256(xex.read_bytes()).hexdigest() != expected:
        raise ValueError(f"Default.xex mismatch for {title}")
    write_manifest(game, xex, update, args.regenerate)
    cross = cross_windows.target_for(args)
    if cross:
        run = cross_windows.runner(run, cross)
    build = build_dir(update, cross)
    configure_pair(args, run, PROJECT, build,
                   f"-DSOULS_TITLE_UPDATE={'ON' if update else 'OFF'}",
                   f"-DSOULS_ENABLE_EXTRA_FEATURES={'OFF' if plain else 'ON'}",
                   f"-DSOULS_SHADOW={'ON' if args.shadow else 'OFF'}", f"-DSOULS_BASE_XEX={xex}")
    if getattr(args, "codegen_only", False):
        run(args.cmake, "--build", build, "--parallel", args.jobs, "--target", f"{title}_codegen")
        return
    target = "diablo3_shadow" if args.shadow else "diablo3" if plain else "diablo3_pc"
    run(args.cmake, "--build", build, "--parallel", args.jobs, "--target", target)
    host = build / "shadow" if args.shadow else build if plain else build / "normal"
    if args.shadow:
        stage_shadow(host, cross=cross)
    game_bin.stage(host, game, title, False, "shadow" if args.shadow else "basic" if plain else "normal",
                   target=getattr(args, "target", None))


def native_build_dir(shared, cross=False):
    if cross:
        platform = "cross-win-arm64" if cross == cross_windows.ARM64 else "cross-win"
        return ROOT / "port/out/build" / (platform + ("-native-shared-016" if shared else "-native-016"))
    return ROOT / f"port/out/build/{NATIVE_PLATFORM}-native-shared-016" if shared else NATIVE_BUILD


def native_host_dir(shared, plain, cross=False):
    build = native_build_dir(shared, cross)
    return build if plain else build / "normal"


def build_native(args, run):
    write_native_manifest(args.game_dir, args.game_dir_update or args.game_dir, args.regenerate)
    cross = cross_windows.target_for(args)
    if cross:
        run = cross_windows.runner(run, cross)
    build = native_build_dir(args.shared_guest, cross)
    targets = set("diablo3" if v.endswith("-plain") else "diablo3_pc" for v in args.variants)
    shadow = getattr(args, "shadow", False)
    if shadow:
        targets = {"diablo3_shadow"}
    pc = shadow or "diablo3_pc" in targets
    flags = [f"-DSOULS_SHADOW={'ON' if shadow else 'OFF'}", "-DSOULS_NATIVE_VARIANTS=ON",
             f"-DSOULS_SHARE_NATIVE={'ON' if args.shared_guest else 'OFF'}",
             f"-DSOULS_ENABLE_EXTRA_FEATURES={'ON' if pc else 'OFF'}"]
    if pc:
        update = update_layout(args.game_dir_update or args.game_dir)[2]
        flags.extend([f"-DSOULS_XEX_base={args.game_dir / 'Default.xex'}", f"-DSOULS_XEX_update={update}"])
    configure_pair(args, run, PROJECT, build, *flags)
    run(args.cmake, "-E", "env", f"SOULS_BUILD_JOBS={args.jobs}",
        args.cmake, "--build", build, "--parallel", args.jobs, "--target", *sorted(targets))
    if shadow:
        stage_shadow(build / "shadow", cross=cross)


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
    shadow = getattr(args, "shadow", False)
    flags.append(f"-DSOULS_SHADOW={'ON' if shadow else 'OFF'}")
    if shadow:
        targets = ["shadow_base", "shadow_update"]
    configure_pair(args, run, PROJECT / "shared", SHARED_BUILD, *flags)
    # Job count is a scheduling hint, not an input that invalidates the split.
    run(args.cmake, "-E", "env", f"SOULS_BUILD_JOBS={args.jobs}",
        args.cmake, "--build", SHARED_BUILD, "--parallel", args.jobs, "--target", *targets)
    if shadow:
        for update in (False, True):
            stage_shadow(shadow_host_dir(update, shared=True), cross=None)
