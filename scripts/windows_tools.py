"""Windows tool and checkout helpers for build_client.py."""
import os
import pathlib
import shutil
import subprocess

VS_CMAKE = pathlib.Path(r"C:\Program Files\Microsoft Visual Studio\2022\Community\Common7\IDE"
                        r"\CommonExtensions\Microsoft\CMake")


def add_tool_paths():
    """Add the usual install locations of clang, CMake and Ninja when they are not on PATH."""
    candidates = [pathlib.Path(r"C:\Program Files\LLVM\bin"), VS_CMAKE / "CMake/bin", VS_CMAKE / "Ninja"]
    for tool, folder in (("clang", candidates[0]), ("cmake", candidates[1]), ("ninja", candidates[2])):
        if not shutil.which(tool) and folder.is_dir():
            os.environ["PATH"] = f"{folder}{os.pathsep}{os.environ['PATH']}"


def restore_symlinks(sdk, checkout=None):
    """Git checks symlinks out as text stubs on Windows; replace them with copies of their targets."""
    out = subprocess.check_output(["git", "-C", str((checkout or sdk) / "thirdparty/libmspack"), "ls-files", "-s"], text=True)
    for line in out.splitlines():
        mode, _, _, name = line.split(maxsplit=3)
        if mode != "120000":
            continue
        link = sdk / "thirdparty/libmspack" / name
        if link.is_symlink() or link.stat().st_size >= 260:
            continue
        target = link.parent / link.read_text().strip()
        if target.is_file():
            shutil.copyfile(target, link)
