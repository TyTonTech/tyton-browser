//! Keeps the browser up to date with the releases on GitHub.
//!
//! A background thread asks GitHub for the newest release now and then. If that is newer than
//! this program, it downloads the release's .exe, checks it against the checksum GitHub lists,
//! and puts it in this program's place. The new version runs the next time the browser is
//! opened, or right away with the toolbar's update button.

use std::io::{Error, ErrorKind, Result};
use std::path::Path;

use serde_json::Value;
use sha2::{Digest, Sha256};

const NEWEST_RELEASE: &str = "https://api.github.com/repos/TyTonTech/tyton-browser/releases/latest";
/// Every release's files are below this address. Nothing is downloaded from anywhere else.
const DOWNLOADS: &str = "https://github.com/TyTonTech/tyton-browser/releases/download/";
/// The name of the program among a release's files.
const PROGRAM_FILE: &str = "tyton-browser.exe";
/// Far more than the program needs; anything bigger isn't it.
const LARGEST_DOWNLOAD: u64 = 200 * 1024 * 1024;

type Version = (u64, u64, u64);

#[derive(Debug, PartialEq)]
struct Release {
    version: Version,
    url: String,
    /// SHA-256 of the program, in lowercase hex.
    checksum: String,
}

/// Reads "0.4.0" or "v0.4.0". Anything else, such as a test version, gives `None`.
fn parse_version(text: &str) -> Option<Version> {
    let mut parts = text.strip_prefix('v').unwrap_or(text).split('.');
    let mut next = || parts.next()?.parse().ok();
    let version = (next()?, next()?, next()?);
    parts.next().is_none().then_some(version)
}

/// Reads GitHub's description of a release. `None` if it has no program that can be checked.
fn parse_release(release: &Value) -> Option<Release> {
    let version = parse_version(release["tag_name"].as_str()?)?;
    let file = release["assets"]
        .as_array()?
        .iter()
        .find(|file| file["name"] == PROGRAM_FILE)?;
    let url = file["browser_download_url"].as_str()?;
    let checksum = file["digest"].as_str()?.strip_prefix("sha256:")?;
    (url.starts_with(DOWNLOADS) && checksum.len() == 64).then(|| Release {
        version,
        url: url.to_string(),
        checksum: checksum.to_ascii_lowercase(),
    })
}

fn checksum(contents: &[u8]) -> String {
    Sha256::digest(contents)
        .iter()
        .map(|byte| format!("{byte:02x}"))
        .collect()
}

/// Puts a new version in the program's place. Windows doesn't let a running program be
/// overwritten, but it can be renamed; `remove_leftovers` deletes it later.
fn replace_program(program: &Path, contents: &[u8]) -> Result<()> {
    let unique = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map_or(0, |time| time.as_nanos());
    let new = program.with_extension(format!("new-{unique}"));
    let old = program.with_extension(format!("old-{unique}"));
    let replaced = std::fs::write(&new, contents)
        // Read back what reached the disk, before the working program is moved away.
        .and_then(|()| std::fs::read(&new))
        .and_then(|written| match written == contents {
            true => std::fs::rename(program, &old),
            false => Err(Error::new(ErrorKind::InvalidData, "the file was damaged")),
        })
        .and_then(|()| {
            std::fs::rename(&new, program).inspect_err(|_| {
                let _ = std::fs::rename(&old, program);
            })
        });
    if replaced.is_err() {
        let _ = std::fs::remove_file(&new);
    }
    replaced
}

/// Deletes the versions that earlier updates replaced. One that still runs stays until next time.
fn remove_leftovers(program: &Path) {
    let Some(files) = program.parent().and_then(|folder| folder.read_dir().ok()) else {
        return;
    };
    for path in files.flatten().map(|file| file.path()) {
        let is_leftover = path.file_stem() == program.file_stem()
            && path.extension().is_some_and(|extension| {
                let extension = extension.to_string_lossy();
                extension.starts_with("old-") || extension.starts_with("new-")
            });
        if is_leftover {
            let _ = std::fs::remove_file(path);
        }
    }
}

/// Whether Cargo built the program here. Such a copy is for trying out changes, so an update
/// must not replace it. Cargo marks its output folder with this file.
fn is_development_copy(program: &Path) -> bool {
    program
        .ancestors()
        .any(|folder| folder.join("CACHEDIR.TAG").exists())
}

#[cfg(windows)]
pub use watcher::start;

#[cfg(windows)]
mod watcher {
    use super::*;
    use std::path::PathBuf;
    use std::time::Duration;

    /// Leaves the first page the internet connection to itself.
    const FIRST_CHECK: Duration = Duration::from_secs(10);
    const NEXT_CHECK: Duration = Duration::from_secs(3 * 60 * 60);

    /// Looks for updates for as long as the browser runs. Calls `installed` with the new
    /// version's number each time one was put in place. Problems, such as no internet, are
    /// left for the next check.
    pub fn start(program: PathBuf, installed: impl Fn(String) + Send + 'static) {
        if is_development_copy(&program) {
            return;
        }
        let _ = std::thread::Builder::new()
            .name("updates".into())
            .spawn(move || {
                remove_leftovers(&program);
                let mut current = parse_version(env!("CARGO_PKG_VERSION")).unwrap_or_default();
                std::thread::sleep(FIRST_CHECK);
                loop {
                    if let Some(version) = update(&program, current) {
                        current = version;
                        installed(format!("{}.{}.{}", version.0, version.1, version.2));
                    }
                    std::thread::sleep(NEXT_CHECK);
                }
            });
    }

    /// Installs the newest release if it is newer than `current`, and returns its version.
    fn update(program: &Path, current: Version) -> Option<Version> {
        let agent = crate::adblock::web_agent(Duration::from_secs(10 * 60));
        let text = agent
            .get(NEWEST_RELEASE)
            .header("Accept", "application/vnd.github+json")
            .call()
            .ok()?
            .body_mut()
            .read_to_string()
            .ok()?;
        let release = parse_release(&serde_json::from_str(&text).ok()?)?;
        if release.version <= current {
            return None;
        }
        // Another window of the browser may have installed it already.
        let is_installed =
            std::fs::read(program).is_ok_and(|contents| checksum(&contents) == release.checksum);
        if !is_installed {
            let contents = agent
                .get(&release.url)
                .call()
                .ok()?
                .body_mut()
                .with_config()
                .limit(LARGEST_DOWNLOAD)
                .read_to_vec()
                .ok()?;
            if checksum(&contents) != release.checksum {
                return None;
            }
            replace_program(program, &contents).ok()?;
        }
        Some(release.version)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    use std::path::PathBuf;

    fn folder(name: &str) -> PathBuf {
        let folder = std::env::temp_dir().join(format!("pb-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&folder);
        std::fs::create_dir_all(&folder).unwrap();
        folder
    }

    #[test]
    fn versions() {
        assert_eq!(parse_version("v0.4.0"), Some((0, 4, 0)));
        assert_eq!(parse_version("1.20.3"), Some((1, 20, 3)));
        assert!(parse_version("0.10.0") > parse_version("0.9.9"));
        for text in ["", "v1", "1.2", "1.2.3.4", "1.2.3-beta", "new"] {
            assert_eq!(parse_version(text), None, "{text}");
        }
    }

    fn release(url: &str, digest: Value) -> Value {
        json!({ "tag_name": "v0.5.0", "assets": [
            { "name": "notes.txt" },
            { "name": PROGRAM_FILE, "browser_download_url": url, "digest": digest },
        ]})
    }

    #[test]
    fn releases() {
        let url = format!("{DOWNLOADS}v0.5.0/{PROGRAM_FILE}");
        let digest = json!(format!("sha256:{}", "aB".repeat(32)));
        let parsed = parse_release(&release(&url, digest.clone())).unwrap();
        assert_eq!(parsed.version, (0, 5, 0));
        assert_eq!(parsed.url, url);
        assert_eq!(parsed.checksum, "ab".repeat(32));

        // Without a checksum, or from another address, it isn't installed.
        assert_eq!(parse_release(&release(&url, Value::Null)), None);
        assert_eq!(parse_release(&release(&url, json!("sha256:12"))), None);
        let elsewhere = "https://example.com/tyton-browser.exe";
        assert_eq!(parse_release(&release(elsewhere, digest)), None);
        assert_eq!(parse_release(&json!({ "message": "Not Found" })), None);
    }

    #[test]
    fn checksums() {
        assert_eq!(
            checksum(b"abc"),
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
        );
    }

    #[test]
    fn replacing_and_cleaning_up() {
        let folder = folder("replace");
        let program = folder.join(PROGRAM_FILE);
        std::fs::write(&program, "one").unwrap();
        std::fs::write(folder.join("other.old-1"), "not ours").unwrap();

        replace_program(&program, b"two").unwrap();
        assert_eq!(std::fs::read(&program).unwrap(), b"two");
        assert_eq!(folder.read_dir().unwrap().count(), 3);

        remove_leftovers(&program);
        assert_eq!(std::fs::read(&program).unwrap(), b"two");
        assert_eq!(folder.read_dir().unwrap().count(), 2);
        std::fs::remove_dir_all(&folder).unwrap();
    }

    #[test]
    fn a_failed_update_leaves_nothing_behind() {
        let folder = folder("failed");
        // There is no program to replace.
        assert!(replace_program(&folder.join(PROGRAM_FILE), b"two").is_err());
        assert_eq!(folder.read_dir().unwrap().count(), 0);
        std::fs::remove_dir_all(&folder).unwrap();
    }

    #[test]
    fn development_copies() {
        let folder = folder("development");
        let program = folder.join("release").join(PROGRAM_FILE);
        assert!(!is_development_copy(&program));
        std::fs::write(folder.join("CACHEDIR.TAG"), "").unwrap();
        assert!(is_development_copy(&program));
        std::fs::remove_dir_all(&folder).unwrap();
    }
}
