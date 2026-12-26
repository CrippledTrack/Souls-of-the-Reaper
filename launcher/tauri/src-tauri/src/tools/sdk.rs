//! ReXGlue 0.16.0 SDK status.

use super::*;
use crate::game::Platform;
use std::{
    fs,
    path::Path,
    process::{Command, Stdio},
};

/// Asks scripts/build_client.py, which owns the install paths and the stamp of
/// the commit and patches an SDK was built from. None when it cannot be run.
pub fn sdk_status_from_script(python: &Path, repo: &Path) -> Option<Sdk> {
    let script = repo.join("scripts/build_client.py");
    if !script.is_file() {
        return None;
    }
    let mut command = Command::new(python);
    command
        .arg(script)
        .arg("--rexglue-016")
        .arg("--print-sdk-status")
        .current_dir(repo)
        .envs(PYTHON_UTF8)
        .stdin(Stdio::null())
        .stderr(Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    let output = command.output().ok().filter(|o| o.status.success())?;
    let text = String::from_utf8_lossy(&output.stdout);
    parse_sdk_status(&text)
}

pub(crate) fn parse_sdk_status(text: &str) -> Option<Sdk> {
    let status: serde_json::Value = serde_json::from_str(text.trim()).ok()?;
    component(&status)
}

/// {state, repository, commit} of a pinned component.
fn component(status: &serde_json::Value) -> Option<Sdk> {
    let state = status["state"].as_str()?;
    let text = |key: &str| status[key].as_str().unwrap_or_default().to_string();
    Some(Sdk {
        installed: state == "current",
        stale: state == "stale",
        repository: text("repository"),
        commit: text("commit"),
    })
}

pub fn sdk_status(platform: Platform, repo: &Path) -> Sdk {
    let lock: serde_json::Value = fs::read(repo.join("port/basic/rexglue.lock.json"))
        .ok()
        .and_then(|d| serde_json::from_slice(&d).ok())
        .unwrap_or_default();
    let text = |key: &str| lock[key].as_str().unwrap_or_default().to_string();
    let prefix = repo.join("tools/rex016-install");
    let present = platform == Platform::Linux && prefix.join("bin/rexglue").is_file();
    let stamp = fs::read(prefix.join(".sotr-sdk.json"))
        .ok()
        .and_then(|d| serde_json::from_slice::<serde_json::Value>(&d).ok());
    let installed = present && lock.is_object() && stamp.as_ref() == Some(&lock);
    Sdk {
        installed,
        stale: present && !installed,
        repository: text("repository"),
        commit: text("commit"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[allow(unused_imports)]
    use crate::tools::test_support::*;

    #[test]
    fn sdk_status_reads_the_pinned_revision_and_install_state() {
        let repo = scratch("sdk");
        fs::create_dir_all(repo.join("port/basic")).unwrap();
        fs::write(
            repo.join("port/basic/rexglue.lock.json"),
            r#"{"repository":"https://example.test/sdk.git","commit":"abc123"}"#,
        )
        .unwrap();
        let sdk = sdk_status(Platform::Linux, &repo);
        assert!(!sdk.installed);
        assert_eq!(
            (sdk.repository.as_str(), sdk.commit.as_str()),
            ("https://example.test/sdk.git", "abc123")
        );
        fs::create_dir_all(repo.join("tools/rex016-install/bin")).unwrap();
        fs::write(repo.join("tools/rex016-install/bin/rexglue"), "").unwrap();
        assert!(sdk_status(Platform::Linux, &repo).stale);
        fs::copy(
            repo.join("port/basic/rexglue.lock.json"),
            repo.join("tools/rex016-install/.sotr-sdk.json"),
        )
        .unwrap();
        assert!(sdk_status(Platform::Linux, &repo).installed);
        assert!(!sdk_status(Platform::Windows, &repo).installed);
    }

    #[test]
    fn script_sdk_status_maps_its_state() {
        let line = r#"{"state": "stale", "repository": "r", "commit": "c"}"#;
        let sdk = parse_sdk_status(line).unwrap();
        assert!(!sdk.installed && sdk.stale);
        assert_eq!((sdk.repository.as_str(), sdk.commit.as_str()), ("r", "c"));
        assert!(parse_sdk_status(r#"{"state": "current"}"#).unwrap().installed);
        assert!(!parse_sdk_status(r#"{"state": "missing"}"#).unwrap().stale);
        assert!(parse_sdk_status("not json").is_none());
    }
}
