//! The browser window: a toolbar strip on top (tabs, address bar, bookmarks) and
//! the showing tab's web page below it.
//!
//! The toolbar and every tab are WebView2 views sharing one engine instance. The
//! toolbar is a small built-in HTML page (`toolbar.html`) that talks to this code
//! over IPC; the tabs' views are the websites. Fullscreen video, address updates (including
//! YouTube/Twitch style in-page navigation) and back/forward state come
//! straight from WebView2 events, never from the website itself.
//!
//! The built-in ad blocker (`adblock.rs`) hooks in here: every request the page
//! makes passes through `WebResourceRequested`, and each new page gets its
//! site's hide rules and scriptlets injected before its own scripts run.

use std::borrow::Cow;
use std::cell::{Cell, RefCell};
use std::collections::VecDeque;
use std::error::Error;
use std::path::PathBuf;
use std::rc::Rc;
use std::time::{Duration, Instant};

use base64::{prelude::BASE64_STANDARD, Engine as _};
use serde_json::json;
use tao::{
    dpi::{LogicalSize, PhysicalPosition, PhysicalSize},
    event::{Event, WindowEvent},
    event_loop::{ControlFlow, EventLoopBuilder, EventLoopProxy},
    platform::windows::{IconExtWindows, WindowBuilderExtWindows, WindowExtWindows},
    window::{Fullscreen, Icon, Window, WindowBuilder},
};
use webview2_com::{
    take_pwstr, AcceleratorKeyPressedEventHandler,
    AddScriptToExecuteOnDocumentCreatedCompletedHandler,
    ContainsFullScreenElementChangedEventHandler, ContextMenuRequestedEventHandler,
    CustomItemSelectedEventHandler, FaviconChangedEventHandler, FocusChangedEventHandler,
    GetFaviconCompletedHandler, HistoryChangedEventHandler,
    Microsoft::Web::WebView2::Win32::{
        ICoreWebView2, ICoreWebView2Environment, ICoreWebView2Environment9,
        ICoreWebView2NavigationStartingEventArgs, ICoreWebView2NavigationStartingEventArgs3,
        ICoreWebView2WebResourceRequestedEventArgs, ICoreWebView2_11, ICoreWebView2_15,
        ICoreWebView2_22, COREWEBVIEW2_CONTEXT_MENU_ITEM_KIND_COMMAND,
        COREWEBVIEW2_FAVICON_IMAGE_FORMAT_PNG, COREWEBVIEW2_KEY_EVENT_KIND,
        COREWEBVIEW2_KEY_EVENT_KIND_KEY_DOWN, COREWEBVIEW2_KEY_EVENT_KIND_SYSTEM_KEY_DOWN,
        COREWEBVIEW2_NAVIGATION_KIND, COREWEBVIEW2_NAVIGATION_KIND_BACK_OR_FORWARD,
        COREWEBVIEW2_NAVIGATION_KIND_NEW_DOCUMENT, COREWEBVIEW2_NAVIGATION_KIND_RELOAD,
        COREWEBVIEW2_PHYSICAL_KEY_STATUS, COREWEBVIEW2_WEB_RESOURCE_CONTEXT,
        COREWEBVIEW2_WEB_RESOURCE_CONTEXT_ALL,
        COREWEBVIEW2_WEB_RESOURCE_CONTEXT_CSP_VIOLATION_REPORT,
        COREWEBVIEW2_WEB_RESOURCE_CONTEXT_DOCUMENT, COREWEBVIEW2_WEB_RESOURCE_CONTEXT_EVENT_SOURCE,
        COREWEBVIEW2_WEB_RESOURCE_CONTEXT_FETCH, COREWEBVIEW2_WEB_RESOURCE_CONTEXT_FONT,
        COREWEBVIEW2_WEB_RESOURCE_CONTEXT_IMAGE, COREWEBVIEW2_WEB_RESOURCE_CONTEXT_MEDIA,
        COREWEBVIEW2_WEB_RESOURCE_CONTEXT_PING, COREWEBVIEW2_WEB_RESOURCE_CONTEXT_SCRIPT,
        COREWEBVIEW2_WEB_RESOURCE_CONTEXT_STYLESHEET, COREWEBVIEW2_WEB_RESOURCE_CONTEXT_WEBSOCKET,
        COREWEBVIEW2_WEB_RESOURCE_CONTEXT_XML_HTTP_REQUEST,
        COREWEBVIEW2_WEB_RESOURCE_REQUEST_SOURCE_KINDS_ALL,
    },
    NavigationStartingEventHandler, NewWindowRequestedEventHandler, SourceChangedEventHandler,
    WebMessageReceivedEventHandler, WebResourceRequestedEventHandler,
    WindowCloseRequestedEventHandler,
};
use windows::core::{w, Interface, BOOL, HSTRING, PCWSTR, PWSTR};
use windows::Win32::Foundation::{ERROR_INVALID_STATE, HWND, POINT};
use windows::Win32::System::Com::IStream;
use windows::Win32::System::Threading::CreateMutexW;
use windows::Win32::UI::Input::KeyboardAndMouse::{
    GetAsyncKeyState, GetKeyState, VIRTUAL_KEY, VK_CONTROL, VK_F4, VK_F6, VK_LBUTTON, VK_MBUTTON,
    VK_MENU, VK_NEXT, VK_PRIOR, VK_RBUTTON, VK_SHIFT, VK_TAB,
};
use windows::Win32::UI::Shell::SHCreateMemStream;
use windows::Win32::UI::WindowsAndMessaging::{
    AppendMenuW, CreatePopupMenu, DestroyMenu, DestroyWindow, GetCursorPos, GetSystemMetrics,
    GetWindow, IsChild, MessageBoxW, SetForegroundWindow, TrackPopupMenu, WindowFromPoint,
    GW_CHILD, MB_ICONERROR, MB_OK, MF_STRING, SM_CXICON, SM_CXSMICON, SYSTEM_METRICS_INDEX,
    TPM_NONOTIFY, TPM_RETURNCMD, TPM_RIGHTBUTTON,
};
use wry::{
    http::{header::CONTENT_TYPE, Request, Response},
    MemoryUsageLevel, NewWindowResponse, PageLoadEvent, Rect, WebContext, WebView, WebViewBuilder,
    WebViewBuilderExtWindows, WebViewExtWindows,
};

use crate::adblock::{self, js_string, Blocker, PageScripts, ScriptChange, Verdict};
use crate::address;
use crate::bookmarks::Bookmarks;
use crate::package;
use crate::tabs::{TabId, Tabs};
use crate::updates;

const APP_NAME: &str = "TyTon Browser";
/// While this exists, the installer and uninstaller (installer/tyton-browser.iss) ask to close
/// the browser first.
const RUNNING_MUTEX: PCWSTR = w!("TyTonBrowserIsRunning");
/// The icon's number inside the .exe, set in build.rs.
const APP_ICON: u16 = 1;
/// Folder under %LOCALAPPDATA% for cookies, logins, cache, settings and filter lists. It has the
/// browser's first name, "Personal Browser", so that renaming it didn't lose anyone's logins.
const DATA_FOLDER: &str = "PersonalBrowser";
/// Environment variable that points the browser at another data folder (for tests).
const DATA_OVERRIDE: &str = "TYTON_BROWSER_DATA";
/// Added to the command line when the browser has Explorer open it again, so that happens once.
const REOPENED: &str = "--reopened";
/// Followed by a number on the command line: which of the given pages to show, counted from 0.
const SHOW: &str = "--show=";
/// Windows allows command lines of up to 32,767 characters. This leaves room for the rest.
const LONGEST_PAGE_LIST: usize = 30_000;
const HOME_URL: &str = "https://www.google.com/";

/// Toolbar height in logical pixels, scaled for the display's DPI: the tab strip and the
/// address bar, plus the bookmarks bar while it shows. Matches the rows in toolbar.html.
const TOOLBAR_HEIGHT: f64 = 78.0;
const BOOKMARKS_HEIGHT: f64 = 32.0;

/// How many closed tabs Ctrl+Shift+T can bring back.
const CLOSED_TABS_KEPT: usize = 25;

/// Tells the browser that a link is being clicked with the middle button or Ctrl, which
/// means "open it in the background". WebView2 doesn't pass that on by itself.
const BACKGROUND_CLICK_SCRIPT: &str = r#"(() => {
  const webview = window.chrome && window.chrome.webview;
  if (window !== window.top || !webview) return;
  const post = webview.postMessage.bind(webview);
  addEventListener("mousedown", (event) => {
    if (event.isTrusted && (event.button === 1 || (event.button === 0 && event.ctrlKey && !event.shiftKey))) {
      post("background-click");
    }
  }, { capture: true, passive: true });
})();"#;
/// How long after such a click a new tab still counts as opened by it.
const BACKGROUND_CLICK_TIME: Duration = Duration::from_millis(1500);

/// The toolbar is served from an internal address that no website can use.
/// WebView2 sees `browser://localhost/` as `https://browser.localhost/`.
const TOOLBAR_PROTOCOL: &str = "browser";
const TOOLBAR_URL: &str = "browser://localhost/toolbar.html";
const TOOLBAR_HTML: &str = include_str!("toolbar.html");

/// No mini menu over selected text. wry's own default also turns off SmartScreen, Microsoft's
/// warnings about dangerous websites and downloads, which this leaves on.
const ENGINE_ARGUMENTS: &str = "--disable-features=msWebOOUI,msPdfOOUI";
/// How long to wait for an older version, which may use other settings, to finish closing.
const OLD_VERSION_TIME: Duration = Duration::from_secs(10);
/// WebView2's own variable for extra settings. WebView2 ignores it once a program passes
/// settings of its own, so the browser adds it itself (the test scripts use it to open
/// the DevTools port).
const EXTRA_ENGINE_ARGUMENTS: &str = "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS";

/// Things that happen in the web views or on other threads, delivered to the window's event loop.
enum UserEvent {
    /// A command from the toolbar, such as "back", "navigate:<typed text>" or "closetab:<id>".
    /// `Browser::handle_toolbar` has them all.
    Toolbar(String),
    /// Something changed in one tab's page.
    Page(TabId, PageEvent),
    /// Pages opened tabs; they wait in `PageFactory::opened`.
    TabsOpened,
    Shortcut(Shortcut),
    /// The ad blocker finished loading (or reloading) its lists.
    BlockerReady(Box<Blocker>),
    /// This newer version was put in the program's place.
    UpdateInstalled(String),
}

enum PageEvent {
    LoadingChanged(bool),
    TitleChanged(String),
    /// The site's icon as a `data:` URL, or empty.
    IconChanged(String),
    UrlChanged,
    HistoryChanged,
    FullscreenChanged,
    /// The blocked count or the blocker's state changed; refresh the shield button.
    ShieldChanged,
    /// "Open link in new tab" was chosen for this address.
    OpenInBackground(String),
    /// The page closed itself.
    Closed,
}

/// The browser's own keyboard shortcuts.
#[derive(Clone, Copy, Debug, PartialEq)]
enum Shortcut {
    FocusAddressBar,
    NewTab,
    CloseTab,
    ReopenTab,
    /// The tab to the right (true) or left.
    Neighbour(bool),
    /// Ctrl+1 to Ctrl+9.
    Numbered(usize),
    Bookmark,
    BookmarksBar,
}

/// The ad blocker, shared by all tabs. `None` until its lists are loaded.
type SharedBlocker = Rc<RefCell<Option<Blocker>>>;

/// One tab's ad blocker state, shared between the window and WebView2's event handlers.
#[derive(Default)]
struct Ads {
    blocker: SharedBlocker,
    /// The page being shown. Requests are judged relative to it (first or third party).
    page_url: String,
    /// The page currently being loaded. Its own document request is never blocked.
    navigating_to: String,
    /// Requests blocked on the current page.
    blocked: u32,
    /// A shield refresh is already waiting in the event queue.
    shield_update_queued: bool,
    /// Counts navigations, so a page held back is only let go if nothing replaced it.
    generation: u64,
    /// The sites' hide rules and scriptlets registered with WebView2.
    scripts: PageScripts,
    /// The next navigation is a page we held back and are now letting go.
    releasing: bool,
    /// The address of the page being held back, until it is let go. WebView2 still sends out
    /// the request of a navigation that was cancelled, so that request is answered here,
    /// or the website would get every page request twice.
    holding: Option<String>,
}

type SharedAds = Rc<RefCell<Ads>>;

/// Creates the window and runs the browser until the window is closed.
pub fn run() -> Result<(), Box<dyn Error>> {
    if reopened_from_explorer() {
        return Ok(());
    }

    // Windows removes it when the last browser quits.
    let _ = unsafe { CreateMutexW(None, false, RUNNING_MUTEX) };

    let event_loop = EventLoopBuilder::<UserEvent>::with_user_event().build();
    let proxy = event_loop.create_proxy();

    let window = WindowBuilder::new()
        .with_title(APP_NAME)
        .with_window_icon(app_icon(SM_CXSMICON))
        .with_taskbar_icon(app_icon(SM_CXICON))
        .with_inner_size(LogicalSize::new(1280.0, 800.0))
        .with_min_inner_size(LogicalSize::new(480.0, 320.0))
        .build(&event_loop)?;

    let data = data_folder()?;
    let profile = data.join("Profile");
    std::fs::create_dir_all(&profile)?;
    start_blocker(
        data.join("Filters"),
        data.join("adblock-allowlist.txt"),
        proxy.clone(),
    );

    let program = std::env::current_exe()?;
    let on_update = proxy.clone();
    updates::start(program.clone(), move |version| {
        let _ = on_update.send_event(UserEvent::UpdateInstalled(version));
    });

    let window = Rc::new(window);
    let blocker = SharedBlocker::default();
    let mut web_context = WebContext::new(Some(profile));
    let toolbar = start_engine(&window, &mut web_context, &proxy)?;
    let keyboard_in_toolbar = Rc::new(Cell::new(false));
    attach_keyboard(&toolbar, true, &keyboard_in_toolbar, &proxy)?;
    let factory = Rc::new(PageFactory {
        window: window.clone(),
        environment: toolbar.environment(),
        blocker: blocker.clone(),
        keyboard_in_toolbar: keyboard_in_toolbar.clone(),
        proxy,
        last_id: Cell::new(0),
        opened: RefCell::default(),
    });
    let (id, first) = factory.create()?;
    // Only start loading now, so the ad blocker sees the very first page as well.
    let (urls, show) = start_pages(std::env::args().skip(1));
    first.page.load_url(&urls[0])?;

    let mut browser = Browser {
        window,
        toolbar,
        factory,
        blocker,
        tabs: Tabs::new(id, first),
        closed: Vec::new(),
        bookmarks: Bookmarks::load(data.join("bookmarks.json")),
        keyboard_in_toolbar,
        fullscreen: false,
        quit: false,
        program,
        update: None,
    };
    for (index, url) in urls.iter().enumerate().skip(1) {
        if let Some((id, tab)) = browser.create_tab(Some(url)) {
            browser.tabs.push(id, tab);
            if index == show {
                browser.tabs.activate(id);
            }
        }
    }
    browser.show_active_tab(None);
    browser.focus_page();

    event_loop.run(move |event, _, control_flow| {
        *control_flow = ControlFlow::Wait;
        // Keep the engine's data settings alive for as long as the window runs.
        let _ = &web_context;

        match event {
            Event::WindowEvent {
                event: WindowEvent::CloseRequested,
                ..
            } => *control_flow = ControlFlow::Exit,
            Event::WindowEvent {
                event: WindowEvent::Resized(_) | WindowEvent::ScaleFactorChanged { .. },
                ..
            } => browser.layout(),
            Event::WindowEvent {
                event: WindowEvent::Focused(true),
                ..
            } => {
                browser.restore_keyboard();
                // Another browser window may have changed the bookmarks meanwhile.
                if browser.bookmarks.refresh() {
                    browser.bookmarks_changed();
                }
            }
            Event::UserEvent(event) => browser.handle(event),
            _ => {}
        }
        if browser.quit {
            *control_flow = ControlFlow::Exit;
        }
    })
}

/// The browser's icon at one of Windows' standard icon sizes, which follow the display scaling.
/// A missing icon is no reason not to start, so that gives Windows' default icon instead.
fn app_icon(size: SYSTEM_METRICS_INDEX) -> Option<Icon> {
    let pixels = unsafe { GetSystemMetrics(size) } as u32;
    Icon::from_resource(APP_ICON, Some(PhysicalSize::new(pixels, pixels))).ok()
}

/// Shows a message box when the browser cannot start (for example, no WebView2 runtime).
pub fn show_startup_error(message: &str) {
    let text = HSTRING::from(format!(
        "{APP_NAME} could not start.\n\n{message}\n\n\
         If this mentions WebView2, install the Microsoft Edge WebView2 Runtime and try again."
    ));
    let title = HSTRING::from(APP_NAME);
    unsafe {
        MessageBoxW(None, &text, &title, MB_ICONERROR | MB_OK);
    }
}

/// One open page and what the toolbar shows about it.
struct Tab {
    page: WebView,
    ads: SharedAds,
    title: String,
    icon: String,
    loading: bool,
    /// Nothing was loaded in it yet.
    empty: bool,
}

impl Tab {
    fn url(&self) -> String {
        self.page.url().unwrap_or_default()
    }
}

struct Browser {
    window: Rc<Window>,
    toolbar: WebView,
    factory: Rc<PageFactory>,
    blocker: SharedBlocker,
    tabs: Tabs<Tab>,
    /// Address and position of recently closed tabs, newest last.
    closed: Vec<(String, usize)>,
    bookmarks: Bookmarks,
    /// Which view had the keyboard last: the toolbar, or the showing page.
    keyboard_in_toolbar: Rc<Cell<bool>>,
    fullscreen: bool,
    /// The last tab was closed, or the new version takes over.
    quit: bool,
    /// Where this program is. After an update, the new version is there.
    program: PathBuf,
    /// The version an update installed, which runs once the browser is opened again.
    update: Option<String>,
}

impl Browser {
    fn handle(&mut self, event: UserEvent) {
        match event {
            UserEvent::Toolbar(message) => self.handle_toolbar(&message),
            UserEvent::Page(id, event) => self.handle_page(id, event),
            UserEvent::TabsOpened => self.add_opened_tabs(),
            UserEvent::Shortcut(shortcut) => self.handle_shortcut(shortcut),
            UserEvent::BlockerReady(blocker) => {
                *self.blocker.borrow_mut() = Some(*blocker);
                self.sync_shield();
            }
            UserEvent::UpdateInstalled(version) => {
                self.update = Some(version);
                self.sync_update();
            }
        }
    }

    /// Events can still arrive from a tab that was just closed; those are ignored.
    fn handle_page(&mut self, id: TabId, event: PageEvent) {
        let showing = id == self.tabs.active_id();
        let Some(tab) = self.tabs.get_mut(id) else {
            return;
        };
        match event {
            PageEvent::LoadingChanged(loading) => {
                tab.loading = loading;
                self.sync_tabs();
                if showing {
                    self.sync_loading();
                }
            }
            PageEvent::TitleChanged(title) => {
                tab.title = title.trim().to_string();
                self.sync_tabs();
                if showing {
                    self.sync_title();
                }
            }
            PageEvent::IconChanged(icon) => {
                tab.icon = icon;
                let url = tab.url();
                self.sync_icon(id);
                let icon = self
                    .tabs
                    .get(id)
                    .map(|tab| tab.icon.clone())
                    .unwrap_or_default();
                // Not worth a message if this can't be saved: it is tried again next visit.
                if matches!(self.bookmarks.update_icon(&url, &icon), Ok(true)) {
                    self.bookmarks_changed();
                }
            }
            PageEvent::UrlChanged if showing => {
                self.sync_url();
                self.sync_star();
                self.sync_shield();
            }
            PageEvent::HistoryChanged if showing => self.sync_history(),
            PageEvent::FullscreenChanged if showing => self.update_fullscreen(),
            PageEvent::ShieldChanged => {
                tab.ads.borrow_mut().shield_update_queued = false;
                if showing {
                    self.sync_shield();
                }
            }
            PageEvent::OpenInBackground(url) => self.open_in_background(&url, id),
            PageEvent::Closed => self.close_tab(id),
            PageEvent::UrlChanged | PageEvent::HistoryChanged | PageEvent::FullscreenChanged => {}
        }
    }

    fn handle_shortcut(&mut self, shortcut: Shortcut) {
        match shortcut {
            Shortcut::FocusAddressBar => self.focus_address_bar(),
            Shortcut::NewTab => self.new_tab(),
            Shortcut::CloseTab => self.close_tab(self.tabs.active_id()),
            Shortcut::ReopenTab => self.reopen_tab(),
            Shortcut::Neighbour(forward) => self.switch_to(self.tabs.neighbour(forward)),
            Shortcut::Numbered(number) => {
                if let Some(id) = self.tabs.numbered(number) {
                    self.switch_to(id);
                }
            }
            Shortcut::Bookmark => self.toggle_bookmark(),
            Shortcut::BookmarksBar => {
                let saved = self.bookmarks.toggle_bar();
                self.bookmarks_edited(saved);
            }
        }
    }

    fn handle_toolbar(&mut self, message: &str) {
        let (command, argument) = message.split_once(':').unwrap_or((message, ""));
        // Commands about a tab or bookmark start with its number, some with more after it.
        let (number, rest) = argument.split_once(':').unwrap_or((argument, ""));
        let number = number.parse::<u32>();
        let page = &self.tabs.active().page;
        match (command, number) {
            // The toolbar page finished loading: give it the current state.
            ("ready", _) => {
                self.sync_tabs();
                for (id, _) in self.tabs.iter() {
                    self.sync_icon(id);
                }
                self.sync_bookmarks();
                self.sync_page();
                self.sync_update();
            }
            ("navigate", _) => {
                if let Some(url) = address::to_url(argument) {
                    self.load(&url);
                }
            }
            ("back", _) => {
                let _ = page.go_back();
            }
            ("forward", _) => {
                let _ = page.go_forward();
            }
            ("reload", _) => {
                let _ = page.reload();
            }
            ("stop", _) => unsafe {
                let _ = page.webview().Stop();
            },
            ("home", _) => self.load(HOME_URL),
            // Turn the ad blocker off for this site, or back on, then reload to apply it.
            ("shield", _) => {
                let page_url = self.tabs.active().ads.borrow().page_url.clone();
                let toggled = self
                    .blocker
                    .borrow_mut()
                    .as_mut()
                    .map(|blocker| blocker.toggle_site(&page_url));
                if toggled.is_some() {
                    let _ = page.reload();
                }
                self.sync_shield();
            }

            ("update", _) => {
                self.restart();
                return;
            }

            ("newtab", _) => self.new_tab(),
            ("tab", Ok(id)) => self.switch_to(id),
            ("closetab", Ok(id)) => self.close_tab(id),
            ("movetab", Ok(id)) => {
                if let Ok(index) = rest.parse() {
                    self.tabs.move_to(id, index);
                    self.sync_tabs();
                }
            }

            ("star", _) => self.toggle_bookmark(),
            ("bookmark", Ok(index)) => self.open_bookmark(index as usize, false),
            ("bookmarktab", Ok(index)) => self.open_bookmark(index as usize, true),
            ("bookmarkmenu", Ok(index)) => self.show_bookmark_menu(index as usize),
            ("allbookmarks", _) => self.show_all_bookmarks(),
            ("renamebookmark", Ok(index)) => {
                let saved = self.bookmarks.rename(index as usize, rest);
                self.bookmarks_edited(saved);
            }
            ("movebookmark", Ok(index)) => {
                if let Ok(to) = rest.parse() {
                    let saved = self.bookmarks.move_to(index as usize, to);
                    self.bookmarks_edited(saved);
                }
            }
            // The user finished typing in the toolbar.
            ("done", _) => {}
            _ => {}
        }
        // Clicking in the toolbar took the keyboard from the page: give it back, except
        // where the user goes on typing in the toolbar.
        if !matches!(
            command,
            "ready" | "newtab" | "bookmarkmenu" | "renamebookmark"
        ) {
            self.focus_page();
        }
    }

    // --- Tabs ---

    /// The + button and Ctrl+T: an empty tab, ready to type an address. It loads no page, so
    /// it opens at once and no memory goes to a page the user is about to leave.
    fn new_tab(&mut self) {
        let Some((id, mut tab)) = self.create_tab(None) else {
            return;
        };
        tab.empty = true;
        // An empty page is white; this makes it dark when Windows is.
        let _ = tab
            .page
            .evaluate_script("document.documentElement.style.colorScheme = 'light dark'");
        let previous = self.tabs.active_id();
        self.tabs.push(id, tab);
        self.tabs.activate(id);
        self.show_active_tab(Some(previous));
        self.focus_page();
    }

    fn create_tab(&self, url: Option<&str>) -> Option<(TabId, Tab)> {
        match self.factory.create() {
            Ok((id, tab)) => {
                if let Some(url) = url {
                    let _ = tab.page.load_url(url);
                }
                Some((id, tab))
            }
            Err(error) => {
                self.show_problem(&format!("Could not open a new tab.\n\n{error}"));
                None
            }
        }
    }

    /// Opens an address in a tab beside the one it came from, without switching to it.
    fn open_in_background(&mut self, url: &str, opener: TabId) {
        if let Some((id, tab)) = self.create_tab(Some(url)) {
            self.add_background_tab(opener, id, tab);
        }
    }

    fn add_background_tab(&mut self, opener: TabId, id: TabId, tab: Tab) {
        let _ = tab.page.set_memory_usage_level(MemoryUsageLevel::Low);
        self.tabs.insert_from(opener, id, tab);
        self.sync_tabs();
    }

    /// Puts the tabs that pages opened into the tab strip.
    fn add_opened_tabs(&mut self) {
        let opened = std::mem::take(&mut *self.factory.opened.borrow_mut());
        for OpenedTab {
            id,
            tab,
            opener,
            background,
        } in opened
        {
            let previous = self.tabs.active_id();
            // A tab that isn't showing doesn't take over the window.
            if background || opener != previous {
                self.add_background_tab(opener, id, tab);
            } else {
                self.tabs.insert_from(opener, id, tab);
                self.tabs.activate(id);
                self.show_active_tab(Some(previous));
                self.focus_page();
            }
        }
    }

    fn switch_to(&mut self, id: TabId) {
        let previous = self.tabs.active_id();
        if id != previous && self.tabs.activate(id) {
            self.show_active_tab(Some(previous));
            self.focus_page();
        }
    }

    /// Closing the last tab closes the browser.
    fn close_tab(&mut self, id: TabId) {
        if self.tabs.len() == 1 {
            self.quit |= id == self.tabs.active_id();
            return;
        }
        let was_showing = id == self.tabs.active_id();
        let Some((index, tab)) = self.tabs.remove(id) else {
            return;
        };
        let url = tab.url();
        if !url.is_empty() && url != "about:blank" {
            if self.closed.len() == CLOSED_TABS_KEPT {
                self.closed.remove(0);
            }
            self.closed.push((url, index));
        }
        if was_showing {
            self.show_active_tab(None);
            self.focus_page();
        } else {
            self.sync_tabs();
        }
        // The page is only taken down here, after the next one is in its place.
        drop(tab);
    }

    fn reopen_tab(&mut self) {
        let Some((url, index)) = self.closed.pop() else {
            return;
        };
        if let Some((id, tab)) = self.create_tab(Some(&url)) {
            let previous = self.tabs.active_id();
            self.tabs.insert(index, id, tab);
            self.tabs.activate(id);
            self.show_active_tab(Some(previous));
            self.focus_page();
        }
    }

    /// Shows the active tab's page instead of the previous one, and lets the previous
    /// one give back what memory it can while it keeps running in the background.
    fn show_active_tab(&mut self, previous: Option<TabId>) {
        let page = &self.tabs.active().page;
        let _ = page.set_memory_usage_level(MemoryUsageLevel::Normal);
        self.fullscreen = contains_fullscreen(page);
        self.apply_fullscreen();
        let _ = self.tabs.active().page.set_visible(true);
        if let Some(tab) = previous.and_then(|id| self.tabs.get(id)) {
            let _ = tab.page.set_visible(false);
            let _ = tab.page.set_memory_usage_level(MemoryUsageLevel::Low);
        }
        self.sync_tabs();
        self.sync_page();
    }

    // --- Bookmarks ---

    /// The star button and Ctrl+D: bookmarks the page, or removes its bookmark.
    fn toggle_bookmark(&mut self) {
        let tab = self.tabs.active();
        let url = tab.url();
        if url.is_empty() || url == "about:blank" {
            return;
        }
        let saved = self.bookmarks.toggle(&tab.title, &url, &tab.icon);
        self.bookmarks_edited(saved);
    }

    fn open_bookmark(&mut self, index: usize, in_new_tab: bool) {
        let Some(bookmark) = self.bookmarks.items().get(index) else {
            return;
        };
        let url = bookmark.url.clone();
        if in_new_tab {
            self.open_in_background(&url, self.tabs.active_id());
        } else {
            self.load(&url);
        }
    }

    /// Right-click on a bookmark.
    fn show_bookmark_menu(&mut self, index: usize) {
        if index >= self.bookmarks.items().len() {
            return;
        }
        match self.popup_menu(&["Open in new tab", "Rename", "Delete"]) {
            Some(0) => self.open_bookmark(index, true),
            Some(1) => {
                self.focus_toolbar();
                self.call_toolbar(&format!("browser.renameBookmark({index})"));
                return;
            }
            Some(2) => {
                let saved = self.bookmarks.remove(index);
                self.bookmarks_edited(saved);
            }
            _ => {}
        }
        self.focus_page();
    }

    /// The button at the end of a bookmarks bar that is too full to show everything.
    fn show_all_bookmarks(&mut self) {
        let titles: Vec<String> = self
            .bookmarks
            .items()
            .iter()
            .map(|item| shorten(&item.title, 60))
            .collect();
        let titles: Vec<&str> = titles.iter().map(String::as_str).collect();
        if let Some(index) = self.popup_menu(&titles) {
            self.open_bookmark(index, false);
        }
    }

    /// Shows a Windows menu at the mouse and returns the position of the chosen item.
    /// (A menu inside the toolbar page would be cut off at the toolbar's edge.)
    fn popup_menu(&self, items: &[&str]) -> Option<usize> {
        let window = HWND(self.window.hwnd() as _);
        let mut mouse = POINT::default();
        let chosen = unsafe {
            let menu = CreatePopupMenu().ok()?;
            for (index, item) in items.iter().enumerate() {
                // "&" would underline the next letter instead of showing.
                let text = HSTRING::from(item.replace('&', "&&"));
                let _ = AppendMenuW(menu, MF_STRING, index + 1, &text);
            }
            let _ = GetCursorPos(&mut mouse);
            // Without this the menu would stay open when clicking elsewhere.
            let _ = SetForegroundWindow(window);
            let flags = TPM_RETURNCMD | TPM_NONOTIFY | TPM_RIGHTBUTTON;
            let chosen = TrackPopupMenu(menu, flags, mouse.x, mouse.y, None, window, None);
            let _ = DestroyMenu(menu);
            chosen.0
        };
        usize::try_from(chosen).ok()?.checked_sub(1)
    }

    /// After a change the user made: shows it, and says so if it couldn't be saved.
    fn bookmarks_edited(&mut self, saved: std::io::Result<()>) {
        self.bookmarks_changed();
        if let Err(error) = saved {
            self.show_problem(&format!("Your bookmarks could not be saved.\n\n{error}"));
        }
    }

    fn bookmarks_changed(&self) {
        self.layout();
        self.sync_bookmarks();
        self.sync_star();
    }

    // --- Updates ---

    /// The update button: opens the new version with the same pages, and quits this one.
    fn restart(&mut self) {
        let active = self.tabs.active_id();
        let pages: Vec<_> = self
            .tabs
            .iter()
            .map(|(id, tab)| (tab.url(), id == active))
            .collect();
        match std::process::Command::new(&self.program)
            .args(restart_arguments(&pages))
            .spawn()
        {
            Ok(_) => self.quit = true,
            Err(error) => self.show_problem(&format!(
                "The new version could not be started. Close the browser and open it again.\n\n{error}"
            )),
        }
    }

    // --- Window ---

    fn show_problem(&self, message: &str) {
        let window = HWND(self.window.hwnd() as _);
        let (text, title) = (HSTRING::from(message), HSTRING::from(APP_NAME));
        unsafe {
            MessageBoxW(Some(window), &text, &title, MB_ICONERROR | MB_OK);
        }
    }

    /// Loads an address in the showing tab.
    fn load(&mut self, url: &str) {
        if let Some(tab) = self.tabs.get_mut(self.tabs.active_id()) {
            tab.empty = false;
            let _ = tab.page.load_url(url);
        }
        self.focus_page();
    }

    /// Gives the keyboard to the showing page, or to the address bar if the tab is empty.
    fn focus_page(&self) {
        let tab = self.tabs.active();
        if tab.empty {
            self.focus_address_bar();
        } else {
            self.keyboard_in_toolbar.set(false);
            let _ = tab.page.focus();
        }
    }

    fn focus_toolbar(&self) {
        self.keyboard_in_toolbar.set(true);
        let _ = self.toolbar.focus();
    }

    /// Windows gives the keyboard to the window itself when it comes to the front, where
    /// it is of no use: hand it on to the view that had it last.
    fn restore_keyboard(&self) {
        if self.is_being_clicked() {
            // The view being clicked takes the keyboard by itself.
        } else if self.keyboard_in_toolbar.get() {
            self.focus_toolbar();
        } else {
            self.focus_page();
        }
    }

    /// Whether the mouse is pressing on the toolbar or the page right now.
    fn is_being_clicked(&self) -> bool {
        let pressed = |button: VIRTUAL_KEY| unsafe { GetAsyncKeyState(i32::from(button.0)) } < 0;
        let window = HWND(self.window.hwnd() as _);
        let mut mouse = POINT::default();
        (pressed(VK_LBUTTON) || pressed(VK_RBUTTON) || pressed(VK_MBUTTON))
            && unsafe {
                GetCursorPos(&mut mouse).is_ok()
                    && IsChild(window, WindowFromPoint(mouse)).as_bool()
            }
    }

    /// Places the toolbar and the showing page inside the window. In fullscreen the page
    /// fills it. The other tabs get their place when they are shown.
    fn layout(&self) {
        let size = self.window.inner_size();
        let toolbar_height = if self.fullscreen {
            0
        } else {
            let height = if self.bookmarks.bar_visible() {
                TOOLBAR_HEIGHT + BOOKMARKS_HEIGHT
            } else {
                TOOLBAR_HEIGHT
            };
            ((height * self.window.scale_factor()).round() as u32).min(size.height)
        };
        let _ = self.toolbar.set_visible(!self.fullscreen);
        let _ = self
            .toolbar
            .set_bounds(rect(0, 0, size.width, toolbar_height));
        let _ = self.tabs.active().page.set_bounds(rect(
            0,
            toolbar_height,
            size.width,
            size.height - toolbar_height,
        ));
    }

    /// Follows the page in and out of fullscreen (e.g. the fullscreen button on a video).
    fn update_fullscreen(&mut self) {
        let fullscreen = contains_fullscreen(&self.tabs.active().page);
        if fullscreen != self.fullscreen {
            self.fullscreen = fullscreen;
            self.apply_fullscreen();
        }
    }

    fn apply_fullscreen(&self) {
        if self.fullscreen != self.window.fullscreen().is_some() {
            self.window
                .set_fullscreen(self.fullscreen.then_some(Fullscreen::Borderless(None)));
        }
        self.layout();
    }

    fn focus_address_bar(&self) {
        if self.fullscreen {
            return;
        }
        self.focus_toolbar();
        self.call_toolbar("browser.focusAddress()");
    }

    // --- Telling the toolbar what to show ---

    fn sync_update(&self) {
        if let Some(version) = &self.update {
            self.call_toolbar(&format!("browser.setUpdate({})", js_string(version)));
        }
    }

    /// Everything about the showing tab.
    fn sync_page(&self) {
        self.sync_title();
        self.sync_url();
        self.sync_star();
        self.sync_history();
        self.sync_loading();
        self.sync_shield();
    }

    fn sync_tabs(&self) {
        let tabs: Vec<_> = self
            .tabs
            .iter()
            .map(|(id, tab)| json!({ "id": id, "title": tab.title, "loading": tab.loading }))
            .collect();
        let active = self.tabs.active_id();
        self.call_toolbar(&format!("browser.setTabs({}, {active})", json!(tabs)));
    }

    /// Icons go separately from the rest of the tab, because they are much bigger.
    fn sync_icon(&self, id: TabId) {
        if let Some(tab) = self.tabs.get(id) {
            self.call_toolbar(&format!(
                "browser.setTabIcon({id}, {})",
                js_string(&tab.icon)
            ));
        }
    }

    fn sync_bookmarks(&self) {
        let items: Vec<_> = self
            .bookmarks
            .items()
            .iter()
            .map(|item| json!({ "title": item.title, "url": item.url, "icon": item.icon }))
            .collect();
        let visible = self.bookmarks.bar_visible();
        self.call_toolbar(&format!(
            "browser.setBookmarks({}, {visible})",
            json!(items)
        ));
    }

    fn sync_star(&self) {
        let marked = self.bookmarks.contains(&self.tabs.active().url());
        self.call_toolbar(&format!("browser.setStar({marked})"));
    }

    fn sync_title(&self) {
        let title = &self.tabs.active().title;
        if title.is_empty() {
            self.window.set_title(APP_NAME);
        } else {
            self.window.set_title(&format!("{title} - {APP_NAME}"));
        }
    }

    fn sync_url(&self) {
        let id = self.tabs.active_id();
        let url = js_string(&self.tabs.active().url());
        self.call_toolbar(&format!("browser.setUrl({id}, {url})"));
    }

    fn sync_history(&self) {
        let page = &self.tabs.active().page;
        let back = page.can_go_back().unwrap_or(false);
        let forward = page.can_go_forward().unwrap_or(false);
        self.call_toolbar(&format!("browser.setNav({back}, {forward})"));
    }

    fn sync_loading(&self) {
        let loading = self.tabs.active().loading;
        self.call_toolbar(&format!("browser.setLoading({loading})"));
    }

    /// Shows whether the ad blocker is on for this site and how much it blocked.
    fn sync_shield(&self) {
        let (state, blocked) = {
            let ads = self.tabs.active().ads.borrow();
            let state = match self.blocker.borrow().as_ref() {
                None => "loading",
                Some(blocker) if blocker.is_on_for(&ads.page_url) => "on",
                Some(_) => "off",
            };
            (state, ads.blocked)
        };
        self.call_toolbar(&format!(
            "browser.setShield({}, {blocked})",
            js_string(state)
        ));
    }

    fn call_toolbar(&self, script: &str) {
        let _ = self
            .toolbar
            .evaluate_script(&format!("window.browser && {script}"));
    }
}

/// Loads the ad blocker on a background thread: first whatever lists are already
/// saved (quick, from the compiled cache), then again after fetching any that are
/// missing or out of date.
fn start_blocker(folder: PathBuf, allowlist: PathBuf, proxy: EventLoopProxy<UserEvent>) {
    let _ = std::thread::Builder::new()
        .name("ad blocker".into())
        .spawn(move || {
            if let Some(blocker) = Blocker::load(&folder, allowlist.clone()) {
                let _ = proxy.send_event(UserEvent::BlockerReady(Box::new(blocker)));
            }
            if adblock::download_stale(&folder) {
                if let Some(blocker) = Blocker::load(&folder, allowlist) {
                    let _ = proxy.send_event(UserEvent::BlockerReady(Box::new(blocker)));
                }
            }
        });
}

/// Makes the toolbar, which starts the engine. WebView2 refuses to while an older version of
/// the browser, with other engine settings, still has the profile open. After an update that
/// version is just closing, so this tries again for a while.
fn start_engine(
    window: &Window,
    context: &mut WebContext,
    proxy: &EventLoopProxy<UserEvent>,
) -> Result<WebView, Box<dyn Error>> {
    let deadline = Instant::now() + OLD_VERSION_TIME;
    loop {
        match build_toolbar(window, context, proxy.clone()) {
            Err(error) if is_other_version_open(&error) => {
                remove_child_windows(window);
                if Instant::now() > deadline {
                    return Err("An older version of the browser is still open. \
                         Close its windows and try again."
                        .into());
                }
                std::thread::sleep(Duration::from_millis(200));
            }
            result => return Ok(result?),
        }
    }
}

/// wry leaves the empty window of a view it couldn't make, which would cover the pages.
fn remove_child_windows(window: &Window) {
    let window = HWND(window.hwnd() as _);
    while let Ok(child) = unsafe { GetWindow(window, GW_CHILD) } {
        if unsafe { DestroyWindow(child) }.is_err() {
            return;
        }
    }
}

fn is_other_version_open(error: &wry::Error) -> bool {
    use webview2_com::Error::WindowsError;
    matches!(error, wry::Error::WebView2Error(WindowsError(error))
        if error.code() == ERROR_INVALID_STATE.to_hresult())
}

fn build_toolbar(
    window: &Window,
    context: &mut WebContext,
    proxy: EventLoopProxy<UserEvent>,
) -> wry::Result<WebView> {
    WebViewBuilder::new_with_web_context(context)
        // The toolbar starts the engine that the page view then shares, so its settings apply to both.
        .with_additional_browser_args(engine_arguments())
        .with_custom_protocol(TOOLBAR_PROTOCOL.into(), |_id, _request| {
            Response::builder()
                .header(CONTENT_TYPE, "text/html; charset=utf-8")
                .body(Cow::Borrowed(TOOLBAR_HTML.as_bytes()))
                .expect("static response is valid")
        })
        .with_https_scheme(true)
        .with_url(TOOLBAR_URL)
        .with_ipc_handler(move |request: Request<String>| {
            if is_toolbar_url(&request.uri().to_string()) {
                let _ = proxy.send_event(UserEvent::Toolbar(request.into_body()));
            }
        })
        // The toolbar never leaves its own page, even if a link is dropped on it.
        .with_navigation_handler(|url| is_toolbar_url(&url))
        .with_new_window_req_handler(|_, _| NewWindowResponse::Deny)
        .with_hotkeys_zoom(false)
        .with_devtools(cfg!(debug_assertions))
        .with_focused(false)
        .with_bounds(Rect::default())
        .build_as_child(window)
}

/// A tab that a page opened, waiting to be put into the tab strip.
struct OpenedTab {
    id: TabId,
    tab: Tab,
    opener: TabId,
    /// Opened with the middle button or Ctrl: don't switch to it.
    background: bool,
}

/// Makes the web views for new tabs.
struct PageFactory {
    window: Rc<Window>,
    /// The toolbar's engine instance. Every tab shares it instead of starting another.
    environment: ICoreWebView2Environment,
    blocker: SharedBlocker,
    keyboard_in_toolbar: Rc<Cell<bool>>,
    proxy: EventLoopProxy<UserEvent>,
    last_id: Cell<TabId>,
    opened: RefCell<Vec<OpenedTab>>,
}

impl PageFactory {
    /// Makes an empty, hidden tab with everything attached, so the first page it loads
    /// already goes through the ad blocker.
    fn create(self: &Rc<Self>) -> Result<(TabId, Tab), Box<dyn Error>> {
        let id = self.last_id.get() + 1;
        self.last_id.set(id);

        let requests = Rc::new(NewWindowRequests::default());
        let page = self.build_page(id, requests.clone())?;
        let ads = SharedAds::default();
        ads.borrow_mut().blocker = self.blocker.clone();
        attach_page_events(&page, id, &self.proxy, requests)?;
        // Without it, WebView2's own menu still works, so that's no reason to give up the tab.
        let _ = attach_link_menu(&page, id, &self.proxy);
        attach_keyboard(&page, false, &self.keyboard_in_toolbar, &self.proxy)?;
        attach_ad_blocker(&page, id, &ads, &self.proxy)?;
        let tab = Tab {
            page,
            ads,
            title: String::new(),
            icon: String::new(),
            loading: false,
            empty: false,
        };
        Ok((id, tab))
    }

    fn build_page(
        self: &Rc<Self>,
        id: TabId,
        requests: Rc<NewWindowRequests>,
    ) -> wry::Result<WebView> {
        let factory = self.clone();
        let on_load = self.proxy.clone();
        let on_title = self.proxy.clone();
        // Pages loading in the background need a size too, to lay themselves out.
        let size = self.window.inner_size();

        WebViewBuilder::new()
            .with_environment(self.environment.clone())
            .with_visible(false)
            .with_focused(false)
            .with_hotkeys_zoom(true)
            .with_devtools(true)
            .with_back_forward_navigation_gestures(true)
            .with_new_window_req_handler(move |_url, features| {
                factory.open_window(id, features.size.is_some(), &requests)
            })
            .with_on_page_load_handler(move |event, _url| {
                let loading = matches!(event, PageLoadEvent::Started);
                let _ = on_load.send_event(UserEvent::Page(id, PageEvent::LoadingChanged(loading)));
            })
            .with_document_title_changed_handler(move |title| {
                let _ = on_title.send_event(UserEvent::Page(id, PageEvent::TitleChanged(title)));
            })
            .with_bounds(rect(0, 0, size.width, size.height))
            .build_as_child(&*self.window)
    }

    /// A page wants to open a new window.
    fn open_window(
        self: &Rc<Self>,
        opener: TabId,
        has_size: bool,
        requests: &NewWindowRequests,
    ) -> NewWindowResponse {
        let request = requests.waiting.borrow_mut().pop_front();
        let Some(request) = request.filter(|request| request.by_user) else {
            // The page did this on its own, without a click: an unwanted pop-up.
            return NewWindowResponse::Deny;
        };
        // Pop-ups that ask for a size (sign-in windows, pop-out chat or player) get
        // their own window. Everything else becomes a tab.
        if has_size {
            return NewWindowResponse::Allow;
        }
        let Ok((id, tab)) = self.create() else {
            return NewWindowResponse::Deny;
        };
        let webview = tab.page.webview();
        self.opened.borrow_mut().push(OpenedTab {
            id,
            tab,
            opener,
            background: request.background,
        });
        let _ = self.proxy.send_event(UserEvent::TabsOpened);
        // WebView2 loads the address into the new tab, still connected to this page.
        NewWindowResponse::Create { webview }
    }
}

/// What WebView2 says about a page's requests for new windows, noted as they come in,
/// because wry answers them a moment later and doesn't pass these details along.
#[derive(Default)]
struct NewWindowRequests {
    /// When a link was last clicked with the middle button or Ctrl.
    background_click: Cell<Option<Instant>>,
    waiting: RefCell<VecDeque<NewWindowRequest>>,
}

struct NewWindowRequest {
    by_user: bool,
    background: bool,
}

/// Listens to WebView2 events that wry doesn't expose.
fn attach_page_events(
    page: &WebView,
    id: TabId,
    proxy: &EventLoopProxy<UserEvent>,
    requests: Rc<NewWindowRequests>,
) -> windows::core::Result<()> {
    let core = page.webview();
    // We never unregister these handlers, so one token slot is enough.
    let mut token = 0i64;

    unsafe {
        // Fires on every address change, including in-page navigation on YouTube and Twitch.
        let p = proxy.clone();
        core.add_SourceChanged(
            &SourceChangedEventHandler::create(Box::new(move |_, _| {
                let _ = p.send_event(UserEvent::Page(id, PageEvent::UrlChanged));
                Ok(())
            })),
            &mut token,
        )?;

        let p = proxy.clone();
        core.add_HistoryChanged(
            &HistoryChangedEventHandler::create(Box::new(move |_, _| {
                let _ = p.send_event(UserEvent::Page(id, PageEvent::HistoryChanged));
                Ok(())
            })),
            &mut token,
        )?;

        let p = proxy.clone();
        core.add_ContainsFullScreenElementChanged(
            &ContainsFullScreenElementChangedEventHandler::create(Box::new(move |_, _| {
                let _ = p.send_event(UserEvent::Page(id, PageEvent::FullscreenChanged));
                Ok(())
            })),
            &mut token,
        )?;

        // window.close() in the page.
        let p = proxy.clone();
        core.add_WindowCloseRequested(
            &WindowCloseRequestedEventHandler::create(Box::new(move |_, _| {
                let _ = p.send_event(UserEvent::Page(id, PageEvent::Closed));
                Ok(())
            })),
            &mut token,
        )?;

        // Older WebView2 versions can't tell the site's icon; tabs then show a plain one.
        if let Ok(core15) = core.cast::<ICoreWebView2_15>() {
            let p = proxy.clone();
            core15.add_FaviconChanged(
                &FaviconChangedEventHandler::create(Box::new(move |sender, _| {
                    let Some(webview) = sender else {
                        return Ok(());
                    };
                    let p = p.clone();
                    webview.cast::<ICoreWebView2_15>()?.GetFavicon(
                        COREWEBVIEW2_FAVICON_IMAGE_FORMAT_PNG,
                        &GetFaviconCompletedHandler::create(Box::new(move |result, image| {
                            let png = image.filter(|_| result.is_ok()).map(|s| read_stream(&s));
                            let icon = match png {
                                Some(png) if !png.is_empty() => {
                                    format!("data:image/png;base64,{}", BASE64_STANDARD.encode(png))
                                }
                                _ => String::new(),
                            };
                            let _ = p.send_event(UserEvent::Page(id, PageEvent::IconChanged(icon)));
                            Ok(())
                        })),
                    )
                })),
                &mut token,
            )?;
        }

        core.AddScriptToExecuteOnDocumentCreated(
            &HSTRING::from(BACKGROUND_CLICK_SCRIPT),
            &AddScriptToExecuteOnDocumentCreatedCompletedHandler::create(Box::new(|_, _| Ok(()))),
        )?;
        // Any page can send this message; all it does is keep its next new tab in the background.
        let clicks = requests.clone();
        core.add_WebMessageReceived(
            &WebMessageReceivedEventHandler::create(Box::new(move |_, args| {
                let mut message = PWSTR::null();
                if let Some(args) = args {
                    // Fails for messages that aren't text, which aren't ours.
                    if args.TryGetWebMessageAsString(&mut message).is_ok()
                        && take_pwstr(message) == "background-click"
                    {
                        clicks.background_click.set(Some(Instant::now()));
                    }
                }
                Ok(())
            })),
            &mut token,
        )?;
        core.add_NewWindowRequested(
            &NewWindowRequestedEventHandler::create(Box::new(move |_, args| {
                let mut by_user = BOOL::default();
                if let Some(args) = args {
                    let _ = args.IsUserInitiated(&mut by_user);
                }
                let click = requests.background_click.take();
                requests.waiting.borrow_mut().push_back(NewWindowRequest {
                    by_user: by_user.as_bool(),
                    background: click.is_some_and(|at| at.elapsed() < BACKGROUND_CLICK_TIME),
                });
                Ok(())
            })),
            &mut token,
        )?;
    }

    Ok(())
}

fn read_stream(stream: &IStream) -> Vec<u8> {
    let mut data = Vec::new();
    let mut buffer = [0u8; 4096];
    loop {
        let mut read = 0u32;
        let result = unsafe {
            stream.Read(
                buffer.as_mut_ptr().cast(),
                buffer.len() as u32,
                Some(&mut read),
            )
        };
        if result.is_err() || read == 0 {
            return data;
        }
        data.extend_from_slice(&buffer[..read as usize]);
    }
}

/// Puts "Open link in new tab" into the page's right-click menu, in place of WebView2's own
/// "Open link in new window".
fn attach_link_menu(
    page: &WebView,
    id: TabId,
    proxy: &EventLoopProxy<UserEvent>,
) -> windows::core::Result<()> {
    // Older WebView2 versions can't change the menu. Their item opens a tab too, but
    // switches to it (see `PageFactory::open_window`).
    let (Ok(core), Ok(environment)) = (
        page.webview().cast::<ICoreWebView2_11>(),
        page.environment().cast::<ICoreWebView2Environment9>(),
    ) else {
        return Ok(());
    };
    // The link that the menu was last opened on.
    let link = Rc::new(RefCell::new(String::new()));
    let mut token = 0i64;

    unsafe {
        let item = environment.CreateContextMenuItem(
            w!("Open link in new tab"),
            None,
            COREWEBVIEW2_CONTEXT_MENU_ITEM_KIND_COMMAND,
        )?;
        let chosen = link.clone();
        let p = proxy.clone();
        item.add_CustomItemSelected(
            &CustomItemSelectedEventHandler::create(Box::new(move |_, _| {
                let url = chosen.borrow().clone();
                let _ = p.send_event(UserEvent::Page(id, PageEvent::OpenInBackground(url)));
                Ok(())
            })),
            &mut token,
        )?;

        core.add_ContextMenuRequested(
            &ContextMenuRequestedEventHandler::create(Box::new(move |_, args| {
                let Some(args) = args else {
                    return Ok(());
                };
                let target = args.ContextMenuTarget()?;
                let mut has_link = BOOL::default();
                target.HasLinkUri(&mut has_link)?;
                if !has_link.as_bool() {
                    return Ok(());
                }
                let mut url = PWSTR::null();
                target.LinkUri(&mut url)?;
                let url = take_pwstr(url);
                // Other kinds of links, such as blob: and mailto:, only work when the page
                // itself opens them, which is what WebView2's own item does.
                if !url.starts_with("https://") && !url.starts_with("http://") {
                    return Ok(());
                }
                *link.borrow_mut() = url;

                let items = args.MenuItems()?;
                let mut count = 0u32;
                items.Count(&mut count)?;
                for index in 0..count {
                    let mut name = PWSTR::null();
                    items.GetValueAtIndex(index)?.Name(&mut name)?;
                    if take_pwstr(name) == "openLinkInNewWindow" {
                        items.RemoveValueAtIndex(index)?;
                        items.InsertValueAtIndex(index, &item)?;
                        break;
                    }
                }
                Ok(())
            })),
            &mut token,
        )
    }
}

/// Makes the browser's keyboard shortcuts work while this view (a page or the toolbar)
/// has the keyboard, and keeps track of which of them has it.
fn attach_keyboard(
    view: &WebView,
    is_toolbar: bool,
    keyboard_in_toolbar: &Rc<Cell<bool>>,
    proxy: &EventLoopProxy<UserEvent>,
) -> windows::core::Result<()> {
    let controller = view.controller();
    let in_toolbar = keyboard_in_toolbar.clone();
    let p = proxy.clone();
    let mut token = 0i64;
    unsafe {
        controller.add_GotFocus(
            &FocusChangedEventHandler::create(Box::new(move |_, _| {
                in_toolbar.set(is_toolbar);
                Ok(())
            })),
            &mut token,
        )?;

        controller.add_AcceleratorKeyPressed(
            &AcceleratorKeyPressedEventHandler::create(Box::new(move |_, args| {
                let Some(args) = args else {
                    return Ok(());
                };
                let mut kind = COREWEBVIEW2_KEY_EVENT_KIND::default();
                args.KeyEventKind(&mut kind)?;
                if kind != COREWEBVIEW2_KEY_EVENT_KIND_KEY_DOWN
                    && kind != COREWEBVIEW2_KEY_EVENT_KIND_SYSTEM_KEY_DOWN
                {
                    return Ok(());
                }
                let mut key = 0u32;
                args.VirtualKey(&mut key)?;
                let held = |key: VIRTUAL_KEY| GetKeyState(i32::from(key.0)) < 0;
                let shortcut = shortcut_for(key, held(VK_CONTROL), held(VK_SHIFT), held(VK_MENU));
                if let Some(shortcut) = shortcut {
                    args.SetHandled(true)?;
                    let mut status = COREWEBVIEW2_PHYSICAL_KEY_STATUS::default();
                    args.PhysicalKeyStatus(&mut status)?;
                    // Holding the keys down only repeats going through the tabs.
                    if !status.WasKeyDown.as_bool() || matches!(shortcut, Shortcut::Neighbour(_)) {
                        let _ = p.send_event(UserEvent::Shortcut(shortcut));
                    }
                }
                Ok(())
            })),
            &mut token,
        )
    }
}

/// The shortcut for a key pressed while Ctrl, Shift or Alt are held or not.
fn shortcut_for(key: u32, ctrl: bool, shift: bool, alt: bool) -> Option<Shortcut> {
    let key = VIRTUAL_KEY(u16::try_from(key).ok()?);
    // Letter and digit keys have their character as key code.
    let letter = u8::try_from(key.0).map(char::from).unwrap_or_default();
    match (ctrl, shift, alt) {
        (false, _, false) if key == VK_F6 => Some(Shortcut::FocusAddressBar),
        (false, false, true) if letter == 'D' => Some(Shortcut::FocusAddressBar),
        (true, shift, false) if key == VK_TAB => Some(Shortcut::Neighbour(!shift)),
        (true, false, false) => match (key, letter) {
            (VK_NEXT, _) => Some(Shortcut::Neighbour(true)),
            (VK_PRIOR, _) => Some(Shortcut::Neighbour(false)),
            (VK_F4, _) => Some(Shortcut::CloseTab),
            (_, 'L') => Some(Shortcut::FocusAddressBar),
            (_, 'T') => Some(Shortcut::NewTab),
            (_, 'W') => Some(Shortcut::CloseTab),
            (_, 'D') => Some(Shortcut::Bookmark),
            (_, '1'..='9') => Some(Shortcut::Numbered(usize::from(key.0 - u16::from(b'0')))),
            _ => None,
        },
        (true, true, false) => match letter {
            'T' => Some(Shortcut::ReopenTab),
            'B' => Some(Shortcut::BookmarksBar),
            _ => None,
        },
        _ => None,
    }
}

/// Connects the ad blocker to the page: request filtering, per-page scripts and the counter.
fn attach_ad_blocker(
    page: &WebView,
    id: TabId,
    ads: &SharedAds,
    proxy: &EventLoopProxy<UserEvent>,
) -> windows::core::Result<()> {
    let core = page.webview();
    let environment = page.environment();
    let mut token = 0i64;

    unsafe {
        // A new page is starting to load: reset the counter and make sure its site's rules
        // will run on it. WebView2 only runs a script once it has finished registering it,
        // so when the site's script isn't registered yet, the page is held back, the script
        // is registered, and then the page is loaded again.
        let state = ads.clone();
        let p = proxy.clone();
        core.add_NavigationStarting(
            &NavigationStartingEventHandler::create(Box::new(move |sender, args| {
                let (Some(webview), Some(args)) = (sender, args) else {
                    return Ok(());
                };
                let mut uri = PWSTR::null();
                args.Uri(&mut uri)?;
                let uri = take_pwstr(uri);

                let (change, generation) = {
                    let mut ads = state.borrow_mut();
                    ads.page_url = uri.clone();
                    ads.navigating_to = uri.clone();
                    ads.blocked = 0;
                    ads.generation += 1;
                    ads.holding = None;
                    let change = if std::mem::take(&mut ads.releasing) {
                        // This is a page we held back and let go: its script is in place.
                        ScriptChange::None
                    } else {
                        let script = ads
                            .blocker
                            .borrow()
                            .as_ref()
                            .and_then(|blocker| blocker.page_script(&uri));
                        ads.scripts.plan(&uri, script)
                    };
                    (change, ads.generation)
                };
                queue_shield_update(&state, id, &p);

                let ScriptChange::Update { remove, add } = change else {
                    return Ok(());
                };
                for id in remove {
                    let _ = webview.RemoveScriptToExecuteOnDocumentCreated(&HSTRING::from(id));
                }
                let replay = replay_for(&args);
                if replay.is_some() {
                    args.SetCancel(true)?;
                    state.borrow_mut().holding = Some(uri.clone());
                }
                // With no script to add, a do-nothing one marks when the removals are done.
                let (site, script) = add.unwrap_or_default();
                let script_text = HSTRING::from(if script.is_empty() { ";" } else { &script });
                let held = state.clone();
                let state = state.clone();
                let registered_on = webview.clone();
                let registering = webview.AddScriptToExecuteOnDocumentCreated(
                    &script_text,
                    &AddScriptToExecuteOnDocumentCreatedCompletedHandler::create(Box::new(
                        move |result, id| {
                            let current = state.borrow().generation == generation;
                            if result.is_ok() {
                                if current && !site.is_empty() {
                                    state.borrow_mut().scripts.added(site, &script, id);
                                } else {
                                    // Only a marker, or the user already went elsewhere.
                                    let _ = registered_on
                                        .RemoveScriptToExecuteOnDocumentCreated(&HSTRING::from(id));
                                }
                            }
                            if let (true, Some(replay)) = (current, replay) {
                                {
                                    let mut ads = state.borrow_mut();
                                    ads.releasing = true;
                                    ads.holding = None;
                                }
                                if replay_navigation(&registered_on, replay, &uri).is_err() {
                                    state.borrow_mut().releasing = false;
                                }
                            }
                            Ok(())
                        },
                    )),
                );
                if registering.is_err() && replay.is_some() {
                    // The script can't be registered: let the page load as it is.
                    held.borrow_mut().holding = None;
                    args.SetCancel(false)?;
                }
                Ok(())
            })),
            &mut token,
        )?;

        // Keep the page address current through in-page navigation.
        let state = ads.clone();
        core.add_SourceChanged(
            &SourceChangedEventHandler::create(Box::new(move |sender, _| {
                if let Some(webview) = sender {
                    let mut uri = PWSTR::null();
                    webview.Source(&mut uri)?;
                    state.borrow_mut().page_url = take_pwstr(uri);
                }
                Ok(())
            })),
            &mut token,
        )?;

        // Route every request the page makes (including its service workers) through the blocker.
        match core.cast::<ICoreWebView2_22>() {
            Ok(core22) => core22.AddWebResourceRequestedFilterWithRequestSourceKinds(
                w!("*"),
                COREWEBVIEW2_WEB_RESOURCE_CONTEXT_ALL,
                COREWEBVIEW2_WEB_RESOURCE_REQUEST_SOURCE_KINDS_ALL,
            )?,
            Err(_) => {
                core.AddWebResourceRequestedFilter(w!("*"), COREWEBVIEW2_WEB_RESOURCE_CONTEXT_ALL)?
            }
        }

        let state = ads.clone();
        let p = proxy.clone();
        core.add_WebResourceRequested(
            &WebResourceRequestedEventHandler::create(Box::new(move |_, args| {
                let Some(args) = args else {
                    return Ok(());
                };
                if is_held_back(&state, &args)? {
                    let response = environment.CreateWebResourceResponse(
                        None,
                        204,
                        w!("No Content"),
                        w!(""),
                    )?;
                    return args.SetResponse(&response);
                }
                let response = match judge_request(&state, &args)? {
                    Verdict::Allow => return Ok(()),
                    Verdict::Block => {
                        environment.CreateWebResourceResponse(None, 403, w!("Blocked"), w!(""))?
                    }
                    Verdict::Replace { content_type, body } => {
                        let stream = SHCreateMemStream(Some(&body));
                        let headers = HSTRING::from(format!(
                            "Content-Type: {content_type}\r\nAccess-Control-Allow-Origin: *"
                        ));
                        environment.CreateWebResourceResponse(
                            stream.as_ref(),
                            200,
                            w!("OK"),
                            &headers,
                        )?
                    }
                };
                args.SetResponse(&response)?;
                state.borrow_mut().blocked += 1;
                queue_shield_update(&state, id, &p);
                Ok(())
            })),
            &mut token,
        )?;
    }

    Ok(())
}

/// How a page that was held back gets loaded again.
#[derive(Clone, Copy)]
enum Replay {
    /// It was a reload.
    Reload,
    /// The user, the browser or a server redirect asked for it.
    Navigate,
    /// The page's own script asked for it. It is asked again the same way, as a replacement,
    /// so redirect pages don't end up in the back history.
    FromPage,
}

/// Whether and how this navigation can be held back and replayed. Back/forward and sending
/// a form can't be replayed exactly, so those go ahead, and the site's script applies from
/// the next page on.
fn replay_for(args: &ICoreWebView2NavigationStartingEventArgs) -> Option<Replay> {
    let mut kind: COREWEBVIEW2_NAVIGATION_KIND = COREWEBVIEW2_NAVIGATION_KIND_NEW_DOCUMENT;
    let mut user = BOOL::from(true);
    let mut redirected = BOOL::default();
    let mut has_body = BOOL::default();
    unsafe {
        if let Ok(args3) = args.cast::<ICoreWebView2NavigationStartingEventArgs3>() {
            let _ = args3.NavigationKind(&mut kind);
        }
        let _ = args.IsUserInitiated(&mut user);
        let _ = args.IsRedirected(&mut redirected);
        if let Ok(headers) = args.RequestHeaders() {
            let _ = headers.Contains(w!("Content-Type"), &mut has_body);
        }
    }
    if kind == COREWEBVIEW2_NAVIGATION_KIND_BACK_OR_FORWARD || has_body.as_bool() {
        None
    } else if kind == COREWEBVIEW2_NAVIGATION_KIND_RELOAD {
        Some(Replay::Reload)
    } else if user.as_bool() || redirected.as_bool() {
        Some(Replay::Navigate)
    } else {
        Some(Replay::FromPage)
    }
}

fn replay_navigation(
    webview: &ICoreWebView2,
    replay: Replay,
    uri: &str,
) -> windows::core::Result<()> {
    unsafe {
        match replay {
            Replay::Reload => webview.Reload(),
            Replay::Navigate => webview.Navigate(&HSTRING::from(uri)),
            Replay::FromPage => webview.ExecuteScript(
                &HSTRING::from(format!("location.replace({})", js_string(uri))),
                None,
            ),
        }
    }
}

/// Whether this is the request of a page that is being held back (see `Ads::holding`).
fn is_held_back(
    ads: &SharedAds,
    args: &ICoreWebView2WebResourceRequestedEventArgs,
) -> windows::core::Result<bool> {
    let ads = ads.borrow();
    let Some(holding) = &ads.holding else {
        return Ok(false);
    };
    let mut context = COREWEBVIEW2_WEB_RESOURCE_CONTEXT::default();
    let mut uri = PWSTR::null();
    unsafe {
        args.ResourceContext(&mut context)?;
        args.Request()?.Uri(&mut uri)?;
    }
    Ok(context == COREWEBVIEW2_WEB_RESOURCE_CONTEXT_DOCUMENT
        && without_fragment(&take_pwstr(uri)) == without_fragment(holding))
}

/// Decides what happens to one request from the page.
fn judge_request(
    ads: &SharedAds,
    args: &ICoreWebView2WebResourceRequestedEventArgs,
) -> windows::core::Result<Verdict> {
    let ads = ads.borrow();
    let blocker = ads.blocker.borrow();
    let Some(blocker) = blocker.as_ref() else {
        return Ok(Verdict::Allow);
    };

    let mut context = COREWEBVIEW2_WEB_RESOURCE_CONTEXT::default();
    let mut uri = PWSTR::null();
    let mut method = PWSTR::null();
    let request = unsafe {
        args.ResourceContext(&mut context)?;
        let request = args.Request()?;
        request.Uri(&mut uri)?;
        request
    };
    let uri = take_pwstr(uri);
    let is_web = ["http://", "https://", "ws://", "wss://"]
        .iter()
        .any(|scheme| uri.starts_with(scheme));
    if !is_web {
        return Ok(Verdict::Allow);
    }
    // Never block the page itself, only what it loads.
    if context == COREWEBVIEW2_WEB_RESOURCE_CONTEXT_DOCUMENT
        && without_fragment(&uri) == without_fragment(&ads.navigating_to)
    {
        return Ok(Verdict::Allow);
    }

    unsafe { request.Method(&mut method)? };
    let method = take_pwstr(method);
    Ok(blocker.check(&uri, &ads.page_url, request_type(context), &method))
}

/// Asks the window to refresh the shield button, once per burst of changes.
fn queue_shield_update(ads: &SharedAds, id: TabId, proxy: &EventLoopProxy<UserEvent>) {
    let mut ads = ads.borrow_mut();
    if !ads.shield_update_queued {
        ads.shield_update_queued = true;
        let _ = proxy.send_event(UserEvent::Page(id, PageEvent::ShieldChanged));
    }
}

/// The filter lists' name for each kind of request WebView2 reports.
fn request_type(context: COREWEBVIEW2_WEB_RESOURCE_CONTEXT) -> &'static str {
    match context {
        COREWEBVIEW2_WEB_RESOURCE_CONTEXT_DOCUMENT => "sub_frame",
        COREWEBVIEW2_WEB_RESOURCE_CONTEXT_STYLESHEET => "stylesheet",
        COREWEBVIEW2_WEB_RESOURCE_CONTEXT_IMAGE => "image",
        COREWEBVIEW2_WEB_RESOURCE_CONTEXT_MEDIA => "media",
        COREWEBVIEW2_WEB_RESOURCE_CONTEXT_FONT => "font",
        COREWEBVIEW2_WEB_RESOURCE_CONTEXT_SCRIPT => "script",
        COREWEBVIEW2_WEB_RESOURCE_CONTEXT_XML_HTTP_REQUEST
        | COREWEBVIEW2_WEB_RESOURCE_CONTEXT_FETCH
        | COREWEBVIEW2_WEB_RESOURCE_CONTEXT_EVENT_SOURCE => "xmlhttprequest",
        COREWEBVIEW2_WEB_RESOURCE_CONTEXT_WEBSOCKET => "websocket",
        COREWEBVIEW2_WEB_RESOURCE_CONTEXT_PING => "ping",
        COREWEBVIEW2_WEB_RESOURCE_CONTEXT_CSP_VIOLATION_REPORT => "csp_report",
        _ => "other",
    }
}

fn without_fragment(url: &str) -> &str {
    url.split('#').next().unwrap_or(url)
}

fn contains_fullscreen(page: &WebView) -> bool {
    let mut contains = BOOL::default();
    unsafe {
        let _ = page.webview().ContainsFullScreenElement(&mut contains);
    }
    contains.as_bool()
}

/// Cuts long text for a menu.
fn shorten(text: &str, length: usize) -> String {
    match text.char_indices().nth(length) {
        Some((end, _)) => format!("{}...", text[..end].trim_end()),
        None => text.to_string(),
    }
}

fn is_toolbar_url(url: &str) -> bool {
    url.starts_with("https://browser.localhost/") || url.starts_with("browser://localhost/")
}

fn engine_arguments() -> String {
    let extra = std::env::var(EXTRA_ENGINE_ARGUMENTS).unwrap_or_default();
    let extra = extra.trim();
    if extra.is_empty() {
        ENGINE_ARGUMENTS.to_string()
    } else {
        format!("{ENGINE_ARGUMENTS} {extra}")
    }
}

/// The first pages, and which of them to show: the addresses or searches given on the command
/// line (the way Windows opens links in a default browser), otherwise the home page.
fn start_pages(arguments: impl Iterator<Item = String>) -> (Vec<String>, usize) {
    let mut show = 0;
    let mut urls = Vec::new();
    for argument in arguments {
        if let Some(index) = argument.strip_prefix(SHOW) {
            show = index.parse().unwrap_or(0);
        } else if argument != REOPENED {
            urls.extend(address::to_url(&argument));
        }
    }
    if urls.is_empty() {
        urls.push(HOME_URL.to_string());
    }
    (urls, show)
}

/// The command line that opens the same pages again. Each page is its address and whether it
/// is showing. Empty tabs, and pages that can't be opened by address, are left out.
fn restart_arguments(pages: &[(String, bool)]) -> Vec<String> {
    let mut show = 0;
    let mut length = 0;
    let mut urls = Vec::new();
    for (url, showing) in pages {
        let opens = url != "about:blank" && address::to_url(url).as_ref() == Some(url);
        // Addresses contain no spaces or quotes, so they take no more room than their length.
        if !opens || length + url.len() + 1 > LONGEST_PAGE_LIST {
            continue;
        }
        if *showing {
            show = urls.len();
        }
        length += url.len() + 1;
        urls.push(url.clone());
    }
    urls.insert(0, format!("{SHOW}{show}"));
    urls
}

/// Has Explorer open the browser instead if this window would get a separate set of logins and
/// bookmarks, because a packaged app started it (see `package.rs`). Returns whether it did.
fn reopened_from_explorer() -> bool {
    // Tests choose their own data folder, so there it doesn't matter.
    if data_override().is_some() || std::env::args().any(|argument| argument == REOPENED) {
        return false;
    }
    let Some(local) = std::env::var_os("LOCALAPPDATA") else {
        return false;
    };
    let Ok(program) = std::env::current_exe() else {
        return false;
    };
    let arguments = format!("{} {REOPENED}", package::arguments());
    package::is_redirected(local.as_ref())
        && package::start_from_explorer(&program, &arguments).is_ok()
}

/// The folder named by `TYTON_BROWSER_DATA`. The test scripts use it so they never touch
/// the real profile.
fn data_override() -> Option<PathBuf> {
    std::env::var_os(DATA_OVERRIDE)
        .filter(|folder| !folder.is_empty())
        .map(PathBuf::from)
}

/// Where the browser keeps its data: %LOCALAPPDATA%\PersonalBrowser, unless a test says otherwise.
fn data_folder() -> Result<PathBuf, Box<dyn Error>> {
    if let Some(folder) = data_override() {
        return Ok(folder);
    }
    let base = std::env::var_os("LOCALAPPDATA")
        .map(PathBuf::from)
        .or_else(|| {
            std::env::current_exe()
                .ok()
                .and_then(|exe| exe.parent().map(PathBuf::from))
        })
        .ok_or("could not find a folder to keep browser data in")?;
    Ok(base.join(DATA_FOLDER))
}

fn rect(x: u32, y: u32, width: u32, height: u32) -> Rect {
    Rect {
        position: PhysicalPosition::new(x, y).into(),
        size: PhysicalSize::new(width, height).into(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn shortcuts() {
        let ctrl = |key: char| shortcut_for(key.into(), true, false, false);
        assert_eq!(ctrl('T'), Some(Shortcut::NewTab));
        assert_eq!(ctrl('W'), Some(Shortcut::CloseTab));
        assert_eq!(ctrl('D'), Some(Shortcut::Bookmark));
        assert_eq!(ctrl('L'), Some(Shortcut::FocusAddressBar));
        assert_eq!(ctrl('1'), Some(Shortcut::Numbered(1)));
        assert_eq!(ctrl('9'), Some(Shortcut::Numbered(9)));

        let ctrl_shift = |key: char| shortcut_for(key.into(), true, true, false);
        assert_eq!(ctrl_shift('T'), Some(Shortcut::ReopenTab));
        assert_eq!(ctrl_shift('B'), Some(Shortcut::BookmarksBar));

        let special =
            |key: VIRTUAL_KEY, ctrl, shift| shortcut_for(key.0.into(), ctrl, shift, false);
        assert_eq!(
            special(VK_TAB, true, false),
            Some(Shortcut::Neighbour(true))
        );
        assert_eq!(
            special(VK_TAB, true, true),
            Some(Shortcut::Neighbour(false))
        );
        assert_eq!(special(VK_F4, true, false), Some(Shortcut::CloseTab));
        assert_eq!(
            special(VK_F6, false, false),
            Some(Shortcut::FocusAddressBar)
        );
        assert_eq!(
            shortcut_for('D'.into(), false, false, true),
            Some(Shortcut::FocusAddressBar)
        );
    }

    #[test]
    fn typing_and_page_shortcuts_are_left_alone() {
        for key in ['T', 'W', 'D', 'L', 'B', '0', '1', '9'] {
            assert_eq!(shortcut_for(key.into(), false, false, false), None);
            assert_eq!(shortcut_for(key.into(), false, true, false), None);
            // AltGr, which types characters on many keyboards, counts as Ctrl+Alt.
            assert_eq!(shortcut_for(key.into(), true, false, true), None);
        }
        for key in ['A', 'C', 'F', 'V', 'X', 'Z', '0'] {
            assert_eq!(shortcut_for(key.into(), true, false, false), None);
        }
        assert_eq!(shortcut_for(VK_TAB.0.into(), false, false, false), None);
        assert_eq!(shortcut_for(VK_F4.0.into(), false, false, true), None);
    }

    #[test]
    fn pages_come_back_after_an_update() {
        let start = |arguments: &[String]| start_pages(arguments.iter().cloned());
        let home = (vec![HOME_URL.to_string()], 0);
        assert_eq!(start(&[]), home);
        assert_eq!(start(&[REOPENED.to_string()]), home);
        assert_eq!(
            start(&["youtube.com".to_string()]).0,
            ["https://youtube.com"]
        );

        let page = |url: &str, showing| (url.to_string(), showing);
        let arguments = restart_arguments(&[
            page("https://a.example/?q=1&r=%20", false),
            page("about:blank", false),
            page("data:text/html,hello", false),
            page("https://b.example/", true),
        ]);
        let (urls, show) = start(&arguments);
        assert_eq!(urls, ["https://a.example/?q=1&r=%20", "https://b.example/"]);
        assert_eq!(show, 1);
        assert_eq!(
            start(&restart_arguments(&[page("about:blank", true)])),
            home
        );

        let long = format!("https://a.example/{}", "x".repeat(20_000));
        let arguments = restart_arguments(&[page(&long, false), page(&long, false)]);
        assert_eq!(arguments.len(), 2);
    }

    #[test]
    fn long_menu_titles_are_cut() {
        assert_eq!(shorten("short", 10), "short");
        assert_eq!(shorten("0123456789", 10), "0123456789");
        assert_eq!(shorten("ab cdef", 3), "ab...");
        assert_eq!(shorten("\u{e9}\u{e9}\u{e9}", 2), "\u{e9}\u{e9}...");
    }
}
