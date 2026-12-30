"""Linux x64 -> Windows x64 or ARM64, using native LLVM with msvc-wine headers and libraries."""
import hashlib
import os
from pathlib import Path
import re
import subprocess
import uuid

ROOT = Path(__file__).resolve().parents[1]
TARGET = "windows-x64"
ARM64 = "windows-arm64"
PREFIXES = {target: ROOT / f"tools/rex016-{target}" for target in (TARGET, ARM64)}

TOOLS = ("lld-link", "llvm-rc", "llvm-mt", "llvm-ar", "wine")


def target_for(args):
    target = getattr(args, "target", None)
    return target if target in PREFIXES else None


def workspace(target):
    return ROOT / f"port/out/sdk-016-{target}"


def toolchain(target):
    return ROOT / f"port/basic/{target}.cmake"


def identity(target=TARGET):
    return {"target": target, "toolchain": hashlib.sha256(toolchain(target).read_bytes()).hexdigest()}


def environment_file(target=TARGET):
    arch = target.removeprefix("windows-")
    default = "tools/msvc-arm64" if target == ARM64 else "tools/msvc"
    return Path(os.environ.get("SOTR_MSVC_ROOT") or ROOT / default).resolve() / f"bin/{arch}/msvcenv.sh"


def environment(target=TARGET):
    # Source the generated wrapper in Bash. Convert Wine Z: paths without
    # importing WINEPATH or changing the user's compiler search path.
    script = environment_file(target)
    if not script.is_file():
        raise ValueError(f"Missing {script}. Install msvc-wine as described in docs/building-the-game.md.")
    values = subprocess.check_output(
        ["bash", "-ec", 'source "$1" >/dev/null; printf "%s\\n" "$INCLUDE" "$LIB" "$SDKBINDIR/fxc.exe"', "msvc", script],
        text=True).splitlines()
    if len(values) != 3:
        raise ValueError(f"Invalid msvc-wine environment from {script}")
    if not Path(values[2]).is_file():
        raise ValueError(f"Missing Windows SDK shader compiler: {values[2]}")
    env = {
        key: ";".join(re.sub(r"(?i)^z:", "", entry).replace("\\", "/") for entry in value.split(";"))
        for key, value in zip(("INCLUDE", "LIB"), values[:2])
    }
    env["SOTR_FXC"] = values[2]
    # msvc-wine provides lowercase aliases. ReXGlue includes these Windows
    # headers with mixed casing that differs from the SDK's spelling.
    aliases = workspace(target) / "aliases"
    aliases.mkdir(parents=True, exist_ok=True)
    for name in ("ObjBase.h", "SDKDDKVer.h"):
        for directory in env["INCLUDE"].split(";"):
            header = Path(directory) / name.lower()
            if header.is_file():
                alias = aliases / name
                if not (alias.is_symlink() and alias.readlink() == header):
                    tmp = aliases / f".{name}.{os.getpid()}.{uuid.uuid4().hex}"
                    tmp.symlink_to(header)
                    tmp.replace(alias)
                break
    env["INCLUDE"] += f";{aliases}"
    return env


def runner(run, target=TARGET):
    env = {**os.environ, **environment(target)}
    return lambda *cmd: run(*cmd, env=env)
