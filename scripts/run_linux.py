#!/usr/bin/env python3
"""Launch the Linux game with RexGlue 0.16.0."""
import argparse
import hashlib
import os
import pathlib
import subprocess

import d3_glyphs
import d3_ps4_cutscenes
import d3_ps4_textures
from title_updates import DISC_SHA256, USA_UPDATE_SHA256, update_layout

ROOT = pathlib.Path(__file__).resolve().parents[1]


def saved_pc_option(state, key, legacy, maximum):
    """Read a PC menu selection including the legacy single-value files."""
    text = None
    try:
        for line in (state / "pc-settings.ini").read_text(encoding="utf-8").splitlines():
            name, _, value = line.partition("=")
            if name == key:
                text = value
    except (OSError, UnicodeError):
        pass
    try:
        if text is None:
            text = (state / legacy).read_text(encoding="utf-8")
        value = int(text.strip())
        return value if 1 <= value <= maximum else None
    except (OSError, ValueError):
        return None


def saved_render_scale(state):
    return saved_pc_option(state, "render_scale", "pc-render-scale.txt", 3)


def launch_command(args, extra):
    import rexglue_basic
    game = args.game_dir.resolve()
    _, update, xex = update_layout(game) if args.title_update else (game, None, game / "Default.xex")
    plain = args.basic or args.plain
    host = rexglue_basic.host_dir(bool(args.title_update), plain)
    shadow = getattr(args, "shadow", False)
    side = getattr(args, "shadow_side_by_side", False)
    if shadow:
        host = rexglue_basic.shadow_host_dir(bool(args.title_update), getattr(args, "native_variants", False),
                                             getattr(args, "shared_guest", False))
    elif getattr(args, "native_variants", False):
        host = rexglue_basic.native_host_dir(getattr(args, "shared_guest", False), plain)
    elif getattr(args, "shared_guest", False):
        host = rexglue_basic.shared_host_dir(bool(args.title_update), plain)
    import game_bin
    mode = "shadow" if shadow else "basic" if plain else "normal"
    staged = game_bin.find(game, bool(args.title_update), mode,
                           getattr(args, "native_variants", False), getattr(args, "shared_guest", False))
    command = [str(staged or host / "diablo3"),
               f"--title.game_root={game}", f"--title.entry={xex.relative_to(game).as_posix()}",
               f"--app.user_root={args.state_dir.resolve()}"]
    # 480 MiB can exhaust the title budget during guest thread creation.
    defaults = {"--runtime.title_memory_mb": "0", "--runtime.ignore_thread_affinities": "false"}
    overrides = {arg.split("=", 1)[0] for arg in extra}
    if shadow:
        if side:
            defaults["--shadow.renderer"] = "true"
            defaults["--gpu.driver"] = "vulkan"
        else:
            defaults["--shadow.renderer_only"] = "true"
            defaults["--gpu.driver"] = "null"
    if not plain and getattr(args, "extra_features", False):
        defaults["--pc.extra_features"] = "true"
        # These settings must be in place before the SDK opens the window and GPU.
        state = args.state_dir.resolve()
        scale = saved_render_scale(state)
        if scale and shadow:
            defaults["--shadow.render_height"] = 720 * int(scale)
        if scale and (not shadow or side) and not overrides.intersection({"--gpu.resolution_scale_x", "--gpu.resolution_scale_y"}):
            defaults["--gpu.resolution_scale_x"] = defaults["--gpu.resolution_scale_y"] = scale
        mode = saved_pc_option(state, "window_mode", "pc-window-mode.txt", 2)
        if mode and "--ui.fullscreen" not in overrides:
            defaults["--ui.fullscreen"] = "true" if mode == 2 else "false"
    command.extend(f"{key}={value}" for key, value in defaults.items() if key not in overrides)
    if update:
        command.append(f"--title.update_root={update}")
    return [*command, *extra]


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--extra-features", action="store_true",
                      help="Switch on the optional PC menu settings and read the saved render scale")
    parser.add_argument("--shadow", action="store_true", help="Present using Shadow Vulkan on RexGlue 0.16")
    parser.add_argument("--shadow-side-by-side", action="store_true", help="Show Shadow beside stock Vulkan")
    parser.add_argument("--native-variants", action="store_true", help="Run the native Base and Update host")
    parser.add_argument("--shared-guest", action="store_true", help="Run the shared guest Linux 0.16 build")
    mode.add_argument("--basic", action="store_true", help="Run the Basic build without PC features or Shadow")
    mode.add_argument("--plain", action="store_true",
                      help="Run the build compiled without the optional PC features")
    parser.add_argument("--title-update", choices=["usa"], help="Run the separate verified update build")
    parser.add_argument("--game-dir", type=pathlib.Path, default=ROOT / "game")
    parser.add_argument("--state-dir", type=pathlib.Path,
                        help="Override the user data directory (the update build uses a separate default)")
    parser.add_argument("--button-glyphs", choices=sorted(["xbox", *d3_glyphs.STYLES]),
                        help="Overlay button icons via .spg texture patching (ps4, ps3, xb1, or xbox)")
    parser.add_argument("--ps4-textures", type=pathlib.Path,
                        help="Shadow only: path to base PS4 Diablo III directory or CPKs/ for higher-res textures")
    parser.add_argument("--ps4-cutscenes", type=pathlib.Path,
                        help="Path to base PS4 Diablo III directory or CPKs/ to overlay 1080p .ogv cutscenes")
    args, extra = parser.parse_known_args()
    removed = {"--legacy-sdk", "--probe", "--render-smoke", "--profile", "--player-profile",
               "--username", "--import-ps3-save"}
    for arg in extra:
        if arg.split("=", 1)[0] in removed:
            parser.error(f"{arg.split('=', 1)[0]} is unavailable with RexGlue 0.16")
    if args.shadow or args.shadow_side_by_side:
        if args.basic or args.plain:
            parser.error("Shadow requires Normal or Extras")
        if any(arg.split("=")[0] in {"--gpu.driver", "--shadow.renderer", "--shadow.renderer_only"} for arg in extra):
            parser.error("Use --shadow or --shadow-side-by-side to select the renderer")
        args.shadow = True
    reserved = {"--game_data_root", "--user_data_root", "--title.game_root", "--title.entry",
                "--title.update_root", "--app.user_root"}
    if any(arg.split("=")[0] in reserved for arg in extra):
        parser.error("Use --game-dir, --title-update and --state-dir for 0.16 SDK paths")

    if args.state_dir is None:
        data_home = pathlib.Path(os.environ.get("XDG_DATA_HOME") or pathlib.Path.home() / ".local/share")
        name = "souls-of-the-reaper-update" if args.title_update else "souls-of-the-reaper"
        if args.title_update and not (data_home / name).exists() and (data_home / "souls-of-the-reaper-tu2").exists():
            name = "souls-of-the-reaper-tu2"  # saves created before the folder was renamed
        if args.native_variants:
            name += "-native-shared" if args.shared_guest else "-native"
        elif args.shared_guest:
            name += "-shared"
        name += "-basic-016" if args.basic or args.plain else "-normal-016"
        args.state_dir = data_home / name
    command = launch_command(args, extra)
    if not pathlib.Path(command[0]).is_file():
        if args.shadow:
            variant = "update" if args.title_update else "base"
            flags = " --native-variants" if args.native_variants else ""
            if args.shared_guest:
                flags += " --shared-guest"
            parser.error("Executable missing; run scripts/build_client.py --shadow" +
                         (flags or f" --variants {variant}"))
        if args.native_variants:
            flag = " --shared-guest" if args.shared_guest else ""
            basic = " --basic" if args.basic or args.plain else ""
            parser.error("Executable missing; run scripts/build_client.py --native-variants" + flag + basic)
        if args.shared_guest:
            flag = " --basic" if args.basic or args.plain else ""
            parser.error("Executable missing; run scripts/build_client.py --shared-guest" + flag)
        flag = " --title-update usa" if args.title_update else ""
        if args.basic:
            flag += " --basic"
        elif args.plain:
            flag += " --no-extra-features"
        parser.error("Executable missing; run scripts/build_linux.py" + flag)
    game = args.game_dir.resolve()
    xex = update_layout(game)[2] if args.title_update else game / "Default.xex"
    if not xex.is_file():
        parser.error("Game directory must contain Default.xex (Linux filenames are case-sensitive)"
                     + ("; for update run build_client.py or stage_title_update.py first" if args.title_update else ""))
    expected = USA_UPDATE_SHA256 if args.title_update else DISC_SHA256
    if hashlib.sha256(xex.read_bytes()).hexdigest() != expected:
        if args.title_update and xex.parent == game:
            parser.error(f"The title update is not installed in {game} (there is no update/Default.xex). Add it with: "
                         f"python3 scripts/build_client.py --title-update <Title Update package> --game-dir {game} --variants update")
        parser.error(f"Executable SHA-256 does not match the {args.title_update or 'base-disc'} build; select the matching --title-update and --game-dir")
    try:
        args.state_dir.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        parser.exit(1, f"Cannot create user data directory: {error}\n")
    env = os.environ.copy()
    if args.button_glyphs and args.button_glyphs != "xbox":
        try:
            glyph_paths = d3_glyphs.build(game, args.state_dir / "glyphs", style=args.button_glyphs)
            env["SOTR_GLYPH_ATLAS"] = ";".join(str(p) for p in glyph_paths)
        except (OSError, ValueError) as error:
            parser.exit(1, f"Cannot prepare {args.button_glyphs} button glyphs: {error}\n")
    def _ps4_cache_root(subdir: str) -> pathlib.Path:
        candidate = game / "ps4-cache" / subdir
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            return candidate
        except OSError:
            return args.state_dir / f"ps4-{subdir}"

    if args.ps4_textures:
        if not args.shadow:
            parser.error("--ps4-textures requires --shadow or --shadow-side-by-side")
        try:
            idx_path, ps4_cpks = d3_ps4_textures.ensure_index(
                game / "CPKs", args.ps4_textures, _ps4_cache_root("textures"))
            env["SOTR_PS4_TEXTURES"] = f"{idx_path}|{ps4_cpks}"
        except (OSError, ValueError) as error:
            parser.exit(1, f"Cannot prepare PS4 texture index: {error}\n")
    if args.ps4_cutscenes:
        try:
            overlay = d3_ps4_cutscenes.ensure_overlay(
                game / "CPKs", args.ps4_cutscenes, _ps4_cache_root("cutscenes"))
            if not any(arg.split("=", 1)[0] == "--title.game_vfs_overlay" for arg in extra):
                command.append(f"--title.game_vfs_overlay={overlay}")
        except (OSError, ValueError) as error:
            parser.exit(1, f"Cannot prepare PS4 cutscene overlay: {error}\n")
    try:
        raise SystemExit(subprocess.run(command, cwd=ROOT, env=env).returncode)
    except KeyboardInterrupt:
        raise SystemExit(130) from None
    except OSError as error:
        parser.exit(1, f"Linux launch failed: {error}\n")


if __name__ == "__main__":
    main()
