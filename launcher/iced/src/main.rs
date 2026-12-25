#![cfg_attr(target_os = "windows", windows_subsystem = "windows")]
mod art;
#[allow(dead_code, unused_imports)]
#[path = "../../tauri/src-tauri/src/game/mod.rs"]
mod game;
#[path = "../../tauri/src-tauri/src/message.rs"]
mod message;
mod runtime;
mod ui;

use iced::{Size, Subscription, Task, Theme};
use runtime::Runtime;
use serde_json::json;
use std::{
    fs,
    io::{Read, Seek, SeekFrom},
    path::PathBuf,
    process::Child,
    time::Duration,
};

const INITIAL: Size = Size::new(1280., 800.);
fn main() -> iced::Result {
    iced::application(App::new, App::update, App::view)
        .title("Game Launcher")
        .window(iced::window::Settings {
            size: INITIAL,
            min_size: Some(Size::new(840., 560.)),
            ..Default::default()
        })
        .centered()
        .theme(|_: &App| Theme::Dark)
        .antialiasing(true)
        .font(&include_bytes!("../../tauri/src/assets/old-fenris.ttf")[..])
        .subscription(App::events)
        .run()
}
#[derive(Debug, Clone, Copy, PartialEq)]
enum Page {
    Home,
    Game,
    Video,
    Files,
    Build,
}
#[derive(Debug, Clone, Copy)]
enum Field {
    Disc,
    Patch,
    Game,
    User,
    Update,
    Cmake,
}
impl Field {
    fn get(self, s: &mut game::Settings) -> &mut String {
        match self {
            Self::Disc => &mut s.build_iso,
            Self::Patch => &mut s.build_title_update,
            Self::Game => &mut s.game_dir,
            Self::User => &mut s.user_data_root,
            Self::Update => &mut s.user_data_root_update,
            Self::Cmake => &mut s.build_cmake,
        }
    }
}
#[derive(Debug, Clone)]
enum Msg {
    Resize(Size),
    Tick(iced::time::Instant),
    Go(Page),
    Set(&'static str, i64),
    Select(String),
    Driver(String),
    Device(String),
    Edit(Field, String),
    Browse(Field),
    Picked(Field, Option<PathBuf>),
    Save,
    Play,
    Started(Result<(), String>),
    Refresh,
    Variant(bool, bool),
    Approve(bool),
    Compile,
    Poll,
    Cancel,
}
struct Job {
    child: Child,
    log: PathBuf,
    variant: String,
}
impl Drop for Job {
    fn drop(&mut self) {
        if matches!(self.child.try_wait(), Ok(None)) {
            #[cfg(unix)]
            // The Python build client leads a dedicated process group.
            unsafe {
                libc::kill(-(self.child.id() as i32), libc::SIGTERM);
            }
            let _ = self.child.kill();
            let _ = self.child.wait();
        }
    }
}
struct App {
    rt: Runtime,
    sky: art::Sky,
    backdrop: art::Backdrop,
    page: Page,
    size: Size,
    // Keep the last panel mounted while it slides offscreen.
    drawer: Page,
    slide: iced::animation::Animation<bool>,
    now: iced::time::Instant,
    status: String,
    starting: bool,
    update_game: bool,
    basic: bool,
    approve: bool,
    job: Option<Job>,
    log: String,
}
impl App {
    fn new() -> Self {
        let rt = Runtime::load();
        let update_game = rt.selected().is_some_and(|b| b.update);
        Self {
            backdrop: art::Backdrop::load(&rt),
            rt,
            sky: Default::default(),
            page: Page::Home,
            size: INITIAL,
            drawer: Page::Game,
            slide: iced::animation::Animation::new(false)
                .duration(Duration::from_millis(220))
                .easing(iced::animation::Easing::EaseOutQuint),
            now: iced::time::Instant::now(),
            status: String::new(),
            starting: false,
            update_game,
            basic: false,
            approve: false,
            job: None,
            log: String::new(),
        }
    }
    fn events(&self) -> Subscription<Msg> {
        let mut events = vec![
            iced::window::resize_events().map(|(_, size)| Msg::Resize(size)),
            iced::keyboard::listen().filter_map(|key| match key {
                iced::keyboard::Event::KeyPressed {
                    key: iced::keyboard::Key::Named(iced::keyboard::key::Named::Escape),
                    ..
                } => Some(Msg::Go(Page::Home)),
                _ => None,
            }),
        ];
        if self.job.is_some() {
            events.push(iced::time::every(Duration::from_millis(400)).map(|_| Msg::Poll));
        }
        if self.slide.is_animating(self.now) {
            events.push(iced::window::frames().map(Msg::Tick));
        }
        Subscription::batch(events)
    }
    fn navigate(&mut self, page: Page) {
        self.page = page;
        self.now = iced::time::Instant::now();
        if page != Page::Home {
            self.drawer = page;
        }
        self.slide.go_mut(page != Page::Home, self.now);
    }
    fn build(&self) -> Result<Job, String> {
        let variant = format!(
            "{}{}",
            if self.update_game { "update" } else { "base" },
            if self.basic { "-plain" } else { "" }
        );
        let mut cmd = self.rt.compile(&variant, self.approve)?;
        let log = self.rt.config.with_file_name("build.log");
        let err = |e: std::io::Error| e.to_string();
        let file = fs::File::create(&log).map_err(err)?;
        let child = cmd
            .stdout(file.try_clone().map_err(err)?)
            .stderr(file)
            .spawn()
            .map_err(err)?;
        Ok(Job { child, log, variant })
    }
    fn poll(&mut self) {
        let Some(job) = self.job.as_mut() else { return };
        if let Ok(mut f) = fs::File::open(&job.log) {
            let _ = f.seek(SeekFrom::End(-4096));
            let mut bytes = vec![];
            let _ = f.read_to_end(&mut bytes);
            self.log = String::from_utf8_lossy(&bytes)
                .lines()
                .rev()
                .take(7)
                .map(|s| s.chars().take(87).collect::<String>())
                .collect::<Vec<_>>()
                .into_iter()
                .rev()
                .collect::<Vec<_>>()
                .join("\n");
        }
        match job.child.try_wait() {
            Ok(None) => return,
            Ok(Some(exit)) if exit.success() => {
                let id = match job.variant.as_str() {
                    "base" => "extras",
                    "update" => "update-extras",
                    id => id,
                };
                self.rt.settings.ui_state["build"] = json!(id);
                self.rt.refresh();
                self.backdrop = art::Backdrop::load(&self.rt);
                self.status = "Build complete".into();
                self.navigate(Page::Home);
            }
            _ => self.status = format!("Build failed. See {}", job.log.display()),
        }
        self.job = None;
    }
    fn update(&mut self, msg: Msg) -> Task<Msg> {
        if !matches!(msg, Msg::Resize(_) | Msg::Tick(_)) {
            if self.starting && !matches!(msg, Msg::Started(_)) {
                return Task::none();
            }
            if self.job.is_some() && !matches!(msg, Msg::Poll | Msg::Cancel) {
                return Task::none();
            }
            self.status.clear();
        }
        match msg {
            Msg::Tick(now) => self.now = now,
            Msg::Resize(size) => self.size = size,
            Msg::Go(p) => self.navigate(p),
            Msg::Set(k, v) => {
                self.rt.settings.ui_state[k] = json!(v);
                if k == "fps" {
                    self.rt.settings.ui_state["fpsVersion"] = json!(2);
                }
            }
            Msg::Select(id) => {
                self.rt.settings.ui_state["build"] = json!(id);
                self.backdrop.sync(&self.rt);
            }
            Msg::Driver(v) => self.rt.settings.video_driver = v,
            Msg::Device(v) => {
                if v.is_empty() {
                    self.rt.settings.vulkan_device = -1
                } else if let Ok(n @ 0..=15) = v.parse() {
                    self.rt.settings.vulkan_device = n
                }
            }
            Msg::Refresh => {
                self.rt.refresh();
                self.backdrop = art::Backdrop::load(&self.rt);
                self.status = format!("{} launch options found", self.rt.builds.len())
            }
            Msg::Edit(k, v) => *k.get(&mut self.rt.settings) = v,
            Msg::Browse(k) => {
                return Task::perform(
                    async move {
                        let d = rfd::AsyncFileDialog::new();
                        let item = match k {
                            Field::Disc | Field::Patch | Field::Cmake => d.pick_file().await,
                            _ => d.pick_folder().await,
                        };
                        item.map(|h| h.path().to_owned())
                    },
                    move |v| Msg::Picked(k, v),
                )
            }
            Msg::Picked(k, Some(v)) => *k.get(&mut self.rt.settings) = v.display().to_string(),
            Msg::Picked(_, None) => {}
            Msg::Variant(up, basic) => {
                self.update_game = up;
                self.basic = basic
            }
            Msg::Approve(on) => self.approve = on,
            Msg::Poll => self.poll(),
            Msg::Cancel => {
                self.job = None;
                self.status = "Build cancelled".into()
            }
            Msg::Started(Ok(())) => return iced::exit(),
            Msg::Started(Err(e)) => {
                self.starting = false;
                self.status = e
            }
            Msg::Save | Msg::Play | Msg::Compile => {
                if let Err(e) = self.rt.save() {
                    self.status = e.to_string();
                    return Task::none();
                }
                match msg {
                    Msg::Save => {
                        self.backdrop.sync(&self.rt);
                        self.navigate(Page::Home);
                        self.status = "Settings saved".into()
                    }
                    Msg::Play => {
                        if let Some(b) = self.rt.selected().cloned() {
                            self.starting = true;
                            let s = self.rt.settings.clone();
                            let d = self.rt.defaults.clone();
                            return Task::perform(
                                async move {
                                    tokio::task::spawn_blocking(move || runtime::launch(b, s, d))
                                        .await
                                        .unwrap_or_else(|e| Err(e.to_string()))
                                },
                                Msg::Started,
                            );
                        }
                    }
                    _ => {
                        self.log.clear();
                        match self.build() {
                            Ok(job) => self.job = Some(job),
                            Err(e) => self.status = e,
                        };
                        self.approve = false;
                    }
                }
            }
        }
        Task::none()
    }
}
