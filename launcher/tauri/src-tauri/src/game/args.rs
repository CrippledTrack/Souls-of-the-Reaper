//! Launcher choices mapped to stock ReXGlue 0.16.0 settings.

use super::*;
use crate::message::{msg, Message};
use serde::Deserialize;
use std::path::Path;

/// Choices from the launcher menu (src/js/launch-config.js, `LaunchConfig` in src/js/types.d.ts).
#[derive(Clone, Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct GameOptions {
    pub build: Option<String>,
    pub fps: u32,
    pub vsync: bool,
    pub mnk_mouse: bool,
    /// Stock only. 0 keeps the extras build's saved in-game scale.
    pub res_scale: u32,
    /// None keeps the extras build's saved in-game window mode.
    pub fullscreen: Option<bool>,
    pub lang_id: u32,
    pub country_id: u32,
    pub rtp: String,
    pub vk_path: String,
    /// "playstation" shows PlayStation button prompts (extras builds only);
    /// "xbox" or absent keeps the game's Xbox prompts.
    #[serde(default)]
    pub glyphs: String,
    /// Shadow can run alone or alongside Vulkan. Windows also supports D3D12.
    #[serde(default)]
    pub backend: String,
    /// Unscaled game display, only used by the standalone Shadow renderer.
    pub shadow_size: Option<[u32; 2]>,
    /// 0 fits the initial display or window. Positive values select a preset.
    #[serde(default)]
    pub shadow_height: u32,
    /// 0 disables dynamic resolution.
    #[serde(default)]
    pub shadow_min_height: u32,
    #[serde(skip)]
    pub monitor: Option<ShadowDisplay>,
    /// Linux display server, filled from the saved settings (the page does not send it).
    #[serde(default)]
    pub video_driver: String,
    /// Optional SDK log level override (`--log.level`).
    #[serde(default)]
    pub log_level: String,
    /// Optional extra CLI flags appended at the end of the launch command.
    #[serde(default)]
    pub extra_args: String,
}

/// Splits user-supplied CLI arguments on whitespace while respecting single and
/// double quotes (and `\"` inside double quotes). No shell is ever invoked.
pub fn parse_extra_args(input: &str) -> Result<Vec<String>, Message> {
    let mut out = Vec::new();
    let mut current = String::new();
    let mut in_token = false;
    let mut quote: Option<char> = None;
    let mut chars = input.chars().peekable();
    while let Some(c) = chars.next() {
        match quote {
            Some(q) => {
                if q == '"' && c == '\\' && matches!(chars.peek(), Some('"' | '\\')) {
                    current.push(chars.next().unwrap());
                } else if c == q {
                    quote = None;
                } else {
                    current.push(c);
                }
            }
            None => match c {
                '\'' | '"' => {
                    quote = Some(c);
                    in_token = true;
                }
                c if c.is_whitespace() => {
                    if in_token {
                        out.push(std::mem::take(&mut current));
                        in_token = false;
                    }
                }
                _ => {
                    current.push(c);
                    in_token = true;
                }
            },
        }
    }
    if quote.is_some() {
        return Err(msg!("err.option.extraArgs"));
    }
    if in_token {
        out.push(current);
    }
    Ok(out)
}

impl GameOptions {
    pub fn executable<'a>(&self, build: &'a Build) -> Result<&'a Path, Message> {
        if matches!(self.backend.as_str(), "shadow" | "compare") {
            return build.shadow_executable.as_deref().ok_or(msg!("err.option.renderer"));
        }
        if build.shadow_executable.as_ref() == Some(&build.executable) {
            return Err(msg!("err.option.renderer"));
        }
        Ok(&build.executable)
    }
}

fn saved_option(user: &Path, key: &str, fallback: &str, max: u32) -> Option<u32> {
    let ini = std::fs::read_to_string(user.join("pc-settings.ini")).unwrap_or_default();
    let raw = ini
        .lines()
        .rev()
        .filter_map(|line| line.split_once('='))
        .find(|(name, _)| *name == key)
        .map(|(_, value)| value.to_owned())
        .or_else(|| std::fs::read_to_string(user.join(fallback)).ok())?;
    raw.trim().parse().ok().filter(|v| (1..=max).contains(v))
}

pub fn launch_arguments(
    platform: Platform,
    build: &Build,
    game: &Path,
    user: &Path,
    options: &GameOptions,
    vulkan_device: i32,
) -> Result<Vec<String>, Message> {
    let shadow = options.backend == "shadow";
    let compare = options.backend == "compare";
    if !shadow && (options.res_scale > 3 || (options.res_scale == 0 && !build.extras)) {
        return Err(msg!("err.option.resolution"));
    }
    if options.fullscreen.is_none() && !build.extras {
        return Err(msg!("err.option.display"));
    }
    if !["", "xbox", "playstation", "auto"].contains(&options.glyphs.as_str()) {
        return Err(msg!("err.option.glyphs"));
    }
    if ![30, 60, 120, 144, 240].contains(&options.fps) {
        return Err(msg!("err.option.fps"));
    }

    let mut args = vec![
        format!("--title.game_root={}", game.display()),
        format!("--app.user_root={}", user.display()),
        format!("--app.log_root={}", user.display()),
        // Match run_linux.py: the stock memory limit can starve guest thread creation.
        "--runtime.title_memory_mb=0".into(),
        "--runtime.ignore_thread_affinities=false".into(),
        format!("--gpu.frame_limit={}", options.fps),
        format!("--gpu.vsync={}", options.vsync),
        "--hid.mnk_mode=true".into(),
        format!("--hid.mnk_mouse={}", options.mnk_mouse),
        format!("--kernel.user_language={}", options.lang_id),
        format!("--kernel.user_country={}", options.country_id),
    ];
    if build.update {
        let (root, entry) = update_layout(game);
        let relative = entry.strip_prefix(game).map_err(|e| e.to_string())?;
        args.push(format!(
            "--title.entry={}",
            relative.to_string_lossy().replace('\\', "/")
        ));
        args.push(format!("--title.update_root={}", root.display()));
    } else {
        args.push("--title.entry=Default.xex".into());
    }
    if shadow || compare {
        if build.basic || build.shadow_executable.is_none() {
            return Err(msg!("err.option.renderer"));
        }
        if vulkan_device >= 0 {
            args.push(format!("--shadow.device={vulkan_device}"));
        }
    }
    let mut shadow_view = [1280, 720];
    if shadow {
        args.extend(["--gpu.driver=null".into(), "--shadow.renderer_only=true".into()]);
        if let Some([width, height]) = options.shadow_size {
            // The display hook rounds and clamps, but the renderer uses the raw
            // values. Reject mismatches before either one sees the dimensions.
            if !(640..=2048).contains(&width) || !(480..=1536).contains(&height)
                || width % 2 != 0 || height % 2 != 0
            {
                return Err(msg!("err.option.aspect"));
            }
            shadow_view = [width, height];
            args.extend([
                format!("--shadow.guest_width={width}"),
                format!("--shadow.guest_height={height}"),
                format!("--ui.window_width={width}"),
                format!("--ui.window_height={height}"),
            ]);
            // RexGlue can constrain only its named window shapes. Shadow
            // preserves the game's aspect even for a freely resizable window.
            for (w, h) in [(4, 3), (5, 4), (3, 2), (16, 10), (16, 9), (21, 9), (32, 9)] {
                if width * h == height * w {
                    args.push(format!("--ui.aspect_ratio={w}:{h}"));
                    break;
                }
            }
        }
    } else if platform == Platform::Windows && !compare && options.backend != "vulkan" {
        if !["", "d3d12"].contains(&options.backend.as_str()) {
            return Err(msg!("err.option.renderer"));
        }
        if !["rov", "rtv"].contains(&options.rtp.as_str()) {
            return Err(msg!("err.option.renderPath"));
        }
        args.push("--gpu.driver=d3d12".into());
        args.push(format!("--gpu.d3d12.render_target_path={}", options.rtp));
    } else {
        if !["fsi", "fbo"].contains(&options.vk_path.as_str()) {
            return Err(msg!("err.option.vulkanPath"));
        }
        if compare {
            args.push("--shadow.renderer=true".into());
        }
        args.push("--gpu.driver=vulkan".into());
        args.push(format!("--gpu.vulkan.render_target_path={}", options.vk_path));
        if vulkan_device >= 0 {
            args.push(format!("--gpu.vulkan.device={vulkan_device}"));
        }
    }
    if platform == Platform::Linux {
        match options.video_driver.as_str() {
            "" => {}
            driver @ ("wayland" | "x11") => args.push(format!("--ui.sdl.video_driver={driver}")),
            _ => return Err(msg!("err.option.displayServer")),
        }
    }
    let mut scale = options.res_scale;
    let mut fullscreen = options.fullscreen;
    if build.extras {
        args.push("--pc.extra_features=true".into());
        if !options.glyphs.is_empty() {
            args.push(format!("--pc.button_glyphs={}", options.glyphs));
        }
        if !shadow && scale == 0 {
            scale = saved_option(user, "render_scale", "pc-render-scale.txt", 3).unwrap_or(0);
        }
        if fullscreen.is_none() {
            fullscreen = saved_option(user, "window_mode", "pc-window-mode.txt", 2).map(|m| m == 2);
        }
    }
    if shadow || compare {
        // The secondary Shadow window always opens at 1280×720, even when
        // the primary Vulkan window is fullscreen.
        let height = match options.shadow_height {
            0 => options.monitor.map_or(shadow_view[1], |monitor| {
                monitor.native_height(shadow_view, shadow && fullscreen.unwrap_or(true))
            }),
            h @ (720 | 1080 | 1440 | 2160) => h,
            _ => return Err(msg!("err.option.resolution")),
        };
        let floor = options.shadow_min_height;
        if floor != 0 && !(720..=*SHADOW_HEIGHT_RANGE.end()).contains(&floor) {
            return Err(msg!("err.option.renderHeight", min = 720, max = SHADOW_HEIGHT_RANGE.end()));
        }
        args.push(format!("--shadow.render_height={height}"));
        if floor > 0 && floor < height {
            args.push("--shadow.dynamic_resolution=true".into());
            args.push(format!("--shadow.dynamic_min_height={floor}"));
        }
    }
    if scale > 0 && !shadow {
        args.push(format!("--gpu.resolution_scale_x={scale}"));
        args.push(format!("--gpu.resolution_scale_y={scale}"));
    }
    if let Some(value) = fullscreen {
        args.push(format!("--ui.fullscreen={value}"));
    }
    match options.log_level.as_str() {
        "" => {}
        level @ ("off" | "error" | "warn" | "info" | "debug" | "trace") => {
            args.push(format!("--log.level={level}"));
        }
        _ => return Err(msg!("err.option.logLevel")),
    }
    if !options.extra_args.trim().is_empty() {
        args.extend(parse_extra_args(&options.extra_args)?);
    }
    Ok(args)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::game::test_support::*;
    use std::fs;

    #[test]
    fn advanced_log_level_and_extra_args_are_validated_and_appended() {
        let dir = Path::new("/game");
        let mut o = options();
        o.log_level = "debug".into();
        o.extra_args = r#"--audio.mute=true --shadow.compare_dir="C:\My Captures\shot 1" '--flag=a b'"#.into();
        let args = launch_arguments(Platform::Linux, &build(false, false), dir, dir, &o, -1).unwrap();
        assert!(args.contains(&"--log.level=debug".to_string()));
        assert_eq!(
            &args[args.len() - 3..],
            &[
                "--audio.mute=true",
                r"--shadow.compare_dir=C:\My Captures\shot 1",
                "--flag=a b",
            ]
        );
        o.log_level = "verbose".into();
        assert_eq!(
            launch_arguments(Platform::Linux, &build(false, false), dir, dir, &o, -1).unwrap_err().key,
            "err.option.logLevel"
        );
        o.log_level.clear();
        o.extra_args = "--broken \"unclosed".into();
        assert_eq!(
            launch_arguments(Platform::Linux, &build(false, false), dir, dir, &o, -1).unwrap_err().key,
            "err.option.extraArgs"
        );
    }

    #[test]
    fn overlay_and_extras_use_sdk_settings() {
        let dir = scratch("016 args");
        fs::create_dir(dir.join("update")).unwrap();
        fs::write(dir.join("update/Default.xex"), "").unwrap();
        fs::write(dir.join("pc-settings.ini"), "render_scale=3\nwindow_mode=1").unwrap();
        let mut o = options();
        o.res_scale = 0;
        o.fullscreen = None;
        o.glyphs = "auto".into();
        o.vk_path = "fbo".into();
        let args = launch_arguments(Platform::Linux, &build(true, true), &dir, &dir, &o, 1).unwrap();
        for flag in [
            "--title.entry=update/Default.xex",
            "--runtime.title_memory_mb=0",
            "--runtime.ignore_thread_affinities=false",
            "--gpu.vulkan.device=1",
            "--gpu.vulkan.render_target_path=fbo",
            "--pc.extra_features=true",
            "--pc.button_glyphs=auto",
            "--gpu.resolution_scale_x=3",
            "--gpu.resolution_scale_y=3",
            "--ui.fullscreen=false",
        ] {
            assert!(args.contains(&flag.to_string()), "{flag}");
        }
        assert!(args.contains(&format!("--title.update_root={}", dir.join("update").display())));
        let args = launch_arguments(Platform::Linux, &build(true, true), &dir, &dir, &options(), -1).unwrap();
        assert!(args.contains(&"--ui.fullscreen=true".into()));
        assert!(args.contains(&"--gpu.resolution_scale_x=2".into()));
    }

    #[test]
    fn base_launch_uses_only_namespaced_options() {
        let dir = Path::new("/game data");
        for platform in [Platform::Linux, Platform::Windows, Platform::MacOs] {
            let args = launch_arguments(platform, &build(false, false), dir, dir, &options(), -1).unwrap();
            assert!(args
                .iter()
                .all(|a| a.split('=').next().unwrap().contains('.') && !a.starts_with("--pc.")));
            assert!(args.contains(&"--title.entry=Default.xex".into()));
            let driver = if platform == Platform::Windows {
                "d3d12"
            } else {
                "vulkan"
            };
            assert!(args.contains(&format!("--gpu.driver={driver}")));
        }
    }

    #[test]
    fn rejects_invalid_choices() {
        let dir = Path::new(".");
        for o in [
            GameOptions { fps: 7, ..options() },
            GameOptions {
                res_scale: 0,
                ..options()
            },
            GameOptions {
                vk_path: "host".into(),
                ..options()
            },
            GameOptions {
                fullscreen: None,
                ..options()
            },
        ] {
            assert!(launch_arguments(Platform::Linux, &build(false, false), dir, dir, &o, -1).is_err());
        }
    }

    #[test]
    fn native_shadow_uses_the_window_without_the_saved_stock_scale() {
        let dir = scratch("shadow aspect");
        fs::write(dir.join("pc-settings.ini"), "render_scale=2\nwindow_mode=1").unwrap();
        let mut host = build(false, true);
        host.shadow_executable = Some(dir.join("shadow/diablo3"));
        let mut opts = GameOptions {
            backend: "shadow".into(), res_scale: 0, fullscreen: None,
            monitor: Some(ShadowDisplay { size: (2560, 1600), window_scale: 1.0 }),
            shadow_size: Some([1280, 800]), ..options()
        };
        for platform in [Platform::Linux, Platform::Windows, Platform::MacOs] {
            let args = launch_arguments(platform, &host, &dir, &dir, &opts, -1).unwrap();
            for flag in ["--shadow.guest_width=1280", "--shadow.guest_height=800",
                         "--ui.window_width=1280", "--ui.window_height=800",
                         "--ui.aspect_ratio=16:10", "--ui.fullscreen=false",
                         "--shadow.render_height=800"] {
                assert!(args.iter().any(|arg| arg == flag), "{flag}");
            }
        }
        opts.res_scale = 3;
        opts.fullscreen = Some(true);
        opts.shadow_size = Some([1728, 720]);
        let args = launch_arguments(Platform::Linux, &host, &dir, &dir, &opts, -1).unwrap();
        assert!(args.contains(&"--shadow.guest_width=1728".into()));
        assert!(args.contains(&"--shadow.render_height=1067".into()));
        assert!(!args.iter().any(|s| s.starts_with("--ui.aspect_ratio=")));
        for size in [[639, 720], [2050, 720], [1280, 478], [1280, 1538], [1281, 720], [1280, 801]] {
            opts.shadow_size = Some(size);
            assert!(launch_arguments(Platform::Linux, &host, &dir, &dir, &opts, -1).is_err());
        }
    }

    #[test]
    fn shadow_resolution_is_independent_of_stock_and_dynamic_needs_headroom() {
        let dir = scratch("shadow height");
        let mut host = build(false, false);
        host.shadow_executable = Some(dir.join("shadow/diablo3"));
        let mut opts = GameOptions {
            backend: "shadow".into(), res_scale: 0,
            monitor: Some(ShadowDisplay { size: (1920, 1200), window_scale: 1.0 }),
            shadow_min_height: 720,
            ..options()
        };
        let run = |o: &GameOptions| launch_arguments(Platform::Linux, &host, &dir, &dir, o, -1);
        let args = run(&opts).unwrap();
        for flag in ["--shadow.render_height=1080", "--shadow.dynamic_resolution=true",
                     "--shadow.dynamic_min_height=720"] {
            assert!(args.iter().any(|arg| arg == flag), "{flag}");
        }
        assert!(!args.iter().any(|arg| arg.starts_with("--gpu.resolution")));
        for height in [720, 1080, 1440, 2160] {
            opts.shadow_height = height;
            let args = run(&opts).unwrap();
            assert!(args.contains(&format!("--shadow.render_height={height}")));
            assert_eq!(args.iter().any(|arg| arg.starts_with("--shadow.dynamic")), height > 720);
        }
        for (height, floor) in [(359, 0), (987, 0), (2881, 0), (1440, 719), (0, 2881)] {
            opts.shadow_height = height;
            opts.shadow_min_height = floor;
            assert!(run(&opts).is_err());
        }
    }

    #[test]
    fn shadow_routes_the_executable_scale_and_device() {
        let dir = scratch("shadow args");
        fs::write(dir.join("pc-settings.ini"), "render_scale=2").unwrap();
        let mut host = build(true, true);
        let mut opts = GameOptions { backend: "shadow".into(), res_scale: 0, ..options() };
        assert!(opts.executable(&host).is_err());
        host.shadow_executable = Some(dir.join("shadow/diablo3"));
        assert_eq!(opts.executable(&host).unwrap(), dir.join("shadow/diablo3"));
        let args = launch_arguments(Platform::Linux, &host, &dir, &dir, &opts, 2).unwrap();
        for flag in ["--shadow.renderer_only=true", "--gpu.driver=null", "--shadow.device=2",
                     "--shadow.render_height=720", "--pc.extra_features=true"] {
            assert!(args.contains(&flag.to_string()));
        }
        assert!(!args.iter().any(|s| s.starts_with("--gpu.vulkan.") || s.starts_with("--gpu.resolution")));
        opts.shadow_size = Some([1280, 800]);
        opts.backend = "compare".into();
        opts.monitor = Some(ShadowDisplay { size: (1920, 1080), window_scale: 1.0 });
        let args = launch_arguments(Platform::Linux, &host, &dir, &dir, &opts, 2).unwrap();
        assert!(args.contains(&"--shadow.render_height=720".into()));
        opts.shadow_height = 1080;
        let args = launch_arguments(Platform::Linux, &host, &dir, &dir, &opts, 2).unwrap();
        for flag in ["--shadow.renderer=true", "--gpu.driver=vulkan", "--gpu.vulkan.device=2",
                     "--shadow.device=2", "--shadow.render_height=1080", "--gpu.resolution_scale_x=2"] {
            assert!(args.contains(&flag.to_string()));
        }
        for platform in [Platform::Windows, Platform::MacOs] {
            let args = launch_arguments(platform, &host, &dir, &dir, &opts, -1).unwrap();
            assert!(args.contains(&"--gpu.driver=vulkan".into()));
            assert!(args.contains(&"--shadow.renderer=true".into()));
        }
        opts.backend = "vulkan".into();
        assert_eq!(opts.executable(&host).unwrap(), host.executable);
        for backend in ["vulkan", "compare", "d3d12"] {
            opts.backend = backend.into();
            let args = launch_arguments(Platform::Windows, &host, &dir, &dir, &opts, -1).unwrap();
            assert!(!args.iter().any(|s| s.starts_with("--shadow.guest_")
                || s.starts_with("--ui.aspect_ratio=") || s.starts_with("--ui.window_")));
        }
        host.shadow_executable = Some(host.executable.clone());
        assert!(opts.executable(&host).is_err());
    }
}
