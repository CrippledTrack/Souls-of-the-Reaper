"""Stock RexGlue 0.16.0 for Linux and Apple Silicon builds, isolated from the patched SDK."""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import sdk_patches
from title_updates import DISC_SHA256, USA_UPDATE_SHA256, update_layout

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / "port/basic"
SUBMODULE = "third_party/rexglue-sdk"
SOURCE = ROOT / SUBMODULE
PREFIX = ROOT / "tools/rex016-install"
NATIVE_PLATFORM = "macos-arm64" if sys.platform == "darwin" else "linux"
NATIVE_BUILD = ROOT / f"port/out/build/{NATIVE_PLATFORM}-native-016"
SHARED_BUILD = ROOT / "port/out/build/linux-shared-016"
SDK_BUILD = ROOT / "port/out/sdk-016-submodule"


def lock():
    # The JSON also supports source archives and the launcher's offline fallback.
    pinned = json.loads((PROJECT / "rexglue.lock.json").read_text())
    if (ROOT / ".git").exists():
        entry = subprocess.check_output(
            ["git", "-C", ROOT, "ls-files", "--stage", "--", SUBMODULE], text=True
        ).split()
        if len(entry) != 4 or entry[0] != "160000" or entry[2] != "0":
            raise ValueError(f"Missing or conflicted Git submodule entry for {SUBMODULE}")
        pinned["commit"] = entry[1]
    return pinned


def prepare_sdk(source, pinned, run):
    # Never reset or clean a developer's checkout, including nested dependencies.
    if (source / ".git").exists():
        if subprocess.check_output(["git", "-C", source, "status", "--porcelain",
                                    "--ignore-submodules=none"]):
            raise ValueError(f"Local changes in {source}. Save them before building the stock SDK "
                             "or supply an installed SDK with --sdk-prefix.")
    if source == SOURCE and (ROOT / ".git").exists():
        # Fully initialized clones can build offline with read-only Git metadata.
        if (source / ".git").exists():
            revisions = subprocess.check_output(
                ["git", "-C", ROOT, "submodule", "status", "--recursive", "--", SUBMODULE],
                text=True).splitlines()
            if (revisions and revisions[0].startswith(" " + pinned["commit"] + " ")
                    and all(line.startswith(" ") for line in revisions)):
                return
        run("git", "-C", ROOT, "submodule", "update", "--init", "--checkout", "--", SUBMODULE)
        if subprocess.check_output(["git", "-C", source, "rev-parse", "HEAD"],
                                   text=True).strip() != pinned["commit"]:
            raise ValueError(f"{source} does not match the pinned SDK revision")
        update = ["git", "-C", source, "submodule", "update", "--init", "--recursive",
                  "--checkout", "--jobs", sdk_patches.SUBMODULE_JOBS]
        try:
            run(*update, "--depth", 1)
        except subprocess.CalledProcessError:
            run(*update)
    else:
        # Explicit --sdk-source or a source archive without a parent Git index.
        sdk_patches.checkout_pinned(source, pinned["repository"], pinned["commit"], run, tags=True)


def build_dir(update):
    return ROOT / "port/out/build" / ("linux-basic-update-016" if update else "linux-basic-016")


def host_dir(update, plain):
    build = build_dir(update)
    return build if plain else build / "normal"


def build_sdk(args, cmake, run):
    pinned = lock()
    prepare_sdk(args.sdk_source, pinned, run)
    build = SDK_BUILD
    if args.sdk_source != SOURCE:
        # CMake caches the absolute source path.
        build = build.with_name("sdk-016-" + hashlib.sha256(str(args.sdk_source).encode()).hexdigest()[:12])
    run(cmake, "-S", args.sdk_source, "-B", build, "-G", "Ninja",
        "-DCMAKE_BUILD_TYPE=Release", "-DCMAKE_C_COMPILER=clang", "-DCMAKE_CXX_COMPILER=clang++",
        f"-DCMAKE_C_FLAGS=-march={pinned['architecture']}",
        f"-DCMAKE_CXX_FLAGS=-march={pinned['architecture']}",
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
    toolchain = (["-DCMAKE_CXX_COMPILER=/usr/bin/clang++", "-DCMAKE_CXX_FLAGS=-mcpu=apple-m1"]
                 if sys.platform == "darwin" else
                 ["-DCMAKE_CXX_COMPILER=clang++", "-DCMAKE_CXX_FLAGS=-march=x86-64-v2",
                  "-DCMAKE_EXE_LINKER_FLAGS=-fuse-ld=lld"])
    run(args.cmake, "-S", source, "-B", build, "-G", "Ninja",
        "-DCMAKE_BUILD_TYPE=RelWithDebInfo", *toolchain,
        "-DREXGLUE_RECOMP_OPTIMIZATION=O1", "-DREXGLUE_RECOMP_DEBUG_INFO=none",
        f"-Drexglue_DIR={args.sdk_prefix / 'lib/cmake/rexglue'}", f"-DCMAKE_PREFIX_PATH={args.sdk_prefix}",
        *flags)


def native_build_dir(shared):
    return ROOT / f"port/out/build/{NATIVE_PLATFORM}-native-shared-016" if shared else NATIVE_BUILD


def native_host_dir(shared, plain):
    build = native_build_dir(shared)
    return build if plain else build / "normal"


def build_native(args, run):
    write_native_manifest(args.game_dir, args.game_dir_update or args.game_dir, args.regenerate)
    build = native_build_dir(args.shared_guest)
    targets = set("diablo3" if v.endswith("-plain") else "diablo3_pc" for v in args.variants)
    pc = "diablo3_pc" in targets
    flags = ["-DSOULS_NATIVE_VARIANTS=ON", f"-DSOULS_SHARE_NATIVE={'ON' if args.shared_guest else 'OFF'}",
             f"-DSOULS_ENABLE_EXTRA_FEATURES={'ON' if pc else 'OFF'}"]
    if pc:
        update = update_layout(args.game_dir_update or args.game_dir)[2]
        flags.extend([f"-DSOULS_XEX_base={args.game_dir / 'Default.xex'}", f"-DSOULS_XEX_update={update}"])
    configure_pair(args, run, PROJECT, build, *flags)
    run(args.cmake, "-E", "env", f"SOULS_BUILD_JOBS={args.jobs}",
        args.cmake, "--build", build, "--parallel", args.jobs, "--target", *sorted(targets))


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
    configure_pair(args, run, PROJECT / "shared", SHARED_BUILD, *flags)
    # Job count is a scheduling hint, not an input that invalidates the split.
    run(args.cmake, "-E", "env", f"SOULS_BUILD_JOBS={args.jobs}",
        args.cmake, "--build", SHARED_BUILD, "--parallel", args.jobs, "--target", *targets)
