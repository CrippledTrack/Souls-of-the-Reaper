# Souls of the Reaper

Xbox 360 → PC port of Diablo III built on the [ReXGlue SDK](https://github.com/rexglue/rexglue-sdk) — an AOT recompiler that translates the Xbox 360 PPC binary to native C++, with a Xenia-based kernel HLE.

Linux supports x86-64 and experimental ARM64 builds with Vulkan.
Windows and macOS builds are experimental.

## Getting started

Use the [Tauri launcher](launcher/tauri/README.md) to build from your own
USA Xbox 360 disc image or select a complete game folder. On Linux you can
also [package the launcher as an AppImage](docs/building-the-launcher.md#linux-launcher-only-appimage).

## Build from source

Detailed guides live in [`docs/`](docs/README.md): [building the game](docs/building-the-game.md) and [building the launcher](docs/building-the-launcher.md).

Upstream RexGlue 0.16.0 is a [Git submodule](third_party/rexglue-sdk).
The first 0.16 build initializes it and its dependencies automatically when
the SDK needs building. The build applies [project patches](patches/rexglue-016)
to a separate copy, including the controller keyboard for character names.

Shadow initializes the optional [XenosRecomp submodule](third_party/XenosRecomp)
on demand. The default 0.16 Basic, Normal and Extras builds skip it.

`scripts/build_client.py`, the Tauri launcher and the Linux run script require
[RexGlue 0.16.0](docs/building-the-game.md#linux-builds-with-rexglue-0160).
Build from your disc image, optionally adding `--title-update /path/to/title-update`.
If the game is already staged in `game/`, omit `--iso`.

```sh
python3 scripts/build_client.py --iso /path/to/disc.iso
python3 scripts/run_linux.py
```

Build scripts automatically install playable files under `game/bin/`. The Tauri
launcher and Linux run script prefer those copies. Keep the whole `game/` folder
together when moving it. See [game installations](docs/building-the-game.md#game-installations)
for filenames and variant selection.

The launcher includes Base by default when building Update. Uncheck **Include
Base in the same executable** for Update alone. Combined builds and Shadow on
Windows and macOS are [experimental](docs/building-the-game.md#testing-rexglue-016-on-windows-and-macos).

The matching USA update can also be built separately; see the
[title update setup](port/title_updates/update/README.md).

#### Supported game files and basic builds

Only the USA *Ultimate Evil Edition* disc and the USA Title Update are supported: the build checks
each executable (`Default.xex`) by SHA-256 and refuses anything else, since the recompilation data in
`port/base` and `port/title_updates` is made for those exact files. For each supported executable,
`scripts/title_updates.py` (`EXECUTABLES`) also records what has been verified on top of the game
itself: the optional PC features and the Shadow renderer, which both rely on knowing where things
are in that executable. An executable without both builds in **basic mode**: the plain build (no
optional PC features), compiled without the Shadow renderer, so the launcher offers neither. Pass
`--basic` to `build_client.py` to request this explicitly.

The [Tauri release launcher](launcher/tauri/README.md) supports separate
0.16.0 hosts and [combined Base and Update builds](docs/building-the-game.md#native-normal-and-extras-on-linux).

### Linux (Vulkan)

For a previously extracted disc, build and run directly with the default SDK.

```sh
python3 scripts/build_linux.py --build-sdk --game-dir /path/to/extracted/disc
python3 scripts/run_linux.py --game-dir /path/to/extracted/disc
```

See [building the game](docs/building-the-game.md#linux-builds-with-rexglue-0160) for launch options and saves.

The [optional PC features](port/extra-features.md) add a saved
resolution-scale setting and live window-mode selector to Options > Video, PC wording to the autosave
warning, and ` + Extras` to the launch-screen version label. They are built into
the normal executable and switched on at launch: `--extra-features` on Linux,
`-ExtraFeatures` on Windows, or "Base + Extras" in the launcher. Build with
`--basic` to omit these features entirely.

### Windows

Use [the Windows build guide](docs/building-the-game.md#windows) for
prerequisites. Run the following from the repository root in PowerShell.

```powershell
python scripts/build_client.py --iso C:\path\to\disc.iso
./scripts/run_windows.ps1 -ExtraFeatures
```

### Saves and multiplayer

Keep Base and Update saves separate. To reuse a save directory, select it in
the launcher or pass `--state-dir` on Linux or `-UserDataRoot` on Windows.
See [System Link](docs/building-the-game.md#system-link-with-rexglue-0160)
for discovery, player identities and firewall settings.

## Credits

- [ReXGlue SDK](https://github.com/rexglue/rexglue-sdk) — recompiler + runtime (based on [Xenia](https://xenia.jp/))
- [XenosRecomp](https://github.com/hedge-dev/XenosRecomp) by hedge-dev and contributors — the shader converter the Shadow renderer uses to turn the game's Xbox 360 shaders into host shaders (MIT License)
