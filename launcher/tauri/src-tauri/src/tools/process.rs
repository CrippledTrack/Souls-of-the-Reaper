//! Running the build script: its environment and stopping its process tree.

use std::{
    ffi::OsString,
    path::PathBuf,
};

/// Set on every Python child: on Windows it otherwise writes piped output in
/// the ANSI code page, and the launcher reads UTF-8 (paths with accents).
pub const PYTHON_UTF8: [(&str, &str); 2] = [("PYTHONUTF8", "1"), ("PYTHONIOENCODING", "utf-8")];

/// Stops `pid` and the processes it started (CMake and the compilers under the
/// build script, git's transport helpers under git): its process group on Unix,
/// where the child must lead one (`process_group(0)`), its process tree on Windows.
pub fn kill_tree(pid: u32) {
    #[cfg(unix)]
    {
        if pid == 0 || pid > i32::MAX as u32 {
            return;
        }
        let pgid = -(pid as i32);
        unsafe {
            libc::kill(pgid, libc::SIGTERM);
        }
    }
    #[cfg(windows)]
    {
        if pid == 0 {
            return;
        }
        use std::os::windows::process::CommandExt;
        use std::process::{Command, Stdio};
        let _ = Command::new("taskkill")
            .args(["/PID", &pid.to_string(), "/T", "/F"])
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .creation_flags(0x0800_0000) // CREATE_NO_WINDOW
            .status();
    }
}

/// Escalates a process group kill to `SIGKILL` on Unix when `SIGTERM` was ignored.
#[cfg(unix)]
pub fn force_kill_tree(pid: u32) {
    if pid == 0 || pid > i32::MAX as u32 {
        return;
    }
    unsafe {
        libc::kill(-(pid as i32), libc::SIGKILL);
    }
}

/// Stops `child` and its process tree, escalating to `SIGKILL` on Unix if it
/// does not exit within a short grace period, and reaps the child.
pub fn kill_and_wait(child: &mut std::process::Child) {
    let pid = child.id();
    kill_tree(pid);
    #[cfg(unix)]
    {
        let deadline = std::time::Instant::now() + std::time::Duration::from_secs(2);
        while std::time::Instant::now() < deadline {
            if !matches!(child.try_wait(), Ok(None)) {
                return;
            }
            std::thread::sleep(std::time::Duration::from_millis(25));
        }
        force_kill_tree(pid);
    }
    let _ = child.wait();
}

/// `PATH` for the build script: `extra` ahead of the inherited one.
pub fn path_with(extra: &[PathBuf]) -> Option<OsString> {
    if extra.is_empty() {
        return None;
    }
    let inherited = crate::appimage::host_path().unwrap_or_default();
    let all = extra.iter().cloned().chain(std::env::split_paths(&inherited));
    std::env::join_paths(all).ok()
}

#[cfg(test)]
mod tests {
    use super::*;
    #[allow(unused_imports)]
    use crate::tools::test_support::*;

    #[test]
    fn extra_folders_go_ahead_of_path() {
        assert!(path_with(&[]).is_none());
        let joined = path_with(&[PathBuf::from("/opt/llvm/bin")]).unwrap();
        assert_eq!(std::env::split_paths(&joined).next(), Some(PathBuf::from("/opt/llvm/bin")));
    }
}
