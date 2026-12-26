//! TyTon Browser's own program file. The browser is beside it, one folder for each version:
//!
//!   tyton-browser.exe        this program
//!   engine-0.5.0\tyton.exe   the browser
//!
//! Shortcuts, Windows' settings and other programs only know this one. It starts the newest
//! version and ends. (Not if that one came as a small update and never worked: versions.rs.) A new version comes in as another folder while the browser runs, so no
//! file that is in use has to be replaced, and the next start simply has it.
//!
//!   tyton-browser.exe [addresses and files]    starts the browser with them
//!   tyton-browser.exe --after 123 [...]        the same, once process 123 has ended
//!   tyton-browser.exe --update 0.5.0           looks for a newer version than the running 0.5.0;
//!                                              exit code 10: there is one for the next start
//!   tyton-browser.exe --pack folder file       makes a release's file out of a finished version
//!   tyton-browser.exe --pack-small folder key file   the same for a small update, signed (small.rs)
//!   tyton-browser.exe --make-key key           makes the key for that, once
//!
//! TyTon up to version 0.4 was a single file, and its update puts this program in the file's
//! place. There is no browser beside it then, so it fetches the installer, which does the rest.

#![cfg_attr(windows, windows_subsystem = "windows")]

mod package;
mod small;
mod system;
#[cfg(test)]
mod testing;
mod updates;
mod versions;

use std::ffi::OsString;
use std::io::{ErrorKind, Result};
use std::path::Path;
use std::process::ExitCode;
use std::sync::Arc;

use updates::Progress;

const NEWER_IS_READY: u8 = 10;

fn main() -> ExitCode {
    let Ok(program) = std::env::current_exe() else {
        return ExitCode::FAILURE;
    };
    let folder = program.parent().unwrap_or(Path::new("."));
    let given: Vec<OsString> = std::env::args_os().skip(1).collect();
    let text = |index: usize| given.get(index).and_then(|one| one.to_str()).unwrap_or_default();
    match (text(0), given.len()) {
        ("--update", 2) => update(&program, folder, text(1)),
        ("--pack", 3) => done(package::pack(Path::new(&given[1]), Path::new(&given[2]))),
        ("--pack-small", 4) => done(small::pack(Path::new(&given[1]), Path::new(&given[2]), Path::new(&given[3]))),
        ("--make-key", 2) => done(small::make_key(Path::new(&given[1]))),
        ("--after", 2..) => {
            if let Ok(process) = text(1).parse() {
                system::wait_for_end(process);
            }
            start(folder, &given[2..])
        }
        _ => start(folder, &given),
    }
}

fn done(result: Result<()>) -> ExitCode {
    match result {
        Ok(()) => ExitCode::SUCCESS,
        Err(_) => ExitCode::FAILURE,
    }
}

fn start(folder: &Path, given: &[OsString]) -> ExitCode {
    for (_, version) in versions::to_start(folder) {
        if system::start_browser(&version, given).is_ok() {
            return ExitCode::SUCCESS;
        }
    }
    if install(folder, given).is_ok() {
        return ExitCode::SUCCESS;
    }
    system::say("Files of TyTon Browser are missing, and getting them didn't work. Please install it again:\n\nhttps://github.com/TyTonTech/tyton-browser");
    ExitCode::FAILURE
}

/// Fetches the installer and starts it, unless the user closes the window that shows how far it is.
fn install(folder: &Path, given: &[OsString]) -> Result<()> {
    let progress = Arc::new(Progress::default());
    let seen = progress.clone();
    let download = std::thread::spawn(move || {
        updates::fetch_installer(&std::env::temp_dir(), &mut system::open, &seen)
    });
    if !system::show(&progress, &|| download.is_finished()) {
        return Ok(());
    }
    let installer = download.join().map_err(|_| ErrorKind::Other)??;
    system::run(&installer, &updates::installer_options(folder, given))
}

fn update(program: &Path, folder: &Path, running: &str) -> ExitCode {
    // Two at once would get in each other's way.
    let lock = std::fs::File::create(folder.join("update.lock"));
    if !lock.as_ref().is_ok_and(|file| file.try_lock().is_ok()) {
        return ExitCode::FAILURE;
    }
    system::stay_in_the_background();
    let running = versions::parse(running);
    if let Some(running) = running {
        versions::end_trial(folder, running);
    }
    let updated = updates::update(program, small::release_key().as_ref(), &mut system::open);
    versions::remove_old(folder, running);
    updates::remove_leftovers(program);
    updates::remove_installers(&std::env::temp_dir());
    let newest = versions::installed(folder).first().map(|(version, _)| *version);
    match updated {
        _ if newest > running => ExitCode::from(NEWER_IS_READY),
        Ok(()) => ExitCode::SUCCESS,
        Err(_) => ExitCode::FAILURE,
    }
}
