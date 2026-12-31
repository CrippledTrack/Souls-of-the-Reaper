//! Saving the settings and starting the game.

use crate::game::{self, GameOptions, Settings};
use crate::host::{write_settings, Host};
use crate::message::{msg, Message};
use std::{
    fs,
    process::Stdio,
    time::{Duration, Instant},
};
use tauri::Emitter;

#[tauri::command]
pub fn save_settings(host: tauri::State<Host>, settings: Settings) -> Result<Vec<game::Build>, Message> {
    write_settings(&host.settings_file, &settings)?;
    let mut builds = host.discover();
    game::prefer_staged(&mut builds, host.platform, &settings, &host.defaults);
    *host.builds.lock().unwrap_or_else(|e| e.into_inner()) = builds.clone();
    Ok(builds)
}

/// Grants the game the foreground; Windows otherwise opens it behind the
/// closing launcher.
#[cfg(target_os = "windows")]
fn allow_foreground(pid: u32) {
    #[link(name = "user32")]
    extern "system" {
        fn AllowSetForegroundWindow(process_id: u32) -> i32;
    }
    unsafe {
        AllowSetForegroundWindow(pid);
    }
}

#[cfg(not(target_os = "windows"))]
fn allow_foreground(_pid: u32) {}

/// Generates or reuses cached SPG2 glyph overlays (`scripts/d3_glyphs.py`)
/// for `style` ("ps4", "ps3", "xb1") when the CPKs and Python are available.
fn prepare_glyph_atlas(host: &Host, game: &std::path::Path, user: &std::path::Path, style: &str) -> Option<String> {
    if !game.join("CPKs/Common.cpk").is_file() || !game.join("CPKs/CacheCommon.cpk").is_file() {
        return None;
    }
    let script = host.repo.as_deref()
        .map(|r| r.join("scripts/d3_glyphs.py"))
        .filter(|p| p.is_file())?;
    let python = if cfg!(windows) { "python" } else { "python3" };
    let mut cmd = crate::appimage::command(python);
    cmd.args([
        script.as_os_str(),
        std::ffi::OsStr::new("--game-dir"),
        game.as_os_str(),
        std::ffi::OsStr::new("--out-dir"),
        user.join("glyphs").as_os_str(),
        std::ffi::OsStr::new("--style"),
        std::ffi::OsStr::new(style),
    ])
    .stdin(Stdio::null())
    .stderr(Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x0800_0000);
    }
    let output = cmd.output().ok()?;
    if !output.status.success() {
        return None;
    }
    let paths: Vec<&str> = std::str::from_utf8(&output.stdout)
        .ok()?
        .lines()
        .map(str::trim)
        .filter(|line| !line.is_empty())
        .collect();
    (!paths.is_empty()).then(|| paths.join(";"))
}

/// Returns `<game>/ps4-cache/<subdir>` when writable so Base, Update, and Development
/// save folders share one cached index and 4 GB cutscene overlay; falls back to `<user>/ps4-<subdir>`.
fn ps4_cache_dir(game: &std::path::Path, user: &std::path::Path, subdir: &str) -> std::path::PathBuf {
    let shared = game.join("ps4-cache").join(subdir);
    if fs::create_dir_all(&shared).is_ok() {
        shared
    } else {
        user.join(format!("ps4-{subdir}"))
    }
}

/// Ensures the cached PS4 higher-res texture index (`scripts/d3_ps4_textures.py`)
/// exists and returns the `SOTR_PS4_TEXTURES` value (`<idx>|<ps4_cpks>`).
fn prepare_ps4_textures(
    repo: &std::path::Path,
    game: &std::path::Path,
    user: &std::path::Path,
    ps4_dir: &std::path::Path,
) -> Option<String> {
    let script = repo.join("scripts/d3_ps4_textures.py");
    if !script.is_file() || !game.join("CPKs").is_dir() || !ps4_dir.is_dir() {
        return None;
    }
    let cache_dir = ps4_cache_dir(game, user, "textures");
    let python = if cfg!(windows) { "python" } else { "python3" };
    let mut cmd = crate::appimage::command(python);
    cmd.args([
        script.as_os_str(),
        std::ffi::OsStr::new("--x360-cpks"),
        game.join("CPKs").as_os_str(),
        std::ffi::OsStr::new("--ps4-dir"),
        ps4_dir.as_os_str(),
        std::ffi::OsStr::new("--cache-dir"),
        cache_dir.as_os_str(),
        std::ffi::OsStr::new("-q"),
    ])
    .stdin(Stdio::null())
    .stderr(Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x0800_0000);
    }
    let output = cmd.output().ok()?;
    if !output.status.success() {
        return None;
    }
    let spec = std::str::from_utf8(&output.stdout).ok()?.trim().to_string();
    (!spec.is_empty()).then_some(spec)
}

/// Ensures the cached PS4 1080p cutscene overlay (`scripts/d3_ps4_cutscenes.py`)
/// exists and returns the overlay directory for `--title.game_vfs_overlay`.
fn prepare_ps4_cutscenes(
    repo: &std::path::Path,
    game: &std::path::Path,
    user: &std::path::Path,
    ps4_dir: &std::path::Path,
) -> Option<String> {
    let script = repo.join("scripts/d3_ps4_cutscenes.py");
    let x360_cpk = game.join("CPKs/enUS_Cutscene.cpk");
    if !script.is_file() || !x360_cpk.is_file() || !ps4_dir.is_dir() {
        return None;
    }
    let overlay_dir = ps4_cache_dir(game, user, "cutscenes");
    let python = if cfg!(windows) { "python" } else { "python3" };
    let mut cmd = crate::appimage::command(python);
    cmd.args([
        script.as_os_str(),
        std::ffi::OsStr::new("--x360-cpk"),
        x360_cpk.as_os_str(),
        std::ffi::OsStr::new("--ps4-dir"),
        ps4_dir.as_os_str(),
        std::ffi::OsStr::new("--overlay-dir"),
        overlay_dir.as_os_str(),
        std::ffi::OsStr::new("-q"),
    ])
    .stdin(Stdio::null())
    .stderr(Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x0800_0000);
    }
    let output = cmd.output().ok()?;
    if !output.status.success() {
        return None;
    }
    let dir = std::str::from_utf8(&output.stdout).ok()?.trim().to_string();
    (!dir.is_empty()).then_some(dir)
}

/// Validates the selected build and folders, saves the launcher choices and
/// starts the game. Returns once the game has survived startup briefly, so an
/// immediate failure is reported here instead of disappearing with the window.
#[tauri::command]
pub async fn launch_game(
    window: tauri::WebviewWindow,
    host: tauri::State<'_, Host>,
    settings: Settings,
    mut options: GameOptions,
) -> Result<(), Message> {
    // Launch settings (Settings panel), not menu-only choices.
    options.video_driver = settings.video_driver.trim().to_string();
    if options.log_level.is_empty() {
        options.log_level = settings.log_level.trim().to_string();
    }
    if options.extra_args.is_empty() {
        options.extra_args = settings.extra_args.trim().to_string();
    }
    if matches!(options.backend.as_str(), "shadow" | "compare") && options.shadow_height == 0 {
        options.monitor = window.current_monitor().ok().flatten()
            .or_else(|| window.primary_monitor().ok().flatten())
            .and_then(|m| game::ShadowDisplay::new(
                host.platform, &options.video_driver, options.backend == "compare",
                (m.size().width, m.size().height), m.scale_factor(),
            ));
    }
    let build = {
        let builds = host.builds.lock().unwrap_or_else(|e| e.into_inner());
        match &options.build {
            Some(id) => builds.iter().find(|b| &b.id == id),
            None => builds.first(),
        }
        .ok_or(msg!("err.launch.noBuild"))?
        .clone()
    };
    let (game, user) = game::folders_for(&build, &settings, &host.defaults);
    let game = fs::canonicalize(&game)
        .map_err(|e| msg!("err.launch.gameFolder", folder = game.display(), detail = e))?;
    let game = game::plain_path(game);
    game::validate_game_dir(&build, &game)?;
    fs::create_dir_all(&user).map_err(|e| msg!("err.launch.saveFolder", folder = user.display(), detail = e))?;
    let user = game::plain_path(fs::canonicalize(&user).map_err(|e| e.to_string())?);
    let spg_style = match options.glyphs.as_str() {
        "playstation" | "ps4" => Some("ps4"),
        "ps3" => Some("ps3"),
        "xb1" => Some("xb1"),
        _ => None,
    };
    let glyph_atlas = spg_style.and_then(|style| prepare_glyph_atlas(&host, &game, &user, style));
    if glyph_atlas.is_some() {
        // Keep the game on its native Xbox texture slot so the SPG2 overlay patches it cleanly.
        options.glyphs = "xbox".into();
    }
    let mut args = game::launch_arguments(
        host.platform,
        &build,
        &game,
        &user,
        &options,
        settings.vulkan_device,
    )?;
    let ps4_root = settings.ps4_dir.trim();
    let want_ps4_tex = !ps4_root.is_empty()
        && settings.ps4_textures
        && matches!(options.backend.as_str(), "shadow" | "compare");
    let want_ps4_cut = !ps4_root.is_empty() && settings.ps4_cutscenes;
    let (ps4_textures_env, ps4_cutscene_overlay) = if let Some(repo) = host.repo.clone() {
        if want_ps4_tex || want_ps4_cut {
            let game_c = game.clone();
            let user_c = user.clone();
            let ps4_path = std::path::PathBuf::from(ps4_root);
            let win = window.clone();
            let res = tauri::async_runtime::spawn_blocking(move || {
                let tex = if want_ps4_tex {
                    let _ = win.emit("launch-status", msg!("status.ps4Textures"));
                    prepare_ps4_textures(&repo, &game_c, &user_c, &ps4_path)
                } else {
                    None
                };
                let cut = if want_ps4_cut {
                    let _ = win.emit("launch-status", msg!("status.ps4Cutscenes"));
                    prepare_ps4_cutscenes(&repo, &game_c, &user_c, &ps4_path)
                } else {
                    None
                };
                (tex, cut)
            })
            .await
            .unwrap_or((None, None));
            let _ = window.emit("launch-status", msg!("status.starting"));
            res
        } else {
            (None, None)
        }
    } else {
        (None, None)
    };
    if let Some(overlay) = ps4_cutscene_overlay {
        if !args.iter().any(|a| a.starts_with("--title.game_vfs_overlay=")) {
            args.push(format!("--title.game_vfs_overlay={overlay}"));
        }
    }
    let executable = options.executable(&build)?;
    let mut command = crate::appimage::command(executable);
    command
        .env_remove("SOTR_PROFILE")
        .env_remove("SOTR_USERNAME")
        .env_remove("SOTR_GLYPH_ATLAS")
        .env_remove("SOTR_PS4_TEXTURES");
    if let Some(atlas) = glyph_atlas {
        command.env("SOTR_GLYPH_ATLAS", atlas);
    }
    if let Some(ps4_tex) = ps4_textures_env {
        command.env("SOTR_PS4_TEXTURES", ps4_tex);
    }
    if game::system_link_instance().is_none() {
        if settings.profile == "ingame" {
            command.env("SOTR_PROFILE", "ingame");
        } else {
            let profile = game::launch_profile(&user, &settings.profile, &settings.username)?;
            command.env("SOTR_PROFILE", profile.xuid).env("SOTR_USERNAME", profile.name);
        }
    }
    write_settings(&host.settings_file, &settings)?;

    let stdio_log = user.join("launcher-stdio.log");
    let output = fs::File::create(&stdio_log).map_err(|e| e.to_string())?;
    let exec_dir = executable.parent().filter(|p| !p.as_os_str().is_empty()).unwrap_or_else(|| std::path::Path::new("."));
    let mut child = command
        .args(&args)
        .current_dir(exec_dir)
        .stdout(Stdio::from(output.try_clone().map_err(|e| e.to_string())?))
        .stderr(Stdio::from(output))
        .spawn()
        .map_err(|e| msg!("err.launch.start", program = executable.display(), detail = e))?;
    allow_foreground(child.id());
    let exited = tauri::async_runtime::spawn_blocking(move || {
        let deadline = Instant::now() + Duration::from_millis(1500);
        while Instant::now() < deadline {
            match child.try_wait() {
                Ok(Some(status)) => return Some(status),
                Ok(None) => std::thread::sleep(Duration::from_millis(100)),
                Err(_) => break,
            }
        }
        None
    })
    .await
    .map_err(|e| e.to_string())?;
    if let Some(status) = exited.filter(|s| !s.success()) {
        return Err(msg!("err.launch.exited", status = status, log = stdio_log.display()));
    }
    Ok(window.close().map_err(|e| e.to_string())?)
}
