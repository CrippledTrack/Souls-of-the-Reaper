"""Smoke-test a staged Windows build with separate Wine settings and saves."""
import argparse
import hashlib
import os
import platform
import shutil
from pathlib import Path

import cross_windows
import game_bin
from title_updates import DISC_SHA256, USA_UPDATE_SHA256, update_layout


def wine_path(path):
    return "Z:" + path.resolve().as_posix()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game-dir", type=Path, default=cross_windows.ROOT / "game")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--basic", action="store_true")
    modes.add_argument("--extra-features", action="store_true", help="Enable Extras in the Normal executable")
    parser.add_argument("--shadow", action="store_true", help="Use the Shadow Vulkan renderer")
    parser.add_argument("--native-variants", action="store_true", help="Require a combined Base/Update binary")
    parser.add_argument("--shared-guest", action="store_true", help="Require a shared guest build")
    parser.add_argument("--user-root", type=Path, help="Override the Wine test save and log directory")
    parser.add_argument("--keyboard", action="store_true", help="Use keyboard and mouse as a controller")
    parser.add_argument("--title-update", choices=["usa"])
    parser.add_argument("--backend", choices=["vulkan", "d3d12"], default="vulkan")
    parser.add_argument("--vulkan-device", type=int, help="Index in the RexGlue Vulkan device list")
    args = parser.parse_args()
    if not shutil.which("wine"):
        parser.error("Wine is required on PATH")
    game = args.game_dir.resolve()
    update = bool(args.title_update)
    if args.shadow and (args.basic or args.backend != "vulkan"):
        parser.error("--shadow requires the Shadow executable and Vulkan")
    mode = "shadow" if args.shadow else "basic" if args.basic else "normal"
    if args.shared_guest and not args.native_variants:
        parser.error("--shared-guest requires --native-variants on Windows")
    target = cross_windows.ARM64 if platform.machine().lower() in ("aarch64", "arm64") else cross_windows.TARGET
    exe = game_bin.find(game, update, mode, native=args.native_variants, shared=args.shared_guest,
                        target=target)
    if not exe:
        parser.error(f"No staged Windows {mode} build. Use build_client.py --target {target} first.")
    _, overlay, xex = update_layout(game) if update else (game, None, game / "Default.xex")
    if not xex.is_file():
        parser.error(f"Missing {xex}")
    expected = USA_UPDATE_SHA256 if update else DISC_SHA256
    if hashlib.sha256(xex.read_bytes()).hexdigest() != expected:
        if update and xex.parent == game:
            parser.error(
                f"The title update is not installed in {game} (there is no update/Default.xex). "
                f"Add it with: python3 scripts/build_client.py --title-update <Title Update package> "
                f"--game-dir {game} --variants update"
            )
        parser.error(
            f"Executable SHA-256 does not match the {args.title_update or 'base-disc'} build; "
            f"select the matching --title-update and --game-dir"
        )
    root = cross_windows.ROOT / "port/out/wine-game"
    root.mkdir(parents=True, exist_ok=True)
    user = args.user_root or root / ("update" if update else "base")
    user.mkdir(parents=True, exist_ok=True)
    flags = [f"--title.game_root={wine_path(game)}", f"--title.entry={xex.relative_to(game).as_posix()}",
             f"--app.user_root={wine_path(user)}", f"--app.log_root={wine_path(user)}",
             "--runtime.title_memory_mb=0", "--ui.fullscreen=false"]
    if not args.basic:
        flags.append(f"--pc.extra_features={'true' if args.extra_features else 'false'}")
    if args.keyboard:
        flags.append("--hid.mnk_mode=true")
    if overlay:
        flags.append(f"--title.update_root={wine_path(overlay)}")
    if args.shadow:
        flags.extend(["--gpu.driver=null", "--shadow.renderer_only=true"])
        if args.vulkan_device is not None:
            flags.append(f"--shadow.device={args.vulkan_device}")
    else:
        flags.append(f"--gpu.driver={args.backend}")
    if not args.shadow and args.backend == "vulkan":
        flags.append("--gpu.vulkan.render_target_path=fbo")
        if args.vulkan_device is not None:
            flags.append(f"--gpu.vulkan.device={args.vulkan_device}")
    os.environ["WINEPREFIX"] = str(root / "prefix")
    os.environ.setdefault("WINEDLLOVERRIDES", "mscoree,mshtml=")
    os.chdir(exe.parent)
    os.execvp("wine", ["wine", str(exe), *flags])


if __name__ == "__main__":
    main()
