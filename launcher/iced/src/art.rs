//! Cached vector backdrop. All distances use the reference 1024 × 620 scene.
use iced::{
    mouse,
    widget::canvas::{self, Frame, Geometry, Path, Stroke},
    Color, Point, Rectangle, Renderer, Theme, Vector,
};
use std::f32::consts::TAU;

#[derive(Default)]
pub struct Sky(canvas::Cache);
fn p(x: f32, y: f32) -> Point {
    Point::new(x, y)
}
fn ink(r: u8, g: u8, b: u8, a: f32) -> Color {
    Color::from_rgba8(r, g, b, a)
}
fn line(f: &mut Frame, a: Point, b: Point, c: Color, w: f32) {
    f.stroke(&Path::line(a, b), Stroke::default().with_width(w).with_color(c));
}
fn polygon(f: &mut Frame, v: &[Point], c: Color) {
    f.fill(
        &Path::new(|b| {
            b.move_to(v[0]);
            for &pt in &v[1..] {
                b.line_to(pt)
            }
            b.close()
        }),
        c,
    );
}
impl<M> canvas::Program<M> for Sky {
    type State = ();
    fn draw(
        &self,
        _: &(),
        renderer: &Renderer,
        _: &Theme,
        bounds: Rectangle,
        _: mouse::Cursor,
    ) -> Vec<Geometry> {
        vec![self.0.draw(renderer, bounds.size(), |f| {
            let size = f.size();
            f.fill_rectangle(Point::ORIGIN, size, ink(12, 10, 12, 1.));
            let scale = (size.height / 620.).min(size.width / 1024.);
            f.translate(Vector::new(size.width * 0.33, size.height * 0.445));
            f.scale(scale);
            let mut seed = 39u32;
            let mut rand = || {
                seed = seed.wrapping_mul(1664525).wrapping_add(1013904223);
                (seed >> 8) as f32 / 16777216.
            };
            for i in (1..=100).rev() {
                let t = i as f32 / 100.;
                f.fill(
                    &Path::circle(Point::ORIGIN, 540. * t),
                    ink(205, 44, 18, 0.043 * (1. - t)),
                );
            }
            // Astrolabe and the corona
            for (r, a) in [(244., 0.27), (238., 0.16), (206., 0.4), (165., 0.45), (122., 0.6)] {
                f.stroke(
                    &Path::circle(Point::ORIGIN, r),
                    Stroke::default().with_color(ink(244, 174, 95, a)).with_width(0.8),
                );
            }
            for i in 0..180 {
                let (s, c) = (TAU * i as f32 / 180.).sin_cos();
                let at = |r| p(c * r, s * r);
                line(
                    f,
                    at(238.),
                    at(if i % 15 == 0 {
                        211.
                    } else if i % 5 == 0 {
                        224.
                    } else {
                        233.
                    }),
                    ink(242, 173, 105, 0.45),
                    1.,
                );
                if i % 15 == 0 {
                    let d = at(245.);
                    polygon(
                        f,
                        &[
                            at(252.),
                            p(d.x - 3. * s, d.y + 3. * c),
                            at(238.),
                            p(d.x + 3. * s, d.y - 3. * c),
                        ],
                        ink(250, 191, 121, 0.85),
                    );
                }
                line(
                    f,
                    at(101.),
                    at(105. + rand().powi(4) * 64.),
                    ink(255, 147, 54, rand() * 0.55),
                    1.,
                );
            }
            for i in (0..70).rev() {
                let t = i as f32 / 70.;
                f.fill(
                    &Path::circle(Point::ORIGIN, 103. + 65. * t * t),
                    ink(255, 106, 21, 0.105 * (1. - t)),
                );
            }
            f.fill(&Path::circle(Point::ORIGIN, 104.), ink(255, 211, 127, 1.));
            f.fill(&Path::circle(p(0., -2.), 101.), ink(57, 12, 13, 1.));
            for i in 0..45 {
                f.fill(&Path::circle(p(0., -3.), 100. - i as f32), ink(17, 7, 13, 0.055));
            }
            // Receding ridges, then the cathedral skyline
            for k in 0..4 {
                let mut ridge = vec![p(-490., 600.)];
                for i in -70..=70 {
                    let x = i as f32 * 7.;
                    let y = 151. + k as f32 * 52. - 0.29 * x.abs() + 18. * (x / 32. + k as f32).sin()
                        - rand() * 27.;
                    ridge.push(p(x, y));
                }
                ridge.push(p(490., 600.));
                polygon(f, &ridge, ink(17, 10, 14, 0.43));
            }
            for i in -14i32..=14 {
                let x = i as f32 * 15.;
                let h = if i == 0 {
                    -37.
                } else if i.abs() == 3 {
                    26.
                } else {
                    60. + rand() * 125. + x.abs() * 0.32
                };
                let w = if i == 0 { 21. } else { 5. + rand() * 10. };
                let c = ink(13, 9, 13, 1.);
                polygon(
                    f,
                    &[
                        p(x - w, 380.),
                        p(x - w, h + 5. * w),
                        p(x - 0.55 * w, h + 4. * w),
                        p(x, h),
                        p(x + 0.55 * w, h + 4. * w),
                        p(x + w, h + 5. * w),
                        p(x + w, 380.),
                    ],
                    c,
                );
                line(f, p(x, h - 13.), p(x, h + 29.), c, 1.5);
                for d in [-1., 1.] {
                    line(f, p(x + d * w, h + 3. * w), p(x + d * w, h + 9. * w), c, 2.);
                    for j in 0..3 {
                        let y = h + 5.5 * w + j as f32 * 27.;
                        line(
                            f,
                            p(x + d * w * 0.42, y),
                            p(x + d * w * 0.42, y + w),
                            ink(255, 103, 31, rand() * 0.9),
                            2.,
                        );
                    }
                }
            }
            for _ in 0..900 {
                let x = rand() * 870. - 520.;
                let y = rand() * 620. - 290.;
                let a = rand().powi(3);
                line(
                    f,
                    p(x, y),
                    p(x + a, y - 1. - a * 2.),
                    ink(255, 135, 58, a * 0.85),
                    0.5 + a,
                );
            }
        })]
    }
}

/// The base disc contains the dashboard background, even when the selected
/// executable lives in an update overlay. Keep the decoded handle out of view().
pub struct Backdrop {
    root: std::path::PathBuf,
    pub image: Option<iced::widget::image::Handle>,
}

impl Backdrop {
    fn folder(rt: &crate::Runtime) -> std::path::PathBuf {
        let configured = rt.settings.game_dir.trim();
        if !configured.is_empty() {
            return configured.into();
        }
        rt.selected()
            .and_then(|build| build.game_dir.clone())
            .unwrap_or_else(|| rt.defaults.game_dir.clone())
    }

    pub fn load(rt: &crate::Runtime) -> Self {
        let root = Self::folder(rt);
        let image = dashboard_image(&root);
        Self { root, image }
    }

    pub fn sync(&mut self, rt: &crate::Runtime) {
        if self.root != Self::folder(rt) {
            *self = Self::load(rt);
        }
    }
}

const BLOCK: usize = 4096;
const MAX_PACKAGE: usize = 172 * BLOCK;

fn dashboard_image(root: &std::path::Path) -> Option<iced::widget::image::Handle> {
    use std::io::{Cursor, Read};
    let file = std::fs::File::open(root.join("nxeart")).ok()?;
    let mut bytes = Vec::new();
    file.take(MAX_PACKAGE as u64 + 1).read_to_end(&mut bytes).ok()?;
    let jpeg = background_jpeg(&bytes)?;
    let mut reader = image::ImageReader::with_format(Cursor::new(jpeg), image::ImageFormat::Jpeg);
    let mut limits = image::Limits::default();
    limits.max_image_width = Some(1920);
    limits.max_image_height = Some(1080);
    reader.limits(limits);
    let rgba = reader.decode().ok()?.into_rgba8();
    Some(iced::widget::image::Handle::from_rgba(
        rgba.width(),
        rgba.height(),
        rgba.into_raw(),
    ))
}

/// Minimal reader for this disc's small read-only STFS package. Like
/// scripts/extract_update.py, the header is followed by a block table.
/// Only accept a single directory block and a contiguous root-level JPEG.
fn background_jpeg(data: &[u8]) -> Option<&[u8]> {
    if data.len() > MAX_PACKAGE
        || data.get(..4)? != b"PIRS"
        || data.get(0x360..0x364)? != 0x394F07D4u32.to_be_bytes()
        || data.get(0x379..0x37e)? != [0x24, 0, 1, 1, 0]
    {
        return None;
    }
    let be32 = |s: &[u8]| u32::from_be_bytes(s.try_into().unwrap()) as usize;
    let le24 = |s: &[u8]| u32::from_le_bytes([s[0], s[1], s[2], 0]) as usize;
    let header = be32(data.get(0x340..0x344)?);
    let count = be32(data.get(0x395..0x399)?);
    if header > data.len() || !(1..=170).contains(&count) {
        return None;
    }
    let base = header.next_multiple_of(BLOCK) + BLOCK;
    let payload = data.get(base..base + count * BLOCK)?;
    let directory = le24(&data[0x37e..0x381]) * BLOCK;
    let entry = payload
        .get(directory..directory + BLOCK)?
        .chunks_exact(64)
        .take_while(|e| e[0] != 0)
        .find(|e| e[40] == (0x40 | 9) && e[50..52] == [0xff, 0xff] && &e[..9] == b"nxebg.jpg")?;
    let first = le24(&entry[47..50]) * BLOCK;
    let len = be32(&entry[52..56]);
    if len > le24(&entry[41..44]) * BLOCK {
        return None;
    }
    payload.get(first..first.checked_add(len)?)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn selects_only_the_named_background_and_bounds_checks_it() {
        let mut data = vec![0; BLOCK * 5];
        data[..4].copy_from_slice(b"PIRS");
        data[0x342] = 0x10;
        data[0x360..0x364].copy_from_slice(&0x394F07D4u32.to_be_bytes());
        data[0x379..0x37e].copy_from_slice(&[0x24, 0, 1, 1, 0]);
        data[0x398] = 3;
        let table = 2 * BLOCK;
        data[table] = b'x';
        let entry = table + 64;
        data[entry..entry + 9].copy_from_slice(b"nxebg.jpg");
        data[entry + 40] = 0x49;
        data[entry + 41] = 1;
        data[entry + 47] = 2;
        data[entry + 50..entry + 52].fill(255);
        data[entry + 55] = 3;
        data[4 * BLOCK..4 * BLOCK + 3].copy_from_slice(b"art");
        assert_eq!(background_jpeg(&data), Some(b"art".as_slice()));
        for n in [0, 4, 0x37e, 1024, 4 * BLOCK, data.len() - 1] {
            assert!(background_jpeg(&data[..n]).is_none());
        }
        data[entry + 47] = 3;
        assert!(background_jpeg(&data).is_none());
        data[entry + 47] = 2;
        data[entry + 40] = 9;
        assert!(background_jpeg(&data).is_none());
    }
}
