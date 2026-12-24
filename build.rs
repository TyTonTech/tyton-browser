//! Puts the icon and program name into the Windows .exe, where the taskbar, Start menu
//! and File Explorer look for them.

fn main() {
    println!("cargo:rerun-if-changed=build.rs");
    println!("cargo:rerun-if-changed=assets/icon.ico");
    if std::env::var("CARGO_CFG_TARGET_OS").as_deref() != Ok("windows") {
        return;
    }
    winresource::WindowsResource::new()
        // `APP_ICON` in src/browser.rs loads the icon by this number.
        .set_icon_with_id("assets/icon.ico", "1")
        .set("FileDescription", "TyTon Browser")
        .set("ProductName", "TyTon Browser")
        .compile()
        .expect("could not add the icon to the program");
}
