"""Build Shadow's optional XenosRecomp dependency in an isolated workspace."""
import hashlib
import io
import json
import os
import pathlib
import platform
import shutil
import urllib.request
import zipfile

import cross_windows
import game_bin
import isolated_patches

ROOT = pathlib.Path(__file__).resolve().parents[1]
EXPERIMENT = ROOT / "experiments/gpu-layer"
LOCK = EXPERIMENT / "xenosrecomp.lock.json"
SUBMODULE = "third_party/XenosRecomp"
SOURCE = ROOT / SUBMODULE
WORKSPACE = ROOT / "port/out/xenosrecomp-patched"
PATCH_DIR = ROOT / "patches/xenosrecomp"
# The submodule's ARM64 DXC 1.8 rejects valid image sampling operations.
ARM_DXC_URL = ("https://github.com/microsoft/DirectXShaderCompiler/releases/download/"
               "v1.10.2611/dxc_2026_11_26.zip")
ARM_DXC_SHA256 = "c3a3a2ae487b80907671eb2b141749a875fe316f50de228d1bf20eb96374f113"
STAMP = ".sotr-converter.json"
# xxHash caches BUILD_SHARED_LIBS=ON after fmt is configured. Pin it on every
# configure so a rebuild never adds a dependency on an unstaged libfmt.
CMAKE_OPTIONS = ["-DBUILD_SHARED_LIBS:BOOL=OFF"]
WINDOWS = platform.system() == "Windows"
EXECUTABLE = "XenosRecomp.exe" if WINDOWS else "XenosRecomp"


def lock():
    return isolated_patches.lock(ROOT, SUBMODULE, LOCK)


def _wanted(cross=None):
    wanted = {**isolated_patches.identity(lock(), PATCH_DIR), "cmake": CMAKE_OPTIONS}
    if cross:
        wanted.update(cross_windows.identity(cross))
    if cross == cross_windows.ARM64:
        wanted["dxc"] = ARM_DXC_SHA256
    return wanted


def workspace_for(cross):
    return ROOT / f"port/out/xenosrecomp-{cross}" if cross else WORKSPACE


def stage_windows_arm64_dxc(workspace):
    """Use the SPIR-V capable standalone release, not the Windows SDK build."""
    archive = workspace / ARM_DXC_URL.rsplit("/", 1)[1]
    if archive.is_file():
        data = archive.read_bytes()
    else:
        print(f"Downloading {ARM_DXC_URL}", flush=True)
        with urllib.request.urlopen(ARM_DXC_URL, timeout=120) as response:
            data = response.read()
    if hashlib.sha256(data).hexdigest() != ARM_DXC_SHA256:
        raise ValueError(f"DXC checksum mismatch. Check the download and remove {archive} if corrupt.")
    if not archive.exists():
        tmp = archive.with_name(f".{archive.name}.{os.getpid()}.tmp")
        try:
            tmp.write_bytes(data)
            tmp.replace(archive)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    target = workspace / "build/XenosRecomp"
    with zipfile.ZipFile(io.BytesIO(data)) as release:
        entries = {name.replace("\\", "/"): name for name in release.namelist()}
        for name in ("bin/arm64/dxcompiler.dll", "bin/arm64/dxil.dll", *game_bin.DXC_NOTICES):
            (target / pathlib.Path(name).name).write_bytes(release.read(entries[name]))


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


def files(workspace=None, *, cross=None):
    """The files the game needs beside it: the converter, its DXC libraries and the header."""
    workspace = workspace or workspace_for(cross)
    source = workspace / "source"
    built = workspace / "build/XenosRecomp"
    if WINDOWS or cross:  # the build copies the DLLs next to the executable
        libraries = [built / "dxcompiler.dll", built / "dxil.dll"]
        if cross == cross_windows.ARM64:
            libraries.extend(built / name for name in game_bin.DXC_NOTICES)
    else:
        dxc = source / "thirdparty/dxc-bin/lib" / ("arm64" if platform.machine().lower() in ("aarch64", "arm64") else "x64")
        if platform.system() == "Darwin":  # SPIR-V only: there is no DXIL library for macOS
            libraries = [dxc / "libdxcompiler.dylib"]
        else:
            libraries = [dxc / "libdxcompiler.so", dxc / "libdxil.so"]
    return [built / ("XenosRecomp.exe" if cross else EXECUTABLE), *libraries, source / "XenosRecomp/shader_common.h"]


def state(workspace=None, *, cross=None):
    """"missing", "stale" (built from another commit or patch) or "current"."""
    workspace = workspace or workspace_for(cross)
    if not all(path.is_file() for path in files(workspace, cross=cross)):
        return "missing"
    try:
        stamp = json.loads((workspace / "build" / STAMP).read_text())
    except (OSError, ValueError):
        return "stale"
    return "current" if stamp == _wanted(cross) else "stale"


def build(cmake, jobs, run, *, cross=None):
    """Only a requested converter build initializes the optional submodule."""
    wanted = _wanted(cross)
    workspace = workspace_for(cross)
    isolated_patches.prepare(ROOT, SUBMODULE, SOURCE, wanted, run)
    source = isolated_patches.stage(SOURCE, workspace, PATCH_DIR, wanted["patches"])
    if not cross:
        stage_linux_arm64_dxc(source)
    build_dir = workspace / "build"
    (build_dir / STAMP).unlink(missing_ok=True)
    # clang-cl on Windows (the configuration the fork has been built with there).
    c, cxx = ("clang-cl", "clang-cl") if WINDOWS else ("clang", "clang++")
    toolchain = [f"-DCMAKE_C_COMPILER={c}", f"-DCMAKE_CXX_COMPILER={cxx}"]
    if cross:
        run = cross_windows.runner(run, cross)
        toolchain = [f"-DCMAKE_TOOLCHAIN_FILE={cross_windows.toolchain(cross)}"]
    run(cmake, "-S", source, "-B", build_dir, "-G", "Ninja", "-DCMAKE_BUILD_TYPE=RelWithDebInfo",
        *toolchain, *CMAKE_OPTIONS)
    run(cmake, "--build", build_dir, "--target", "XenosRecomp", "--parallel", jobs)
    if cross == cross_windows.ARM64:
        stage_windows_arm64_dxc(workspace)
    missing = [path.name for path in files(workspace, cross=cross) if not path.is_file()]
    if missing:
        raise ValueError(f"the converter build did not produce {', '.join(missing)}")
    (build_dir / STAMP).write_text(json.dumps(wanted) + "\n")


def staged(game_build, workspace=None, *, cross=None):
    """True when `game_build`/xenosrecomp holds the same files as the converter build."""
    target = game_build / "xenosrecomp"
    return all((target / path.name).is_file()
               and (target / path.name).stat().st_size == path.stat().st_size
               and (target / path.name).stat().st_mtime_ns == path.stat().st_mtime_ns
               for path in files(workspace, cross=cross))


def stage(game_build, workspace=None, *, cross=None):
    """Copy the converter next to a built game (times kept: the game's shader cache is
    rebuilt when the converter's size or time changes)."""
    target = game_build / "xenosrecomp"
    target.mkdir(parents=True, exist_ok=True)
    for path in files(workspace, cross=cross):
        shutil.copy2(path, target / path.name)
