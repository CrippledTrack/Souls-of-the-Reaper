"""Build Shadow's optional XenosRecomp dependency in an isolated workspace."""
import json
import os
import pathlib
import platform
import shutil

import isolated_patches

ROOT = pathlib.Path(__file__).resolve().parents[1]
EXPERIMENT = ROOT / "experiments/gpu-layer"
LOCK = EXPERIMENT / "xenosrecomp.lock.json"
SUBMODULE = "third_party/XenosRecomp"
SOURCE = ROOT / SUBMODULE
WORKSPACE = ROOT / "port/out/xenosrecomp-patched"
PATCH_DIR = ROOT / "patches/xenosrecomp"
STAMP = ".sotr-converter.json"
# xxHash caches BUILD_SHARED_LIBS=ON after fmt is configured. Pin it on every
# configure so a rebuild never adds a dependency on an unstaged libfmt.
CMAKE_OPTIONS = ["-DBUILD_SHARED_LIBS:BOOL=OFF"]
WINDOWS = platform.system() == "Windows"
EXECUTABLE = "XenosRecomp.exe" if WINDOWS else "XenosRecomp"


def lock():
    return isolated_patches.lock(ROOT, SUBMODULE, LOCK)


def _wanted():
    return {**isolated_patches.identity(lock(), PATCH_DIR), "cmake": CMAKE_OPTIONS}


def stage_linux_arm64_dxc(source):
    """Supply the Linux libraries missing from the pinned ARM64 dxc-bin tree."""
    if platform.system() != "Linux" or platform.machine().lower() not in ("aarch64", "arm64"):
        return
    target = source / "thirdparty/dxc-bin/lib/arm64"
    libraries = ("libdxcompiler.so", "libdxil.so")
    override = os.environ.get("SOTR_DXC_LIB_DIR")
    candidates = [pathlib.Path(override)] if override else [
        target, pathlib.Path("/usr/lib/aarch64-linux-gnu"), pathlib.Path("/usr/lib"),
        pathlib.Path("/usr/local/lib"), pathlib.Path("/usr/lib64"),
    ]
    for folder in candidates:
        if all((folder / name).is_file() for name in libraries):
            if folder != target:
                target.mkdir(parents=True, exist_ok=True)
                for name in libraries:
                    shutil.copy2(folder / name, target / name)
            return
    raise ValueError("Linux ARM64 Shadow needs SPIR-V capable DXC. Install directx-shader-compiler "
                     "or set SOTR_DXC_LIB_DIR to the folder containing libdxcompiler.so and libdxil.so.")


def files(workspace=WORKSPACE):
    """The files the game needs beside it: the converter, its DXC libraries and the header."""
    source = workspace / "source"
    built = workspace / "build/XenosRecomp"
    if WINDOWS:  # the build copies the DLLs next to the executable
        libraries = [built / "dxcompiler.dll", built / "dxil.dll"]
    else:
        dxc = source / "thirdparty/dxc-bin/lib" / ("arm64" if platform.machine() in ("aarch64", "arm64") else "x64")
        if platform.system() == "Darwin":  # SPIR-V only: there is no DXIL library for macOS
            libraries = [dxc / "libdxcompiler.dylib"]
        else:
            libraries = [dxc / "libdxcompiler.so", dxc / "libdxil.so"]
    return [built / EXECUTABLE, *libraries, source / "XenosRecomp/shader_common.h"]


def state(workspace=WORKSPACE):
    """"missing", "stale" (built from another commit or patch) or "current"."""
    if not all(path.is_file() for path in files(workspace)):
        return "missing"
    try:
        stamp = json.loads((workspace / "build" / STAMP).read_text())
    except (OSError, ValueError):
        return "stale"
    return "current" if stamp == _wanted() else "stale"


def build(cmake, jobs, run):
    """Only a requested converter build initializes the optional submodule."""
    wanted = _wanted()
    isolated_patches.prepare(ROOT, SUBMODULE, SOURCE, wanted, run)
    source = isolated_patches.stage(SOURCE, WORKSPACE, PATCH_DIR, wanted["patches"])
    stage_linux_arm64_dxc(source)
    build_dir = WORKSPACE / "build"
    (build_dir / STAMP).unlink(missing_ok=True)
    # clang-cl on Windows (the configuration the fork has been built with there).
    c, cxx = ("clang-cl", "clang-cl") if WINDOWS else ("clang", "clang++")
    run(cmake, "-S", source, "-B", build_dir, "-G", "Ninja", "-DCMAKE_BUILD_TYPE=RelWithDebInfo",
        f"-DCMAKE_C_COMPILER={c}", f"-DCMAKE_CXX_COMPILER={cxx}", *CMAKE_OPTIONS)
    run(cmake, "--build", build_dir, "--target", "XenosRecomp", "--parallel", jobs)
    missing = [path.name for path in files(WORKSPACE) if not path.is_file()]
    if missing:
        raise ValueError(f"the converter build did not produce {', '.join(missing)}")
    (build_dir / STAMP).write_text(json.dumps(wanted) + "\n")


def staged(game_build, workspace=WORKSPACE):
    """True when `game_build`/xenosrecomp holds the same files as the converter build."""
    target = game_build / "xenosrecomp"
    return all((target / path.name).is_file()
               and (target / path.name).stat().st_size == path.stat().st_size
               and (target / path.name).stat().st_mtime_ns == path.stat().st_mtime_ns
               for path in files(workspace))


def stage(game_build, workspace=WORKSPACE):
    """Copy the converter next to a built game (times kept: the game's shader cache is
    rebuilt when the converter's size or time changes)."""
    target = game_build / "xenosrecomp"
    target.mkdir(parents=True, exist_ok=True)
    for path in files(workspace):
        shutil.copy2(path, target / path.name)
