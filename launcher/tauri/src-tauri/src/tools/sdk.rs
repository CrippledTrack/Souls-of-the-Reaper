//! ReXGlue 0.16.0 SDK status.

use super::*;
use crate::game::Platform;
use sha2::{Digest, Sha256};
use std::{
    fs,
    path::Path,
    process::Stdio,
};

/// Asks scripts/build_client.py, which owns the install paths and the stamp of
/// the commit and patches an SDK was built from. None when it cannot be run.
pub fn sdk_status_from_script(python: &Path, repo: &Path) -> Option<(Sdk, Option<Sdk>)> {
    let script = repo.join("scripts/build_client.py");
    if !crate::sources::supports_build(repo) {
        return None;
    }
    let mut command = crate::appimage::command(python);
    command.arg(script);
    if repo.join("port/basic/shadow.cmake").is_file() {
        command.arg("--shadow");
    }
    command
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

pub(crate) fn parse_sdk_status(text: &str) -> Option<(Sdk, Option<Sdk>)> {
    let status: serde_json::Value = serde_json::from_str(text.trim()).ok()?;
    Some((component(&status)?, component(&status["converter"])))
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

// Match scripts/rexglue_basic.py when Python is unavailable.
fn patch_hashes(repo: &Path) -> Option<serde_json::Value> {
    let mut hashes = serde_json::Map::new();
    for entry in fs::read_dir(repo.join("patches/rexglue-016")).ok()? {
        let path = entry.ok()?.path();
        if path.extension().is_some_and(|ext| ext == "patch") {
            let name = path.file_name()?.to_str()?.to_owned();
            let digest = Sha256::digest(fs::read(path).ok()?);
            hashes.insert(name, format!("{digest:x}").into());
        }
    }
    Some(hashes.into())
}

pub fn sdk_status(platform: Platform, repo: &Path) -> Sdk {
    let mut lock: serde_json::Value = fs::read(repo.join("port/basic/rexglue.lock.json"))
        .ok()
        .and_then(|d| serde_json::from_slice(&d).ok())
        .unwrap_or_default();
    let hashes = patch_hashes(repo);
    let valid = lock.is_object() && hashes.is_some();
    if valid {
        lock["patches"] = hashes.unwrap_or_default();
        match platform.build_prefix() {
            "macos-arm64" => lock["architecture"] = serde_json::json!("apple-m1"),
            "linux-arm64" => lock["architecture"] = serde_json::json!("armv8-a"),
            _ => {}
        }
    }
    let text = |key: &str| lock[key].as_str().unwrap_or_default().to_string();
    let prefix = repo.join("tools/rex016-install");
    let program = if platform == Platform::Windows { "bin/rexglue.exe" } else { "bin/rexglue" };
    let present = prefix.join(program).is_file();
    let stamp = fs::read(prefix.join(".sotr-sdk.json"))
        .ok()
        .and_then(|d| serde_json::from_slice::<serde_json::Value>(&d).ok());
    let installed = present && valid && stamp.as_ref() == Some(&lock);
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
        fs::create_dir_all(repo.join("patches/rexglue-016")).unwrap();
        let patch = repo.join("patches/rexglue-016/test.patch");
        fs::write(&patch, "abc").unwrap();
        fs::write(
            repo.join("tools/rex016-install/.sotr-sdk.json"),
            {
                let mut stamp = serde_json::json!({"repository":"https://example.test/sdk.git","commit":"abc123",
                    "patches":{"test.patch":"ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"}});
                if cfg!(target_arch = "aarch64") {
                    stamp["architecture"] = serde_json::json!("armv8-a");
                }
                stamp.to_string()
            },
        )
        .unwrap();
        assert!(sdk_status(Platform::Linux, &repo).installed);
        fs::write(patch, "changed").unwrap();
        assert!(sdk_status(Platform::Linux, &repo).stale);
        assert!(!sdk_status(Platform::Windows, &repo).installed);
    }

    #[test]
    fn script_sdk_status_maps_its_state() {
        let line = r#"{"state": "stale", "repository": "r", "commit": "c"}"#;
        let (sdk, converter) = parse_sdk_status(line).unwrap();
        assert!(converter.is_none());
        let line = r#"{"state":"current","converter":{"state":"stale","commit":"abc"}}"#;
        let (sdk_with_converter, converter) = parse_sdk_status(line).unwrap();
        assert!(sdk_with_converter.installed && converter.unwrap().stale);
        assert!(!sdk.installed && sdk.stale);
        assert_eq!((sdk.repository.as_str(), sdk.commit.as_str()), ("r", "c"));
        assert!(
            parse_sdk_status(r#"{"state": "current"}"#)
                .unwrap()
                .0
                .installed
        );
        assert!(!parse_sdk_status(r#"{"state": "missing"}"#).unwrap().0.stale);
        assert!(parse_sdk_status("not json").is_none());
    }
}
