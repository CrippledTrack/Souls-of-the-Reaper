"""Publish runnable game hosts independently of their CMake build trees."""
import filecmp
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

CONVERTER = ("XenosRecomp", "libdxcompiler.so", "libdxil.so", "shader_common.h")
MARKER = ".rexglue-0.16.0.json"


def bin_dir(game):
    folder = game / "bin" / ("macos-arm64" if sys.platform == "darwin" else "linux-x64")
    if os.environ.get("SOTR_BUILD_CHANNEL") == "development":
        folder /= "development"
    return folder


def executable_name(title, shared, mode):
    # Reserve the shortest names for the combined, shared-guest builds.
    suffix = ("" if shared else "-native") if title == "native" else "-" + title + ("-shared" if shared else "")
    return "diablo3" + suffix + ("" if mode == "normal" else "-" + mode)


def publish(folder, files, marker=None):
    """Finish copying before replacing anything. Never write through a running binary."""
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        pending = []
        for name, source in files.items():
            dest = folder / name
            if dest.is_file() and not dest.is_symlink() and source.stat().st_mode == dest.stat().st_mode \
                    and filecmp.cmp(source, dest, shallow=False):
                continue
            copy = Path(tmp) / name
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, copy)
            pending.append((copy, dest))
        for copy, dest in pending:
            dest.parent.mkdir(parents=True, exist_ok=True)
            copy.replace(dest)
        if marker:
            name, info = marker
            path = Path(tmp) / name
            path.write_text(json.dumps(info, indent=2) + "\n")
            path.replace(folder / name)


def stage(host, game, title, shared, mode):
    folder = bin_dir(game)
    exe = executable_name(title, shared, mode)
    libraries = ("*.dylib",) if sys.platform == "darwin" else ("librex*.so*", "libSDL3.so*")
    files = {p.name: p for pattern in libraries for p in host.glob(pattern) if p.is_file()}
    if sys.platform == "linux" and not {"librexapp.so", "libSDL3.so.0"} <= files.keys():
        raise ValueError(f"Missing RexGlue runtime libraries in {host}")
    if mode == "shadow":
        for name in CONVERTER:
            files["xenosrecomp/" + name] = host / "xenosrecomp" / name
    info = dict(title=title, shared=shared, mode=mode, runtime=sorted(files))
    files[exe] = host / "diablo3"
    publish(folder, files, (exe + MARKER, info))
    print(f"Staged {folder / exe}", flush=True)


def find(game, update, mode, native=False, shared=False):
    """Explicit compilation flags select an exact host. Otherwise prefer the last staged."""
    folder = bin_dir(game)
    title = "update" if update else "base"
    choices = []
    for target in (title, "native"):
        for paired in (False, True):
            if (native or shared) and (native != (target == "native") or shared != paired):
                continue
            name = executable_name(target, paired, mode)
            exe = folder / name
            marker = folder / (name + MARKER)
            if not exe.is_file():
                continue
            try:
                info = json.loads(marker.read_text())
                if (info["title"], info["shared"], info["mode"]) != (target, paired, mode):
                    continue
                if all((folder / f).is_file() for f in info["runtime"]):
                    choices.append((marker.stat().st_mtime_ns, exe))
            except (OSError, ValueError, TypeError, KeyError):
                continue
    return max(choices)[1] if choices else None


def stage_legacy(host, game, platform, basic):
    """Keep older SDKs and build profiles out of the shared 0.16 runtime."""
    folder = game / "bin" / platform / "legacy" / host.name
    exe = "diablo3.exe" if platform == "windows-x64" else "diablo3"
    files = {p.name: p for pattern in ("*.dll", "*.so*", "*.dylib")
             for p in host.glob(pattern) if p.is_file()}
    if not basic:
        import shader_converter
        for path in shader_converter.files():
            # Prefer the up-to-date converter even when Ninja skipped relinking.
            source = path if path.is_file() else host / "xenosrecomp" / path.name
            if source.is_file():
                files["xenosrecomp/" + path.name] = source
    files[exe] = host / exe
    publish(folder, files)
    print(f"Staged {folder / exe}", flush=True)
