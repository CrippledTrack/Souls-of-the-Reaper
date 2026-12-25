# Native game launcher

The launcher reads the Xbox 360 dashboard background (`nxebg.jpg`) directly
from the extracted disc's `nxeart` file. The JPEG stays in your game folder.
Save a new game folder or use **Game → Refresh builds** to reload the artwork.
If the package is absent or unreadable, the launcher uses the built-in eclipse.

![Iced launcher with fallback artwork](preview.png)

Run from the repository root with Rust and Cargo installed.

```sh
cargo run --locked --manifest-path launcher/iced/Cargo.toml
cargo test --locked --manifest-path launcher/iced/Cargo.toml
```

For an optimized binary, run `cargo build --release --locked --manifest-path launcher/iced/Cargo.toml`.
The executable is `launcher/iced/target/release/sotr-launcher` with a `.exe` suffix on Windows.

## Play

The Iced 0.14 app shares game discovery, validation, launch arguments and
`launcher.json` with the Tauri launcher. It compiles the shared Rust modules,
font and English messages into the executable. Running it requires no Node
installation or WebView.

Use the bottom tabs to open a settings drawer. Home, Escape or a click on
the background closes it. The lower-right Play block stays available, and
its buttons open the corresponding settings. The upper-right selector changes
the game language.

- **Game** selects a compiled host, mouse camera and Extras button icons.
- **Graphics** sets frame rate, VSync, resolution, window mode and renderer options.
  Extras can read the in-game resolution and window settings.
- **Folders** overrides the disc folder and Base or Update save folders.
  Empty fields use the 0.15.0 defaults. Select **Save settings** to persist changes.
  Play and Start build also save the current selections.
- **Build** runs [the Linux 0.15.0 build](../../docs/building-the-game.md#linux-builds-with-rexglue-0150)
  in this checkout. Select Base or Update and Basic or Normal + Extras.
  The SDK download checkbox applies to one build. Output goes to `build.log`
  beside `launcher.json`. Closing the launcher during compilation cancels the job.

A packaged game needs its runtime libraries and generated `rexglue-0.15.0`
marker alongside the game and launcher executables. Game logs go to
`launcher-stdio.log` under the selected save directory.

## Migration status

Linux is the tested platform. The interface is currently English. Release
packaging and standalone source downloads still use [Tauri](../tauri/README.md).
The Windows and macOS game ports are pending.
