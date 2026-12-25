//! The versions of the browser beside this program: one folder each, named like "engine-0.5.0".

use std::path::{Path, PathBuf};

pub type Version = (u64, u64, u64);

/// The browser's program in a version's folder.
pub const ENGINE: &str = if cfg!(windows) { "tyton.exe" } else { "tyton" };
const PREFIX: &str = "engine-";

/// Reads "0.4.0" or "v0.4.0". Anything else, such as a test version, gives `None`.
pub fn parse(text: &str) -> Option<Version> {
    let mut parts = text.strip_prefix('v').unwrap_or(text).split('.');
    let mut next = || parts.next()?.parse().ok();
    let version = (next()?, next()?, next()?);
    parts.next().is_none().then_some(version)
}

pub fn folder_of(folder: &Path, version: Version) -> PathBuf {
    folder.join(format!("{PREFIX}{}.{}.{}", version.0, version.1, version.2))
}

/// The complete versions in the folder, newest first.
pub fn installed(folder: &Path) -> Vec<(Version, PathBuf)> {
    let mut found: Vec<_> = engine_folders(folder)
        .filter_map(|(name, path)| Some((parse(&name)?, path)))
        .filter(|(_, path)| path.join(ENGINE).is_file())
        .collect();
    found.sort();
    found.reverse();
    found
}

/// Deletes what no start needs any more. The program goes first: Windows refuses that while it
/// runs, and then its folder stays until next time, like the one that the caller says is running.
/// (Renaming the folder is no such test. Windows allows it with a running program inside.)
pub fn remove_old(folder: &Path, running: Option<Version>) {
    let newest = installed(folder).first().map(|(version, _)| *version);
    for (name, path) in engine_folders(folder) {
        let version = parse(&name);
        if version.is_some() && (version == newest || version == running) {
            continue;
        }
        match std::fs::remove_file(path.join(ENGINE)) {
            Err(error) if error.kind() != std::io::ErrorKind::NotFound => continue,
            _ => {}
        }
        let _ = std::fs::remove_dir_all(path);
    }
}

/// The folders whose names start with "engine-", and the rest of their names.
fn engine_folders(folder: &Path) -> impl Iterator<Item = (String, PathBuf)> {
    folder
        .read_dir()
        .into_iter()
        .flatten()
        .flatten()
        .filter_map(|entry| {
            let name = entry.file_name().into_string().ok()?;
            Some((name.strip_prefix(PREFIX)?.to_string(), entry.path()))
        })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::testing::Folder;

    #[test]
    fn numbers() {
        assert_eq!(parse("v0.4.0"), Some((0, 4, 0)));
        assert_eq!(parse("1.20.3"), Some((1, 20, 3)));
        assert!(parse("0.10.0") > parse("0.9.9"));
        for text in ["", "v1", "1.2", "1.2.3.4", "1.2.3-beta", "new"] {
            assert_eq!(parse(text), None, "{text}");
        }
    }

    #[test]
    fn the_newest_comes_first() {
        let folder = Folder::new("versions");
        for name in ["engine-0.9.9", "engine-0.10.0", "engine-0.5.0"] {
            folder.write(&format!("{name}/{ENGINE}"), "program");
        }
        // None of these is a version: unfinished, without its program, or something else.
        folder.write(&format!("engine-0.11.0.new/{ENGINE}"), "program");
        folder.write("engine-0.12.0/readme.txt", "");
        folder.write("other-0.13.0/tyton.exe", "");
        let found: Vec<_> = installed(&folder.path).into_iter().map(|(version, _)| version).collect();
        assert_eq!(found, [(0, 10, 0), (0, 9, 9), (0, 5, 0)]);
        assert!(installed(&folder.path.join("nothing here")).is_empty());
    }

    #[test]
    fn tidying_keeps_the_newest_and_the_running_one() {
        let folder = Folder::new("tidy");
        for name in ["engine-0.5.0", "engine-0.5.1", "engine-0.5.2", "engine-0.5.3", "engine-0.6.0.new", "engine-0.5.0.old"] {
            folder.write(&format!("{name}/{ENGINE}"), "program");
        }
        folder.write("tyton-browser.exe", "");
        remove_old(&folder.path, Some((0, 5, 1)));
        assert_eq!(folder.names(), ["engine-0.5.1", "engine-0.5.3", "tyton-browser.exe"]);
    }

    /// Another window may still run a version that nobody mentioned.
    #[cfg(windows)]
    #[test]
    fn a_version_in_use_stays() {
        let folder = Folder::new("in-use");
        for name in ["engine-0.5.0", "engine-0.5.1"] {
            folder.write(&format!("{name}/{ENGINE}"), "program");
        }
        folder.write("engine-0.5.0/xul.dll", "needed");
        let program = folder.path.join("engine-0.5.0").join(ENGINE);
        std::fs::copy(r"C:\Windows\System32\PING.EXE", &program).unwrap();
        let mut running = std::process::Command::new(&program)
            .args(["-n", "30", "127.0.0.1"])
            .stdout(std::process::Stdio::null())
            .spawn()
            .unwrap();
        remove_old(&folder.path, None);
        assert_eq!(folder.names(), ["engine-0.5.0", "engine-0.5.1"]);
        assert!(program.exists());
        assert_eq!(folder.read("engine-0.5.0/xul.dll"), "needed");

        running.kill().unwrap();
        running.wait().unwrap();
        remove_old(&folder.path, None);
        assert_eq!(folder.names(), ["engine-0.5.1"]);
    }
}
