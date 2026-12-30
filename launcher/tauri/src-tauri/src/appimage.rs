//! Keep AppRun's private GTK and WebKit environment inside the launcher.
use std::{
    env,
    ffi::{OsStr, OsString},
    path::{Path, PathBuf},
    process::Command,
};

#[cfg(target_os = "linux")]
fn location(exe: &Path, root: &Path, image: &Path) -> Option<PathBuf> {
    // Both a FUSE mount and --appimage-extract-and-run set these paths.
    // Ignore variables inherited from an unrelated AppImage.
    if root.is_absolute() && image.is_absolute() && exe == root.join("usr/bin/sotr-launcher") {
        return image.parent().map(Path::to_owned);
    }
    None
}

pub struct AppImage {
    pub directory: PathBuf,
    root: PathBuf,
}

pub fn current() -> Option<&'static AppImage> {
    #[cfg(target_os = "linux")]
    {
        static IMAGE: std::sync::OnceLock<Option<AppImage>> = std::sync::OnceLock::new();
        IMAGE
            .get_or_init(|| {
                let root = PathBuf::from(env::var_os("APPDIR")?);
                let image = PathBuf::from(env::var_os("APPIMAGE")?);
                let directory = location(&env::current_exe().ok()?, &root, &image)?;
                Some(AppImage { directory, root })
            })
            .as_ref()
    }
    #[cfg(not(target_os = "linux"))]
    None
}

fn host_paths(value: &OsStr, root: &Path) -> Option<OsString> {
    let mut paths = env::split_paths(value)
        .filter(|p| !p.as_os_str().is_empty() && !p.starts_with(root))
        .peekable();
    paths.peek()?;
    env::join_paths(paths).ok()
}

pub fn host_path() -> Option<OsString> {
    let path = env::var_os("PATH")?;
    if let Some(image) = current() {
        return host_paths(&path, &image.root);
    }
    Some(path)
}

pub fn command(program: impl AsRef<OsStr>) -> Command {
    let mut cmd = Command::new(program);
    if let Some(image) = current() {
        for key in ["APPDIR", "APPIMAGE", "ARGV0", "OWD", "GTK_THEME"] {
            cmd.env_remove(key);
        }
        // AppRun prepends its paths and can leave an empty final element
        // (which the dynamic linker would interpret as the working directory).
        for key in [
            "PATH",
            "LD_LIBRARY_PATH",
            "PYTHONHOME",
            "PYTHONPATH",
            "PERLLIB",
            "XDG_DATA_DIRS",
            "GSETTINGS_SCHEMA_DIR",
            "QT_PLUGIN_PATH",
            "GST_PLUGIN_SYSTEM_PATH",
            "GST_PLUGIN_SYSTEM_PATH_1_0",
            "GI_TYPELIB_PATH",
            "GIO_MODULE_DIR",
            "GTK_DATA_PREFIX",
            "GTK_EXE_PREFIX",
            "GTK_PATH",
            "GTK_IM_MODULE_FILE",
            "GDK_PIXBUF_MODULE_FILE",
        ] {
            if let Some(value) = env::var_os(key) {
                if let Some(paths) = host_paths(&value, &image.root) {
                    cmd.env(key, paths);
                } else {
                    cmd.env_remove(key);
                }
            }
        }
    }
    cmd
}

#[cfg(all(test, target_os = "linux"))]
mod tests {
    use super::*;

    #[test]
    fn use_image_parent_only_for_our_own_appdir() {
        let root = Path::new("/tmp/appimage_extracted_test");
        let image = Path::new("/games/My Folder/Launcher.AppImage");
        let exe = root.join("usr/bin/sotr-launcher");
        assert_eq!(
            location(&exe, root, image),
            Some(PathBuf::from("/games/My Folder"))
        );
        assert_eq!(
            location(Path::new("/usr/bin/sotr-launcher"), root, image),
            None
        );
    }

    #[test]
    fn strip_private_libraries_but_preserve_host_paths() {
        let root = Path::new("/tmp/.mount_test");
        let path = OsStr::new("/tmp/.mount_test/usr/lib/:/tmp/.mount_test2:/opt/lib:");
        assert_eq!(
            host_paths(path, root),
            Some(OsString::from("/tmp/.mount_test2:/opt/lib"))
        );
        assert_eq!(host_paths(OsStr::new("/tmp/.mount_test//usr/"), root), None);
    }
}
