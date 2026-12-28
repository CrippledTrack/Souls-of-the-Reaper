//! Read the relative installation records published by scripts/game_bin.py.
use super::builds::{push_builds, shadow_ready};
use super::{game_folders, Build, Defaults, Platform, Settings};
use serde::Deserialize;
use std::{
    fs,
    path::{Path, PathBuf},
    time::SystemTime,
};

#[derive(Deserialize)]
struct Record {
    title: String,
    mode: String,
    runtime: Vec<PathBuf>,
}

fn installed(folder: &Path, title: &str, mode: &str) -> Option<PathBuf> {
    let candidate = |entry: fs::DirEntry| -> Option<(SystemTime, PathBuf)> {
        let name = entry.file_name();
        let stem = name.to_str()?.strip_suffix(".rexglue-0.16.0.json")?;
        if stem != "diablo3" && !stem.starts_with("diablo3-") {
            return None;
        }
        let info: Record = serde_json::from_slice(&fs::read(entry.path()).ok()?).ok()?;
        let exe = folder.join(stem);
        if (info.title != title && info.title != "native")
            || info.mode != mode
            || !exe.is_file()
            || (mode == "shadow" && !shadow_ready(&exe))
            || !info.runtime.iter().all(|p| folder.join(p).is_file())
        {
            return None;
        }
        Some((entry.metadata().ok()?.modified().ok()?, exe))
    };
    fs::read_dir(folder)
        .ok()?
        .flatten()
        .filter_map(candidate)
        .max()
        .map(|(_, exe)| exe)
}

/// Staged hosts supersede matching build-tree entries independently for each renderer.
pub fn prefer_staged(
    builds: &mut Vec<Build>,
    platform: Platform,
    settings: &Settings,
    defaults: &Defaults,
) {
    let arch = match platform {
        Platform::Linux => "linux-x64",
        Platform::MacOs => platform.build_prefix(),
        Platform::Windows => return,
    };
    let (base, update_game) = game_folders(settings, defaults);
    for (update, game, title) in [(false, base, "base"), (true, update_game, "update")] {
        let root = game.join("bin").join(arch);
        for development in [false, true] {
            let folder = if development {
                root.join("development")
            } else {
                root.clone()
            };
            let label = if development { " (Development)" } else { "" };
            let shadow = installed(&folder, title, "shadow");
            for (basic, mode) in [(false, "normal"), (true, "basic")] {
                let normal = installed(&folder, title, mode);
                let alternate = shadow.as_ref().filter(|_| !basic);
                let Some(exe) = normal.as_ref().or(alternate) else {
                    continue;
                };
                push_builds(builds, update, basic, exe, None, label, development);
                for b in builds.iter_mut().filter(|b| {
                    b.update == update && b.basic == basic && b.development == development
                }) {
                    if let Some(path) = &normal {
                        b.executable = path.clone();
                    } else if b.shadow_executable.as_ref() == Some(&b.executable) {
                        b.executable = exe.clone();
                    }
                    if let Some(path) = alternate {
                        b.shadow_executable = Some(path.clone());
                    }
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::game::{default_folders, test_support::scratch};

    #[test]
    fn custom_game_folder_supports_combined_basic_shadow_and_development() {
        let root = scratch("staging");
        let game = root.join("Moved Game");
        let bin = game.join("bin/linux-x64");
        fs::create_dir_all(bin.join("development")).unwrap();
        fs::create_dir_all(bin.join("xenosrecomp")).unwrap();
        for file in [
            "XenosRecomp",
            "libdxcompiler.so",
            "libdxil.so",
            "shader_common.h",
        ] {
            fs::write(bin.join("xenosrecomp").join(file), "").unwrap();
        }
        let defaults = default_folders(Platform::Linux, &root, &root);
        let settings = Settings {
            game_dir: game.display().to_string(),
            ..Settings::default()
        };
        for (name, title, mode) in [
            ("diablo3", "native", "normal"),
            ("diablo3-base-basic", "base", "basic"),
            ("diablo3-update-shadow", "update", "shadow"),
            ("development/diablo3-base", "base", "normal"),
        ] {
            fs::write(bin.join(name), "").unwrap();
            fs::write(
                bin.join(format!("{name}.rexglue-0.16.0.json")),
                serde_json::json!({"title":title,"mode":mode,"runtime":[]}).to_string(),
            )
            .unwrap();
        }
        let mut builds = vec![];
        push_builds(&mut builds, false, false, Path::new("old"), None, "", false);
        prefer_staged(&mut builds, Platform::Linux, &settings, &defaults);
        assert_eq!(builds.len(), 7);
        for b in builds.iter().filter(|b| !b.basic && !b.development) {
            assert_eq!(b.executable, bin.join("diablo3"));
            assert_eq!(
                b.shadow_executable,
                b.update.then(|| bin.join("diablo3-update-shadow"))
            );
        }
        assert!(builds.iter().any(|b| b.basic && !b.update));
        assert_eq!(builds.iter().filter(|b| b.development).count(), 2);
    }
}
