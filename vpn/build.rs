//! Puts the icon and the program's name into the Windows .exe, where the Task Manager and
//! firewalls look for them.

fn main() {
    println!("cargo:rerun-if-changed=build.rs");
    if std::env::var("CARGO_CFG_TARGET_OS").as_deref() != Ok("windows") {
        return;
    }
    winresource::WindowsResource::new()
        .set_icon_with_id("../launcher/assets/icon.ico", "1")
        .set("FileDescription", "TyTon Browser VPN")
        .set("ProductName", "TyTon Browser")
        .compile()
        .expect("could not add the icon to the program");
}
