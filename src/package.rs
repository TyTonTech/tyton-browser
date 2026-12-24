//! Keeps the browser on the same logins and bookmarks, whoever opens it.
//!
//! Windows gives a packaged app (from the Store or an .msix file) a private copy of
//! %LOCALAPPDATA%, and the programs that app starts save their files in it too. A login made in
//! a browser window opened by such an app is then missing when the browser is next opened from
//! the Start menu or the taskbar. So in that case the browser has Explorer open it instead,
//! because Explorer isn't packaged.
//! <https://learn.microsoft.com/windows/msix/desktop/desktop-to-uwp-behind-the-scenes>

use std::fs::OpenOptions;
use std::os::windows::fs::OpenOptionsExt;
use std::path::Path;

use windows::core::{Interface, Result, BSTR};
use windows::Win32::Storage::FileSystem::FILE_FLAG_DELETE_ON_CLOSE;
use windows::Win32::System::Com::{
    CoCreateInstance, CoInitializeEx, IDispatch, IServiceProvider, CLSCTX_LOCAL_SERVER,
    COINIT_APARTMENTTHREADED,
};
use windows::Win32::System::Environment::GetCommandLineW;
use windows::Win32::System::Variant::VARIANT;
use windows::Win32::UI::Shell::{
    IShellBrowser, IShellDispatch2, IShellFolderViewDual, IShellWindows, PathGetArgsW,
    SID_STopLevelBrowser, ShellWindows, CSIDL_DESKTOP, SVGIO_BACKGROUND, SWC_DESKTOP,
    SWFO_NEEDDISPATCH,
};

/// Whether the files this program makes in a folder end up in a packaged app's private copy.
/// Windows says such a program isn't packaged, so this makes a file and looks where it went.
pub fn is_redirected(folder: &Path) -> bool {
    let path = folder.join(format!("tyton-browser-{}.tmp", std::process::id()));
    let file = OpenOptions::new()
        .write(true)
        .create_new(true)
        .custom_flags(FILE_FLAG_DELETE_ON_CLOSE.0)
        .open(&path);
    file.is_ok_and(|_file| std::fs::canonicalize(&path).is_ok_and(|real| is_private(&real)))
}

/// Packaged apps have their copies in `%LOCALAPPDATA%\Packages\<app>\LocalCache`.
fn is_private(path: &Path) -> bool {
    path.iter()
        .any(|part| part.eq_ignore_ascii_case("LocalCache"))
}

/// This program's command line, without the program itself.
pub fn arguments() -> String {
    unsafe { PathGetArgsW(GetCommandLineW()).to_string() }.unwrap_or_default()
}

/// Has Explorer start a program, the way a click on its icon does.
pub fn start_from_explorer(program: &Path, arguments: &str) -> Result<()> {
    unsafe {
        CoInitializeEx(None, COINIT_APARTMENTTHREADED).ok()?;
        // The desktop is a window of Explorer's. It hands out an object that starts programs
        // from inside Explorer.
        let windows: IShellWindows = CoCreateInstance(&ShellWindows, None, CLSCTX_LOCAL_SERVER)?;
        let desktop = windows.FindWindowSW(
            &VARIANT::from(CSIDL_DESKTOP as i32),
            &VARIANT::default(),
            SWC_DESKTOP,
            &mut 0,
            SWFO_NEEDDISPATCH,
        )?;
        let browser: IShellBrowser = desktop
            .cast::<IServiceProvider>()?
            .QueryService(&SID_STopLevelBrowser)?;
        let background: IDispatch = browser
            .QueryActiveShellView()?
            .GetItemObject(SVGIO_BACKGROUND)?;
        let shell: IShellDispatch2 = background
            .cast::<IShellFolderViewDual>()?
            .Application()?
            .cast()?;
        shell.ShellExecute(
            &BSTR::from(program.to_string_lossy().as_ref()),
            &VARIANT::from(BSTR::from(arguments)),
            &VARIANT::default(),
            &VARIANT::default(),
            &VARIANT::default(),
        )
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn private_copies() {
        let app = r"\\?\C:\Users\me\AppData\Local\Packages\App_1a2b3c\LocalCache\Local\file.tmp";
        assert!(is_private(Path::new(app)));
        assert!(!is_private(Path::new(
            r"\\?\C:\Users\me\AppData\Local\file.tmp"
        )));
    }

    #[test]
    fn looking_leaves_nothing_behind() {
        let folder = std::env::temp_dir().join(format!("pb-package-{}", std::process::id()));
        std::fs::create_dir_all(&folder).unwrap();
        is_redirected(&folder);
        assert_eq!(std::fs::read_dir(&folder).unwrap().count(), 0);
        std::fs::remove_dir_all(&folder).unwrap();
    }
}
