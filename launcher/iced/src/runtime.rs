use crate::{game::*, message::Message};
use serde_json::{json, Value};
use std::{
    fs, io,
    path::{Path, PathBuf},
    process::{Command, Stdio},
    thread,
    time::Duration,
};

pub const FPS: [u32; 5] = [30, 60, 120, 144, 240];
pub const LANG: [(&str, u32, u32); 6] = [
    ("English", 1, 103),
    ("Deutsch", 3, 24),
    ("Español", 5, 31),
    ("Italiano", 6, 50),
    ("Português", 9, 84),
    ("Русский", 12, 88),
];

pub struct Runtime {
    pub base: PathBuf,
    pub repo: Option<PathBuf>,
    pub defaults: Defaults,
    pub settings: Settings,
    pub builds: Vec<Build>,
    pub config: PathBuf,
}
fn reason(e: Message) -> String {
    let prefix = format!("\"{}\": ", e.key);
    let mut label = include_str!("../../tauri/src/locales/en.js")
        .lines()
        .find_map(|l| l.trim().strip_prefix(&prefix))
        .and_then(|s| serde_json::from_str::<String>(s.trim_end_matches(',')).ok())
        .unwrap_or_else(|| e.to_string());
    for (key, val) in e.params {
        label = label.replace(&format!("{{{key}}}"), &val)
    }
    label
}
impl Runtime {
    pub fn load() -> Self {
        let base = std::env::current_exe().unwrap().parent().unwrap().to_owned();
        let repo = repository_root(&[base.clone(), std::env::current_dir().unwrap_or_default()]);
        let config = dirs::config_dir()
            .unwrap_or_else(|| base.clone())
            .join("org.soulsofthereaper.launcher/launcher.json");
        let user = if cfg!(windows) {
            dirs::document_dir()
        } else {
            dirs::data_dir()
        }
        .unwrap_or_else(|| base.clone());
        let defaults = default_folders(Platform::current(), repo.as_ref().unwrap_or(&base), &user);
        let mut settings = parse_settings(&fs::read(&config).unwrap_or_default());
        if !settings.ui_state.is_object() {
            settings.ui_state = json!({"res":-1,"display":-1});
        }
        let mut rt = Self {
            base,
            repo,
            config,
            settings,
            defaults,
            builds: vec![],
        };
        rt.refresh();
        rt
    }
    pub fn refresh(&mut self) {
        self.builds = discover_builds(Platform::current(), &self.base, self.repo.as_slice(), &[]);
        let update = update_installed(&self.builds, &self.settings, &self.defaults);
        apply_default_build(&mut self.settings.ui_state, &self.builds, update);
    }
    pub fn save(&self) -> io::Result<()> {
        fs::create_dir_all(self.config.parent().unwrap())?;
        let tmp = self.config.with_extension(format!("{}.tmp", std::process::id()));
        fs::write(&tmp, serde_json::to_vec_pretty(&self.settings)?)?;
        fs::rename(tmp, &self.config)
    }
    pub fn selected(&self) -> Option<&Build> {
        self.builds
            .iter()
            .find(|b| self.settings.ui_state["build"] == b.id)
            .or(self.builds.first())
    }
    pub fn can_build(&self) -> bool {
        cfg!(target_os = "linux")
            && self
                .repo
                .as_ref()
                .is_some_and(|p| p.join("scripts/rexglue_basic.py").is_file())
    }
    pub fn compile(&self, variant: &str, approve: bool) -> Result<Command, String> {
        let repo = self
            .repo
            .as_ref()
            .filter(|_| self.can_build())
            .ok_or("Build from a Linux checkout.")?;
        let s = &self.settings;
        let request = BuildRequest {
            iso: s.build_iso.clone(),
            title_update: s.build_title_update.clone(),
            cmake: s.build_cmake.clone(),
            variants: vec![variant.into()],
            download_sdk: approve,
            ..Default::default()
        };
        let (base, update) = game_folders(s, &self.defaults);
        let args =
            build_client_arguments(Platform::current(), repo, &request, &base, &update).map_err(reason)?;
        let mut cmd = Command::new("python3");
        cmd.current_dir(repo).args(args).env("PYTHONUNBUFFERED", "1");
        #[cfg(unix)]
        {
            use std::os::unix::process::CommandExt;
            cmd.process_group(0);
        }
        Ok(cmd)
    }
}
pub fn choice(v: &Value, key: &str, default: i64, min: i64, max: i64) -> i64 {
    v[key]
        .as_i64()
        .filter(|n| (min..=max).contains(n))
        .unwrap_or(default)
}
pub fn options(s: &Settings, b: &Build) -> GameOptions {
    let v = &s.ui_state;
    let get = |k, d, a, z| choice(v, k, d, a, z);
    let fps = FPS[get("fps", 2, 0, 4) as usize];
    let (_, lang_id, country_id) = LANG[get("lang", 0, 0, 5) as usize];
    let min = if b.extras { -1 } else { 0 };
    GameOptions {
        build: Some(b.id.clone()),
        fps,
        lang_id,
        country_id,
        vsync: match get("vsyncMode", -1, -1, 1) {
            -1 => fps <= 60,
            n => n == 1,
        },
        mnk_mouse: get("mouse", 0, 0, 1) == 1,
        res_scale: (get("res", min, min, 2) + 1) as u32,
        fullscreen: match get("display", min, min, 1) {
            -1 => None,
            n => Some(n == 0),
        },
        rtp: if get("path", 1, 0, 1) == 0 { "rov" } else { "rtv" }.into(),
        backend: if cfg!(windows) && get("backend", 0, 0, 1) == 0 {
            "d3d12"
        } else {
            "vulkan"
        }
        .into(),
        vk_path: if get("vkpath", 1, 0, 1) == 0 { "fsi" } else { "fbo" }.into(),
        glyphs: ["xbox", "playstation", "auto"][get("glyphs", 2, 0, 2) as usize].into(),
        video_driver: s.video_driver.clone(),
    }
}
pub fn launch(b: Build, s: Settings, d: Defaults) -> Result<(), String> {
    let (root, user) = folders_for(&b, &s, &d);
    let err = |e: io::Error| e.to_string();
    let canonical = |p: &Path| {
        fs::canonicalize(p)
            .map(plain_path)
            .map_err(|e| format!("{} — {e}", p.display()))
    };
    let root = canonical(&root)?;
    validate_game_dir(&b, &root).map_err(reason)?;
    fs::create_dir_all(&user).map_err(err)?;
    let user = canonical(&user)?;
    let args = launch_arguments(
        Platform::current(),
        &b,
        &root,
        &user,
        &options(&s, &b),
        s.vulkan_device,
    )
    .map_err(reason)?;
    let log = user.join("launcher-stdio.log");
    let out = fs::File::create(&log).map_err(err)?;
    let mut child = Command::new(&b.executable)
        .args(args)
        .current_dir(b.executable.parent().unwrap())
        .stdout(Stdio::from(out.try_clone().map_err(err)?))
        .stderr(out)
        .spawn()
        .map_err(err)?;
    thread::sleep(Duration::from_millis(1500));
    if let Some(status) = child.try_wait().map_err(err)? {
        return Err(format!("Game exited ({status}). See {}", log.display()));
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    fn fixture() -> Runtime {
        let root = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..");
        Runtime {
            base: root.clone(),
            repo: Some(root.clone()),
            config: PathBuf::new(),
            defaults: default_folders(Platform::current(), &root, &root),
            settings: Settings::default(),
            builds: vec![],
        }
    }
    #[test]
    fn reads_shared_choices_and_preserves_extras_defaults() {
        let s = Settings {
            ui_state: json!({"fps":1,"lang":1,"res":-1,"display":-1,"glyphs":2,"vkpath":2}),
            ..Default::default()
        };
        let mut b = make_build(true, true, "host".into(), None);
        let o = options(&s, &b);
        assert_eq!((o.fps, o.vsync, o.lang_id, o.country_id), (60, true, 3, 24));
        assert_eq!(
            (o.res_scale, o.fullscreen, o.glyphs.as_str(), o.vk_path.as_str()),
            (0, None, "auto", "fbo")
        );
        b.extras = false;
        let o = options(&s, &b);
        assert_eq!((o.res_scale, o.fullscreen), (1, Some(true)));
    }
    #[test]
    fn invalid_indices_fall_back_to_valid_choices() {
        let s = Settings {
            ui_state: json!({"lang":-4,"fps":200,"glyphs":3,"res":4}),
            ..Default::default()
        };
        let b = make_build(false, false, "host".into(), None);
        let o = options(&s, &b);
        assert_eq!((o.lang_id, o.fps, o.res_scale), (1, 120, 1));
    }
    #[test]
    fn validation_errors_use_readable_labels() {
        let b = make_build(false, false, "host".into(), None);
        let error = validate_game_dir(&b, Path::new("missing game")).unwrap_err();
        let text = reason(error);
        assert!(text.contains("missing game") && !text.contains("err.gameDir") && !text.contains("{folder}"));
    }
    #[test]
    fn build_request_is_pinned_and_obeys_approval() {
        let rt = fixture();
        if !cfg!(target_os = "linux") {
            assert!(!rt.can_build());
            return;
        }
        for approved in [false, true] {
            let cmd = rt.compile("update-plain", approved).unwrap();
            let has = |flag: &str| cmd.get_args().any(|a| a == flag);
            assert!(has("--rexglue-015") && has("--variants=update-plain"));
            assert_eq!(has("--no-sdk-download"), !approved);
        }
    }
}
