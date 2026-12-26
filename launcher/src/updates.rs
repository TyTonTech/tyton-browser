//! Brings new versions in from the releases on GitHub.

use std::ffi::OsString;
use std::io::{Error, ErrorKind, Read, Result, Write};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering::Relaxed};

use ed25519_dalek::VerifyingKey;
use serde_json::Value;
use sha2::{Digest, Sha256};

use crate::package::unpack;
use crate::small;
use crate::versions::{self, Version};

const NEWEST_RELEASE: &str = "https://api.github.com/repos/TyTonTech/tyton-browser/releases/latest";
/// Every release's files are below this address. Nothing is downloaded from anywhere else.
const DOWNLOADS: &str = "https://github.com/TyTonTech/tyton-browser/releases/download/";
/// The files of a release: this program, the browser as package.rs packs it, and the installer.
/// If only the window is new, there is also a small update as small.rs packs it.
const STARTER: &str = "tyton-browser.exe";
const ENGINE_PACKAGE: &str = "tyton-engine.tar.zst";
const SMALL_UPDATE: &str = "tyton-small-update.bin";
const INSTALLER: &str = "TyTon-Browser-Setup.exe";
/// Far more than a version needs; anything bigger isn't one.
const LARGEST_DOWNLOAD: u64 = 500 * 1024 * 1024;

#[derive(Debug, PartialEq)]
struct Release {
    version: Version,
    engine: File,
    small: Option<File>,
    starter: Option<File>,
}

#[derive(Debug, PartialEq)]
struct File {
    url: String,
    /// SHA-256, in lowercase hex.
    checksum: String,
    size: u64,
}

/// How much of a download is there.
#[derive(Default)]
pub struct Progress {
    bytes: AtomicU64,
    all: AtomicU64,
}

impl Progress {
    #[cfg_attr(not(windows), allow(dead_code))]
    pub fn percent(&self) -> u64 {
        (100 * self.bytes.load(Relaxed)).checked_div(self.all.load(Relaxed)).unwrap_or(0).min(100)
    }
}

/// Opens an address on the internet for reading.
pub type Open<'a> = dyn FnMut(&str) -> Result<Box<dyn Read>> + 'a;

/// Puts the newest release beside the versions that are there, and replaces this program if that
/// has changed too. What runs goes on running; the next start uses the new version.
/// `key` is the one that small updates are signed with.
pub fn update(program: &Path, key: Option<&VerifyingKey>, open: &mut Open) -> Result<()> {
    let folder = program.parent().ok_or(ErrorKind::NotFound)?;
    let Some(release) = parse(&newest_release(open)?) else {
        return Ok(());
    };
    let installed = versions::installed(folder);
    let newest = installed.first().map(|(version, _)| *version);
    if newest > Some(release.version) {
        return Ok(());
    }
    let is_small = |(_, newest): &(Version, PathBuf)| {
        let (Some(small), Some(key)) = (&release.small, key) else {
            return false;
        };
        update_small(folder, newest, release.version, small, key, open).is_ok()
    };
    if newest < Some(release.version)
        && versions::given_up(folder) != Some(release.version)
        && !installed.first().is_some_and(is_small)
    {
        // Another engine than the installed one, or the small update didn't work out.
        let package = Download::new(&release.engine, folder.join("download.tmp"), open, &Progress::default())?;
        unpack(&package.path, &versions::folder_of(folder, release.version))?;
    }
    match release.starter {
        Some(starter) if checksum_of(program)? != starter.checksum => {
            let new = Download::new(&starter, with_ending(program, "new"), open, &Progress::default())?;
            replace_program(program, &new.path)
        }
        _ => Ok(()),
    }
}

/// Makes the new version out of the installed one and a small download.
fn update_small(folder: &Path, installed: &Path, version: Version, file: &File, key: &VerifyingKey, open: &mut Open) -> Result<()> {
    let package = Download::new(file, folder.join("download.tmp"), open, &Progress::default())?;
    small::unpack(&std::fs::read(&package.path)?, key, version, installed, &versions::folder_of(folder, version))
}

/// Fetches the newest release's installer into a folder.
pub fn fetch_installer(folder: &Path, open: &mut Open, progress: &Progress) -> Result<PathBuf> {
    let file = find(&newest_release(open)?, INSTALLER).ok_or(ErrorKind::NotFound)?;
    let path = with_ending(&folder.join(INSTALLER), "setup").with_added_extension("exe");
    Ok(Download::new(&file, path, open, progress)?.keep())
}

/// What the installer gets to hear. Where TyTon was installed before, it asks nothing and opens
/// the browser when it is done, with the website that was to be opened now.
pub fn installer_options(folder: &Path, given: &[OsString]) -> Vec<OsString> {
    if !folder.join("unins000.exe").is_file() {
        return Vec::new();
    }
    let is_website = |one: &&str| {
        (one.starts_with("https://") || one.starts_with("http://"))
            && !one.contains(|letter: char| letter == '"' || letter.is_whitespace())
    };
    let website = given.iter().filter_map(|one| one.to_str()).find(is_website).unwrap_or_default();
    ["/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", &format!("/OPEN={website}")].map(OsString::from).into()
}

/// GitHub's description of the newest release.
fn newest_release(open: &mut Open) -> Result<Value> {
    let mut text = String::new();
    open(NEWEST_RELEASE)?.take(10 << 20).read_to_string(&mut text)?;
    Ok(serde_json::from_str(&text)?)
}

/// `None` if a release has no browser that can be checked.
fn parse(release: &Value) -> Option<Release> {
    Some(Release {
        version: versions::parse(release["tag_name"].as_str()?)?,
        engine: find(release, ENGINE_PACKAGE)?,
        small: find(release, SMALL_UPDATE),
        starter: find(release, STARTER),
    })
}

/// One of a release's files, if it can be checked.
fn find(release: &Value, name: &str) -> Option<File> {
    let file = release["assets"].as_array()?.iter().find(|file| file["name"] == name)?;
    let url = file["browser_download_url"].as_str()?;
    let checksum = file["digest"].as_str()?.strip_prefix("sha256:")?;
    (url.starts_with(DOWNLOADS) && checksum.len() == 64).then(|| File {
        url: url.to_string(),
        checksum: checksum.to_ascii_lowercase(),
        size: file["size"].as_u64().unwrap_or_default(),
    })
}

/// A file from the internet that is what GitHub says it is. Deleted when no longer needed, unless
/// it is to be kept.
struct Download {
    path: PathBuf,
}

impl Download {
    fn new(file: &File, path: PathBuf, open: &mut Open, progress: &Progress) -> Result<Self> {
        progress.all.store(file.size, Relaxed);
        let mut from = open(&file.url)?.take(LARGEST_DOWNLOAD);
        let download = Self { path };
        let mut to = std::fs::File::create(&download.path)?;
        let mut buffer = vec![0; 1 << 16];
        loop {
            let count = from.read(&mut buffer)?;
            if count == 0 {
                break;
            }
            to.write_all(&buffer[..count])?;
            progress.bytes.fetch_add(count as u64, Relaxed);
        }
        to.sync_all()?;
        // Read back what reached the disk.
        match checksum_of(&download.path)? == file.checksum {
            true => Ok(download),
            false => Err(Error::new(ErrorKind::InvalidData, "not the file that GitHub describes")),
        }
    }

    fn keep(mut self) -> PathBuf {
        std::mem::take(&mut self.path)
    }
}

impl Drop for Download {
    fn drop(&mut self) {
        if !self.path.as_os_str().is_empty() {
            let _ = std::fs::remove_file(&self.path);
        }
    }
}

pub fn checksum_of(path: &Path) -> Result<String> {
    let mut hash = Sha256::new();
    let mut file = std::fs::File::open(path)?;
    let mut buffer = vec![0; 1 << 16];
    loop {
        match file.read(&mut buffer)? {
            0 => return Ok(hex(&hash.finalize())),
            count => hash.update(&buffer[..count]),
        }
    }
}

pub fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|byte| format!("{byte:02x}")).collect()
}

/// Puts a new file in the program's place. Windows doesn't let a running program be
/// overwritten, but it can be renamed; `remove_leftovers` deletes it later.
fn replace_program(program: &Path, new: &Path) -> Result<()> {
    let old = with_ending(program, "old");
    std::fs::rename(program, &old)?;
    std::fs::rename(new, program).inspect_err(|_| {
        let _ = std::fs::rename(&old, program);
    })
}

/// "tyton-browser.exe" with a number of its own: "tyton-browser.old-123".
fn with_ending(program: &Path, ending: &str) -> PathBuf {
    let unique = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map_or(0, |time| time.as_nanos());
    program.with_extension(format!("{ending}-{unique}"))
}

/// Deletes what earlier updates of this program left. One that still runs stays until next time.
pub fn remove_leftovers(program: &Path) {
    delete_files(program.parent().unwrap_or(Path::new(".")), |path| {
        let extension = path.extension().unwrap_or_default().to_string_lossy();
        path.file_stem() == program.file_stem()
            && (extension.starts_with("old-") || extension.starts_with("new-"))
    });
}

/// Deletes installers that `fetch_installer` left in a folder. They can't do it themselves.
pub fn remove_installers(folder: &Path) {
    delete_files(folder, |path| {
        let name = path.file_name().unwrap_or_default().to_string_lossy();
        name.starts_with(&INSTALLER.replace("exe", "setup-")) && name.ends_with(".exe")
    });
}

fn delete_files(folder: &Path, unwanted: impl Fn(&Path) -> bool) {
    for path in folder.read_dir().into_iter().flatten().flatten().map(|file| file.path()) {
        if unwanted(&path) {
            let _ = std::fs::remove_file(path);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::testing::Folder;
    use crate::versions::ENGINE;
    use serde_json::json;
    use std::collections::HashMap;

    /// Stands in for GitHub: a release with these files, and what was asked for.
    struct Page {
        files: HashMap<String, Vec<u8>>,
        asked: Vec<String>,
    }

    impl Page {
        fn new(version: &str, files: &[(&str, &[u8])]) -> Self {
            let address = |name: &str| format!("{DOWNLOADS}v{version}/{name}");
            let assets: Vec<_> = files
                .iter()
                .map(|(name, contents)| {
                    let digest = format!("sha256:{}", hex(&Sha256::digest(contents)));
                    json!({ "name": name, "browser_download_url": address(name), "digest": digest, "size": contents.len() })
                })
                .collect();
            let release = json!({ "tag_name": format!("v{version}"), "assets": assets });
            let mut found = HashMap::from([(NEWEST_RELEASE.to_string(), release.to_string().into_bytes())]);
            for (name, contents) in files {
                found.insert(address(name), contents.to_vec());
            }
            Self { files: found, asked: Vec::new() }
        }

        fn open(&mut self, address: &str) -> Result<Box<dyn Read>> {
            self.asked.push(address.rsplit('/').next().unwrap().to_string());
            let contents = self.files.get(address).ok_or(ErrorKind::NotFound)?;
            Ok(Box::new(std::io::Cursor::new(contents.clone())))
        }
    }

    /// A version of the browser as a package.
    fn packed(folder: &Folder, contents: &str) -> Vec<u8> {
        folder.write(&format!("making/{ENGINE}"), contents);
        let file = folder.path.join("made");
        crate::package::pack(&folder.path.join("making"), &file).unwrap();
        std::fs::remove_dir_all(folder.path.join("making")).unwrap();
        let package = std::fs::read(&file).unwrap();
        std::fs::remove_file(file).unwrap();
        package
    }

    fn installed(name: &str) -> Folder {
        let folder = Folder::new(name);
        folder.write(STARTER, "starter one");
        folder.write(&format!("engine-0.5.0/{ENGINE}"), "engine one");
        folder
    }

    fn look(folder: &Folder, page: &mut Page) -> Result<()> {
        update(&folder.path.join(STARTER), None, &mut |address| page.open(address))
    }

    #[test]
    fn a_new_version_comes_in_beside_the_old_one() {
        let folder = installed("update");
        let package = packed(&folder, "engine two");
        let mut page = Page::new("0.5.1", &[(ENGINE_PACKAGE, &package), (STARTER, b"starter two")]);
        look(&folder, &mut page).unwrap();
        assert_eq!(folder.read(&format!("engine-0.5.0/{ENGINE}")), "engine one");
        assert_eq!(folder.read(&format!("engine-0.5.1/{ENGINE}")), "engine two");
        assert_eq!(folder.read(STARTER), "starter two");

        // The next look has nothing left to download.
        page.asked.clear();
        look(&folder, &mut page).unwrap();
        assert_eq!(page.asked, ["latest"]);

        folder.write("other.old-1", "not ours");
        remove_leftovers(&folder.path.join(STARTER));
        assert_eq!(folder.names(), ["engine-0.5.0", "engine-0.5.1", "other.old-1", STARTER]);
    }

    /// 0.5.0 is installed, and 0.5.1 is out as a small update and as a whole.
    fn small_release(name: &str) -> (Folder, Page, VerifyingKey) {
        let folder = installed(name);
        folder.write("engine-0.5.0/xul.dll", "library");
        folder.write("engine-0.5.0/omni.ja", &format!("window one{}", small::ENGINES_PART));
        let (small, key) = small::made(&folder, "0.5.1", "window two", &|_| {});
        let package = packed(&folder, "all of it");
        let page = Page::new("0.5.1", &[(ENGINE_PACKAGE, &package), (STARTER, b"starter one"), (SMALL_UPDATE, &small)]);
        (folder, page, key)
    }

    #[test]
    fn a_small_update_is_enough_if_the_engine_is_the_same() {
        let (folder, mut page, key) = small_release("small-update");
        update(&folder.path.join(STARTER), Some(&key), &mut |address| page.open(address)).unwrap();
        assert_eq!(page.asked, ["latest", SMALL_UPDATE]);
        assert_eq!(folder.names(), ["engine-0.5.0", "engine-0.5.1", STARTER]);
        assert!(folder.read("engine-0.5.1/omni.ja").starts_with("window two"));
        assert_eq!(folder.read("engine-0.5.1/on-trial"), "0");
    }

    #[test]
    fn where_the_small_update_doesnt_fit_the_whole_version_comes() {
        let (other_engine, mut page, key) = small_release("small-other-engine");
        other_engine.write("engine-0.5.0/xul.dll", "another library");
        update(&other_engine.path.join(STARTER), Some(&key), &mut |address| page.open(address)).unwrap();
        assert_eq!(page.asked, ["latest", SMALL_UPDATE, ENGINE_PACKAGE]);
        assert_eq!(other_engine.names(), ["engine-0.5.0", "engine-0.5.1", STARTER]);
        assert_eq!(other_engine.read(&format!("engine-0.5.1/{ENGINE}")), "all of it");
        assert!(!other_engine.path.join("engine-0.5.1/on-trial").exists());

        let (other_key, mut page, _) = small_release("small-other-key");
        let (_, key) = small::made(&other_key, "0.5.1", "window two", &|_| {});
        update(&other_key.path.join(STARTER), Some(&key), &mut |address| page.open(address)).unwrap();
        assert_eq!(other_key.read(&format!("engine-0.5.1/{ENGINE}")), "all of it");
    }

    #[test]
    fn a_version_that_was_given_up_doesnt_come_back() {
        let (folder, mut page, key) = small_release("small-given-up");
        folder.write("given-up", "0.5.1");
        update(&folder.path.join(STARTER), Some(&key), &mut |address| page.open(address)).unwrap();
        assert_eq!(page.asked, ["latest"]);
        // The one after it does.
        folder.write("given-up", "0.5.0");
        update(&folder.path.join(STARTER), Some(&key), &mut |address| page.open(address)).unwrap();
        assert!(folder.path.join("engine-0.5.1").exists());
    }

    #[test]
    fn nothing_is_downloaded_without_a_newer_release() {
        for version in ["0.5.0", "0.4.9"] {
            let folder = installed("current");
            let mut page = Page::new(version, &[(ENGINE_PACKAGE, b"not needed"), (STARTER, b"starter one")]);
            look(&folder, &mut page).unwrap();
            assert_eq!(page.asked, ["latest"], "{version}");
            assert_eq!(folder.names(), ["engine-0.5.0", STARTER], "{version}");
        }
    }

    #[test]
    fn a_file_that_isnt_what_github_says_is_not_installed() {
        let folder = installed("wrong");
        let package = packed(&folder, "engine two");
        let mut page = Page::new("0.5.1", &[(ENGINE_PACKAGE, &package), (STARTER, b"starter two")]);
        let address = format!("{DOWNLOADS}v0.5.1/{ENGINE_PACKAGE}");
        page.files.insert(address, packed(&folder, "something else"));
        assert!(look(&folder, &mut page).is_err());
        assert_eq!(folder.names(), ["engine-0.5.0", STARTER]);
        assert_eq!(folder.read(STARTER), "starter one");
    }

    #[test]
    fn no_connection_changes_nothing() {
        let folder = installed("offline");
        assert!(update(&folder.path.join(STARTER), None, &mut |_| Err(ErrorKind::TimedOut.into())).is_err());
        assert_eq!(folder.names(), ["engine-0.5.0", STARTER]);
    }

    #[test]
    fn the_installer_comes_from_the_newest_release() {
        let folder = Folder::new("installer");
        let mut page = Page::new("0.5.1", &[(ENGINE_PACKAGE, b"engine"), (INSTALLER, b"installer two")]);
        let progress = Progress::default();
        let path = fetch_installer(&folder.path, &mut |address| page.open(address), &progress).unwrap();
        assert_eq!(std::fs::read_to_string(&path).unwrap(), "installer two");
        assert_eq!(path.extension().unwrap(), "exe");
        assert_eq!(progress.percent(), 100);
        assert_eq!(page.asked, ["latest", INSTALLER]);
    }

    #[test]
    fn the_installer_is_deleted_when_it_has_done_its_work() {
        let folder = Folder::new("done-installer");
        let mut page = Page::new("0.5.1", &[(INSTALLER, b"installer two")]);
        fetch_installer(&folder.path, &mut |address| page.open(address), &Progress::default()).unwrap();
        folder.write(INSTALLER, "somebody downloaded this one");
        folder.write("other.setup-1.exe", "not ours");
        remove_installers(&folder.path);
        assert_eq!(folder.names(), [INSTALLER, "other.setup-1.exe"]);
    }

    #[test]
    fn a_wrong_or_missing_installer_leaves_nothing_behind() {
        let folder = Folder::new("no-installer");
        let mut without = Page::new("0.5.1", &[(ENGINE_PACKAGE, b"engine")]);
        let mut wrong = Page::new("0.5.1", &[(INSTALLER, b"installer two")]);
        wrong.files.insert(format!("{DOWNLOADS}v0.5.1/{INSTALLER}"), b"something else".to_vec());
        for page in [&mut without, &mut wrong] {
            assert!(fetch_installer(&folder.path, &mut |address| page.open(address), &Progress::default()).is_err());
            assert!(folder.names().is_empty(), "{:?}", folder.names());
        }
    }

    #[test]
    fn an_old_installation_is_renewed_without_questions() {
        let folder = Folder::new("options");
        let given = |given: &[&str]| installer_options(&folder.path, &given.iter().map(OsString::from).collect::<Vec<_>>());
        assert!(given(&["https://example.com/"]).is_empty(), "just the file: the installer asks");
        folder.write("unins000.exe", "");
        assert_eq!(given(&[]), ["/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/OPEN="]);
        assert_eq!(given(&["-osint", "-url", "https://example.com/?a=1"])[3], "/OPEN=https://example.com/?a=1");
        assert_eq!(given(&["https://example.com/\" --other"])[3], "/OPEN=");
    }

    #[test]
    fn releases_that_cant_be_checked_dont_count() {
        let url = format!("{DOWNLOADS}v0.6.0/{ENGINE_PACKAGE}");
        let release = |url: &str, digest: Value| {
            json!({ "tag_name": "v0.6.0", "assets": [
                { "name": "notes.txt" },
                { "name": ENGINE_PACKAGE, "browser_download_url": url, "digest": digest },
            ]})
        };
        let digest = json!(format!("sha256:{}", "aB".repeat(32)));
        let parsed = parse(&release(&url, digest.clone())).unwrap();
        assert_eq!(parsed.version, (0, 6, 0));
        assert_eq!(parsed.engine, File { url: url.clone(), checksum: "ab".repeat(32), size: 0 });
        assert_eq!(parsed.starter, None);

        assert_eq!(parse(&release(&url, Value::Null)), None);
        assert_eq!(parse(&release(&url, json!("sha256:12"))), None);
        assert_eq!(parse(&release("https://example.com/tyton-engine.tar.zst", digest)), None);
        assert_eq!(parse(&json!({ "message": "Not Found" })), None);
    }
}
