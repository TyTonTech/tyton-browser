//! Small updates: a new version whose engine is the one that is installed already.
//!
//! What is new are the files of the window (tyton/window in the source). They are inside omni.ja,
//! one archive with the engine's own scripts, so the package brings what goes before and after
//! the engine's part of it. Every other file of the version is taken from the installed one.
//! tools/make-small-update.py makes the folder that becomes such a package.
//!
//! The code in it controls the whole browser. So a package begins with a signature, made with a
//! key that never leaves the PC that makes the releases, and nothing of it is read before that
//! fits. It also says what every file of the version must be, down to the last byte.

use std::collections::HashMap;
use std::ffi::OsString;
use std::io::{Error, ErrorKind, Read, Result, Write};
use std::path::{Component, Path};

use ed25519_dalek::{Signature, Signer, SigningKey, VerifyingKey, SIGNATURE_LENGTH};
use serde_json::Value;

use crate::package::{self, completely, WINDOW};
use crate::updates::{checksum_of, hex};
use crate::versions::{self, Version, ENGINE};

/// The other half of the key that signs the packages.
const KEY: &str = include_str!("update-key.pub");
/// What the package says about the version, and beside it the folder with what it brings.
const DESCRIPTION: &str = "update.json";
/// Far more than the window needs.
const LARGEST: u64 = 100 * 1024 * 1024;

/// The key that the packages of the releases are signed with.
pub fn release_key() -> Option<VerifyingKey> {
    // Builds for testing can have another.
    #[cfg(debug_assertions)]
    if let Ok(key) = std::env::var("TYTON_TEST_KEY") {
        return VerifyingKey::from_bytes(&from_hex(key.trim())?).ok();
    }
    VerifyingKey::from_bytes(&from_hex(KEY.trim())?).ok()
}

/// Makes a version out of a package and the version in the folder `installed`: completely, or
/// not at all. It is on trial at first (versions.rs).
pub fn unpack(package: &[u8], key: &VerifyingKey, version: Version, installed: &Path, target: &Path) -> Result<()> {
    let brought = read(package, key)?;
    let description: Value = serde_json::from_slice(brought.get(DESCRIPTION).ok_or_else(|| wrong("no description"))?)?;
    if description["version"].as_str().and_then(versions::parse) != Some(version) {
        return Err(wrong("the package is for another version"));
    }
    let files = description["files"].as_object().ok_or_else(|| wrong("no files"))?;
    if !files.contains_key(ENGINE) {
        return Err(wrong("the browser is missing"));
    }
    completely(target, |folder| {
        std::fs::create_dir_all(folder)?;
        for (name, file) in files {
            if !is_plain_name(name) {
                return Err(wrong("not a file's name"));
            }
            let path = folder.join(name);
            match file["pieces"].as_array() {
                Some(pieces) => put_together(pieces, &brought, installed, &path)?,
                None => take_over(&installed.join(name), &path)?,
            }
            if file["sha256"] != checksum_of(&path)?.as_str() {
                return Err(wrong("a file isn't what the package describes"));
            }
        }
        versions::begin_trial(folder)
    })
}

/// What is in a package, if the signature fits.
fn read(package: &[u8], key: &VerifyingKey) -> Result<HashMap<String, Vec<u8>>> {
    let (signature, files) = package.split_first_chunk::<SIGNATURE_LENGTH>().ok_or_else(|| wrong("too short"))?;
    key.verify_strict(files, &Signature::from_bytes(signature)).map_err(|_| wrong("not signed with TyTon's key"))?;
    let mut unpacked = zstd::Decoder::with_buffer(files)?;
    unpacked.window_log_max(WINDOW)?;
    let mut found = HashMap::new();
    for file in tar::Archive::new(unpacked.take(LARGEST)).entries()? {
        let mut file = file?;
        if file.header().entry_type().is_file() {
            let path = file.path()?;
            let name: Vec<_> = path.components().filter_map(|part| match part {
                Component::Normal(name) => name.to_str(),
                _ => None,
            }).collect();
            let name = name.join("/");
            let mut contents = Vec::new();
            file.read_to_end(&mut contents)?;
            found.insert(name, contents);
        }
    }
    Ok(found)
}

/// Writes a file whose pieces come from the package, or from a file of the installed version.
fn put_together(pieces: &[Value], brought: &HashMap<String, Vec<u8>>, installed: &Path, path: &Path) -> Result<()> {
    let mut to = std::fs::File::create(path)?;
    for piece in pieces {
        if let Some(name) = piece["brought"].as_str() {
            to.write_all(brought.get(name).ok_or_else(|| wrong("a piece is missing"))?)?;
            continue;
        }
        // Where it is depends on what is before it in the installed version. It is known by its
        // first bytes; the checksum of the whole file then tells whether it was the right one.
        let name = piece["installed"].as_str().filter(|name| is_plain_name(name)).ok_or_else(|| wrong("no name"))?;
        let begins: [u8; 64] = piece["begins"].as_str().and_then(from_hex).ok_or_else(|| wrong("no beginning"))?;
        let size = piece["size"].as_u64().ok_or_else(|| wrong("no size"))? as usize;
        let from = std::fs::read(installed.join(name))?;
        let start = from.windows(begins.len()).position(|some| some == begins);
        let end = start.and_then(|start| start.checked_add(size));
        to.write_all(start.zip(end).and_then(|(start, end)| from.get(start..end)).ok_or_else(|| wrong("another engine"))?)?;
    }
    to.sync_all()
}

/// The same file in both versions takes its place on the disk only once. Not so the program:
/// whether it can be changed says whether its version is running.
fn take_over(from: &Path, to: &Path) -> Result<()> {
    if to.file_name() != Some(ENGINE.as_ref()) && std::fs::hard_link(from, to).is_ok() {
        return Ok(());
    }
    std::fs::copy(from, to).map(|_| ())
}

/// Makes a signed package out of a folder.
pub fn pack(folder: &Path, key: &Path, package: &Path) -> Result<()> {
    let secret = std::fs::read_to_string(key)?;
    let key = SigningKey::from_bytes(&from_hex(secret.trim()).ok_or_else(|| wrong("not a key"))?);
    let mut files = Vec::new();
    package::write(folder, &mut files)?;
    std::fs::write(package, [&key.sign(&files).to_bytes(), &files[..]].concat())
}

/// Makes a new key: a file to keep secret, and beside it the half that goes into this program.
pub fn make_key(path: &Path) -> Result<()> {
    let mut secret = [0; 32];
    getrandom::fill(&mut secret).map_err(Error::other)?;
    // Never in the place of one that is there: the versions that people have only know that one.
    std::fs::File::create_new(path)?.write_all(hex(&secret).as_bytes())?;
    let public = SigningKey::from_bytes(&secret).verifying_key();
    let mut beside = OsString::from(path);
    beside.push(".pub");
    std::fs::write(beside, hex(public.as_bytes()) + "\n")
}

fn is_plain_name(name: &str) -> bool {
    !name.contains(['/', '\\', ':']) && matches!(Path::new(name).components().next(), Some(Component::Normal(_)))
}

fn from_hex<const LENGTH: usize>(text: &str) -> Option<[u8; LENGTH]> {
    let mut bytes = [0; LENGTH];
    if text.len() != 2 * LENGTH || !text.bytes().all(|letter| letter.is_ascii_hexdigit()) {
        return None;
    }
    for (index, byte) in bytes.iter_mut().enumerate() {
        *byte = u8::from_str_radix(&text[2 * index..2 * index + 2], 16).ok()?;
    }
    Some(bytes)
}

fn wrong(what: &str) -> Error {
    Error::new(ErrorKind::InvalidData, what)
}

/// The engine's part of the archive in tests, long enough to be recognised by its beginning.
#[cfg(test)]
pub const ENGINES_PART: &str = "the engine's own scripts, which are the same in every version that has this engine";

/// A package for tests, and the key that it is signed with. The archive is "<front><engine><tail>".
#[cfg(test)]
pub fn made(folder: &crate::testing::Folder, version: &str, window: &str, change: &dyn Fn(&mut Value)) -> (Vec<u8>, VerifyingKey) {
    use sha2::{Digest, Sha256};
    use std::collections::BTreeMap;
    let sum = |contents: &str| hex(&Sha256::digest(contents));
    let files = BTreeMap::from([
        (ENGINE, serde_json::json!({ "sha256": sum("engine one") })),
        ("xul.dll", serde_json::json!({ "sha256": sum("library") })),
        ("omni.ja", serde_json::json!({ "sha256": sum(&format!("{window}{ENGINES_PART}, end")), "pieces": [
            { "brought": "pieces/front" },
            { "installed": "omni.ja", "begins": hex(&ENGINES_PART.as_bytes()[..64]), "size": ENGINES_PART.len() },
            { "brought": "pieces/tail" },
        ]})),
    ]);
    let mut description = serde_json::json!({ "version": version, "files": files });
    change(&mut description);
    folder.write(&format!("small/{DESCRIPTION}"), &description.to_string());
    folder.write("small/pieces/front", window);
    folder.write("small/pieces/tail", ", end");
    let (key, package) = (folder.path.join("small-key"), folder.path.join("small-package"));
    make_key(&key).unwrap();
    pack(&folder.path.join("small"), &key, &package).unwrap();
    let public = from_hex(folder.read("small-key.pub").trim()).unwrap();
    let made = (std::fs::read(&package).unwrap(), VerifyingKey::from_bytes(&public).unwrap());
    std::fs::remove_dir_all(folder.path.join("small")).unwrap();
    for file in ["small-key", "small-key.pub", "small-package"] {
        std::fs::remove_file(folder.path.join(file)).unwrap();
    }
    made
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::testing::Folder;

    fn installed(name: &str) -> Folder {
        let folder = Folder::new(name);
        folder.write(&format!("engine-0.5.0/{ENGINE}"), "engine one");
        folder.write("engine-0.5.0/xul.dll", "library");
        folder.write("engine-0.5.0/omni.ja", &format!("window one, longer{ENGINES_PART}"));
        folder
    }

    fn unpack_in(folder: &Folder, package: &[u8], key: &VerifyingKey) -> Result<()> {
        unpack(package, key, (0, 5, 1), &folder.path.join("engine-0.5.0"), &folder.path.join("engine-0.5.1"))
    }

    #[test]
    fn the_window_is_new_and_the_engine_is_the_installed_one() {
        let folder = installed("small");
        let (package, key) = made(&folder, "0.5.1", "window two", &|_| {});
        unpack_in(&folder, &package, &key).unwrap();
        assert_eq!(folder.read("engine-0.5.1/omni.ja"), format!("window two{ENGINES_PART}, end"));
        assert_eq!(folder.read("engine-0.5.1/xul.dll"), "library");
        assert_eq!(folder.read(&format!("engine-0.5.1/{ENGINE}")), "engine one");
        assert_eq!(folder.read("engine-0.5.0/omni.ja"), format!("window one, longer{ENGINES_PART}"));

        // The one after that can be made from this one as well.
        let (package, key) = made(&folder, "0.5.2", "three", &|_| {});
        unpack(&package, &key, (0, 5, 2), &folder.path.join("engine-0.5.1"), &folder.path.join("engine-0.5.2")).unwrap();
        assert_eq!(folder.read("engine-0.5.2/omni.ja"), format!("three{ENGINES_PART}, end"));
        // Deleting a version takes nothing away from the others.
        std::fs::remove_dir_all(folder.path.join("engine-0.5.0")).unwrap();
        assert_eq!(folder.read("engine-0.5.2/xul.dll"), "library");
    }

    #[test]
    fn only_what_is_signed_with_the_right_key_counts() {
        let folder = installed("signature");
        let (package, key) = made(&folder, "0.5.1", "window two", &|_| {});
        let (_, other) = made(&folder, "0.5.1", "window two", &|_| {});
        assert!(unpack_in(&folder, &package, &other).is_err());
        for place in [0, SIGNATURE_LENGTH, package.len() - 1] {
            let mut changed = package.clone();
            changed[place] ^= 1;
            assert!(unpack_in(&folder, &changed, &key).is_err(), "{place}");
        }
        for length in [0, 10, SIGNATURE_LENGTH, package.len() - 1] {
            assert!(unpack_in(&folder, &package[..length], &key).is_err(), "{length}");
        }
        assert_eq!(folder.names(), ["engine-0.5.0"]);
    }

    #[test]
    fn a_package_for_something_else_is_not_used() {
        let folder = installed("other");
        let changes: [&dyn Fn(&mut Value); 6] = [
            &|one| one["version"] = "0.5.2".into(),
            &|one| one["files"]["xul.dll"]["sha256"] = "00".into(),
            &|one| one["files"]["omni.ja"]["sha256"] = "00".into(),
            &|one| one["files"]["omni.ja"]["pieces"][1]["begins"] = "ab".repeat(64).into(),
            &|one| one["files"]["omni.ja"]["pieces"][1]["size"] = u64::MAX.into(),
            &|one| one["files"]["../outside"] = one["files"]["xul.dll"].clone(),
        ];
        for (index, change) in changes.iter().enumerate() {
            let (package, key) = made(&folder, "0.5.1", "window two", change);
            assert!(unpack_in(&folder, &package, &key).is_err(), "{index}");
            assert_eq!(folder.names(), ["engine-0.5.0"], "{index}");
        }
    }

    #[test]
    fn names_that_lead_elsewhere() {
        for name in ["", ".", "..", "../a", "a/b", "/a", r"a\b", "C:a"] {
            assert!(!is_plain_name(name), "{name}");
        }
        assert!(is_plain_name("omni.ja"));
    }

    #[test]
    fn releases_have_a_key() {
        assert!(VerifyingKey::from_bytes(&from_hex(KEY.trim()).unwrap()).is_ok_and(|key| !key.is_weak()));
    }

    #[test]
    fn a_key_is_never_replaced() {
        let folder = Folder::new("key");
        let path = folder.path.join("key");
        make_key(&path).unwrap();
        let first = folder.read("key");
        assert!(make_key(&path).is_err());
        assert_eq!(folder.read("key"), first);
        assert_eq!(folder.names(), ["key", "key.pub"]);
    }
}
