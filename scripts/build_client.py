#!/usr/bin/env python3
"""Build playable clients from a Diablo III disc image and, optionally, the USA update package.

Each step is skipped when its output already exists and verifies, so an
interrupted build can be resumed with the same command. Progress lines of the
form ``::step::<n>/<total>::<title>`` are printed for the launcher.

Builds use RexGlue 0.16.0 from the SDK submodule. Independent steps can run
alongside disc extraction, including the SDK and optional shader converter.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
import pathlib
import platform
import queue
import re
import shutil
import signal
import subprocess
import sys
import threading

import cross_windows
import windows_tools
import extract_disc
import extract_update
import sdk_patches
import game_bin
import rexglue_basic
import shader_converter
from stage_title_update import USA_UPDATE_PACKAGE_SHA256, stage, stage_overlay
from title_updates import DISC_SHA256, USA_UPDATE_SHA256, basic_only, update_layout
import title_updates as title_updates_module

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
UPDATE_CPKS = ("Patch.cpk", "Patch2.cpk", "enUS_Patch.cpk", "enUS_Patch2.cpk")
# Variant id -> (title update, plain). Normal builds carry the optional PC features and
# switch them on at launch with --extra-features; "plain" omits them from the executable.
VARIANTS = {"base": (False, False), "update": (True, False),
            "base-plain": (False, True), "update-plain": (True, True)}
LABELS = {"base": "Base", "update": "Update", "base-plain": "Base (no extras)", "update-plain": "Update (no extras)"}
WINDOWS = platform.system() == "Windows"
MACOS = platform.system() == "Darwin"
GIB = 1024 ** 3
# Rough upper bounds measured on Linux RelWithDebInfo builds.
SDK_BYTES, VARIANT_BYTES, CODEGEN_BYTES = 3 * GIB, 1 * GIB, GIB // 2
# Allow room for the checkout, isolated source copy (including DXC) and build.
CONVERTER_BYTES = GIB


class BuildError(Exception):
    pass


def step(index, total, title):
    print(f"::step::{index}/{total}::{title}", flush=True)


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(4 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def run(*args, cwd=ROOT, env=None):
    print("$ " + " ".join(str(arg) for arg in args), flush=True)
    subprocess.run([str(arg) for arg in args], cwd=cwd, check=True, env=env)


class Step(tuple):
    """A (title, action) pair, plus the Early tasks to start as the step begins."""

    def __new__(cls, title, action, starts=()):
        self = super().__new__(cls, (title, action))
        self.starts = list(starts)
        return self


class Early:
    """Work started ahead of its step, as a child run of this script (`--task <name>`).

    Its output is held back and printed when the step that needs it calls finish(),
    so the log still reads one step after another. A task only touches what its own
    step owns (TASKS lists them), never the game folders an earlier step is writing.
    """

    def __init__(self, args, name):
        self.args, self.name, self.process = args, name, None

    def start(self):
        if self.process:
            return
        command = [sys.executable, "-u", str(SCRIPTS / "build_client.py"), "--task", self.name,
                   *task_arguments(self.args)]
        # Its own process group on POSIX, so stop() reaches the compilers it starts.
        own_group = {} if WINDOWS else {"start_new_session": True}
        self.process = subprocess.Popen(command, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT, text=True, errors="replace", **own_group)
        self.lines = queue.SimpleQueue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        with self.process.stdout as output:
            for line in output:
                self.lines.put(line)
        self.lines.put(None)

    def finish(self):
        """Print what the task wrote and still writes, wait for it and raise if it failed."""
        self.start()
        while (line := self.lines.get()) is not None:
            sys.stdout.write(line)
            sys.stdout.flush()
        code = self.process.wait()
        if code:
            raise subprocess.CalledProcessError(code, [f"build_client.py --task {self.name}"])

    def stop(self):
        """End a task that is still running (the build failed or was cancelled)."""
        if not self.process or self.process.poll() is not None:
            return
        try:
            if WINDOWS:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.process.pid)],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                os.killpg(self.process.pid, signal.SIGTERM)
            self.process.wait(timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            if not WINDOWS:
                try:
                    os.killpg(self.process.pid, signal.SIGKILL)
                except OSError:
                    self.process.kill()
            else:
                self.process.kill()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass


def task_arguments(args):
    """The options a `--task` child needs to find the same folders and tools."""
    options = ["--game-dir", args.game_dir, "--sdk-source", args.sdk_source, "--sdk-prefix", args.sdk_prefix,
               "--cmake", args.cmake, "--jobs", args.jobs]
    if cross_windows.target_for(args):
        options += ["--target", args.target]
    if args.game_dir_update:
        options += ["--game-dir-update", args.game_dir_update]
    return [str(option) for option in options]


def base_ready(game_dir):
    """A completed extraction writes disc-manifest.json last."""
    xex = game_dir / "Default.xex"
    return (game_dir / "disc-manifest.json").is_file() and xex.is_file() and sha256(xex) == DISC_SHA256


def update_ready(game_dir):
    """True for a complete overlay (`<game>/update`) or a complete separately staged folder."""
    _, update_root, xex = update_layout(game_dir)
    return ((update_root / "applied-update-manifest.json").is_file() and xex.is_file()
            and sha256(xex) == USA_UPDATE_SHA256
            and all((update_root / "CPKs" / name).is_file() for name in UPDATE_CPKS))


def game_update_dir(args):
    """The folder update is built and run from: --game-dir-update, else the base folder (overlay)."""
    return args.game_dir_update or args.game_dir


def cmake_version(cmake):
    try:
        output = subprocess.run([cmake, "--version"], capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    match = re.search(r"(\d+)\.(\d+)", output)
    return (int(match[1]), int(match[2])) if match else None


def missing_tools(args, compile_needed, need_patcher):
    """Human-readable problems that would stop the build before it starts."""
    problems = []
    if not shutil.which("git") and (compile_needed or need_patcher):
        problems.append("git is required to fetch the pinned SDK and patch tools.")
    if not compile_needed and not need_patcher:
        return problems
    if not args.cmake:
        problems.append("CMake 3.25 or newer was not found; install it or choose its path.")
    elif (cmake_version(args.cmake) or (0, 0)) < (3, 25):
        problems.append(f"{args.cmake} is older than CMake 3.25.")
    # clang-cl (part of the LLVM installer) builds the shader converter on Windows.
    if compile_needed and cross_windows.target_for(args):
        tools = cross_windows.TOOLS
        if getattr(args, "shadow", False) and args.target == cross_windows.ARM64:
            tools += ("llvm-dlltool",)
        if getattr(args, "shadow", False) and getattr(args, "shared_guest", False):
            tools += ("llvm-nm",)
        for tool in tools:
            if not shutil.which(tool):
                problems.append(f"{tool} was not found on PATH.")
        if not cross_windows.environment_file(args.target).is_file():
            problems.append(f"Missing {cross_windows.environment_file(args.target)}. Install msvc-wine or set SOTR_MSVC_ROOT.")
    for tool in ("ninja", "clang", "clang++") + (("clang-cl",) if WINDOWS else ()):
        if not shutil.which(tool):
            problems.append(f"{tool} was not found on PATH.")
    if compile_needed and platform.system() not in ("Linux", "Windows", "Darwin"):
        problems.append("Automated compilation supports Linux, Windows and macOS only; use --data-only to "
                        "prepare the game folders.")
    return problems


HOST = "win" if WINDOWS else "macos" if MACOS else "linux"


def sdk_state(args):
    """"missing", "stale" (built from another SDK commit or patch set) or "current".

    An SDK installed elsewhere with --sdk-prefix is trusted as given: its patches
    are the caller's responsibility.
    """
    cross = cross_windows.target_for(args)
    if cross and not rexglue_basic.host_ready():
        return "missing"
    built = (args.sdk_prefix / ("bin/rexglue.exe" if WINDOWS or cross else "bin/rexglue")).is_file()
    if not built:
        return "missing"
    return "current" if rexglue_basic.install_current(args.sdk_prefix) else "stale"


def sdk_installed(args):
    return sdk_state(args) == "current"


def disc_bytes(iso):
    with iso.open("rb") as source:
        return sum(length for _, is_dir, _, length in extract_disc.Disc(source).entries() if not is_dir)


def existing_ancestor(path):
    return next(p for p in (path, *path.parents) if p.exists())


def same_filesystem(a, b):
    return os.stat(existing_ancestor(a)).st_dev == os.stat(existing_ancestor(b)).st_dev


def check_free_space(args, need_base, need_separate_update, need_sdk, compile_needed, need_converter=False):
    """Fail early when a drive the build writes to lacks room for what is still to do."""
    writes = []  # (folder, bytes)
    if need_base:  # an interrupted extraction resumes, so only the rest is needed
        writes.append((args.game_dir, extract_disc.bytes_to_extract(args.iso, args.game_dir)))
    if need_separate_update and not same_filesystem(args.game_dir, args.game_dir_update):
        # A separate update folder hardlinks the disc files when it can and copies them otherwise.
        disc = disc_bytes(args.iso) if need_base else sum(
            f.stat().st_size for f in args.game_dir.rglob("*") if f.is_file())
        writes.append((args.game_dir_update, disc))
    if need_sdk:
        writes.append((args.sdk_source, SDK_BYTES))
    if need_converter:
        writes.append((shader_converter.workspace_for(cross_windows.target_for(args)), CONVERTER_BYTES))
    if compile_needed:
        writes.append((ROOT / "port", VARIANT_BYTES * len(args.variants) + CODEGEN_BYTES * 2))
    needed = {}  # device -> [folder, bytes]
    for folder, size in writes:
        device = os.stat(existing_ancestor(folder)).st_dev
        needed.setdefault(device, [folder, 0])[1] += size
    for folder, size in needed.values():
        free = shutil.disk_usage(existing_ancestor(folder)).free
        if size > free:
            raise BuildError(f"About {size / GIB:.1f} GiB of free space is needed on the drive of {folder}; "
                             f"{free / GIB:.1f} GiB is free.")


def verify_iso(iso):
    if not iso.is_file():
        raise BuildError(f"Disc image not found: {iso}")
    try:
        found = extract_disc.file_sha256(iso, "Default.xex")
    except ValueError as error:
        raise BuildError(f"{iso.name} is not a readable Xbox 360 game disc image ({error}).")
    if found == USA_UPDATE_SHA256:
        raise BuildError("That image already contains the update executable; choose the original disc image.")
    if found != DISC_SHA256:
        raise BuildError(f"{iso.name} is not the USA Diablo III: Reaper of Souls - Ultimate Evil Edition disc "
                         "(Default.xex does not match). Other regions are not supported yet.")


def verify_package(package):
    if not package.is_file():
        raise BuildError(f"Title update package not found: {package}")
    if sha256(package) != USA_UPDATE_PACKAGE_SHA256:
        raise BuildError(f"{package.name} is not the verified USA Title Update package "
                         f"(expected SHA-256 {USA_UPDATE_PACKAGE_SHA256}).")


def build_patcher(args):
    """Clone the pinned XenonRecomp and build tools/d3-patch/d3-patch."""
    lock = json.loads((SCRIPTS / "d3-patch/xenonrecomp.lock.json").read_text())
    source = ROOT / "tools/XenonRecomp"
    sdk_patches.checkout_pinned(source, lock["repository"], lock["commit"], run)
    build = ROOT / "tools/d3-patch"
    run(args.cmake, "-S", SCRIPTS / "d3-patch", "-B", build, "-G", "Ninja", "-DCMAKE_BUILD_TYPE=Release",
        "-DCMAKE_C_COMPILER=clang", "-DCMAKE_CXX_COMPILER=clang++", f"-DXENONRECOMP_DIR={source}")
    run(args.cmake, "--build", build, "--target", "d3-patch", "--parallel", args.jobs)
    return build / ("d3-patch.exe" if os.name == "nt" else "d3-patch")


def basic_variants(args):
    """Turn the requested builds into basic ones where they must be: with --basic, or for an
    executable whose PC features and Shadow renderer are not verified (title_updates.EXECUTABLES).
    A basic build is the plain variant built without the Shadow renderer. Returns the notices."""
    notices = []
    variants, basic = [], set()
    for variant in args.variants:
        update, plain = VARIANTS[variant]
        if args.basic or basic_only(USA_UPDATE_SHA256 if update else DISC_SHA256):
            variant = "update-plain" if update else "base-plain"
            basic.add(variant)
            if not plain:
                notices.append(f"{LABELS[variant.removesuffix('-plain')]}: basic build, without the optional PC "
                               "features or the Shadow renderer.")
        if variant not in variants:
            variants.append(variant)
    args.variants, args.basic_variants = variants, basic
    return notices


def build_sdk(args):
    if cross_windows.target_for(args) and not rexglue_basic.host_ready():
        host = argparse.Namespace(**vars(args))
        host.target, host.sdk_prefix = None, rexglue_basic.PREFIX
        rexglue_basic.build_sdk(host, host.cmake, run)
    rexglue_basic.build_sdk(args, args.cmake, run)


def codegen_kind(variant):
    """Basic and Normal share one generated guest per title."""
    return "update" if VARIANTS[variant][0] else "base"


# What `--task <name>` runs: each is one step's own work, safe beside the steps before it.
TASKS = {"sdk": build_sdk,
         "converter": lambda args: shader_converter.build(args.cmake, args.jobs, run, cross=cross_windows.target_for(args))}


def build_variant(args, variant):
    """Let RexGlue schedule codegen through CMake, forcing it once per title."""
    update, plain = VARIANTS[variant]
    generated = vars(args).setdefault("generated", set())  # already generated during this invocation
    game = game_update_dir(args) if update else args.game_dir
    if WINDOWS or MACOS or cross_windows.target_for(args):
        options = argparse.Namespace(**vars(args))
        options.regenerate = args.regenerate and codegen_kind(variant) not in generated
        rexglue_basic.build_single(options, run, game, update, plain)
        generated.add(codegen_kind(variant))
        return
    command = [sys.executable, SCRIPTS / "build_linux.py", "--game-dir", game,
               "--sdk-prefix", args.sdk_prefix, "--jobs", args.jobs, "--cmake", args.cmake]
    if update:
        command += ["--title-update", "usa"]
    if plain:
        command.append("--basic")
    if getattr(args, "shadow", False):
        command.append("--shadow")
    if getattr(args, "shared_guest", False):
        command.append("--codegen-only")
    # Normal and Basic consume the same guest objects for a title.
    if args.regenerate and codegen_kind(variant) not in generated:
        command.append("--regenerate")
    run(*command)
    generated.add(codegen_kind(variant))


def generate_shared(args):
    # Each SDK invocation owns its own manifest, generated folder and Ninja
    # tree. Wait for both before configuring the common object library.
    def generate_one(variant):
        options = argparse.Namespace(**vars(args))
        # Only generate guest code. The shared project configures the PC hooks.
        options.shadow = False
        options.generated = set()
        options.jobs = max(1, args.jobs // 2)
        build_variant(options, codegen_kind(variant) + "-plain")

    with ThreadPoolExecutor(max_workers=min(args.jobs, 2)) as pool:
        # Basic and PC requests for the same title must never write its
        # manifest or Ninja directory concurrently.
        variants = dict((codegen_kind(v), v) for v in args.variants)
        list(pool.map(generate_one, variants.values()))


def variant_build_dir(args, variant):
    update, plain = VARIANTS[variant]
    if getattr(args, "shadow", False):
        return rexglue_basic.shadow_host_dir(update, getattr(args, "native_variants", False),
                                            getattr(args, "shared_guest", False), cross_windows.target_for(args))
    if getattr(args, "native_variants", False):
        return rexglue_basic.native_host_dir(getattr(args, "shared_guest", False), plain, cross_windows.target_for(args))
    if getattr(args, "shared_guest", False):
        return rexglue_basic.shared_host_dir(update, plain)
    return rexglue_basic.host_dir(update, plain, cross_windows.target_for(args))


def build_pair(args):
    if getattr(args, "native_variants", False):
        rexglue_basic.build_native(args, run)
    else:
        rexglue_basic.build_shared(args, run)
    staged = set()
    for variant in args.variants:
        update, plain = VARIANTS[variant]
        title = "update" if update else "base"
        if getattr(args, "native_variants", False):
            title = "native"
        game = game_update_dir(args) if update else args.game_dir
        mode = "shadow" if getattr(args, "shadow", False) else "basic" if plain else "normal"
        if (game, title, mode) not in staged:
            game_bin.stage(variant_build_dir(args, variant), game, title, args.shared_guest, mode,
                           target=getattr(args, "target", None))
            staged.add((game, title, mode))


def converter_state(args):
    """The Shadow renderer's shader converter: "missing", "stale" or "current"."""
    return shader_converter.state(cross=cross_windows.target_for(args))


def plan(args):
    """Return [Step] ((title, action) pairs) for the work still to do, after checking inputs."""
    steps = []
    ahead = []  # Early tasks that need no earlier step: started with the first one
    wanted_update = any(VARIANTS[v][0] for v in args.variants) or (args.data_only and args.title_update)
    need_base = not base_ready(args.game_dir)
    overlay = args.game_dir_update is None
    need_update = wanted_update and not update_ready(game_update_dir(args))
    compile_needed = bool(args.variants) and not args.data_only
    need_sdk = compile_needed and not sdk_installed(args)
    # The Shadow renderer's shader converter, a pinned component built once like the SDK.
    # Basic builds have no Shadow renderer, so they do not need it.
    need_converter = (compile_needed and getattr(args, "shadow", False)
                      and any(v not in getattr(args, "basic_variants", ()) for v in args.variants)
                      and converter_state(args) != "current")

    if need_base and not args.iso:
        raise BuildError(f"No extracted disc in {args.game_dir}; choose your disc image (ISO).")
    if need_update:
        incomplete = args.game_dir / "update" if overlay else args.game_dir_update
        if incomplete.exists():
            raise BuildError(f"{incomplete} exists but is not a complete staged update; "
                             "move it aside or choose another update game folder.")
        if not args.title_update:
            raise BuildError("update builds need the USA Title Update package.")
    problems = missing_tools(args, compile_needed, need_update and not args.patcher)
    if problems:
        raise BuildError("\n".join(problems))
    if need_sdk and args.no_sdk_download:
        raise BuildError("The pinned ReXGlue SDK is not built yet and downloading it was not approved."
                         if sdk_state(args) == "missing" else
                         "The installed ReXGlue SDK is out of date and rebuilding it was not approved.")
    if need_converter and args.no_sdk_download:
        raise BuildError("The Shadow renderer's shader converter (XenosRecomp) is not built yet and "
                         "downloading it was not approved." if converter_state(args) == "missing" else
                         "The shader converter (XenosRecomp) is out of date and rebuilding it was not approved.")

    if need_base:
        verify_iso(args.iso)
    if need_update:
        verify_package(args.title_update)

    check_free_space(args, need_base, need_update and not overlay, need_sdk, compile_needed, need_converter)

    if need_base:
        steps.append(Step("Extract disc image", lambda: extract_disc.extract(args.iso, args.game_dir)))
    if need_update:
        update_dir = ROOT / "port/out/update-staging"
        steps.append(Step("Extract title update", lambda: extract_update.extract(args.title_update, update_dir)))
        patcher = [args.patcher]
        if not args.patcher:
            def patcher_step():
                patcher[0] = build_patcher(args)
            steps.append(Step("Build update patch tool", patcher_step))
        if overlay:
            steps.append(Step("Apply update", lambda: stage_overlay(args.game_dir, update_dir, patcher[0])))
        else:
            steps.append(Step("Apply update",
                              lambda: stage(args.game_dir, update_dir, args.game_dir_update, patcher[0])))
    # The SDK and the shader converter need nothing from the game folders: both are
    # fetched and built while the disc is extracted and the update applied.
    if need_sdk:
        sdk = Early(args, "sdk")
        ahead.append(sdk)
        steps.append(Step("Build ReXGlue SDK (one-time)", sdk.finish))
    if need_converter:
        converter = Early(args, "converter")
        ahead.append(converter)
        steps.append(Step("Build shader converter (one-time)", converter.finish))
    if compile_needed and getattr(args, "native_variants", False):
        if HOST == "linux" and not cross_windows.target_for(args) and not shutil.which("ld.lld"):
            raise BuildError("--native-variants requires ld.lld")
        label = "Build SDK-native Base and Update variants"
        if args.shared_guest:
            label += " and shared guest functions"
        steps.append(Step(label, lambda: build_pair(args)))
    elif compile_needed and getattr(args, "shared_guest", False):
        if not shutil.which("ld.lld"):
            raise BuildError("--shared-guest requires ld.lld")
        steps.append(Step("Generate Base and Update", lambda: generate_shared(args)))
        steps.append(Step("Compile shared guest and link requested hosts",
                          lambda: build_pair(args)))
    elif compile_needed:
        for variant in args.variants:
            label = (LABELS[variant.removesuffix("-plain")] + " (basic)"
                     if variant in getattr(args, "basic_variants", ()) else LABELS[variant])
            steps.append(Step(f"Build {label} (codegen and compile)",
                              lambda v=variant: build_variant(args, v)))
    if steps:
        steps[0].starts[:0] = ahead
    return steps


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
                                     allow_abbrev=False)
    parser.add_argument("--iso", type=pathlib.Path, help="USA Ultimate Evil Edition disc image")
    parser.add_argument("--title-update", type=pathlib.Path, metavar="PACKAGE",
                        help="USA Title Update package")
    parser.add_argument("--variants", default=None,
                        help="Comma-separated builds: base, update, base-plain, update-plain "
                             "(default: base, plus update when a title update is given)")
    parser.add_argument("--data-only", action="store_true",
                        help="Only prepare the game folders; do not compile")
    parser.add_argument("--game-dir", type=pathlib.Path, default=ROOT / "game")
    parser.add_argument("--game-dir-update", type=pathlib.Path, default=None,
                        help="Stage the update as a complete separate folder here. By default the update is a small "
                             "update/ overlay inside --game-dir (an existing ./game-update is still used)")
    parser.add_argument("--sdk-source", type=pathlib.Path,
                        help="SDK checkout (default: third_party/rexglue-sdk)")
    parser.add_argument("--sdk-prefix", type=pathlib.Path, help="SDK install (default: tools/rex016-install)")
    parser.add_argument("--patcher", type=pathlib.Path, help="Existing d3-patch executable")
    parser.add_argument("--cmake", default="cmake")
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 8)
    parser.add_argument("--regenerate", action="store_true", help="Rerun codegen even if sources are current")
    parser.add_argument("--no-sdk-download", action="store_true",
                        help="Fail instead of cloning and building the pinned SDK or shader converter when "
                             "either is missing (the launcher passes this until the user approves the download)")
    parser.add_argument("--print-sdk-status", action="store_true",
                        help="Print SDK status and, with --shadow, shader converter status as JSON")
    parser.add_argument("--check", action="store_true", help="Validate inputs and tools, list the steps, and stop")
    parser.add_argument("--task", choices=sorted(TASKS), help=argparse.SUPPRESS)  # see Early
    parser.add_argument("--basic", action="store_true",
                        help="Build basic: the game without the optional PC features or the Shadow renderer. "
                             "Executables without a verified port of those always build this way")
    parser.add_argument("--shadow", action="store_true", help="Build the Shadow Vulkan renderer")
    parser.add_argument("--native-variants", action="store_true",
                        help="Build one executable per host with SDK-native variant dispatch")
    parser.add_argument("--shared-guest", action="store_true",
                        help="Share generated functions across Base and Update (defaults to both)")
    parser.add_argument("--target", choices=list(cross_windows.PREFIXES),
                        help="Cross-compile from Linux x64 with msvc-wine (default: native)")
    args = parser.parse_args(argv)
    if args.target:
        if game_bin.platform_dir() != "linux-x64":
            parser.error(f"--target {args.target} requires a Linux x64 build host")
        if args.shared_guest and not args.native_variants:
            parser.error("Use --native-variants with --shared-guest for Windows")
        reserved = [rexglue_basic.PREFIX, *(path for name, path in cross_windows.PREFIXES.items() if name != args.target)]
        if args.sdk_prefix and any(args.sdk_prefix.resolve() == path.resolve() for path in reserved):
            parser.error("Choose a separate SDK prefix for each target")
        args.sdk_prefix = args.sdk_prefix or cross_windows.PREFIXES[args.target]
    paired = args.native_variants or args.shared_guest
    if HOST != "linux" and args.shared_guest and not args.native_variants:
        parser.error("Use --native-variants with --shared-guest on Windows and macOS")
    if args.shadow and (args.basic or args.data_only):
        parser.error("--shadow requires a Normal or Extras build")
    if paired:
        if args.data_only:
            parser.error("A paired build requires a compile step")
        if args.variants is None:
            args.variants = "base,update"
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    if args.variants is None:
        args.variants = ["base"] + (["update"] if args.title_update else [])
    else:
        args.variants = [v.strip() for v in args.variants.split(",") if v.strip()]
        unknown = [v for v in args.variants if v not in VARIANTS]
        if unknown:
            parser.error(f"unknown variant(s): {', '.join(unknown)}")
    for notice in basic_variants(args):
        if not args.task and not args.print_sdk_status:
            print(notice, flush=True)
    if args.shadow and any(VARIANTS[v][1] for v in args.variants):
        parser.error("--shadow supports base and update only")
    if paired and {codegen_kind(v) for v in args.variants} != {"base", "update"}:
        parser.error("A paired build requires both base and update")
    for legacy in (ROOT / "game-update", ROOT / "game-tu2"):  # game-tu2 predates the rename
        if args.game_dir_update is None and legacy.exists() and update_ready(legacy):
            args.game_dir_update = legacy
    source, prefix = rexglue_basic.SOURCE, rexglue_basic.PREFIX
    args.sdk_source, args.sdk_prefix = args.sdk_source or source, args.sdk_prefix or prefix
    for name in ("iso", "title_update", "game_dir", "game_dir_update", "sdk_source", "sdk_prefix", "patcher"):
        value = getattr(args, name)
        if value is not None:
            setattr(args, name, value.expanduser().resolve())
    if args.print_sdk_status:
        lock = rexglue_basic.lock()
        if WINDOWS:
            windows_tools.add_tool_paths()
        status = {"state": sdk_state(args), "repository": lock["repository"], "commit": lock["commit"]}
        if args.shadow:
            converter = shader_converter.lock()
            status["converter"] = {"state": converter_state(args), "repository": converter["repository"],
                                   "commit": converter["commit"]}
        print(json.dumps(status))
        return
    try:
        if WINDOWS:
            # Finds clang, CMake and Ninja in their usual install folders (Visual Studio, LLVM).
            windows_tools.add_tool_paths()
        args.cmake = shutil.which(args.cmake)
        if args.task:
            TASKS[args.task](args)
            return
        steps = plan(args)
        if args.check:
            for index, (title, _) in enumerate(steps, 1):
                print(f"{index}. {title}")
            print("Everything is already built." if not steps else "Inputs and tools look good.")
            return
        early = [task for planned in steps for task in planned.starts]
        if early and threading.current_thread() is threading.main_thread():
            # A cancelled build (the launcher sends SIGTERM) must also end the Early tasks.
            signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
        try:
            for index, planned in enumerate(steps, 1):
                title, action = planned
                step(index, len(steps), title)
                for task in planned.starts:
                    task.start()
                action()
        finally:
            for task in early:
                task.stop()
        print("::done::", flush=True)
        print("Build complete." if steps else "Everything is already built.")
    except (BuildError, OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Build failed: {error}\n")


if __name__ == "__main__":
    main()
