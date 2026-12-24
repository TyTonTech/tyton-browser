// Release builds are GUI apps: no console window behind the browser.
#![cfg_attr(all(windows, not(debug_assertions)), windows_subsystem = "windows")]

#[cfg_attr(not(windows), allow(dead_code))]
mod adblock;
#[cfg_attr(not(windows), allow(dead_code))]
mod address;
#[cfg_attr(not(windows), allow(dead_code))]
mod bookmarks;
#[cfg(windows)]
mod browser;
#[cfg(windows)]
mod package;
#[cfg_attr(not(windows), allow(dead_code))]
mod tabs;
#[cfg_attr(not(windows), allow(dead_code))]
mod updates;

#[cfg(windows)]
fn main() {
    if let Err(error) = browser::run() {
        browser::show_startup_error(&error.to_string());
        std::process::exit(1);
    }
}

#[cfg(not(windows))]
fn main() {
    eprintln!("TyTon Browser runs on Windows only, because it uses the WebView2 engine.");
    std::process::exit(1);
}
