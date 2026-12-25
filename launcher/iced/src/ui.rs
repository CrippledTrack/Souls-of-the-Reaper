use super::*;
use iced::{
    widget::{
        button, canvas, checkbox, column, container, mouse_area, opaque, pick_list, pin, row, scrollable,
        space, stack, text, text_input, Column,
    },
    Alignment::Center,
    Border, Bottom, Color, Element, Fill, Font, Right, Shadow, Vector,
};
use runtime::{choice, LANG};
type El<'a> = Element<'a, Msg>;
const TITLE: Font = Font::with_name("Old Fenris");
const BONE: Color = iced::color!(0xffe8bf);
const GOLD: Color = iced::color!(0xd8a568);
const DIM: Color = iced::color!(0xb7a69d);
fn style(on: bool, hot: bool) -> button::Style {
    button::Style {
        background: Some(
            if on {
                iced::color!(0x532722)
            } else if hot {
                iced::color!(0x352327)
            } else {
                Color::from_rgba8(26, 19, 21, 0.88)
            }
            .into(),
        ),
        text_color: if on || hot { BONE } else { DIM },
        border: Border {
            color: if on || hot { GOLD } else { iced::color!(0x4c3732) },
            width: 1.,
            radius: 3.into(),
        },
        ..Default::default()
    }
}
fn tab<'a>(label: impl Into<String>, selected: bool, msg: Msg) -> El<'a> {
    button(text(label.into()).size(14))
        .padding([9, 14])
        .style(move |_, s| style(selected, matches!(s, button::Status::Hovered)))
        .on_press(msg)
        .into()
}
fn primary(label: &str, msg: Msg) -> El<'_> {
    button(text(label).font(TITLE).size(24).width(156).align_x(Center))
        .padding([15, 18])
        .style(|_, s| {
            let hot = matches!(s, button::Status::Hovered);
            button::Style {
                background: Some(
                    if hot {
                        iced::color!(0xc23b1e)
                    } else {
                        iced::color!(0x922313)
                    }
                    .into(),
                ),
                border: Border {
                    width: 1.,
                    color: GOLD,
                    radius: 2.into(),
                },
                text_color: BONE,
                shadow: Shadow {
                    color: Color::from_rgba8(218, 46, 11, if hot { 0.6 } else { 0.32 }),
                    offset: Vector::ZERO,
                    blur_radius: 30.,
                },
                ..Default::default()
            }
        })
        .on_press(msg)
        .into()
}
fn label(s: &str) -> El<'_> {
    text(s).size(14).color(GOLD).into()
}
fn field<'a>(k: Field, name: &'a str, hint: &'a str, value: &'a str) -> El<'a> {
    column![
        label(name),
        row![
            text_input(hint, value)
                .size(14)
                .padding(10)
                .on_input(move |v| Msg::Edit(k, v)),
            tab("Browse", false, Msg::Browse(k))
        ]
        .spacing(8)
    ]
    .spacing(6)
    .into()
}
const RED: Color = iced::color!(0xe35541);
const PANEL: Color = iced::color!(0x171215);
fn strip(color: Color) -> container::Container<'static, Msg> {
    container(space()).style(move |_| container::Style::default().background(color))
}
impl App {
    fn bar(&self) -> El<'_> {
        let mut tabs = row![].align_y(Center).height(Fill).spacing(2);
        for (page, name) in [
            (Page::Home, "Home"),
            (Page::Game, "Game"),
            (Page::Video, "Graphics"),
            (Page::Files, "Folders"),
            (Page::Build, "Build"),
        ] {
            if page == Page::Build && !self.rt.can_build() {
                continue;
            }
            let active = self.page == page;
            let item = button(text(name).font(TITLE).size(17).height(Fill).align_y(Center))
                .padding([0, 17])
                .height(Fill)
                .style(move |_, status| button::Style {
                    background: active.then(|| iced::color!(0x2a1c20).into()),
                    text_color: if active || matches!(status, button::Status::Hovered) {
                        RED
                    } else {
                        DIM
                    },
                    ..Default::default()
                })
                .on_press(Msg::Go(page));
            tabs = tabs.push(
                column![
                    item,
                    strip(if active { RED } else { Color::TRANSPARENT })
                        .height(2)
                        .width(Fill)
                ]
                .width(iced::Shrink),
            );
        }
        let platform = match std::env::consts::OS {
            "windows" => "Windows",
            "macos" => "macOS",
            _ => "Linux",
        };
        let version = format!("v{}   ·   {platform}", env!("CARGO_PKG_VERSION"));
        let line = row![tabs, space().width(Fill), text(version).size(13).color(DIM)]
            .align_y(Center)
            .height(Fill)
            .padding([0, 16]);
        container(column![strip(iced::color!(0x87231f)).height(1).width(Fill), line])
            .height(52)
            .width(Fill)
            .style(|_| container::Style::default().background(PANEL))
            .into()
    }
    pub fn view(&self) -> El<'_> {
        let background: El = match &self.backdrop.image {
            Some(handle) => iced::widget::image(handle.clone())
                .width(Fill)
                .height(Fill)
                .content_fit(iced::ContentFit::Cover)
                .into(),
            None => canvas(&self.sky).width(Fill).height(Fill).into(),
        };
        let mut scene = stack![background].width(Fill).height(Fill);
        let progress = self.slide.interpolate(0., 1., self.now);
        if self.page != Page::Home || progress > 0. {
            let dim = strip(Color::from_rgba(0., 0., 0., 0.47 * progress))
                .width(Fill)
                .height(Fill);
            scene = scene.push(mouse_area(dim).on_press(Msg::Go(Page::Home)));
        }
        let languages = LANG.map(|l| l.0);
        let selected = choice(&self.rt.settings.ui_state, "lang", 0, 0, 5) as usize;
        let selector = pick_list(languages, Some(languages[selected]), move |name| {
            Msg::Set(
                "lang",
                languages.iter().position(|n| *n == name).unwrap_or(0) as i64,
            )
        })
        .text_size(14)
        .padding([8, 14])
        .style(|theme, status| {
            let mut appearance = iced::widget::pick_list::default(theme, status);
            appearance.background = PANEL.into();
            appearance.text_color = BONE;
            appearance.handle_color = GOLD;
            appearance.border.color = iced::color!(0x664638);
            appearance
        });
        scene = scene
            .push(container(selector).width(Fill).align_x(Right).padding([22, 24]))
            .push(self.home());
        if progress > 0. {
            let width = (self.size.width * 0.46).max(408.);
            scene = scene.push(pin(opaque(self.panel(width))).x((progress - 1.) * width));
        }
        column![scene, self.bar()].into()
    }
    fn home(&self) -> El<'_> {
        let selected = self.rt.selected();
        let (action, msg) = match selected {
            Some(_) => (if self.starting { "STARTING…" } else { "PLAY" }, Msg::Play),
            None if self.rt.can_build() => ("BUILD GAME", Msg::Go(Page::Build)),
            _ => ("REFRESH", Msg::Refresh),
        };
        let small = self.size.width < 1030.;
        let mut block = column![primary(action, msg), space().height(16)].align_x(Right);
        if let Some(b) = selected {
            let opt = runtime::options(&self.rt.settings, b);
            let scale = match opt.res_scale {
                0 => "Game resolution".to_owned(),
                n => format!("{}p", n * 720),
            };
            let display = match opt.fullscreen {
                None => "Game display",
                Some(true) => "Fullscreen",
                Some(false) => "Windowed",
            };
            let chip = |v: String, page| {
                button(text(v).size(13))
                    .padding([5, 10])
                    .style(|_, status| {
                        let mut s = style(false, matches!(status, button::Status::Hovered));
                        s.border.radius = 14.into();
                        s.text_color = BONE;
                        s
                    })
                    .on_press(Msg::Go(page))
            };
            block = block
                .push(
                    row![
                        chip(b.label.clone(), Page::Game),
                        chip(opt.backend.to_uppercase(), Page::Video),
                        chip(format!("{} FPS", opt.fps), Page::Video)
                    ]
                    .spacing(8),
                )
                .push(space().height(10))
                .push(
                    text(format!(
                        "{scale}   ·   {display}   ·   VSync {}",
                        if opt.vsync { "on" } else { "off" }
                    ))
                    .size(14)
                    .color(BONE),
                );
        }
        let hint = if !self.status.is_empty() {
            &self.status
        } else if selected.is_none() {
            "No ReXGlue 0.15.0 build found"
        } else {
            "ReXGlue 0.15.0"
        };
        block = block.push(space().height(10)).push(
            text(hint)
                .width(if small { 360. } else { 450. })
                .align_x(Right)
                .color(DIM)
                .size(13),
        );
        container(block)
            .width(Fill)
            .height(Fill)
            .align_x(Right)
            .align_y(Bottom)
            .padding(
                iced::Padding::ZERO
                    .right(if small { 24. } else { 40. })
                    .bottom(26),
            )
            .into()
    }
    fn choices(
        &self,
        name: &'static str,
        key: &'static str,
        labels: &[&str],
        start: i64,
        default: i64,
    ) -> El<'static> {
        let current = choice(
            &self.rt.settings.ui_state,
            key,
            default,
            start,
            start + labels.len() as i64 - 1,
        );
        let mut r = row![].spacing(5);
        for (i, &s) in labels.iter().enumerate() {
            let n = start + i as i64;
            r = r.push(tab(s, n == current, Msg::Set(key, n)));
        }
        if self.size.width < 1140. {
            column![label(name), r.wrap()].spacing(6).into()
        } else {
            row![container(label(name)).width(135), r.wrap()]
                .spacing(4)
                .align_y(Center)
                .into()
        }
    }
    fn panel(&self, width: f32) -> El<'_> {
        let s = &self.rt.settings;
        let extra = self.rt.selected().is_some_and(|b| b.extras);
        let mut body = Column::new().spacing(12);
        let title = match self.drawer {
            Page::Game => {
                let mut builds = row![].spacing(5);
                for b in &self.rt.builds {
                    builds = builds.push(tab(
                        &b.label,
                        self.rt.selected() == Some(b),
                        Msg::Select(b.id.clone()),
                    ))
                }
                body = body
                    .push(label("Game version"))
                    .push(builds.wrap())
                    .push(tab("Refresh builds", false, Msg::Refresh))
                    .push(self.choices("Mouse camera", "mouse", &["Off", "On"], 0, 0));
                if extra {
                    body = body.push(self.choices(
                        "Button icons",
                        "glyphs",
                        &["Xbox", "PlayStation", "Auto"],
                        0,
                        2,
                    ))
                }
                "Game"
            }
            Page::Video => {
                if cfg!(windows) {
                    body = body.push(self.choices("Renderer", "backend", &["D3D12", "Vulkan"], 0, 0))
                }
                if cfg!(windows) && choice(&s.ui_state, "backend", 0, 0, 1) == 0 {
                    body = body.push(self.choices("Render path", "path", &["ROV", "RTV"], 0, 1))
                } else {
                    body = body
                        .push(self.choices("Vulkan render path", "vkpath", &["FSI", "FBO"], 0, 1))
                        .push(
                            row![
                                container(label("Vulkan device")).width(127),
                                text_input(
                                    "Auto",
                                    &if s.vulkan_device < 0 {
                                        String::new()
                                    } else {
                                        s.vulkan_device.to_string()
                                    }
                                )
                                .width(100)
                                .on_input(Msg::Device)
                            ]
                            .spacing(12)
                            .align_y(Center),
                        )
                }
                body = body
                    .push(self.choices("Frame limit", "fps", &["30", "60", "120", "144", "240"], 0, 2))
                    .push(self.choices("VSync", "vsyncMode", &["Auto", "Off", "On"], -1, -1))
                    .push(if extra {
                        self.choices(
                            "Resolution",
                            "res",
                            &["In-game", "720p", "1440p", "2160p"],
                            -1,
                            -1,
                        )
                    } else {
                        self.choices("Resolution", "res", &["720p", "1440p", "2160p"], 0, 0)
                    })
                    .push(if extra {
                        self.choices(
                            "Display",
                            "display",
                            &["In-game", "Fullscreen", "Windowed"],
                            -1,
                            -1,
                        )
                    } else {
                        self.choices("Display", "display", &["Fullscreen", "Windowed"], 0, 0)
                    });
                if cfg!(target_os = "linux") {
                    let mut drivers = row![].spacing(5);
                    for (name, v) in [("Auto", ""), ("X11", "x11"), ("Wayland", "wayland")] {
                        drivers = drivers.push(tab(name, s.video_driver == v, Msg::Driver(v.into())))
                    }
                    body = body.push(
                        row![container(label("Display server")).width(135), drivers]
                            .spacing(4)
                            .align_y(Center),
                    );
                }
                "Graphics"
            }
            Page::Files => {
                body = body
                    .push(field(
                        Field::Game,
                        "Game folder",
                        "Default game folder",
                        &s.game_dir,
                    ))
                    .push(field(Field::User, "Base saves", "Automatic", &s.user_data_root))
                    .push(field(
                        Field::Update,
                        "Update saves",
                        "Automatic",
                        &s.user_data_root_update,
                    ))
                    .push(
                        text(format!(
                            "Default game folder\n{}",
                            self.rt.defaults.game_dir.display()
                        ))
                        .size(14)
                        .color(DIM),
                    );
                "Folders"
            }
            _ => {
                if self.job.is_some() {
                    body = body
                        .push(label("Compiling with ReXGlue 0.15.0"))
                        .push(text(&self.log).size(13));
                } else {
                    body = body
                        .push(
                            row![
                                tab("Base", !self.update_game, Msg::Variant(false, self.basic)),
                                tab("Update", self.update_game, Msg::Variant(true, self.basic))
                            ]
                            .spacing(6),
                        )
                        .push(
                            row![
                                tab(
                                    "Normal + Extras",
                                    !self.basic,
                                    Msg::Variant(self.update_game, false)
                                ),
                                tab("Basic", self.basic, Msg::Variant(self.update_game, true))
                            ]
                            .spacing(6),
                        )
                        .push(field(
                            Field::Disc,
                            "USA disc image",
                            "Optional for extracted games",
                            &s.build_iso,
                        ));
                    if self.update_game {
                        body = body.push(field(
                            Field::Patch,
                            "USA title update",
                            "Optional for staged updates",
                            &s.build_title_update,
                        ))
                    }
                    body = body.push(field(
                        Field::Cmake,
                        "CMake executable",
                        "Search PATH",
                        &s.build_cmake,
                    ));
                }
                "Build game"
            }
        };
        let subtitle = match self.drawer {
            Page::Game => "Game version and input preferences",
            Page::Video => "Rendering, frame rate and display",
            Page::Files => "Game data and save locations",
            _ => "Compile with ReXGlue 0.15.0",
        };
        let heading = column![
            text(title).font(TITLE).size(30).color(BONE),
            text(subtitle).size(13).color(DIM)
        ]
        .spacing(4)
        .width(Fill);
        let action = if self.job.is_some() {
            tab("Cancel build", true, Msg::Cancel)
        } else if self.drawer == Page::Build {
            body = body.push(
                checkbox(self.approve)
                    .label("Allow SDK download or rebuild")
                    .on_toggle(Msg::Approve),
            );
            tab("Start build", true, Msg::Compile)
        } else {
            tab("Save", true, Msg::Save)
        };
        let header = row![heading, action].spacing(16).align_y(Center);
        let page =
            container(column![header, scrollable(body.width(Fill)).spacing(12).height(Fill)].spacing(22))
                .width(Fill)
                .height(Fill)
                .padding(if width < 490. { 20 } else { 28 });
        container(row![page, strip(iced::color!(0x87231f)).width(1).height(Fill)])
            .width(width)
            .height(Fill)
            .style(|_| container::Style::default().background(PANEL))
            .into()
    }
}
