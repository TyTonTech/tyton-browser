/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

//! The folder with the downloaded lists. The compiled ones lie beside them, in a file that stays
//! open for as long as they are used. It's named after the lists that it was made from, so others
//! get a file of their own. Windows wouldn't let go of the old one while it's in use.

use std::fs;
use std::hash::{DefaultHasher, Hash, Hasher};
use std::path::{Path, PathBuf};

use crate::{List, Shield};

/// Folders for lists: those that may use powerful scripts, and the others.
const FOLDERS: [(&str, bool); 2] = [("trusted", true), ("other", false)];

impl Shield {
    /// Opens the lists in a folder, or `None` if there are none. They are compiled if they aren't
    /// the ones of the last time.
    pub fn open_folder(folder: &Path) -> Option<Self> {
        let mut lists: Vec<(PathBuf, bool)> = FOLDERS
            .iter()
            .flat_map(|(name, trusted)| files(&folder.join(name)).map(|file| (file, *trusted)))
            .filter(|(path, _)| path.extension().is_some_and(|end| end == "txt"))
            .collect();
        if lists.is_empty() {
            return None;
        }
        lists.sort();

        let path = folder.join(format!("shield-{:016x}.dat", what_they_are(folder, &lists)));
        for old in files(folder).filter(|file| is_compiled(file) && *file != path) {
            let _ = fs::remove_file(old);
        }
        if let Some(shield) = Self::open_file(&path) {
            return Some(shield);
        }

        let shield = compile(&lists);
        // Through a second name, so that there is never half of a file.
        let temporary = folder.join("shield.tmp");
        if fs::write(&temporary, shield.save()).is_err() || fs::rename(&temporary, &path).is_err() {
            return Some(shield);
        }
        Some(Self::open_file(&path).unwrap_or(shield))
    }
}

fn compile(files: &[(PathBuf, bool)]) -> Shield {
    let texts: Vec<(String, bool)> = files
        .iter()
        .filter_map(|(path, trusted)| {
            Some((String::from_utf8_lossy(&fs::read(path).ok()?).into_owned(), *trusted))
        })
        .collect();
    let lists: Vec<List> =
        texts.iter().map(|(text, trusted)| List { text, trusted: *trusted }).collect();
    Shield::compile(&lists)
}

fn files(folder: &Path) -> impl Iterator<Item = PathBuf> {
    fs::read_dir(folder).into_iter().flatten().flatten().map(|file| file.path())
}

fn is_compiled(path: &Path) -> bool {
    let name = path.file_name().unwrap_or_default().to_string_lossy();
    name.starts_with("shield-") && name.ends_with(".dat")
}

/// A number that is another one as soon as a list comes, goes or changes, wherever the folder is.
fn what_they_are(folder: &Path, lists: &[(PathBuf, bool)]) -> u64 {
    let mut number = DefaultHasher::new();
    for (path, _) in lists {
        path.strip_prefix(folder).unwrap_or(path).hash(&mut number);
        if let Ok(file) = fs::metadata(path) {
            file.len().hash(&mut number);
            file.modified().ok().hash(&mut number);
        }
    }
    number.finish()
}
