//! The versions of the browser beside this program: one folder each, named like "engine-0.5.0".

use std::io::Result;
use std::path::{Path, PathBuf};

pub type Version = (u64, u64, u64);

/// The browser's program in a version's folder.
pub const ENGINE: &str = if cfg!(windows) { "tyton.exe" } else { "tyton" };
const PREFIX: &str = "engine-";

/// In the folder of a version that came as a small update and hasn't shown yet that it works.
/// Says how often it was started since. Its first look for updates ends the trial: that takes a
/// window that works, and is what brings the correction if something else is wrong with it.
const TRIAL: &str = "on-trial";
/// After so many starts without that, the version before is back.
const STARTS_TRIED: u32 = 2;
/// Beside the versions: the one that didn't work, so that it isn't fetched again.
const GIVEN_UP: &str = "given-up";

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

/// The versions to start, best first. Counts the start of one that is on trial, and gives it up
/// if it had its chances and there is another one.
pub fn to_start(folder: &Path) -> Vec<(Version, PathBuf)> {
    let mut found = installed(folder);
    while let [(version, path), _, ..] = &found[..] {
        // While it runs, this start only hands something over to it.
        let Some(starts) = trial(path).filter(|_| !is_running(path)) else {
            break;
        };
        if starts < STARTS_TRIED {
            let _ = std::fs::write(path.join(TRIAL), (starts + 1).to_string());
            break;
        }
        give_up(folder, *version, path);
        found.remove(0);
    }
    found
}

pub fn begin_trial(path: &Path) -> Result<()> {
    std::fs::write(path.join(TRIAL), "0")
}

/// This version has shown that it works.
pub fn end_trial(folder: &Path, version: Version) {
    let _ = std::fs::remove_file(folder_of(folder, version).join(TRIAL));
}

/// How often a version on trial was started. A file that says nothing counts as all chances
/// used: something went wrong while it was written.
fn trial(path: &Path) -> Option<u32> {
    let text = std::fs::read_to_string(path.join(TRIAL)).ok()?;
    Some(text.trim().parse().unwrap_or(STARTS_TRIED))
}

/// Without its program it is no version any more, and `remove_old` deletes the rest.
fn give_up(folder: &Path, version: Version, path: &Path) {
    let _ = std::fs::write(folder.join(GIVEN_UP), format!("{}.{}.{}", version.0, version.1, version.2));
    let _ = std::fs::remove_file(path.join(ENGINE));
}

pub fn given_up(folder: &Path) -> Option<Version> {
    parse(std::fs::read_to_string(folder.join(GIVEN_UP)).ok()?.trim())
}

/// No system lets a running program be written to. (Windows does let it be opened to append.)
fn is_running(path: &Path) -> bool {
    std::fs::OpenOptions::new().write(true).open(path.join(ENGINE)).is_err()
}

/// Deletes what no start needs any more. The program goes first: Windows refuses that while it
/// runs, and then its folder stays until next time, like the one that the caller says is running.
/// (Renaming the folder is no such test. Windows allows it with a running program inside.)
/// While the newest is on trial, the newest of the others stays too.
pub fn remove_old(folder: &Path, running: Option<Version>) {
    let versions = installed(folder);
    let proven = versions.iter().position(|(_, path)| trial(path).is_none()).unwrap_or(versions.len());
    let needed: Vec<_> = versions.iter().take(proven + 1).map(|(version, _)| *version).collect();
    for (name, path) in engine_folders(folder) {
        let version = parse(&name);
        if version.is_some_and(|version| needed.contains(&version) || Some(version) == running) {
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

    fn starts(folder: &Folder) -> Vec<Version> {
        to_start(&folder.path).into_iter().map(|(version, _)| version).collect()
    }

    #[test]
    fn a_version_that_never_works_is_given_up() {
        let folder = Folder::new("trial");
        for version in [(0, 5, 0), (0, 5, 1)] {
            let path = folder_of(&folder.path, version);
            folder.write(&format!("{}/{ENGINE}", path.file_name().unwrap().to_str().unwrap()), "program");
        }
        begin_trial(&folder_of(&folder.path, (0, 5, 1))).unwrap();
        for _ in 0..STARTS_TRIED {
            assert_eq!(starts(&folder), [(0, 5, 1), (0, 5, 0)]);
            remove_old(&folder.path, Some((0, 5, 1)));
            assert_eq!(folder.names(), ["engine-0.5.0", "engine-0.5.1"], "the one before stays that long");
        }
        assert_eq!(given_up(&folder.path), None);
        assert_eq!(starts(&folder), [(0, 5, 0)]);
        assert_eq!(given_up(&folder.path), Some((0, 5, 1)));
        assert_eq!(starts(&folder), [(0, 5, 0)]);
        remove_old(&folder.path, Some((0, 5, 0)));
        assert_eq!(folder.names(), ["engine-0.5.0", GIVEN_UP]);
    }

    #[test]
    fn a_version_that_works_stays() {
        let folder = Folder::new("proven");
        folder.write(&format!("engine-0.5.0/{ENGINE}"), "program");
        folder.write(&format!("engine-0.5.1/{ENGINE}"), "program");
        begin_trial(&folder.path.join("engine-0.5.1")).unwrap();
        starts(&folder);
        end_trial(&folder.path, (0, 5, 1));
        for _ in 0..5 {
            assert_eq!(starts(&folder)[0], (0, 5, 1));
        }
        remove_old(&folder.path, Some((0, 5, 1)));
        assert_eq!(folder.names(), ["engine-0.5.1"]);
    }

    #[test]
    fn the_only_version_is_never_given_up() {
        let folder = Folder::new("only");
        folder.write(&format!("engine-0.5.1/{ENGINE}"), "program");
        folder.write(&format!("engine-0.5.1/{TRIAL}"), "");
        for _ in 0..5 {
            assert_eq!(starts(&folder), [(0, 5, 1)]);
        }
    }

    /// Links from other programs start this program each time.
    #[test]
    fn handing_something_to_the_running_version_is_no_start() {
        let folder = Folder::new("handing");
        folder.write(&format!("engine-0.5.0/{ENGINE}"), "program");
        folder.write("engine-0.5.1/other", "");
        begin_trial(&folder.path.join("engine-0.5.1")).unwrap();
        let program = folder.path.join("engine-0.5.1").join(ENGINE);
        let (example, wait) = match cfg!(windows) {
            true => (r"C:\Windows\System32\PING.EXE", ["-n", "30", "127.0.0.1"].as_slice()),
            false => ("/bin/sleep", ["30"].as_slice()),
        };
        std::fs::copy(example, &program).unwrap();
        let mut running = std::process::Command::new(&program).args(wait).stdout(std::process::Stdio::null()).spawn().unwrap();
        for _ in 0..5 {
            assert_eq!(starts(&folder)[0], (0, 5, 1));
        }
        running.kill().unwrap();
        running.wait().unwrap();
        assert_eq!(trial(&folder.path.join("engine-0.5.1")), Some(0));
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
