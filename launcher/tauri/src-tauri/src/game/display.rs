//! Shadow sizes at launch. The game view and the pixel count are independent.

use super::Platform;
use std::{fs, path::Path};

/// Limit Native because per-frame memory grows with the square of the height.
pub const SHADOW_HEIGHT_RANGE: std::ops::RangeInclusive<u32> = 360..=2880;

#[derive(Clone, Copy, Debug)]
pub struct ShadowDisplay {
    pub size: (u32, u32),
    pub window_scale: f64,
}

impl ShadowDisplay {
    pub fn new(
        platform: Platform,
        driver: &str,
        compare: bool,
        reported: (u32, u32),
        scale: f64,
    ) -> Option<Self> {
        if reported.0 == 0 || reported.1 == 0 {
            return None;
        }
        let wayland = platform == Platform::Linux
            && (driver == "wayland"
                || (driver.is_empty() && std::env::var_os("WAYLAND_DISPLAY").is_some()));
        let size = if wayland && scale > 1.0 {
            true_monitor_size(
                reported,
                scale,
                &native_display_modes(Path::new("/sys/class/drm")),
            )
        } else {
            reported
        };
        // SDL uses physical window coordinates on Windows and X11. The comparison
        // window requests high pixel density only on macOS.
        let window_scale = if platform == Platform::MacOs || (wayland && !compare) {
            scale * f64::from(size.0) / f64::from(reported.0)
        } else {
            1.0
        };
        Some(Self { size, window_scale })
    }

    pub fn native_height(self, [width, height]: [u32; 2], fullscreen: bool) -> u32 {
        let lines = if fullscreen {
            // Fit the image inside the display, excluding letterbox bars.
            let fit = f64::from(self.size.0) * f64::from(height) / f64::from(width);
            self.size.1.min(fit.round() as u32)
        } else {
            (f64::from(height) * self.window_scale).round() as u32
        };
        lines.clamp(*SHADOW_HEIGHT_RANGE.start(), *SHADOW_HEIGHT_RANGE.end())
    }
}

/// The display's real size in pixels. A toolkit that only knows whole-number scales
/// (GTK 3 on Wayland) reports a fractionally scaled display rounded up: a 2560x1600
/// panel at 125% arrives as 2048x1280 at scale 2, so `reported` is 4096x2560. The
/// displays' own native modes (`native_modes`, from the system) settle it: the one
/// mode of the same shape between the logical and the reported size is the real one.
/// Anything else (an exact scale, no such mode, or several) keeps `reported`.
fn true_monitor_size(reported: (u32, u32), scale: f64, native_modes: &[(u32, u32)]) -> (u32, u32) {
    if scale <= 1.0 || reported.0 == 0 || reported.1 == 0 {
        return reported;
    }
    let logical = (f64::from(reported.0) / scale, f64::from(reported.1) / scale);
    let shape = f64::from(reported.0) / f64::from(reported.1);
    let mut fits: Vec<(u32, u32)> = native_modes
        .iter()
        .copied()
        .filter(|&(w, h)| {
            h > 0
                && (f64::from(w) / f64::from(h) / shape - 1.0).abs() < 0.01
                && f64::from(w) >= logical.0 - 1.0
                && w <= reported.0
        })
        .collect();
    fits.sort_unstable();
    fits.dedup();
    match fits.as_slice() {
        [only] => *only,
        _ => reported,
    }
}

/// Native modes of the connected displays (Linux: the first mode each connector
/// lists under /sys/class/drm). Empty elsewhere or when unreadable.
fn native_display_modes(drm: &Path) -> Vec<(u32, u32)> {
    let Ok(entries) = fs::read_dir(drm) else {
        return Vec::new();
    };
    entries
        .flatten()
        .filter_map(|entry| {
            let dir = entry.path();
            if fs::read_to_string(dir.join("status")).ok()?.trim() != "connected" {
                return None;
            }
            let modes = fs::read_to_string(dir.join("modes")).ok()?;
            // "2560x1600", possibly with an interlace suffix ("1920x1080i").
            let (w, h) = modes.lines().next()?.split_once('x')?;
            let h: String = h.chars().take_while(char::is_ascii_digit).collect();
            Some((w.trim().parse().ok()?, h.parse().ok()?))
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::game::test_support::*;

    #[test]
    fn fractionally_scaled_displays_report_their_real_size() {
        let modes = [(1920, 1080), (2560, 1440), (2560, 1600)];
        // 2560x1600 at 125%: GTK says 2048x1280 at scale 2.
        assert_eq!(true_monitor_size((4096, 2560), 2.0, &modes), (2560, 1600));
        // Unscaled, or a true 200%: as reported.
        assert_eq!(true_monitor_size((2560, 1440), 1.0, &modes), (2560, 1440));
        assert_eq!(true_monitor_size((2560, 1600), 2.0, &modes), (2560, 1600));
        // 4K at 150% (2560x1440 logical, reported 5120x2880) beside a 1440p display of
        // the same shape: two candidates, so nothing is assumed.
        assert_eq!(
            true_monitor_size((5120, 2880), 2.0, &[(3840, 2160), (2560, 1440)]),
            (5120, 2880)
        );
        assert_eq!(
            true_monitor_size((5120, 2880), 2.0, &[(3840, 2160), (1920, 1200)]),
            (3840, 2160)
        );
        assert_eq!(true_monitor_size((4096, 2560), 2.0, &[]), (4096, 2560));

        let drm = scratch("drm");
        for (name, status, modes) in [
            ("card1-eDP-1", "connected", "2560x1600\n1920x1200\n"),
            ("card0-DP-3", "disconnected", ""),
            ("card0-DP-4", "connected", "1920x1080i\n"),
        ] {
            fs::create_dir_all(drm.join(name)).unwrap();
            fs::write(drm.join(name).join("status"), status).unwrap();
            fs::write(drm.join(name).join("modes"), modes).unwrap();
        }
        let mut found = native_display_modes(&drm);
        found.sort_unstable();
        assert_eq!(found, [(1920, 1080), (2560, 1600)]);
        assert!(native_display_modes(&drm.join("missing")).is_empty());
        fs::remove_dir_all(drm).unwrap();
    }

    #[test]
    fn native_fits_the_game_view_and_respects_window_density() {
        let display = ShadowDisplay::new(Platform::MacOs, "", false, (2560, 1600), 2.0).unwrap();
        assert_eq!(display.native_height([1280, 720], true), 1440);
        assert_eq!(display.native_height([1280, 800], true), 1600);
        assert_eq!(display.native_height([960, 720], true), 1600);
        assert_eq!(display.native_height([1280, 720], false), 1440);
        let display = ShadowDisplay::new(Platform::Windows, "", false, (1920, 1080), 1.5).unwrap();
        assert_eq!(display.native_height([1280, 720], false), 720);
        assert_eq!(display.native_height([1728, 720], true), 800);
        assert!(ShadowDisplay::new(Platform::Linux, "x11", false, (0, 0), 1.0).is_none());
    }
}
