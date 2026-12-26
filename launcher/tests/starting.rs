//! The finished program, with a script in the place of the browser.
#![cfg(unix)]

use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::process::{Command, ExitStatus};
use std::sync::{Mutex, MutexGuard, PoisonError};
use std::time::{Duration, Instant};

/// Linux refuses to start a file while another test, just starting something, still holds it open.
static ONE_AT_A_TIME: Mutex<()> = Mutex::new(());

struct Place(PathBuf, #[allow(dead_code)] MutexGuard<'static, ()>);

impl Place {
    fn new(name: &str) -> Self {
        let turn = ONE_AT_A_TIME.lock().unwrap_or_else(PoisonError::into_inner);
        let folder = std::env::temp_dir().join(format!("tyton-starting-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&folder);
        std::fs::create_dir_all(&folder).unwrap();
        std::fs::copy(env!("CARGO_BIN_EXE_tyton-browser"), folder.join("tyton-browser")).unwrap();
        Self(folder, turn)
    }

    /// A version that writes down what it was started with.
    fn add(&self, version: &str, works: bool) {
        let folder = self.0.join(format!("engine-{version}"));
        std::fs::create_dir_all(&folder).unwrap();
        let script = format!("#!/bin/sh\n(echo {version}; printf '%s\\n' \"$@\") > {0}/started.new; mv {0}/started.new {0}/started\n", self.0.display());
        std::fs::write(folder.join("tyton"), script).unwrap();
        let mode = if works { 0o755 } else { 0o644 };
        std::fs::set_permissions(folder.join("tyton"), PermissionsExt::from_mode(mode)).unwrap();
    }

    fn command(&self, arguments: &[&str]) -> Command {
        let mut command = Command::new(self.0.join("tyton-browser"));
        command.args(arguments);
        command
    }

    fn run(&self, arguments: &[&str]) -> ExitStatus {
        self.command(arguments).status().unwrap()
    }

    fn started(&self) -> String {
        let file: &Path = &self.0.join("started");
        let end = Instant::now() + Duration::from_secs(5);
        while !file.exists() && Instant::now() < end {
            std::thread::sleep(Duration::from_millis(10));
        }
        std::fs::read_to_string(file).unwrap_or_default()
    }
}

impl Drop for Place {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

#[test]
fn starts_the_newest_version_with_what_it_was_given() {
    let place = Place::new("newest");
    place.add("0.5.0", true);
    place.add("0.5.1", true);
    assert!(place.run(&["https://example.com/?a=1&b=two words", "C:\\a file.html"]).success());
    assert_eq!(place.started(), "0.5.1\nhttps://example.com/?a=1&b=two words\nC:\\a file.html\n");
}

#[test]
fn a_version_that_doesnt_start_makes_room_for_the_one_before() {
    let place = Place::new("before");
    place.add("0.5.0", true);
    place.add("0.5.1", false);
    assert!(place.run(&[]).success());
    assert_eq!(place.started(), "0.5.0\n\n");
}

#[test]
fn says_so_when_there_is_nothing_to_start() {
    assert_eq!(Place::new("nothing").run(&[]).code(), Some(1));
}

#[test]
fn can_wait_until_the_running_browser_has_ended() {
    let place = Place::new("after");
    place.add("0.5.1", true);
    let mut browser = Command::new("sleep").arg("0.6").spawn().unwrap();
    let id = browser.id().to_string();
    let end = std::thread::spawn(move || {
        browser.wait().unwrap();
        Instant::now()
    });
    assert!(place.run(&["--after", &id, "one"]).success());
    let ran = Instant::now();
    assert!(ran >= end.join().unwrap());
    assert_eq!(place.started(), "0.5.1\none\n");
}

#[test]
fn an_update_that_waits_is_reported_without_a_connection_too() {
    let place = Place::new("report");
    place.add("0.5.0", true);
    // Nothing newer, and no way to find out: a problem. 0.5.1 is there: that counts.
    assert_eq!(place.run(&["--update", "0.5.0"]).code(), Some(1));
    place.add("0.5.1", true);
    assert_eq!(place.run(&["--update", "0.5.0"]).code(), Some(10));
    assert!(place.0.join("engine-0.5.0").exists());
}

#[test]
fn a_look_for_updates_clears_the_first_ones_installer_away() {
    let place = Place::new("installer");
    place.add("0.5.0", true);
    let installer = place.0.join("temporary/TyTon-Browser-Setup.setup-1766570000000000000.exe");
    std::fs::create_dir_all(installer.parent().unwrap()).unwrap();
    std::fs::write(&installer, "").unwrap();
    place.command(&["--update", "0.5.0"]).env("TMPDIR", place.0.join("temporary")).status().unwrap();
    assert!(!installer.exists());
}

#[test]
fn makes_the_package_for_a_release() {
    let place = Place::new("pack");
    place.add("0.5.1", true);
    let (folder, package) = (place.0.join("engine-0.5.1"), place.0.join("tyton-engine.tar.zst"));
    assert!(place.run(&["--pack", folder.to_str().unwrap(), package.to_str().unwrap()]).success());
    assert!(package.metadata().unwrap().len() > 50);
}

#[test]
fn a_small_update_that_doesnt_work_makes_room_for_the_one_before() {
    let place = Place::new("trial");
    place.add("0.5.0", true);
    place.add("0.5.1", true);
    std::fs::write(place.0.join("engine-0.5.1/on-trial"), "0").unwrap();
    let mut started = Vec::new();
    for _ in 0..4 {
        assert!(place.run(&[]).success());
        started.push(place.started().lines().next().unwrap().to_string());
        std::fs::remove_file(place.0.join("started")).unwrap();
    }
    assert_eq!(started, ["0.5.1", "0.5.1", "0.5.0", "0.5.0"]);
}

#[test]
fn the_first_look_for_updates_shows_that_a_small_update_works() {
    let place = Place::new("proven");
    place.add("0.5.0", true);
    place.add("0.5.1", true);
    let trial = place.0.join("engine-0.5.1/on-trial");
    std::fs::write(&trial, "1").unwrap();
    place.run(&["--update", "0.5.1"]);
    assert!(!trial.exists());
    assert!(!place.0.join("engine-0.5.0").exists());
}
