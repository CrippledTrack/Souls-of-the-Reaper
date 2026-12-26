# Building the game

The game is an AOT recompilation of the Xbox 360 executable. The
[stock Linux build](#linux-builds-with-rexglue-0160) uses the RexGlue submodule.
The older patched builds use [a separate SDK pin](../port/base/rexglue.lock.json).

1. Extract the disc image into `game/` (verifying `Default.xex`).
2. Optionally stage Title Update as a small overlay in `game/update/`.
3. Prepare and install the selected SDK under `tools/` (one-time).
4. Generate guest code with RexGlue. Older builds also apply hand patches with `scripts/apply_generated_patches.py`.
5. Compile the game into `port/out/build/<variant>/`.

Every step is skipped when its output already exists, so an interrupted build can be resumed with the same command. Budget roughly 15 GiB of disk for a first build with update, and 12+ minutes for the first SDK build and codegen.

## Inputs

- **Disc image**: USA Ultimate Evil Edition (`.iso`). Or an already-extracted folder holding `Default.xex` and `CPKs/` (the filename must be exactly `Default.xex`), passed as `--game-dir` instead of `--iso`.
- **Title update** (optional): the USA update package.

## Windows

### Requirements

- Windows 10/11 x64
- Visual Studio 2022 (Community is fine) with the **C++** and **CMake** workloads
- LLVM/Clang **22+** (`C:\Program Files\LLVM\bin` is found automatically)
- Git and Python 3
- Ninja (shipped with the Visual Studio CMake workload)

`scripts/build_windows.py` adds the default install folders of Clang, CMake and Ninja to `PATH` if they are missing. It stops with `Not found on PATH: ...` if something is still unavailable. Run it from a regular PowerShell; Visual Studio's folder is only searched at the default `2022\Community` location, so for other editions put CMake and Ninja on `PATH` yourself.

### One command (from the disc image)

```powershell
python scripts\build_client.py --iso C:\path\to\disc.iso --title-update C:\path\to\title-update-package
```

Drop `--title-update` for a base-only build. `--variants base,update,base-plain,update-plain` selects which executables to compile (`-plain` omits the optional PC features). `--check` validates inputs and lists the remaining steps without building.

### Step by step

If you already have an extracted disc in `game\`:

```powershell
python scripts\build_windows.py --build-sdk --game-dir game
```

- `--build-sdk` clones, patches and builds the SDK (`tools\rexglue-sdk-win`, installed to `tools\rexglue-install-win`). Omit it on later builds. Each run resets the checkout to the pinned commit before patching, so local edits there are discarded.
- `--skip-codegen` reuses generated sources, for when only host code (`port\src`) changed. It fails if they were generated from a different executable, manifest, `config/*.toml`, SDK commit or code-generator patch (recorded in `port\generated\<variant>\codegen-inputs.json`).
- `--title-update usa` builds the update executable (needs the staged overlay, see the [update guide](../port/title_updates/update/README.md)).
- `--no-extra-features` compiles without the optional PC features.
- `--jobs N` sets build parallelism (default: CPU count).

Output: `port\out\build\win-amd64-relwithdebinfo\diablo3.exe`

The SDK is patched with `patches/common/*`, `patches/systemlink/*` and `patches/windows/*`. The Direct3D 12 and Vulkan renderers are compiled into the same executable and chosen at launch.

### Run

```powershell
pwsh -File scripts\run_windows.ps1 -ExtraFeatures
```

Useful flags: `-Backend vulkan` (default is Direct3D 12), `-VulkanPath fsi|host`, `-VulkanDevice N`, `-Username "Name"` (max 15 characters). Saves go to `Documents\diablo3`.

## Linux

### Linux builds with RexGlue 0.16.0

Select the [stock SDK submodule](../third_party/rexglue-sdk) with `--rexglue-016`.
The launcher always supplies this flag. Its Build panel is currently Linux-only.
The shared guest prototype selects this SDK automatically. Other command-line builds
without the flag still use the patched SDK.
The 0.16.0 hosts use Vulkan and skip Shadow, XenosRecomp, and the patched SDK's
profile and networking extensions.

The first Linux build initializes `third_party/rexglue-sdk` and its nested
dependencies automatically. To fetch them ahead of time, run
`git submodule update --init --recursive -- third_party/rexglue-sdk`.
The build uses `port/out/sdk-016-submodule` for CMake and installs the SDK in
`tools/rex016-install`. Existing installs at the pinned revision remain valid.
The old `tools/rexglue-sdk-016` checkout can stay in place.

When building the SDK, the scripts stop if the checkout has local edits.
For a development SDK, supply `--sdk-prefix /path/to/installed/sdk`. The SDK
and game compiler must use matching C++ standard library versions.
`--sdk-source` selects a separate checkout of the pinned revision.
`--no-sdk-download` requires an already installed SDK.

Git builds read the SDK revision from the parent repository's index, even
before submodule initialization. When upgrading, stage the new submodule
revision and update [the fallback lock](../port/basic/rexglue.lock.json)
for source archives and launcher detection without Python. CI checks that
the two agree. Shadow continues to use its separate patched checkout.

Default save directories now end in `-normal-016` or `-basic-016`. To continue
an existing character, copy the corresponding 0.15 user directory to the new
location before first launch, or select the existing directory with
`--state-dir` or the launcher's user data setting. Keep Base and Update saves
separate. The first launch rebuilds graphics pipelines.

Build both versions from staged game files. On a first build add
`--iso "/path/to/disc.iso" --title-update "/path/to/package"`. Use
`--variants base` for the disc alone.

```sh
python3 scripts/build_client.py --rexglue-016 --variants base,update
python3 scripts/run_linux.py --rexglue-016
python3 scripts/run_linux.py --rexglue-016 --extra-features
```

Add `--title-update usa` to either run command for the update. Normal and Extras
share an executable and user data directory per game version. F11 toggles
fullscreen. Extras adds render scale and window mode to Video options, PC
autosave wording and the Extras version label. The run script reads the saved
options before the SDK creates the window and graphics driver. To choose button
art, pass `--pc.button_glyphs=xbox`, `playstation` or `auto` with Extras.

For a baseline without the PC hooks, add `--basic` to the build command and
run `python3 scripts/run_linux.py --basic`. The basic executables live in
`port/out/build/linux-basic-016` and `port/out/build/linux-basic-update-016`.
Each folder's `normal/` subdirectory contains the corresponding PC host.
Both hosts reuse the generated guest objects. Basic has separate user data.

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

Both commands run `port/out/build/linux-native-016/diablo3`. The run script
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

The combined executable lives at `port/out/build/linux-native-shared-016/diablo3`.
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

The PC executable is `port/out/build/linux-native-shared-016/normal/diablo3`.
To also link Basic in the same build, add
`--variants base,update,base-plain,update-plain` to the build command.
Both hosts reuse the same guest objects. The PC hooks compile once against
RexGlue's named functions and addresses. Each release keeps its own code
signatures and structure offsets. Normal leaves Extras disabled and forwards
the hooks to the selected release's originals. To compile both guest trees
independently in one PC host, omit `--shared-guest` from the build and launch
commands. That executable lives in `port/out/build/linux-native-016/normal/`.

On Linux the Tauri launcher offers **Include Base in the same executable**
under **Title Update**. It uses the shared native build and can also discover
separate builds. Shadow remains separate. Apple Silicon testing on 0.16.0 is pending.

#### Apple Silicon Basic benchmark

The native variant prototype on an ARM64 Mac requires Xcode Command
Line Tools, CMake 3.25 or newer, Ninja and Python 3.9 or newer. Build
RexGlue 0.16.0 from source and point `--sdk-prefix` at the install folder
containing `bin/rexglue`. Use the staged Base and USA update folders above.

```sh
python3 scripts/build_client.py --basic --native-variants --shared-guest \
    --sdk-prefix "$PWD/sdk/mac-arm64" --jobs 6 --regenerate
```

Apple Clang and the Apple linker use a Mach-O alias list for shared functions.
The executable goes in `port/out/build/macos-arm64-native-shared-016/`.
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
user data directories from standard builds. Shadow remains disabled. Omit
`--shared-guest` for standard builds or to build a single title.

#### Incremental Base and Update builds

Run the same command again after edits. To build all four executables in one pass, use
`python3 scripts/build_client.py --rexglue-016 --variants base,update,base-plain,update-plain`.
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

- Linux x86-64, Python 3
- Clang 18+, CMake 3.25+, Ninja, Git
- The SDK's development packages (SDL/Vulkan/X11/Wayland-related; see the SDK repository for your distribution)
- A Vulkan driver

Use `--cmake /path/to/cmake` if CMake is not on `PATH`. The CPU baseline is x86-64-v2.

`python3 scripts/build_client.py --print-sdk-status` reports whether the SDK is `missing`, `stale` or `current`. After a build the SDK install folder holds `.sotr-sdk.json` (pinned commit and a hash of the patch folders for this host); when either changes, the SDK counts as `stale` and the next build rebuilds it. An SDK reused with `--sdk-prefix` is trusted as given. For the launcher SDK, use `python3 scripts/build_client.py --rexglue-016 --print-sdk-status` instead.

### One command (from the disc image)

```sh
python3 scripts/build_client.py --iso /path/to/disc.iso \
  [--title-update /path/to/title-update] \
  [--variants base,update,base-plain,update-plain]
```

### Step by step

```sh
# Optional: extract the disc (existing files are verified)
python3 scripts/extract_disc.py /path/to/disc.iso game

# Clone the pinned SDK, patch/build/install it, run codegen and compile
python3 scripts/build_linux.py --build-sdk

python3 scripts/run_linux.py
```

- Use `--game-dir /path/to/extracted/disc` to point at a disc extracted elsewhere.
- Use `--sdk-prefix /path/to/installed/sdk` to reuse an installed SDK. It must already include the tracked patches in `patches/common/`; `--build-sdk` is what applies them.
- `--skip-codegen`, `--title-update usa`, `--no-extra-features` and `--jobs N` behave as on Windows.
- `--probe` builds the asset-free GPU diagnostics instead of the game.

Output: `port/out/build/linux-amd64-relwithdebinfo/diablo3`. Saves, logs and caches live in `$XDG_DATA_HOME/souls-of-the-reaper` (default `~/.local/share/souls-of-the-reaper`); override with `--state-dir`.

More run options, diagnostics and input notes are in the [Linux integration notes](../port/base/README.md).

## Build outputs and variants

| Variant | Directory under `port/out/build/` |
| --- | --- |
| Base | `<platform>-amd64-relwithdebinfo` |
| update | `<platform>-amd64-update-relwithdebinfo` |
| Base, no extras | `<platform>-amd64-plain-relwithdebinfo` |
| update, no extras | `<platform>-amd64-update-plain-relwithdebinfo` |

`<platform>` is `win` or `linux`. Normal builds contain the optional [PC features](../port/extra-features.md); they are switched on at launch with `--extra_features` (`-ExtraFeatures` in `run_windows.ps1`).

## Build speed

`build_client.py` reports its steps one after another, but starts work that does not depend on the step before it early: the SDK and the shader converter are fetched and built while the disc is extracted and the update applied, and the second game version's generated sources are written while the first one compiles. Each early task's output is held back until its own step, so the log (and the launcher's progress) still reads in order; cancelling the build stops them too. Other time savers: SDK submodules are fetched at their pinned commits only (`--depth 1`, eight at a time), `patches/common/rexglue-discover-index.patch` speeds up codegen's Discover phase, the generated `*_register.cpp` is rewritten into a loop over the function table (`scripts/apply_generated_patches.py`), and Linux links the game with `lld` when `ld.lld` is installed.

## Troubleshooting

- **`SHA-256 mismatch` / `Default.xex missing`**: only the unmodified USA Ultimate Evil Edition disc (and USA update) is supported at this time.
- **Interrupted or failed SDK build, or a new SDK pin**: rerun with `--build-sdk`. The checkout is fetched if needed and reset to the pinned commit, then patched from scratch.
- **Interrupted disc or update extraction**: rerun the same command. Partly written files (`*.part`) are resumed; a file whose content differs from the disc is reported and left alone.
- **Stale generated code after pulling changes** to manifests, `config/*.toml`, the SDK pin or code-generator patches: `build_client.py` and the launcher regenerate automatically; with `build_*.py`, rerun without `--skip-codegen`.
- **Windows and Linux SDKs are separate** (`tools/rexglue-sdk-win` vs `tools/rexglue-sdk-linux`); do not share a prefix between them. Generated sources in `port/generated/` are shared.
- **Tests**: `python3 -m unittest discover -s tests -p test_linux_tools.py`
