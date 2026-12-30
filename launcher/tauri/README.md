# ReXGlue 0.16.0 launcher

The Tauri launcher targets RexGlue 0.16.0. The **Build from disc image…**
panel supports Linux and includes experimental builds for Windows and macOS.
See [platform testing](../../docs/building-the-game.md#testing-rexglue-016-on-windows-and-macos)
for prerequisites. Older patched executables are ignored.

## Build the game

Open ⚙ and choose **Build from disc image…**. Select your USA Ultimate Evil Edition
ISO and, for the update, your USA Title Update package. **Title Update** uses the disc files and the
overlay in `game/update/`. **Include Base in the same executable**
is checked by default. This builds both releases with native variants and shared
guest compilation. On Linux this requires LLVM's `ld.lld`. Uncheck it for Update alone.
Turn off **Title Update** for Base alone.

With **Optional PC features** checked, one Normal executable offers two menu
choices, with and without Extras. Uncheck it to compile a separate Basic executable.
The launcher lists each title and mode once under Game Version. It prefers the
most recently staged build for each title, mode and renderer. Saving a new
game folder refreshes the list. Development builds have their own
`development/` subdirectory. Each title keeps its own save directory.

| Game Version | Linux executable under `game/bin/linux-x64/` |
| --- | --- |
| Base, Base + Extras | `diablo3-base` |
| Base (Basic) | `diablo3-base-basic` |
| Update, Update + Extras | `diablo3-update` |
| Update (Basic) | `diablo3-update-basic` |
| Both titles, Normal and Extras | `diablo3` |
| Both titles, Basic | `diablo3-basic` |
| Both titles, Shadow | `diablo3-shadow` |

Linux ARM64 builds use `game/bin/linux-arm64/` with the same filenames.
See [ARM64 prerequisites](../../docs/building-the-game.md#linux-arm64) for Shadow.
Windows uses the same filenames with `.exe` under `game/bin/windows-x64/`.
macOS uses `game/bin/macos-arm64/` or `game/bin/macos-x86_64/`. Keep the
staged Vulkan loader and MoltenVK files with the macOS game.

The panel uses [build_client.py](../../scripts/build_client.py) and its default
RexGlue 0.16.0 SDK for both status checks and compilation. It asks before downloading
the [RexGlue submodule](../../third_party/rexglue-sdk) and its dependencies.
See [Building the game](../../docs/building-the-game.md#linux-builds-with-rexglue-0160)
for command-line examples.

### Experimental Shadow renderer

Keep **Optional PC features** checked and select **Shadow renderer (experimental)**.
Use **Title Update** and **Include Base in the same executable** for a shared
native build. The launcher checks XenosRecomp and asks before downloading or
rebuilding it. Only Shadow builds initialize the converter submodule. The first launch converts the game's shaders and can briefly
display a dark window. See the [Vulkan requirements](../../docs/building-the-game.md#experimental-shadow-renderer-on-linux).

Choose **Renderer** on the main screen to switch between Vulkan and Shadow.
**Side by side** opens both renderers for comparison on the selected GPU.
**Render Path** and **Internal Resolution** control Vulkan in this mode.
**Shadow Resolution** and **Dynamic Resolution** control the second window.
A Shadow-only install offers Shadow and comparison. Basic uses stock rendering.

Shadow shares the corresponding Normal save folder. The build installs its
shader converter in `xenosrecomp/` beside the executable.

The launcher supports RexGlue 0.16.0. For local checkouts it checks the build
files without enforcing an SDK version. Forks using other SDKs must provide
their own compatibility with the current build commands and launch settings.

### Without a checkout

On Linux, [build the launcher-only AppImage](../../docs/building-the-launcher.md#linux-launcher-only-appimage)
with `npm run build:appimage`. It looks for `game/` beside the AppImage
and uses the same per-user settings and saves as the bare launcher.

Keep the launcher beside `game/` or select a game folder in Settings.
Move the complete folder, including the libraries and `*.rexglue-0.16.0.json`
records in `bin/`. The launcher also supports older packages with the
executable, runtime libraries and `rexglue-0.16.0` marker beside the launcher.

A standalone launcher can fetch sources after confirmation. Stable is available
when the pinned revision contains the 0.16.0 project or a clean release pins itself.
Development uses the launcher's own clean, pushed commit. If the stable pin predates
0.16.0, only Development is available. When neither revision is available, build
inside a checkout. See [release pins](../../docs/building-the-launcher.md#releasing-a-new-stable-version).

## Launch settings (⚙)

The launcher verifies the game executable and update assets before Play.
Vulkan defaults to FBO. FSI requires fragment shader interlock. Extras can read
the saved in-game window mode and render scale. Explicit menu choices take priority.

Selecting **Shadow** replaces **Render Path** with **Aspect Ratio**. The default
is 16:9. Choose 16:10, 4:3, 21:9, 24:10, or **Auto** to match the launcher's
display at launch. Auto uses 16:9 if the display size is unavailable or outside
the supported range. Cycling past Auto opens the custom size editor. Use even
dimensions from 640 to 2048 pixels wide and 480 to 1536 high. Click a saved
custom size to edit it, or use the arrows to switch presets.

These dimensions change the game's view at startup. Side by side and stock
renderers ignore the saved Shadow aspect ratio.

**Shadow Resolution** defaults to **Native**, independent of the stock multiplier
and the render scale saved in Extras. At launch, Native fits the picture to the
launcher's display in fullscreen or to the initial window in windowed mode.
For example, a 1920×1200 screen gives 1920×1080 at 16:9 or 1920×1200 at 16:10.
The comparison window starts at 1280×720. If display information is missing,
Shadow uses the unscaled game dimensions. Resizing later scales the picture.

Select **720p**, **1080p**, **1440p** or **2160p** for a fixed height. The next
choice after 2160p is **Native**. Width follows the game's aspect ratio.
Native limits the height to 360–2880 pixels to bound GPU memory use.

**Dynamic Resolution** defaults to **Off**. Choose a minimum height to let
Shadow lower the scene resolution under load while keeping the interface sharp.
The selected resolution is the maximum. Scaling needs GPU timestamp support
and a maximum above the minimum. Selecting 720p hides this row.

Linux uses `$XDG_DATA_HOME` (normally `~/.local/share`), macOS uses Application
Support, and Windows uses Documents. Default Linux and macOS save directories are
`souls-of-the-reaper[-update][-development]-normal-016` or
`souls-of-the-reaper[-update][-development]-basic-016`. Windows uses the same
suffixes with `diablo3`. Explicit folder choices override these defaults.
Game output goes to `launcher-stdio.log` in the selected save folder.
The launcher keeps its settings in `launcher.json` under Tauri's app config directory.

The first time a Development build runs, the launcher offers to copy existing
saves from the matching stable build, start fresh, or cancel. Logs and shader
caches are excluded from the copy.

## Run and build

Install Rust, Node.js 22.13+ (22 LTS) or 24+ with npm, and the
[Tauri prerequisites](https://v2.tauri.app/start/prerequisites/). Linux needs
the GTK 3 and WebKitGTK 4.1 development packages; Windows needs the MSVC build
tools and the WebView2 runtime (included with Edge on Windows 10/11); macOS needs
the Xcode command line tools.

```sh
cd launcher/tauri
npm ci
npm run dev          # Tauri and Vite with hot reloading
npm run dev:web      # browser preview with sample builds, no native actions
npm run build:web    # production frontend only
npm run build        # production frontend and Release executable
```

Run one command at a time. The debug executable needs the Vite server on
`127.0.0.1:1420`. For a standalone executable use `npm run build`, which embeds
`web-dist/` in `src-tauri/target/release/sotr-launcher` (`.exe` on Windows).
Run it inside the checkout or beside an installed `diablo3`. The desktop
commands generate icons automatically.

## Page layout

Vite compiles the Svelte 5 frontend. Edit the source files below and keep the
generated output out of Git.

| Path | What it holds |
| --- | --- |
| `src/index.html`, `src/js/boot.js`, `src/main.ts` | Page entry, browser preview and Svelte mount |
| `src/App.svelte` | Window controls, layout, launch flow and active view |
| `src/components/` | Menu rows, language picker, profiles, remapping, prompts, settings and builds |
| `src/css/`, `src/assets/` | Shared styles, fonts and artwork |
| `src/locales/` | Launcher messages by language |
| `src/js/state.js`, `menu.js`, `remap.js`, `profiles.js` | Saved choices, renderer rules, key names and profile commands |
| `src/js/launch-config.js`, `host.js`, `types.d.ts` | Launch options, Tauri commands, events and shared types |

`npm test` runs Svelte and TypeScript checks, then Vite bundles the same
components for jsdom. Each test window mounts the app with a stub Tauri host.

The Rust host is split the same way: `game/` (build discovery, folders,
validation, game arguments; no Tauri, so it is tested on any host), `tools/`
(the Build panel's tool check and winget installs), `commands/` (the Tauri
commands the page calls), `host.rs` (state and `launcher.json`), `job.rs` (one
build or install at a time), `message.rs` and `sources.rs`.

## Localization

All launcher text lives in `src/locales/<code>.js`, one object of named keys
per language. `en.js` is the source of truth: it defines every key, and any key
another locale leaves out shows in English. The launcher's language follows the
game language chosen with the language button (`ui` in `src/js/languages.js`).

- In JS, `t('key', { name })` returns the text with `{name}` filled in.
- In Svelte, use `{t('key')}` for text and `title={t('key')}` for attributes.
  Changing the selected language updates them automatically.
- The host never sends English. Errors, tool notes and warnings are
  `Message { key, params }` (`msg!("err.…", name = value)` in Rust); the page
  shows them with `t`. Detail nobody can translate (an I/O error, the build
  script's output) is `err.other` with the text in `{detail}`.

To translate, copy keys from `en.js` into the language's file and keep every
`{placeholder}`. To add text, add the key to `en.js` first. The tests check
that every key used by `msg!`, Svelte markup and the locales exists in `en.js`,
and that translations keep the English placeholders. Key groups: `menu.*`,
`value.*`, `remap.*` (main screen), `settings.*`, `build.*`, `status.*`,
`common.*` (panels), `err.*`, `note.*`, `warn.*` (from the host).

## Checks

```sh
npm test                                          # Svelte, TypeScript and jsdom tests
cargo test --manifest-path src-tauri/Cargo.toml   # discovery, validation, arguments, message keys
```

The page tests (`test/*.test.mjs`) run the page in jsdom with a stubbed host.
The Rust tests cover every platform's arguments on any host.

## Known gaps

- On Wayland with NVIDIA, the launcher window captured blank in a desktop test
  but rendered correctly under XWayland (`GDK_BACKEND=x11`). On a later setup
  it stayed blank under XWayland too, with WebKitGTK printing `Failed to create
  GBM buffer`; `WEBKIT_DISABLE_DMABUF_RENDERER=1` made it draw.
- The Remap Controls screen does not send bindings to the game.
