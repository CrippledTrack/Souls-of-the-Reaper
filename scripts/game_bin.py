"""Publish runnable game hosts independently of their CMake build trees."""
import filecmp
import json
import os
import platform
from pathlib import Path
import shutil
import sys
import uuid

DXC_NOTICES = ("LICENCE-MIT.txt", "LICENSE-LLVM.txt", "LICENSE-MS.txt")
WINDOWS_TARGETS = ("windows-x64", "windows-arm64")
MARKER = ".rexglue-0.16.0.json"


def converter_files(target=None):
    if sys.platform == "win32" or target in WINDOWS_TARGETS:
        files = ("XenosRecomp.exe", "dxcompiler.dll", "dxil.dll", "shader_common.h")
        return files + DXC_NOTICES if target == "windows-arm64" else files
    if sys.platform == "darwin":
        return ("XenosRecomp", "libdxcompiler.dylib", "shader_common.h")
    return ("XenosRecomp", "libdxcompiler.so", "libdxil.so", "shader_common.h")


def platform_dir():
    if sys.platform == "darwin":
        return f"macos-{platform.machine()}"
    if sys.platform == "win32":
        return "windows-arm64" if platform.machine().lower() in ("aarch64", "arm64") else "windows-x64"
    return "linux-arm64" if platform.machine().lower() in ("aarch64", "arm64") else "linux-x64"


def bin_dir(game, target=None):
    folder = game / "bin" / (target or platform_dir())
    if os.environ.get("SOTR_BUILD_CHANNEL") == "development":
        folder /= "development"
    return folder


def executable_name(title, shared, mode, target=None):
    # Reserve the shortest names for the combined, shared-guest builds.
    suffix = ("" if shared else "-native") if title == "native" else "-" + title + ("-shared" if shared else "")
    name = "diablo3" + suffix + ("" if mode == "normal" else "-" + mode)
    return name + ".exe" if (target or platform_dir()) in WINDOWS_TARGETS else name


def publish(folder, files, marker=None):
    """Finish copying before replacing anything. Never write through a running binary."""
    folder.mkdir(parents=True, exist_ok=True)
    # Python 3.13+ restricts Windows TemporaryDirectory ACLs to the creator.
    # Renamed files retain those ACLs, so an elevated build would be unreadable
    # to the desktop launcher. Inherit the destination directory's ACL instead.
    tmp = folder / (".stage-" + uuid.uuid4().hex)
    tmp.mkdir(mode=0o777 if sys.platform == "win32" else 0o700)
    try:
        pending = []
        for name, source in files.items():
            dest = folder / name
            if dest.is_file() and not dest.is_symlink() and source.stat().st_mode == dest.stat().st_mode \
                    and filecmp.cmp(source, dest, shallow=False):
                continue
            copy = tmp / name
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, copy)
            pending.append((copy, dest))
        for copy, dest in pending:
            dest.parent.mkdir(parents=True, exist_ok=True)
            copy.replace(dest)
        if marker:
            name, info = marker
            path = tmp / name
            path.write_text(json.dumps(info, indent=2) + "\n")
            path.replace(folder / name)
    finally:
        shutil.rmtree(tmp)


def stage(host, game, title, shared, mode, target=None):
    folder = bin_dir(game, target)
    exe = executable_name(title, shared, mode, target)
    system = "win32" if target in WINDOWS_TARGETS else sys.platform
    libraries = {"darwin": ("*.dylib",), "win32": ("*.dll",)}.get(system, ("librex*.so*", "libSDL3.so*"))
    files = {p.name: p for pattern in libraries for p in host.glob(pattern) if p.is_file()}
    if system == "win32" and not {"rexapp.dll", "sdl3.dll"} <= {name.lower() for name in files}:
        raise ValueError(f"Missing Windows RexGlue runtime libraries in {host}")
    if system == "linux" and not {"librexapp.so", "libSDL3.so.0"} <= files.keys():
        raise ValueError(f"Missing RexGlue runtime libraries in {host}")
    if system == "darwin":
        files.update({p.relative_to(host).as_posix(): p for p in (host / "vulkan").rglob("*") if p.is_file()})
    if mode == "shadow":
        for name in converter_files(target):
            files["xenosrecomp/" + name] = host / "xenosrecomp" / name
    info = dict(title=title, shared=shared, mode=mode, runtime=sorted(files))
    files[exe] = host / ("diablo3.exe" if system == "win32" else "diablo3")
    publish(folder, files, (exe + MARKER, info))
    print(f"Staged {folder / exe}", flush=True)


def find(game, update, mode, native=False, shared=False, target=None):
    """Explicit compilation flags select an exact host. Otherwise prefer the last staged."""
    folder = bin_dir(game, target)
    title = "update" if update else "base"
    choices = []
    for variant in (title, "native"):
        for paired in (False, True):
            if (native or shared) and (native != (variant == "native") or shared != paired):
                continue
            name = executable_name(variant, paired, mode, target)
            exe = folder / name
            marker = folder / (name + MARKER)
            if not exe.is_file():
                continue
            try:
                info = json.loads(marker.read_text())
                if (info["title"], info["shared"], info["mode"]) != (variant, paired, mode):
                    continue
                if all((folder / f).is_file() for f in info["runtime"]):
                    choices.append((marker.stat().st_mtime_ns, exe))
            except (OSError, ValueError, TypeError, KeyError):
                continue
    return max(choices)[1] if choices else None
