/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

//! The folder with the downloaded lists, and the compiled ones beside them.

use std::fs;
use std::path::{Path, PathBuf};
use std::time::{Duration, SystemTime};

use tyton_shield::{Shield, Verdict};

struct Folder(PathBuf);

impl Folder {
    fn new(name: &str) -> Self {
        tyton_shield::set_site_finder(Box::new(|host| {
            host.rsplitn(3, '.').take(2).map(|label| label.len() + 1).sum::<usize>() - 1
        }));
        let folder = std::env::temp_dir().join(format!("tyton-lists-{name}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&folder);
        fs::create_dir_all(folder.join("trusted")).unwrap();
        fs::create_dir_all(folder.join("other")).unwrap();
        Folder(folder)
    }

    /// Writes a list as if it had been downloaded some minutes ago.
    fn list(&self, name: &str, text: &str, minutes: u64) {
        let path = self.0.join(name);
        fs::write(&path, text).unwrap();
        let file = fs::File::options().write(true).open(&path).unwrap();
        file.set_modified(SystemTime::now() - Duration::from_secs(minutes * 60)).unwrap();
    }

    fn open(&self) -> Option<Shield> {
        Shield::open_folder(&self.0)
    }

    fn compiled(&self) -> Vec<PathBuf> {
        let files = fs::read_dir(&self.0).unwrap().map(|file| file.unwrap().path());
        files.filter(|path| path.is_file()).collect()
    }
}

impl Drop for Folder {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

fn blocks(shield: &Shield, host: &str) -> bool {
    let verdict = shield.check(&format!("https://{host}/a.js"), host, "news.example", "script", true);
    matches!(verdict, Verdict::Block)
}

#[test]
fn lists_of_both_kinds_count() {
    let folder = Folder::new("both");
    folder.list("trusted/one.txt", "||one.example^", 5);
    folder.list("other/two.txt", "||two.example^", 5);
    folder.list("other/two.txt.part", "||part.example^", 5);
    let shield = folder.open().expect("opens");
    assert!(blocks(&shield, "one.example") && blocks(&shield, "two.example"));
    assert!(!blocks(&shield, "part.example"));
}

#[test]
fn without_lists_there_is_no_shield() {
    let folder = Folder::new("none");
    assert!(folder.open().is_none());
    assert!(Shield::open_folder(Path::new("/there/is/no/such/folder")).is_none());
}

#[test]
fn lists_are_compiled_only_when_they_changed() {
    let folder = Folder::new("changed");
    let path = folder.0.join("other/list.txt");
    folder.list("other/list.txt", "||one.example^", 9);
    let time = fs::metadata(&path).unwrap().modified().unwrap();
    assert!(blocks(&folder.open().unwrap(), "one.example"));
    // Changed without a sign of it, which shows that the compiled ones were opened
    fs::write(&path, "||two.example^").unwrap();
    fs::File::options().write(true).open(&path).unwrap().set_modified(time).unwrap();
    assert!(blocks(&folder.open().unwrap(), "one.example"));
    // An older one counts too, since clocks get set back.
    folder.list("other/list.txt", "||two.example^", 30);
    let shield = folder.open().unwrap();
    assert!(blocks(&shield, "two.example") && !blocks(&shield, "one.example"));
}

#[test]
fn a_folder_that_moves_keeps_its_compiled_lists() {
    let folder = Folder::new("moves");
    folder.list("other/list.txt", "||one.example^", 9);
    drop(folder.open().unwrap());
    let elsewhere = Folder::new("moves-here");
    fs::remove_dir_all(&elsewhere.0).unwrap();
    fs::rename(&folder.0, &elsewhere.0).unwrap();
    let names = |files: Vec<PathBuf>| files.iter().map(|file| file.file_name().unwrap().to_owned()).collect::<Vec<_>>();
    let before = names(elsewhere.compiled());
    drop(elsewhere.open().unwrap());
    assert_eq!(names(elsewhere.compiled()), before);
}

#[test]
fn a_removed_list_no_longer_counts() {
    let folder = Folder::new("removed");
    folder.list("trusted/one.txt", "||one.example^", 9);
    folder.list("other/two.txt", "||two.example^", 9);
    assert!(blocks(&folder.open().unwrap(), "two.example"));
    fs::remove_file(folder.0.join("other/two.txt")).unwrap();
    let shield = folder.open().unwrap();
    assert!(blocks(&shield, "one.example") && !blocks(&shield, "two.example"));
}

#[test]
fn new_lists_come_in_while_the_old_ones_are_in_use() {
    let folder = Folder::new("in-use");
    folder.list("other/list.txt", "||one.example^", 9);
    let old = folder.open().unwrap();
    let mut shields = vec![old];
    for number in 0..3 {
        folder.list("other/list.txt", &format!("||new{number}.example^"), 0);
        shields.push(folder.open().unwrap());
    }
    assert!(blocks(&shields[0], "one.example"));
    for (number, shield) in shields[1..].iter().enumerate() {
        assert!(blocks(shield, &format!("new{number}.example")), "{number}");
    }
    drop(shields);
    assert!(blocks(&folder.open().unwrap(), "new2.example"));
    assert_eq!(folder.compiled().len(), 1, "{:?}", folder.compiled());
}

#[test]
fn a_damaged_file_is_replaced() {
    let folder = Folder::new("damaged");
    folder.list("other/list.txt", "||one.example^", 5);
    drop(folder.open().unwrap());
    let file = folder.compiled().pop().expect("a compiled file");
    let good = fs::read(&file).unwrap();
    for bad in [&good[..good.len() / 2], b"", b"something else"] {
        fs::write(&file, bad).unwrap();
        assert!(blocks(&folder.open().expect("opens"), "one.example"));
        assert!(blocks(&folder.open().expect("opens"), "one.example"));
        let files = folder.compiled();
        assert_eq!(files.len(), 1, "{files:?}");
        fs::rename(&files[0], &file).unwrap();
    }
}
