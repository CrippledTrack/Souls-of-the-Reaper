# Building the game

The game is an AOT recompilation of the Xbox 360 executable. The
build uses the pinned [RexGlue 0.16.0 submodule](../third_party/rexglue-sdk).

1. Extract the disc image into `game/` (verifying `Default.xex`).
2. Optionally stage Title Update as a small overlay in `game/update/`.
3. Prepare and install the pinned SDK under `tools/` (one-time).
4. Generate guest code with RexGlue.
5. Compile under `port/out/build/` and stage runtime files under the chosen game folder’s `bin/` directory.

Every step is skipped when its output already exists, so an interrupted build can be resumed with the same command. Budget roughly 15 GiB of disk for a first build with update, and 12+ minutes for the first SDK build and codegen.

## Inputs

- **Disc image**: USA Ultimate Evil Edition (`.iso`). Or an already-extracted folder holding `Default.xex` and `CPKs/` (the filename must be exactly `Default.xex`), passed as `--game-dir` instead of `--iso`.
- **Title update** (optional): the USA update package.

## Testing RexGlue 0.16 on Windows and macOS

These launcher paths are experimental. Use a checkout containing the 0.16
submodule and build scripts. The Build panel and `scripts/build_client.py`
build the pinned SDK automatically. Supply the USA disc and update in the
launcher or use an already staged game folder.

- Windows x64 needs the tools listed [below](#windows). For Shadow, install
  the Vulkan SDK and keep LLVM’s `llvm-nm` and `clang-cl` on PATH.
- macOS needs Xcode 26 command line tools (Apple Clang 17+), CMake 3.25+,
  Ninja, Git, Python 3, the Vulkan loader and MoltenVK. Shadow also requires
  a device supporting the renderer’s Vulkan features.

With the game and update already extracted, these commands build a combined
executable for each mode. On Windows use `python` if needed.

```sh
python3 scripts/build_client.py --native-variants --shared-guest --basic
python3 scripts/build_client.py --native-variants --shared-guest
python3 scripts/build_client.py --native-variants --shared-guest --shadow
```

The launcher looks under `game/bin/windows-x64/` for `diablo3.exe`,
`diablo3-basic.exe` and `diablo3-shadow.exe`. On macOS it looks under
`game/bin/macos-arm64/` or `game/bin/macos-x86_64/` without the `.exe` suffix.
Use **Game Version** to test Base and Update separately. With the Normal and
Shadow builds present, try **Renderer → Shadow** and **Side by side**.
The comparison uses Vulkan for the standard window, including on Windows.
Shared guest builds with separate executables remain Linux-only.

## Windows

### Requirements

- Windows 10/11 x64
- Visual Studio 2022 (Community is fine) with the **C++** and **CMake** workloads
- LLVM/Clang **22+** (`C:\Program Files\LLVM\bin` is found automatically)
- Git and Python 3
- Ninja (shipped with the Visual Studio CMake workload)

On Windows the build client searches the default LLVM and Visual Studio 2022
Community folders. For other editions put CMake and Ninja on PATH.

### One command (from the disc image)

```powershell
python scripts\build_client.py --iso C:\path\to\disc.iso --title-update C:\path\to\title-update-package
```

Drop `--title-update` for a base-only build. `--variants base,update,base-plain,update-plain` selects which executables to compile (`-plain` omits the optional PC features). `--check` validates inputs and lists the remaining steps without building.

### Run

The launcher and `scripts/run_windows.ps1` read the staged 0.16 build records
in `game/bin/windows-x64/`. The script defaults to Direct3D 12. For Vulkan
choose `-Backend vulkan` and optionally `-VulkanPath fsi` on hardware with
fragment shader interlock. Use the launcher for Shadow.

```powershell
./scripts/run_windows.ps1 -ExtraFeatures
./scripts/run_windows.ps1 -TitleUpdate usa -Backend vulkan
./scripts/run_windows.ps1 -Plain
```

The script prefers the launcher's existing save directory and retains its
previous Documents folder fallback, including `diablo3-tu2`. Pass
`-UserDataRoot` to choose a directory explicitly.

## Cross-compile Windows x64 on Linux

This experimental path uses Linux x86-64, Clang 22 or newer, LLD, LLVM's
archive and resource tools, CMake 3.25+, Ninja, Git, Bash, Python 3 and Wine.
Install `msitools` and `gcab` for SDK extraction. Start with the Base disc
extracted in `game/`. Run these commands from the repository root.

[msvc-wine](https://github.com/mstorsjo/msvc-wine) installs the Microsoft
headers, libraries and FXC shader compiler. Review the Microsoft license when
prompted. Keep these tools local and outside distributed game packages.

```sh
git clone https://github.com/mstorsjo/msvc-wine.git tools/msvc-wine
git -C tools/msvc-wine checkout 38ecd7f1e1d8a0d247e68e1c35499ae089b4fe02
python3 tools/msvc-wine/vsdownload.py --architecture x64 --dest tools/msvc
mkdir -p port/out
WINEPREFIX="$PWD/port/out/wine-fxc" tools/msvc-wine/install.sh tools/msvc
```

For an existing installation, set `SOTR_MSVC_ROOT` to the folder containing
`bin/x64/msvcenv.sh`. Put CMake, Ninja, LLVM and Wine on PATH, then run

```sh
python3 scripts/build_client.py --target windows-x64 --basic --check
python3 scripts/build_client.py --target windows-x64 --basic
python3 scripts/run_wine.py --basic
```

The first build prepares the native Linux RexGlue tool for code generation
and a separate Windows SDK in `tools/rex016-windows-x64/`. Clang and LLD
cross-compile the game. Wine runs FXC for Direct3D shaders during the SDK build.
The game executable is `game/bin/windows-x64/diablo3-base-basic.exe`. Keep
its DLLs and build record together. Windows and Linux use separate build
trees but share the generated sources, so finish one build before starting
another.

With the USA title update staged, build Normal and Extras together. One
`game/bin/windows-x64/diablo3.exe` handles both titles and modes.
Pass the build flags to the runner to require that exact executable even
if you have also built individual titles.

```sh
python3 scripts/build_client.py --target windows-x64 --native-variants --shared-guest
python3 scripts/run_wine.py --native-variants --shared-guest
python3 scripts/run_wine.py --native-variants --shared-guest --extra-features
python3 scripts/run_wine.py --native-variants --shared-guest --title-update usa
python3 scripts/run_wine.py --native-variants --shared-guest --title-update usa --extra-features
```

### Shadow under Wine

The combined Shadow build also needs `llvm-nm` and an x64 Windows Vulkan
import library. CMake looks for Wine's `x86_64-windows/libvulkan-1.a` in
standard system directories. Alternatively, point `VULKAN_SDK` at a Windows
Vulkan SDK containing `Lib/vulkan-1.lib`.

```sh
python3 scripts/build_client.py --target windows-x64 --native-variants --shared-guest --shadow
python3 scripts/run_wine.py --shadow --native-variants --shared-guest --keyboard
python3 scripts/run_wine.py --shadow --native-variants --shared-guest --keyboard --title-update usa --extra-features
```

The first Shadow build prepares XenosRecomp in `port/out/xenosrecomp-windows-x64/`.
Keep `game/bin/windows-x64/xenosrecomp/` beside `diablo3-shadow.exe`. It holds
the Windows shader converter, both DXC libraries and `shader_common.h`.
Shadow uses its own Vulkan presenter. On a fresh cache some draws may be
missing while shaders convert. Check the log for `shadow_shaders: up to date`.

### Experimental Windows ARM64 builds

Use the same Linux x86-64 build host and msvc-wine checkout as above. Install
the ARM64 libraries alongside x64 in a separate directory. The Windows SDK
shader compiler runs on the build host.

```sh
python3 tools/msvc-wine/vsdownload.py --architecture x64 arm64 --dest tools/msvc-arm64
mkdir -p port/out
WINEPREFIX="$PWD/port/out/wine-fxc" tools/msvc-wine/install.sh tools/msvc-arm64
python3 scripts/build_client.py --target windows-arm64 --basic --check
python3 scripts/build_client.py --target windows-arm64 --basic
```

An existing `SOTR_MSVC_ROOT` must contain `bin/arm64/msvcenv.sh`. The build
uses `tools/rex016-windows-arm64/` and applies the extra SDK patches under
`patches/rexglue-016/windows-arm64/` only to the ARM64 cross-build workspace.
With the USA update installed, build the combined Normal and Extras host or
add `--shadow` to build the combined Shadow host. Both reuse the same guest
objects.

```sh
python3 scripts/build_client.py --target windows-arm64 --native-variants --shared-guest
python3 scripts/build_client.py --target windows-arm64 --native-variants --shared-guest --shadow
```

ARM64 Shadow uses `llvm-nm` and `llvm-dlltool` to route hooks and generate
Vulkan imports from the SDK headers. The first converter build downloads
[Microsoft DXC v1.10.2611](https://github.com/microsoft/DirectXShaderCompiler/releases/tag/v1.10.2611)
and verifies its SHA-256. For offline builds, place `dxc_2026_11_26.zip` in
`port/out/xenosrecomp-windows-arm64/` beforehand. The Windows SDK copy
lacks SPIR-V support and the older bundled ARM64 compiler fails on some
pixel shaders. Keep the staged `xenosrecomp/` folder beside `diablo3-shadow.exe`.

On an ARM64 Linux test machine, keep `game/Default.xex`, `game/CPKs/` and
the complete `game/bin/windows-arm64/` together. Copy `scripts/run_wine.py`,
`scripts/cross_windows.py`, `scripts/game_bin.py` and `scripts/title_updates.py`
into the same relative locations. With native ARM64 Wine on PATH, run
`python3 scripts/run_wine.py --basic --keyboard`. The runner selects the
Windows binary matching the Linux machine architecture. For Shadow, use

```sh
python3 scripts/run_wine.py --shadow --native-variants --shared-guest --keyboard
```

Add `--extra-features` for Extras or `--title-update usa` for the update.
The latter requires the matching `game/update/` directory on the test machine.

On the A18 Pro test system, the Linux kernel uses 16 KiB pages. Wine
reports 4 KiB to the application, but it still needs aligned shared file
mappings. The ARM64 patch uses RexGlue's in-code physical offset for the
`0xE0000000` view. This allows the same Windows executable to run directly
under native Wine without a 4 KiB VM. Native Windows ARM64 remains untested.

To reproduce the local Wine runtime build on ARM64 Linux with Clang, LLD,
LLVM, standard build tools and the X11, audio and Vulkan development files
installed, run these commands in the test directory on the ARM machine.

```sh
git clone https://github.com/wine-mirror/wine.git wine
git -C wine checkout 4b6832c74120862389b8a273a68a00efd1fbc288
mkdir -p wine-build
(cd wine-build && ../wine/configure --enable-win64 --prefix="$PWD/../wine-install" && make -j6 install-lib)
PATH="$PWD/wine-install/bin:$PATH" python3 scripts/run_wine.py --basic --keyboard
```

### Wine test settings

The Wine runner defaults to Vulkan. On hybrid graphics systems, use
`--vulkan-device 1` if the second GPU in the RexGlue log drives the display.
Add `--keyboard` for keyboard controller emulation with Space for A and
Backspace for B. The runner keeps a separate Wine prefix, logs and test
saves under `port/out/wine-game/`. Cleaning `port/out/` removes these saves.
Pass `--user-root DIR` to override the save and log directory for a run.
Testing under Wine does not validate native Windows drivers or the installer.

## Linux

### Game installations

After a successful game build, the Python build scripts copy the executable
and its runtime dependencies into the selected game folder. Repeating a build
restores missing files even when Ninja skips linking. Code generation alone
and asset-free probes skip installation. Keep `port/out/build/` for incremental
compilation. The installed game can run independently of that directory.

Linux x86-64 uses `game/bin/linux-x64/`. Linux ARM64 uses `game/bin/linux-arm64/`.
The examples below show x86-64 paths. Both architectures use the same filenames.

| Linux build | Normal and Extras executable |
| --- | --- |
| Single title | `diablo3-base` or `diablo3-update` |
| `--shared-guest` | `diablo3-base-shared` or `diablo3-update-shared` |
| `--native-variants` | `diablo3-native` |
| `--native-variants --shared-guest` | `diablo3` |

Append `-basic` for Basic and `-shadow` for Shadow. All Linux 0.16 hosts
in one folder share the libraries beside them. Keep those libraries, the
`*.rexglue-0.16.0.json` records and Shadow's `xenosrecomp/` together when
moving the game. The standalone launcher's Development builds use a separate
`development/` folder. Separate full update folders get their own `bin/`.

The launcher and Linux run script prefer the most recently staged matching
host and fall back to the build tree. Passing `--native-variants` or
`--shared-guest` to the run script selects that exact combination and keeps
its existing save directory convention. Saves stay outside `game/bin/`.

### Linux builds with RexGlue 0.16.0

Linux game builds, launches and SDK status checks use the
[upstream SDK submodule](../third_party/rexglue-sdk) by default. This matches
the Tauri Build panel. A plain build targets Base with Vulkan, with PC
features available through `--extra-features` at launch. Shadow,
native variants and shared compilation remain optional.

The first Linux build initializes `third_party/rexglue-sdk` and its nested
dependencies automatically. To fetch them ahead of time, run
`git submodule update --init --recursive -- third_party/rexglue-sdk`.
The build copies tracked files from the SDK and its nested dependencies to
`port/out/sdk-016-patched/source`. It applies [the 0.16 patches](../patches/rexglue-016)
there in filename order, builds in `port/out/sdk-016-patched/build` and installs
in `tools/rex016-install`. The submodule stays clean. To add a patch, use paths
relative to the SDK root with `a/` and `b/` prefixes. An incompatible patch
stops the build before installation and reports its filename.

The launcher and `build_client.py` check the revision and SHA-256 of every patch.
Adding, changing or removing a patch marks an existing install stale. With
`build_linux.py`, pass `--build-sdk` to refresh it. External SDK prefixes
are trusted as supplied and must provide their own patches.

For character names, use the D-pad or left stick to highlight a key and A to
select it. B deletes, X inserts a space, Y toggles caps, Start accepts and Back
cancels. You can also click keys or type in the text field and press Enter.

When building the SDK, the scripts stop if the checkout has local edits.
For a development SDK, supply `--sdk-prefix /path/to/installed/sdk`. The SDK
and game compiler must use matching C++ standard library versions.
`--sdk-source` selects a separate checkout of the pinned revision.
`--no-sdk-download` requires an already installed SDK.

Git builds read the SDK revision from the parent repository's index, even
before submodule initialization. When upgrading, stage the new submodule
revision and update [the fallback lock](../port/basic/rexglue.lock.json)
for source archives and launcher detection without Python. CI checks that
the two agree.

Default save directories now end in `-normal-016` or `-basic-016`. To continue
an existing character, copy the corresponding 0.15 user directory to the new
location before first launch, or select the existing directory with
`--state-dir` or the launcher's user data setting. Keep Base and Update saves
separate. The first launch rebuilds graphics pipelines.

Build both versions from staged game files. On a first build add
`--iso "/path/to/disc.iso" --title-update "/path/to/package"`. Use
`--variants base` for the disc alone.

```sh
python3 scripts/build_client.py --variants base,update
python3 scripts/run_linux.py
python3 scripts/run_linux.py --extra-features
```

Add `--title-update usa` to either run command for the update. Normal and Extras
share an executable and user data directory per game version. F11 toggles
fullscreen. Extras adds render scale and window mode to Video options, PC
autosave wording and the Extras version label. The run script reads the saved
options before the SDK creates the window and graphics driver. To choose button
art, pass `--pc.button_glyphs=xbox`, `playstation` or `auto` with Extras.

For a baseline without the PC hooks, add `--basic` to the build command and
run `python3 scripts/run_linux.py --basic`. The separate Basic hosts are
`game/bin/linux-x64/diablo3-base-basic` and `game/bin/linux-x64/diablo3-update-basic`.
Both hosts reuse the generated guest objects. Basic has separate user data.

#### Experimental Shadow renderer on Linux

The first Shadow build initializes the optional [XenosRecomp submodule](../third_party/XenosRecomp)
and its nested dependencies. Basic, Normal and Extras on RexGlue 0.16 skip
this download. Git skips the converter during a general recursive update.
To prefetch only the converter and its dependencies, run
`git submodule update --init --checkout --recursive -- third_party/XenosRecomp`.
RexGlue and XenosRecomp share [isolated patch handling](../scripts/isolated_patches.py)
and have separate build directories and stamps. See the
[converter guide](../experiments/gpu-layer/README.md#building-the-shader-converter).

In the [Tauri launcher](../launcher/tauri/README.md#shadow-renderer-on-linux),
enable **Optional PC features** and **Shadow renderer (experimental)** in
the Build panel, then select **Shadow** under **Renderer**. Shadow requires
a Vulkan 1.3 driver, Vulkan loader and development headers for Vulkan, X11 and
Wayland. The SDK submodule also supplies Vulkan headers. With game data staged,
run the following commands from the repository root.

```sh
python3 scripts/build_client.py --shadow --variants base,update
python3 scripts/run_linux.py --shadow
python3 scripts/run_linux.py --shadow --title-update usa --extra-features
```

Use `--variants update` or `--variants base` to build just one. Each
Shadow host reuses the generated guest objects of its corresponding
single-title build and the Normal user directory for that title. Use
`--state-dir` for isolated saves. The build stages XenosRecomp beside the
executable. The first launch converts shaders into `shader_cache` under the
user directory. The window can stay dark briefly during conversion.

- `--shadow` presents in the game window. RexGlue's null GPU driver still
  processes guest commands. Shadow handles drawing and presentation.
- `--shadow-side-by-side` runs stock Vulkan in the game window and Shadow in
  a second window. F9 saves only Shadow's output in `shadow_compare`.
- Add `--shadow.render_height=1080` to override the render height or
  `--hid.mnk_mode=true` for keyboard and mouse controller emulation.
  Extras uses the saved render scale unless overridden.

For **one Shadow executable with shared Base and Update functions**, use
the same flags when building and running. The SDK selects the guest image
from the executable digest. The second launch below runs Update with Extras.

```sh
python3 scripts/build_client.py --shadow --native-variants --shared-guest
python3 scripts/run_linux.py --shadow --native-variants --shared-guest
python3 scripts/run_linux.py --shadow --native-variants --shared-guest --title-update usa --extra-features
```

| Flags alongside `--shadow` | Output under `game/bin/linux-x64/` |
| --- | --- |
| `--native-variants --shared-guest` | `diablo3-shadow` |
| `--native-variants` | `diablo3-native-shadow` |
| `--shared-guest` | `diablo3-{base,update}-shared-shadow` |

All three modes require both titles. Each uses the corresponding Normal
build's default save directories, still separate for Base and Update.
Replace `--shadow` with `--shadow-side-by-side` at launch to compare output.
Shadow is available for Normal and Extras. The
[renderer notes](../experiments/gpu-layer/RENDERING.md) also describe the
legacy implementation and its older option names.

#### Local profiles

Rebuild the game and its runtime with [the local profile patch](../patches/rexglue-016/user-profiles.patch)
before choosing a profile. Older runtimes ignore the selection and use their
default identity. The launcher lists profiles from the selected save root.
Use **Manage Profiles** to create or rename a player, then choose **Profile**
before pressing Play. Select **Choose in game** to prompt Player 1 at startup.
The first active controller takes Player 1.

At the main menu, press **A** on another controller to join as Player 2, 3 or 4.
Use the D-pad and **A** to choose an unused profile or **+ New profile**.
You can also use the arrow keys and Enter. Each player loads and saves their
own heroes and title settings. Signed-in profiles stay assigned until you
exit the game. Restart to change assignments.

Names are UTF-8 labels of up to 15 bytes in `profiles/<XUID>.name`.
The 16-digit XUID identifies the save folder. Renaming keeps the same XUID.
Existing unnamed save folders acquire labels when listed. No saves are moved.
The runtime prefers `394F07D4/profile/<XUID>` for title settings and continues
using existing stock `User` or numbered `UserN` directories when appropriate.

Direct launches can supply `SOTR_PROFILE` (the existing 16-digit hex XUID)
and `SOTR_USERNAME` (display name). The launcher resolves these together.
Use `SOTR_PROFILE=ingame` to open the picker at startup instead.
Starting the launcher with a numbered `SOTR_SYSTEMLINK_INSTANCE` bypasses the
local selector and keeps that instance's original save identity.

On Linux, `python3 tests/test_local_profiles.py` exercises the built SDK with
temporary save containers. It also checks title settings when the disc executable is available.

#### System Link with RexGlue 0.16.0

Use the same game revision on both computers. Linux ARM64 and x86-64 have
been tested together with Update and Extras. The SDK build applies
[`system-link.patch`](../patches/rexglue-016/system-link.patch) automatically.
External SDK installations need the patch too.

1. Start the game on a trusted LAN. Leave the primary computer's profile
   unchanged. For a separate player on the second computer, launch with
   `SOTR_SYSTEMLINK_INSTANCE=2 ./launcher/tauri/src-tauri/target/release/sotr-launcher`.
   The number (1–65535) selects a separate user and save directory. Keep the
   same number to see that user's heroes. Unset it to return to the original
   profile.
2. On both computers, open Network Settings from the main menu (Back on the
   controller or Z on the keyboard) and select **System Link**.
3. Leave the host at the main menu. On the other computer, select **Find
   Game** and join the host. Once both heroes appear, start the game on
   the host.

Discovery uses IPv4 broadcast by default. If replies are filtered, set
`SOTR_SYSTEMLINK_PEER` to the **other** computer's IPv4 address on each
machine before starting the launcher. This replaces broadcast discovery
with direct discovery on the same subnet. On a computer with multiple
interfaces, `SOTR_SYSTEMLINK_ADDRESS` selects its **own** LAN address.
If a firewall blocks discovery or gameplay, allow inbound UDP 11000
(guest port 1000) and UDP 1200 from the trusted LAN only. Traffic is
unencrypted. Keep the firewall enabled and avoid forwarding these ports.

To test discovery and replies without sending packets on the physical LAN,
run these commands after building the project SDK on Linux. The test
requires iproute2 and permission to create user and network namespaces.

```sh
cmake -S port/out/sdk-016-patched/source -B port/out/sdk-016-patched/build -DREXGLUE_BUILD_TESTS=ON
cmake --build port/out/sdk-016-patched/build --target unit_tests
sh tests/system_link_lan.sh
```

#### Linux audio with RexGlue 0.16.0

Basic, Normal and Extras request 256 sample frames from SDL per callback
(about 5.3 ms at 48 kHz). This matches the guest mixer period. The device
may choose a different interval. An existing `SDL_AUDIO_DEVICE_SAMPLE_FRAMES`
environment variable takes precedence. For a device that struggles with the
short interval, try 512 for one launch.

```sh
SDL_AUDIO_DEVICE_SAMPLE_FRAMES=512 python3 scripts/run_linux.py --native-variants --shared-guest
```

Normal and Extras accept `--pc.audio_stats=true` to log stream count, queue
depth, underruns, average queue latency and channel count twice a second.
The underrun counter includes the silent interval before the first samples
arrive. Watch for increases during playback. The SDK setting
`--apu.max_queued_frames` controls the guest queue separately.

#### Checking character creation on RexGlue 0.16.0

Basic and PC hosts use the stock 0.16.0 SDL driver. It queues event polling
without waiting on the UI while holding the input lock, so closing an XAM
dialog no longer needs a project-specific driver wrapper.

To test on Base and Update, use a disposable `--app.user_root` for each run.
Create a hero, enter a name and press Enter. Open Switch Hero from the main
menu and check that the new name appears and navigation works. Repeat after
canceling the name dialog and dismissing any blank-name message.

#### Native variant prototype for Linux Basic

With Base and the USA update staged, use the stock 0.16.0 variant mechanism
to build one executable. This path needs LLVM's `ld.lld` on PATH.

```sh
python3 scripts/build_client.py --basic --native-variants
python3 scripts/run_linux.py --basic --native-variants
python3 scripts/run_linux.py --basic --native-variants --title-update usa
```

Both commands run `game/bin/linux-x64/diablo3-native-basic`. The run script
selects the game entry and update mount. RexGlue then checks the executable's
section digest and logs the selected variant. Each release has a separate
default user data directory. For a separately staged update folder, also pass
`--game-dir /path/to/update-folder` when launching Update.

The build generates a local manifest and named function and address tables
from the existing version profiles. By default, both guest trees under
`port/basic/generated/native/` compile in full. To compile matching functions
once inside the same executable, add `--shared-guest` to both commands.
This combination requires Python 3.9 or newer.

```sh
python3 scripts/build_client.py --basic --native-variants --shared-guest
python3 scripts/run_linux.py --basic --native-variants --shared-guest
python3 scripts/run_linux.py --basic --native-variants --shared-guest --title-update usa
```

The combined executable lives at `game/bin/linux-x64/diablo3-basic`.
RexGlue generates both variants in one invocation. Matching runs alongside
compilation of the image metadata. Named functions stay private to each
release. When RexGlue attaches a title, the shared functions use that title's
return addresses, integer operands, code bounds and version-specific call
targets. Basic keeps a separate user data directory.

#### Native Normal and Extras on Linux

With both versions staged, omit `--basic` to build the PC host. The same
executable serves Base and Update, with Extras enabled at launch.

```sh
python3 scripts/build_client.py --native-variants --shared-guest
python3 scripts/run_linux.py --native-variants --shared-guest
python3 scripts/run_linux.py --native-variants --shared-guest --extra-features
python3 scripts/run_linux.py --native-variants --shared-guest --extra-features --title-update usa
```

The PC executable is `game/bin/linux-x64/diablo3`.
To also link Basic in the same build, add
`--variants base,update,base-plain,update-plain` to the build command.
Both hosts reuse the same guest objects. The PC hooks compile once against
RexGlue's named functions and addresses. Each release keeps its own code
signatures and structure offsets. Normal leaves Extras disabled and forwards
the hooks to the selected release's originals. To compile both guest trees
independently in one PC host, omit `--shared-guest` from the build and launch
commands. That executable lives in `game/bin/linux-x64/diablo3-native`.

The Tauri launcher checks **Include Base in the same executable**
by default when **Title Update** is selected. Uncheck it to build only Update.
The launcher can also discover separate builds. The Renderer row appears when Shadow is installed. Apple Silicon testing on 0.16.0 is pending.

#### Apple Silicon Basic benchmark

For a benchmark that excludes SDK compilation, use an existing ARM64 RexGlue
0.16.0 install containing `bin/rexglue` and the staged Base and USA update
folders above. Omit `--sdk-prefix` for an automatic SDK build.

```sh
python3 scripts/build_client.py --basic --native-variants --shared-guest \
    --sdk-prefix "$PWD/sdk/mac-arm64" --jobs 6 --regenerate
```

Apple Clang and the Apple linker use a Mach-O alias list for shared functions.
The executable goes in `game/bin/macos-arm64/diablo3-basic`.
For a clean benchmark, use a fresh source tree with no generated files or
build outputs. Keep the game and SDK outside that tree and pass their paths
with `--game-dir` and `--sdk-prefix`. The `--regenerate` flag alone reruns
code generation and allows Ninja to reuse unchanged objects.

#### Shared guest builds for Basic, Normal and Extras

With both game versions staged, Linux users can compile matching guest functions
once and link two executables. This requires Python 3.10 or newer and LLVM's
`ld.lld` in addition to the usual Linux build tools.

```sh
python3 scripts/build_client.py --shared-guest
python3 scripts/run_linux.py --shared-guest
python3 scripts/run_linux.py --shared-guest --extra-features
```

Add `--title-update usa` to either run command for Update. Normal and Extras
share the PC executable and settings for each title. Add `--basic` to the
build and run commands for Basic. To link both host types in a single build,
use `python3 scripts/build_client.py --shared-guest --variants base,update,base-plain,update-plain`.
Each title's Basic and PC hosts reuse the same guest objects. The PC hooks
remain version-specific so calls to the original implementations work.

With at least two jobs, both stock 0.16.0 code generators run concurrently.
The matcher compares generated C++ after accounting for local labels, calls,
return addresses and selected integer operands. It processes files in parallel
and preserves their order so the generated tables stay consistent across job
counts. The reported match rate includes parameterized functions.

Ninja compiles initialization and registration while matching runs. Each
executable registers functions by walking its own SDK mapping table. The
build checks the addresses, targets and order against the generated registration
calls before linking. Each title keeps its own linker aliases, operands and
indirect call bounds. Unmatched functions compile in batches per title.

The first build creates a separate object cache under
`port/out/build/linux-shared-016/`. Keep that directory for incremental builds.
Both executables contain the shared code, so the saving is in compilation work.
The `base/` and `update/` directories contain Basic, with the PC executables
in their respective `normal/` subdirectories. Shared builds use separate default
user data directories from standard builds. Add `--shadow` for the optional
[Shadow host](#experimental-shadow-renderer-on-linux). Omit
`--shared-guest` for standard builds or to build a single title.

#### Incremental Base and Update builds

Run the same command again after edits. To build all four executables in one pass, use
`python3 scripts/build_client.py --variants base,update,base-plain,update-plain`.
Leave out any variants you do not need. Extras is a runtime option of the Normal executable.

The first build compiles the translated guest code once per title. Base and Update
have different code layouts and hook addresses, so they keep separate guest objects
and versions of `pc_features.cpp`. Within each title, Basic and Normal link the same
guest objects. Even with `--regenerate`, the script requests code generation only
once per title in that invocation.

Both titles use the same SDK and share host libraries under
`port/out/build/linux-host-016/`. Editing `pc_startup.cpp` or
`pc_features_storage.cpp` recompiles the changed file once and relinks the requested
Normal executables. Editing `main.cpp` compiles it once per requested host type
because Basic omits the PC features. Keep the build directories and
`port/basic/generated/` between runs to preserve incremental builds.

The run script disables the SDK's 480 MiB title cap to avoid thread allocation
failures and honors guest thread affinities. Override either setting with
`--runtime.title_memory_mb=N` or `--runtime.ignore_thread_affinities=true`.
Guest cache drives are temporary.

### Requirements

- Linux x86-64 or ARM64 (experimental), Python 3
- Clang 20+, CMake 3.25+, Ninja, Git
- The SDK's development packages (SDL/Vulkan/X11/Wayland-related; see the SDK repository for your distribution)
- A Vulkan driver

Use `--cmake /path/to/cmake` if CMake is not on `PATH`. The CPU baselines are x86-64-v2 and ARMv8-A.

#### Linux ARM64

Use a native AArch64 Python and Clang with the 0.16 SDK. The same build and
run commands apply. The launcher and run script look under `game/bin/linux-arm64/`
and use build trees starting with `linux-arm64-`. Keep separate checkouts
for ARM64 and x86-64 if you build on both machines. Each checkout contains
its own SDK installation and CMake caches.

For Shadow, the pinned converter lacks Linux ARM64 DXC binaries. Install a
native DXC with SPIR-V support (on Arch Linux ARM, `directx-shader-compiler`).
For a custom install, set `SOTR_DXC_LIB_DIR` to the folder containing both
`libdxcompiler.so` and `libdxil.so`. The build copies the libraries into the
isolated converter workspace and stages them beside XenosRecomp. Basic,
Normal and Extras builds without Shadow skip DXC.

Run `python3 scripts/build_client.py --print-sdk-status` to check the default
SDK install. Add `--shadow` to include XenosRecomp.

## Troubleshooting

- **`SHA-256 mismatch` / `Default.xex missing`**: only the unmodified USA Ultimate Evil Edition disc (and USA update) is supported at this time.
- **Interrupted SDK build** — rerun `scripts/build_client.py`. Resolve local submodule edits first. Patches are applied to an isolated copy.
- **Interrupted disc or update extraction**: rerun the same command. Partly written files (`*.part`) are resumed; a file whose content differs from the disc is reported and left alone.
- **Stale generated code** — pass `--regenerate` to force RexGlue to regenerate the selected titles.
- **Tests** — run `python3 -m unittest discover -s tests`.
