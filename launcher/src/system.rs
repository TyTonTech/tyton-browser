//! What Windows does for this program. The other half only serves the tests on Linux.

pub use here::*;

#[cfg(windows)]
mod here {
    use std::ffi::OsString;
    use std::io::{Error, Read, Result};
    use std::path::Path;
    use std::process::Command;
    use std::time::Duration;

    use windows::core::{w, HRESULT, HSTRING, PCWSTR};
    use windows::Win32::Foundation::{CloseHandle, HWND, LPARAM, S_OK, WPARAM};
    use windows::Win32::System::LibraryLoader::GetModuleHandleW;
    use windows::Win32::System::Registry::{RegSetKeyValueW, HKEY_CURRENT_USER, REG_SZ};
    use windows::Win32::System::Threading::{
        GetCurrentProcess, OpenProcess, SetPriorityClass, WaitForSingleObject,
        PROCESS_MODE_BACKGROUND_BEGIN, PROCESS_SYNCHRONIZE,
    };
    use windows::Win32::UI::Controls::{
        TaskDialogIndirect, TASKDIALOGCONFIG, TASKDIALOG_NOTIFICATIONS, TDCBF_CANCEL_BUTTON,
        TDF_ALLOW_DIALOG_CANCELLATION, TDF_CALLBACK_TIMER, TDF_CAN_BE_MINIMIZED, TDF_SHOW_PROGRESS_BAR,
        TDM_CLICK_BUTTON, TDM_SET_PROGRESS_BAR_POS, TDN_CREATED, TDN_TIMER,
    };
    use windows::Win32::UI::WindowsAndMessaging::{
        AllowSetForegroundWindow, GetSystemMetrics, LoadImageW, MessageBoxW, SendMessageW, ASFW_ANY,
        ICON_BIG, ICON_SMALL, IDCANCEL, IMAGE_ICON, LR_SHARED, MB_ICONWARNING, SM_CXICON, SM_CXSMICON,
        WM_SETICON,
    };

    use crate::updates::Progress;
    use crate::versions::ENGINE;

    /// Windows' name for all versions of TyTon. The installer gives it to the shortcuts too.
    const TASKBAR_ID: &str = "TyTonTech.TyTonBrowser";

    /// Starts the browser in the folder of one of its versions.
    pub fn start_browser(version: &Path, given: &[OsString]) -> Result<()> {
        share_taskbar_icon(version);
        run(&version.join(ENGINE), given)
    }

    pub fn run(program: &Path, given: &[OsString]) -> Result<()> {
        // Windows lets the program that was just opened come to the front. Pass that on.
        let _ = unsafe { AllowSetForegroundWindow(ASFW_ANY) };
        Command::new(program).args(given).spawn().map(|_| ())
    }

    /// Tells the browser its name for the taskbar; it looks there under its own folder. Without
    /// that, an icon that the user pinned would belong to one version only.
    fn share_taskbar_icon(version: &Path) {
        let id = HSTRING::from(TASKBAR_ID);
        let bytes = 2 * (id.len() as u32 + 1); // with the zero at the end
        let _ = unsafe {
            RegSetKeyValueW(
                HKEY_CURRENT_USER,
                w!(r"Software\Mozilla\TyTonBrowser\TaskBarIDs"),
                &HSTRING::from(version.as_os_str()),
                REG_SZ.0,
                Some(id.as_ptr().cast()),
                bytes,
            )
        };
    }

    /// Not longer than a minute: a browser that takes more isn't about to end.
    pub fn wait_for_end(process: u32) {
        if let Ok(process) = unsafe { OpenProcess(PROCESS_SYNCHRONIZE, false, process) } {
            unsafe { WaitForSingleObject(process, 60_000) };
            let _ = unsafe { CloseHandle(process) };
        }
    }

    pub fn say(text: &str) {
        unsafe { MessageBoxW(None, &HSTRING::from(text), w!("TyTon Browser"), MB_ICONWARNING) };
    }

    /// Shows a window with a download's progress until it is `finished`. False if the user closed it.
    pub fn show(progress: &Progress, finished: &dyn Fn() -> bool) -> bool {
        let shown = Shown { progress, finished };
        let config = TASKDIALOGCONFIG {
            cbSize: size_of::<TASKDIALOGCONFIG>() as u32,
            dwFlags: TDF_SHOW_PROGRESS_BAR | TDF_CALLBACK_TIMER | TDF_ALLOW_DIALOG_CANCELLATION | TDF_CAN_BE_MINIMIZED,
            dwCommonButtons: TDCBF_CANCEL_BUTTON,
            pszWindowTitle: w!("TyTon Browser"),
            pszMainInstruction: w!("TyTon Browser is getting its new engine"),
            pszContent: w!("This happens only once. Your bookmarks come along. Websites will ask you to sign in again."),
            pfCallback: Some(on_event),
            lpCallbackData: &shown as *const Shown as isize,
            ..Default::default()
        };
        let _ = unsafe { TaskDialogIndirect(&config, None, None, None) };
        finished()
    }

    struct Shown<'a> {
        progress: &'a Progress,
        finished: &'a dyn Fn() -> bool,
    }

    /// The window calls this about five times a second.
    unsafe extern "system" fn on_event(
        window: HWND,
        event: TASKDIALOG_NOTIFICATIONS,
        _: WPARAM,
        _: LPARAM,
        shown: isize,
    ) -> HRESULT {
        if event == TDN_CREATED {
            use_own_icon(window);
        } else if event == TDN_TIMER {
            let shown = unsafe { &*(shown as *const Shown) };
            let (message, value) = match (shown.finished)() {
                true => (TDM_CLICK_BUTTON, IDCANCEL.0 as usize), // closes it
                false => (TDM_SET_PROGRESS_BAR_POS, shown.progress.percent() as usize),
            };
            unsafe { SendMessageW(window, message.0 as u32, Some(WPARAM(value)), None) };
        }
        S_OK
    }

    /// Windows puts one of its own icons on such a window and its button on the taskbar.
    fn use_own_icon(window: HWND) {
        const NUMBER: PCWSTR = PCWSTR(std::ptr::without_provenance(1)); // see build.rs
        let program = unsafe { GetModuleHandleW(None) }.ok().map(Into::into);
        for (place, size) in [(ICON_SMALL, SM_CXSMICON), (ICON_BIG, SM_CXICON)] {
            let size = unsafe { GetSystemMetrics(size) };
            if let Ok(icon) = unsafe { LoadImageW(program, NUMBER, IMAGE_ICON, size, size, LR_SHARED) } {
                let (place, icon) = (WPARAM(place as usize), LPARAM(icon.0 as isize));
                unsafe { SendMessageW(window, WM_SETICON, Some(place), Some(icon)) };
            }
        }
    }

    /// The processor, the disk and memory go to other programs first.
    pub fn stay_in_the_background() {
        let _ = unsafe { SetPriorityClass(GetCurrentProcess(), PROCESS_MODE_BACKGROUND_BEGIN) };
    }

    /// Only https, with Windows' own TLS and certificates.
    pub fn open(address: &str) -> Result<Box<dyn Read>> {
        use ureq::tls::{RootCerts, TlsConfig, TlsProvider};

        // Builds for testing can get everything from somewhere else.
        #[cfg(debug_assertions)]
        let address = &match std::env::var("TYTON_TEST_SERVER") {
            Ok(server) => address.replace("https://api.github.com", &server).replace("https://github.com", &server),
            Err(_) => address.to_string(),
        };
        let agent: ureq::Agent = ureq::Agent::config_builder()
            .tls_config(
                TlsConfig::builder()
                    .provider(TlsProvider::NativeTls)
                    .root_certs(RootCerts::PlatformVerifier)
                    .build(),
            )
            .https_only(!cfg!(debug_assertions))
            .timeout_connect(Some(Duration::from_secs(30)))
            .timeout_global(Some(Duration::from_secs(60 * 60)))
            .build()
            .into();
        let answer = agent.get(address).call().map_err(Error::other)?;
        Ok(Box::new(answer.into_body().into_reader()))
    }
}

#[cfg(not(windows))]
mod here {
    use std::ffi::OsString;
    use std::io::{ErrorKind, Read, Result};
    use std::path::Path;
    use std::process::Command;
    use std::time::Duration;

    use crate::updates::Progress;
    use crate::versions::ENGINE;

    pub fn start_browser(version: &Path, given: &[OsString]) -> Result<()> {
        run(&version.join(ENGINE), given)
    }

    pub fn run(program: &Path, given: &[OsString]) -> Result<()> {
        Command::new(program).args(given).spawn().map(|_| ())
    }

    pub fn show(_: &Progress, finished: &dyn Fn() -> bool) -> bool {
        while !finished() {
            std::thread::sleep(Duration::from_millis(20));
        }
        true
    }

    pub fn wait_for_end(process: u32) {
        while Path::new(&format!("/proc/{process}")).exists() {
            std::thread::sleep(Duration::from_millis(20));
        }
    }

    pub fn say(text: &str) {
        eprintln!("{text}");
    }

    pub fn stay_in_the_background() {}

    /// Only for tests that say where to look instead of on the internet.
    pub fn open(address: &str) -> Result<Box<dyn Read>> {
        let server = std::env::var("TYTON_TEST_SERVER").map_err(|_| ErrorKind::Unsupported)?;
        let address = address.replace("https://api.github.com", &server).replace("https://github.com", &server);
        let answer = Command::new("curl").args(["--silent", "--fail", &address]).output()?;
        match answer.status.success() {
            true => Ok(Box::new(std::io::Cursor::new(answer.stdout))),
            false => Err(ErrorKind::NotFound.into()),
        }
    }
}
