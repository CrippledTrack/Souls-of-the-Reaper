//! Game builds: discovery (source checkouts and release installs), the
//! update overlay layout and game-folder validation.

use super::*;
use crate::message::{msg, Message};
use serde::Serialize;
use sha2::{Digest, Sha256};
use std::{
    fs,
    path::{Path, PathBuf},
};

/// Verified guest executables (scripts/title_updates.py).
pub const BASE_HASH: &str = "cc918a70940517f974d0fd60d4936c8236e8dc21130cf4a8b8ae915451c289ef";

pub const USA_UPDATE_HASH: &str = "447652ffa8abe4c7b8bed590a3887efc23e1181fd836b7a3192b8a2a37ddf80f";

/// Update assets a staged update folder must hold (scripts/stage_title_update.py).
pub const UPDATE_CPKS: [&str; 4] = [
    "Patch.cpk",
    "Patch2.cpk",
    "enUS_Patch.cpk",
    "enUS_Patch2.cpk",
];

/// Id suffix of builds from a standalone launcher's Development sources.
pub(crate) const DEVELOPMENT_SUFFIX: &str = "-development";

#[derive(Clone, Debug, PartialEq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Build {
    pub id: String,
    pub label: String,
    pub update: bool,
    /// Launch with `--pc.extra_features`. An executable that carries the features
    /// is offered twice, with and without this, so the plain game stays one click away.
    pub extras: bool,
    /// Built by a standalone launcher from its Development sources (its own commit)
    /// rather than the stable release. These keep their own save folders.
    pub development: bool,
    pub basic: bool,
    pub glyphs: bool,
    pub executable: PathBuf,
    /// Same as executable when only the Shadow host is installed.
    pub shadow_executable: Option<PathBuf>,
    /// Release installs pair the executable with the game folder beside it.
    pub game_dir: Option<PathBuf>,
}

pub(crate) fn variant(update: bool, extras: bool) -> (&'static str, &'static str) {
    match (update, extras) {
        (false, false) => ("base", "Base"),
        (false, true) => ("extras", "Base + Extras"),
        (true, false) => ("update", "Update"),
        (true, true) => ("update-extras", "Update + Extras"),
    }
}

pub(crate) fn make_build(update: bool, extras: bool, executable: PathBuf, game_dir: Option<PathBuf>) -> Build {
    let (id, label) = variant(update, extras);
    Build {
        id: id.into(),
        label: label.into(),
        update,
        extras,
        development: false,
        basic: false,
        glyphs: false,
        shadow_executable: None,
        executable,
        game_dir,
    }
}

/// Folder names the overlay is staged under, newest first.
pub(crate) const OVERLAY_NAMES: [&str; 2] = ["update", "tu2"];

/// Where an update game folder keeps its files: `(update root, executable)`. The overlay
/// layout puts the patched executable and update CPKs in `<game>/update` beside the
/// unmodified disc; otherwise the folder is a complete staged copy.
pub fn update_layout(game: &Path) -> (PathBuf, PathBuf) {
    // The overlay was staged as `tu2` before it was renamed; that folder still works.
    for name in OVERLAY_NAMES {
        let overlay = game.join(name);
        if overlay.join("Default.xex").is_file() {
            return (overlay.clone(), overlay.join("Default.xex"));
        }
    }
    (game.to_path_buf(), game.join("Default.xex"))
}

pub fn sha256_file(path: &Path) -> Result<String, String> {
    let mut file = fs::File::open(path).map_err(|e| format!("{}: {e}", path.display()))?;
    let mut hasher = Sha256::new();
    std::io::copy(&mut file, &mut hasher).map_err(|e| format!("{}: {e}", path.display()))?;
    Ok(format!("{:x}", hasher.finalize()))
}

/// Adds the builds an executable offers: plain, and with extras when it was
/// compiled with the optional PC features. Earlier entries win a duplicate.
/// `label` is appended to the variant's label, e.g. " (beta-1.4)"; `development`
/// marks builds from a standalone launcher's Development sources (own ids).
pub(crate) fn push_builds(
    builds: &mut Vec<Build>,
    update: bool,
    basic: bool,
    executable: &Path,
    game_dir: Option<&Path>,
    label: &str,
    development: bool,
) {
    for extras in [false, true] {
        if (extras && basic)
            || builds.iter().any(|b| b.basic == basic && b.update == update && b.extras == extras && b.development == development)
        {
            continue;
        }
        let mut build = make_build(
            update,
            extras,
            executable.to_path_buf(),
            game_dir.map(Path::to_path_buf),
        );
        if basic {
            build.id += "-plain";
            build.label += " (Basic)";
        }
        build.label += label;
        build.basic = basic;
        build.glyphs = extras;
        if development {
            build.id += DEVELOPMENT_SUFFIX;
            build.development = true;
        }
        builds.push(build);
    }
}

/// A fetched source tree a standalone launcher builds in.
pub struct SourceTree<'a> {
    pub root: &'a Path,
    /// Appended to the labels of its builds: " (beta-1.4)", " (Development)".
    pub label: &'a str,
    /// The Development sources (the launcher's own commit).
    pub development: bool,
}

pub(super) fn shadow_ready(platform: Platform, exe: &Path) -> bool {
    let dir = exe.with_file_name("xenosrecomp");
    let files: &[&str] = match platform {
        Platform::Linux => &["XenosRecomp", "libdxcompiler.so", "libdxil.so"],
        Platform::Windows => &["XenosRecomp.exe", "dxcompiler.dll", "dxil.dll"],
        Platform::MacOs => &["XenosRecomp", "libdxcompiler.dylib"],
    };
    exe.is_file() && dir.join("shader_common.h").is_file()
        && files.iter().all(|name| dir.join(name).is_file())
}

/// An incremental build may leave the requested executable older than a
/// different build. Prefer the requested output until the next discovery.
pub fn prefer_shadow_output(builds: &mut [Build], platform: Platform, repo: &Path, variants: &[String], development: bool) {
    let out = repo.join("port/out/build");
    let has = |title| variants.iter().any(|name| name == title);
    let paired = has("base") && has("update");
    for build in builds {
        if build.basic || build.development != development || build.game_dir.is_some()
            || !has(if build.update { "update" } else { "base" }) {
            continue;
        }
        let kind = if paired { "native-shared" } else if build.update { "basic-update" } else { "basic" };
        let folder = format!("{}-{kind}-016", platform.build_prefix());
        let exe = out.join(folder).join("shadow").join(platform.executable());
        if shadow_ready(platform, &exe) {
            if build.shadow_executable.as_ref() == Some(&build.executable) {
                build.executable = exe.clone();
            }
            build.shadow_executable = Some(exe);
        }
    }
}

/// Only search the isolated 0.16.0 output directories.
fn discover_tree(builds: &mut Vec<Build>, platform: Platform, root: &Path, label: &str, development: bool) {
    for (update, suffix) in [(false, ""), (true, "-update")] {
        let out = root.join("port/out/build");
        let prefix = platform.build_prefix();
        let separate = out.join(format!("{prefix}-basic{suffix}-016"));
        let native = out.join(format!("{prefix}-native-shared-016"));
        let title = if update { "update" } else { "base" };
        let shared = out.join(format!("{prefix}-shared-016")).join(title);
        let native_unshared = out.join(format!("{prefix}-native-016"));
        let shadow = [&separate, &shared, &native_unshared, &native].into_iter()
            .map(|dir| dir.join("shadow").join(platform.executable()))
            .filter(|exe| shadow_ready(platform, exe))
            .max_by_key(|exe| exe.metadata().and_then(|m| m.modified()).ok());
        for (basic, folder) in [(false, "normal"), (true, "")] {
            // Keep one menu entry per title and mode. A later single-title
            // rebuild should supersede an older combined executable and vice versa.
            let newest = [&separate, &native].into_iter()
                .map(|dir| dir.join(folder).join(platform.executable()))
                .filter(|exe| exe.is_file())
                .max_by_key(|exe| exe.metadata().and_then(|m| m.modified()).ok());
            let alternate = shadow.as_ref().filter(|_| !basic);
            if let Some(exe) = newest.as_ref().or(alternate) {
                let start = builds.len();
                push_builds(builds, update, basic, exe, None, label, development);
                for build in &mut builds[start..] {
                    build.shadow_executable = alternate.cloned();
                }
            }
        }
    }
}

/// A packaged executable must include the version and variant file from port/basic.
pub fn discover_builds(
    platform: Platform,
    launcher_dir: &Path,
    search_from: &[PathBuf],
    trees: &[SourceTree],
) -> Vec<Build> {
    let mut builds = Vec::new();
    let installed = launcher_dir.join(platform.executable());
    if installed.is_file() {
        let marker = fs::read_to_string(launcher_dir.join("rexglue-0.16.0")).unwrap_or_default();
        let game = launcher_dir.join("game");
        match marker.trim() {
            variant @ ("base" | "base-basic" | "update" | "update-basic") => {
                push_builds(&mut builds, variant.starts_with("update"), variant.ends_with("-basic"),
                    &installed, Some(&game), "", false);
            }
            variant @ ("base-shadow" | "update-shadow" | "native-shadow")
                if shadow_ready(platform, &installed) =>
            {
                for update in [false, true] {
                    if variant == "native-shadow" || update == variant.starts_with("update") {
                        push_builds(&mut builds, update, false, &installed, Some(&game), "", false);
                    }
                }
                for build in &mut builds {
                    build.shadow_executable = Some(installed.clone());
                }
            }
            _ => {}
        }
    }
    if let Some(root) = repository_root(search_from) {
        discover_tree(&mut builds, platform, &root, "", false);
    }
    for tree in trees {
        discover_tree(&mut builds, platform, tree.root, tree.label, tree.development);
    }
    builds
}

pub fn repository_root(search_from: &[PathBuf]) -> Option<PathBuf> {
    search_from.iter().find_map(|start| {
        start
            .ancestors()
            .find(|p| p.join("port/CMakeLists.txt").is_file())
            .map(Path::to_path_buf)
    })
}

/// Checks the game folder holds the executable this build was compiled for.
pub fn validate_game_dir(build: &Build, game: &Path) -> Result<(), Message> {
    let (update_root, update_xex) = update_layout(game);
    let xex = if build.update { update_xex } else { game.join("Default.xex") };
    let folder = game.display();
    if !xex.is_file() {
        return Err(if build.update {
            msg!("err.gameDir.noXex.update", folder = folder)
        } else {
            msg!("err.gameDir.noXex.base", folder = folder)
        });
    }
    let hash = sha256_file(&xex)?;
    let (expected, other) = if build.update { (USA_UPDATE_HASH, BASE_HASH) } else { (BASE_HASH, USA_UPDATE_HASH) };
    if hash != expected {
        if build.update && hash == other && xex.parent() == Some(game) {
            return Err(msg!("err.gameDir.updateNotInstalled", folder = folder));
        }
        return Err(match (hash == other, build.update) {
            // The folder holds the other executable.
            (true, true) => msg!("err.gameDir.holdsBase", folder = folder, build = &build.label),
            (true, false) => msg!("err.gameDir.holdsUpdate", folder = folder, build = &build.label),
            (false, true) => msg!("err.gameDir.unverified.update", folder = folder),
            (false, false) => msg!("err.gameDir.unverified.base", folder = folder),
        });
    }
    if build.update {
        if let Some(missing) = UPDATE_CPKS
            .iter()
            .find(|n| !update_root.join("CPKs").join(n).is_file())
        {
            return Err(msg!("err.gameDir.missingCpk", file = missing, folder = update_root.display()));
        }
    }
    Ok(())
}

/// True when an update build exists and its game folder holds the verified update
/// executable and CPKs. The title update is an overlay in the base game folder, so providing
/// the update is what makes the update builds usable.
pub fn update_installed(builds: &[Build], settings: &Settings, defaults: &Defaults) -> bool {
    builds.iter().filter(|b| b.update).any(|b| {
        let (game, _) = folders_for(b, settings, defaults);
        validate_game_dir(b, &game).is_ok()
    })
}

/// Seeds the menu's build choice when none was saved (or the saved one is gone):
/// Update + Extras when the update is installed, else the best there is (update over
/// base, extras over plain, stable over Development). An explicit saved choice is
/// never overridden.
pub fn apply_default_build(
    ui_state: &mut serde_json::Value,
    builds: &[Build],
    update_installed: bool,
) {
    let saved = ui_state
        .get("build")
        .and_then(|v| v.as_str())
        .is_some_and(|id| builds.iter().any(|b| b.id == id));
    if saved {
        return;
    }
    // The update over the base game (when its files are installed), + Extras over the
    // plain build, and the stable or checkout builds over Development ones: the same
    // preference as the Build panel's choice after a build.
    let score = |b: &Build| (!b.development, b.update && update_installed, b.extras);
    let pick = builds.iter().filter(|b| update_installed || !b.update).max_by_key(|b| score(b));
    if let (Some(build), Some(state)) = (pick, ui_state.as_object_mut()) {
        state.insert("build".into(), build.id.clone().into());
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::game::test_support::*;

    #[test]
    fn update_becomes_the_default_build_when_it_is_installed() {
        let builds = [pair(false, false), pair(false, true), pair(true, false), pair(true, true)];
        let mut state = serde_json::json!({ "res": -1 });
        apply_default_build(&mut state, &builds, true);
        assert_eq!(state["build"], "update-extras", "the update, with the extras");
        assert_eq!(state["res"], -1, "other saved menu state is kept");

        // Extras builds first: the update default keeps extras.
        let extras_first = [pair(false, true), pair(true, true)];
        let mut state = serde_json::Value::Null;
        state = if state.is_null() { serde_json::json!({}) } else { state };
        apply_default_build(&mut state, &extras_first, true);
        assert_eq!(state["build"], "update-extras");
    }

    #[test]
    fn default_build_respects_saved_choice_and_missing_update() {
        let builds = [pair(false, false), pair(true, false)];
        let mut saved = serde_json::json!({ "build": "base" });
        apply_default_build(&mut saved, &builds, true);
        assert_eq!(saved["build"], "base", "explicit choice wins");
        let mut none = serde_json::json!({});
        apply_default_build(&mut none, &builds, false);
        assert_eq!(none["build"], "base", "no update files: the base game");
        let mut stale = serde_json::json!({ "build": "update-plain" });
        apply_default_build(&mut stale, &builds, true);
        assert_eq!(stale["build"], "update", "a saved build that no longer exists is replaced");
        let mut only_base = serde_json::json!({});
        apply_default_build(&mut only_base, &[pair(false, false), pair(false, true)], true);
        assert_eq!(only_base["build"], "extras", "no update build: the base game with the extras");
        let mut development = pair(true, true);
        development.development = true;
        development.id += "-development";
        let mut both = serde_json::json!({});
        apply_default_build(&mut both, &[pair(false, true), development], true);
        assert_eq!(both["build"], "extras", "stable builds over Development ones");
    }

    #[test]
    fn only_discovers_016_hosts_and_keeps_basic_separate() {
        let root = scratch("discover016");
        let out = root.join("port/out/build");
        let prefix = Platform::Linux.build_prefix();
        for suffix in ["amd64-relwithdebinfo", "basic-update-015",
                       "basic-016", "basic-016/normal", "basic-update-016/normal"] {
            let name = format!("{prefix}-{suffix}");
            fs::create_dir_all(out.join(&name)).unwrap();
            fs::write(out.join(name).join("diablo3"), "").unwrap();
        }
        fs::write(root.join("port/CMakeLists.txt"), "").unwrap();
        let builds = discover_builds(Platform::Linux, &root, &[root.clone()], &[]);
        assert_eq!(builds.iter().map(|b| b.id.as_str()).collect::<Vec<_>>(),
            ["base", "extras", "base-plain", "update", "update-extras"]);
        assert!(builds[2].executable.ends_with(format!("{prefix}-basic-016/diablo3")));
        assert!(builds[1].glyphs);
    }

    #[test]
    fn native_hosts_offer_both_titles_without_duplicate_modes() {
        let root = scratch("native016");
        let out = root.join("port/out/build");
        let native = out.join(format!("{}-native-shared-016", Platform::Linux.build_prefix()));
        fs::create_dir_all(native.join("normal")).unwrap();
        fs::write(native.join("diablo3"), "").unwrap();
        fs::write(native.join("normal/diablo3"), "").unwrap();
        fs::write(root.join("port/CMakeLists.txt"), "").unwrap();
        let discover = || discover_builds(Platform::Linux, &root, &[root.clone()], &[]);
        let builds = discover();
        assert_eq!(builds.len(), 6);
        assert!(builds.iter().all(|b| b.executable.starts_with(&native)));
        let single = out.join(format!("{}-basic-update-016/normal/diablo3", Platform::Linux.build_prefix()));
        fs::create_dir_all(single.parent().unwrap()).unwrap();
        fs::write(&single, "").unwrap();
        fs::File::open(native.join("normal/diablo3")).unwrap()
            .set_modified(std::time::UNIX_EPOCH).unwrap();
        let builds = discover();
        assert_eq!(builds.len(), 6);
        for build in builds {
            assert_eq!(build.executable == single, build.update && !build.basic);
        }
    }

    #[test]
    fn packaged_build_requires_016_marker() {
        let root = scratch("packaged016");
        fs::write(root.join("diablo3.exe"), "pc_use_saved_render_scale").unwrap();
        fs::write(root.join("rexglue-0.15.0"), "update-basic").unwrap();
        assert!(discover_builds(Platform::Windows, &root, &[], &[]).is_empty());
        fs::write(root.join("rexglue-0.16.0"), "update-basic").unwrap();
        let builds = discover_builds(Platform::Windows, &root, &[], &[]);
        assert_eq!(builds.len(), 1);
        assert_eq!(builds[0].id, "update-plain");
    }

    #[test]
    fn validation_names_the_folder_mismatch() {
        let game = scratch("validate");
        assert_eq!(validate_game_dir(&build(false, false), &game).unwrap_err().key, "err.gameDir.noXex.base");
        fs::write(game.join("Default.xex"), "not a real xex").unwrap();
        assert_eq!(validate_game_dir(&build(true, false), &game).unwrap_err().key, "err.gameDir.unverified.update");
        fs::remove_dir_all(game).unwrap();
    }

    #[test]
    fn legacy_tu2_overlay_saves_and_staged_folder_are_still_found() {
        let root = scratch("legacy-tu2");
        let game = root.join("game");
        fs::create_dir_all(game.join("tu2")).unwrap();
        fs::write(game.join("tu2").join("Default.xex"), b"x").unwrap();
        assert_eq!(update_layout(&game).0, game.join("tu2"));
        fs::create_dir_all(game.join("update")).unwrap();
        fs::write(game.join("update").join("Default.xex"), b"x").unwrap();
        assert_eq!(update_layout(&game).0, game.join("update"), "the new name wins");

        fs::create_dir_all(root.join("game-tu2")).unwrap();
        assert_eq!(default_folders(Platform::Linux, &root, &root).game_dir_update, root.join("game-tu2"));
    }

    #[test]
    fn shadow_hosts_require_staged_files_and_share_version_entries() {
        let root = scratch("shadow016");
        let native = root.join(format!("port/out/build/{}-native-shared-016", Platform::Linux.build_prefix()));
        let shadow = native.join("shadow");
        let converter = shadow.join("xenosrecomp");
        fs::create_dir_all(&converter).unwrap();
        fs::write(root.join("port/CMakeLists.txt"), "").unwrap();
        fs::write(shadow.join("diablo3"), "").unwrap();
        let discover = || discover_builds(Platform::Linux, &root, &[root.clone()], &[]);
        assert!(discover().is_empty());
        for file in ["XenosRecomp", "libdxcompiler.so", "libdxil.so", "shader_common.h"] {
            fs::write(converter.join(file), "").unwrap();
        }
        let builds = discover();
        assert_eq!(builds.len(), 4);
        assert!(builds.iter().all(|b| b.shadow_executable.as_ref() == Some(&b.executable)));
        let single = root.join(format!("port/out/build/{}-basic-update-016/shadow", Platform::Linux.build_prefix()));
        fs::create_dir_all(&single).unwrap();
        fs::write(single.join("diablo3"), "").unwrap();
        fs::create_dir_all(single.join("xenosrecomp")).unwrap();
        for entry in fs::read_dir(&converter).unwrap().flatten() {
            fs::copy(entry.path(), single.join("xenosrecomp").join(entry.file_name())).unwrap();
        }
        let mut builds = discover();
        prefer_shadow_output(&mut builds, Platform::Linux, &root, &["update".into()], false);
        assert!(builds.iter().filter(|b| b.update).all(|b| b.executable.starts_with(&single)));
        prefer_shadow_output(&mut builds, Platform::Linux, &root, &["base".into(), "update".into()], false);
        assert!(builds.iter().all(|b| b.executable.starts_with(&shadow)));
        fs::write(native.join("diablo3"), "").unwrap();
        fs::create_dir_all(native.join("normal")).unwrap();
        fs::write(native.join("normal/diablo3"), "").unwrap();
        let builds = discover();
        assert_eq!(builds.len(), 6);
        for b in builds {
            assert_eq!(b.shadow_executable.is_none(), b.basic);
            assert!(!b.executable.starts_with(&shadow));
        }
        fs::write(shadow.join("rexglue-0.16.0"), "native-shadow").unwrap();
        assert_eq!(discover_builds(Platform::Linux, &shadow, &[], &[]).len(), 4);
    }
}
