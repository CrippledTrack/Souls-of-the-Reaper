# ReXGlue 0.16.0 launcher

The Tauri launcher uses the stock SDK on every platform. The **Build from disc image…**
panel currently works on Linux. Windows and macOS need compatible game hosts before
they can be tested. Older patched executables are ignored.

## Build the game

Open ⚙ and choose **Build from disc image…**. Select your USA Ultimate Evil Edition
ISO and, for the update, your USA Title Update package. **Title Update** alone
builds Update using the disc files and the overlay in `game/update/`. On Linux,
check **Include Base in the same executable** to build both with native
variants and shared guest compilation. This requires LLVM's `ld.lld`.

With **Optional PC features** checked, one Normal executable offers two menu
choices, with and without Extras. Uncheck it to compile a separate Basic executable.
The launcher lists each title and mode once under Game Version. If separate
and combined executables coexist, it uses the most recently modified executable
for that title and mode. Each title keeps its own save directory.

| Game Version | Linux executable under `port/out/build/` |
| --- | --- |
| Base, Base + Extras | `linux-basic-016/normal/diablo3` |
| Base (Basic) | `linux-basic-016/diablo3` |
| Update, Update + Extras | `linux-basic-update-016/normal/diablo3` |
| Update (Basic) | `linux-basic-update-016/diablo3` |
| Both titles, Normal and Extras | `linux-native-shared-016/normal/diablo3` |
| Both titles, Basic | `linux-native-shared-016/diablo3` |

The panel calls [build_client.py](../../scripts/build_client.py) with
`--rexglue-016` for both SDK checks and compilation. It asks before downloading
the [RexGlue submodule](../../third_party/rexglue-sdk) and its dependencies.
See [Building the game](../../docs/building-the-game.md#linux-builds-with-rexglue-0160)
for command-line examples. Shadow, the shader converter, patched presentation
effects and the patched profile selector are unavailable with this SDK.

### Without a checkout

For a packaged install, keep the executable, runtime libraries and generated
`rexglue-0.16.0` file together beside the launcher, with your files under `game/`.
The marker identifies the compiled variant even when the disc and update share a folder.

A standalone Linux launcher can fetch sources after confirmation. Stable is available
when the pinned revision contains the 0.16.0 project or a clean release pins itself.
Development uses the launcher's own clean, pushed commit. If the stable pin predates
0.16.0, only Development is available. When neither revision is available, build
inside a checkout. See [release pins](../../docs/building-the-launcher.md#releasing-a-new-stable-version).

## Launch settings (⚙)

The launcher verifies the game executable and update assets before Play.
Vulkan defaults to FBO. FSI requires fragment shader interlock. Extras can read
the saved in-game window mode and render scale. Explicit menu choices take priority.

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

Install Rust, Node.js/npm and the
[Tauri prerequisites](https://v2.tauri.app/start/prerequisites/). Linux needs
the GTK 3 and WebKitGTK 4.1 development packages; Windows needs the MSVC build
tools and the WebView2 runtime (included with Edge on Windows 10/11); macOS needs
the Xcode command line tools.

```sh
cd launcher/tauri
npm ci
npm run dev          # or: npm run build (Release, no installer bundle)
```

The debug executable is `src-tauri/target/debug/sotr-launcher` (`.exe` on
Windows); `npm run build` produces `src-tauri/target/release/sotr-launcher`. Run it from
anywhere inside the checkout, or place a Release build beside an installed
`diablo3`. The page is served straight from `src/` (see [Page layout](#page-layout));
`npm run icons` (run by `dev` and `build`) generates the icons. Generated files,
dependencies and build outputs are ignored.

## Page layout

The page is plain HTML, CSS and ES modules, served as they are (no bundler, no
compile step):

| Path | What it holds |
| --- | --- |
| `src/index.html` | Markup: the menu stage, the Launch settings and Build panels |
| `src/css/` | `base.css` (design, menu), `panels.css` (panels, status line) |
| `src/assets/` | The Old Fenris font, the background and the font credit image |
| `src/locales/` | Launcher text, one module per language (see [Localization](#localization)) |
| `src/js/main.js` | `start(window)`: builds the context and wires the modules together |
| `src/js/state.js` | Menu state restored from `SAVED_STATE`, and the rules derived from it |
| `src/js/menu.js`, `remap.js`, `rows.js`, `lang-popup.js` | The main menu, the Remap Controls view, a menu row, the language button |
| `src/js/launch-config.js` | What Play sends (`GameOptions` on the host) |
| `src/js/settings-panel.js`, `build-panel.js` | The two panels |
| `src/js/host.js`, `types.d.ts` | Tauri commands and events; the shared types, including every command's arguments |

Modules export functions and touch no DOM when they load, so the tests import
`main.js` and run `start()` against a jsdom window. The JavaScript carries
`// @ts-check` and JSDoc types: `npm test` runs `tsc` (no output files) first,
which catches unknown message keys, command names and argument shapes.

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
- Static markup carries the key instead: `data-i18n="key"` (text),
  `data-i18n-html="key"` (markup, when a text needs it) and
  `data-i18n-attr="title:key;aria-label:key"`. The English text stays in the
  HTML as written.
- The host never sends English. Errors, tool notes and warnings are
  `Message { key, params }` (`msg!("err.…", name = value)` in Rust); the page
  shows them with `t`. Detail nobody can translate (an I/O error, the build
  script's output) is `err.other` with the text in `{detail}`.

To translate, copy keys from `en.js` into the language's file and keep every
`{placeholder}`. To add text, add the key to `en.js` first. The tests check
that every key used by `msg!`, `index.html` and the locales exists in `en.js`,
and that translations keep the English placeholders. Key groups: `menu.*`,
`value.*`, `remap.*` (main screen), `settings.*`, `build.*`, `status.*`,
`common.*` (panels), `err.*`, `note.*`, `warn.*` (from the host).

## Checks

```sh
npm test                                          # tsc type check, then the page tests (jsdom)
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
