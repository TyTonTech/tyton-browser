/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/** One browser window: puts the toolbar, the tabs and the engine's requests together. */

import { App } from "resource://tyton/modules/App.sys.mjs";
import { Bookmarks } from "resource://tyton/modules/Bookmarks.sys.mjs";
import { Dialogs } from "resource://tyton/modules/Dialogs.sys.mjs";
import { DownloadPanel } from "resource://tyton/modules/DownloadPanel.sys.mjs";
import { FindBars } from "resource://tyton/modules/FindBars.sys.mjs";
import { FirstRequest } from "resource://tyton/modules/FirstRequest.sys.mjs";
import { Fullscreen } from "resource://tyton/modules/Fullscreen.sys.mjs";
import { Menus } from "resource://tyton/modules/Menus.sys.mjs";
import { PageDialogs } from "resource://tyton/modules/PageDialogs.sys.mjs";
import { PageOpener } from "resource://tyton/modules/PageOpener.sys.mjs";
import { RequestBar } from "resource://tyton/modules/RequestBar.sys.mjs";
import { Session } from "resource://tyton/modules/Session.sys.mjs";
import { Shield } from "resource://tyton/modules/Shield.sys.mjs";
import { SpareProcess } from "resource://tyton/modules/SpareProcess.sys.mjs";
import { Tabs } from "resource://tyton/modules/Tabs.sys.mjs";
import { Toolbar } from "resource://tyton/modules/Toolbar.sys.mjs";
import { Updates } from "resource://tyton/modules/Updates.sys.mjs";
import { Vpn } from "resource://tyton/modules/Vpn.sys.mjs";
import { HOME_URL, checkLink, toAddress } from "resource://tyton/modules/Address.sys.mjs";

const lazy = {};
ChromeUtils.defineESModuleGetters(lazy, {
  PictureInPicture: "moz-src:///toolkit/components/pictureinpicture/PictureInPicture.sys.mjs",
  XPCOMUtils: "resource://gre/modules/XPCOMUtils.sys.mjs",
});

const SMALLEST_ZOOM = 0.3;
const LARGEST_ZOOM = 5;

export class BrowserWindow {
  /** When the user last came to this window. */
  lastUsed = Date.now();

  /** @param {Window} window */
  constructor(window) {
    this.window = window;
    this.document = window.document;
    this.shield = Shield;
    window.tyton = this;
  }

  start() {
    const { window } = this;
    this.tabs = new Tabs(window, {
      onTabs: () => this.#onTabs(),
      onActive: () => this.#onActive(),
      onPage: tab => this.#onPage(tab),
      onIcon: ({ icon }, urls) => urls.forEach(url => Bookmarks.setIcon(url, icon)),
      onShown: () => this.#onShown(),
      onNewPage: tab => this.#onNewPage(tab),
      onClosed: tab => this.requests.pageGone(tab, { closed: true }),
      onPopupsBlocked: tab => this.#offerPopups(tab),
      onDrop: (links, principal) => this.#openDropped(links, principal),
      onEmptied: () => window.close(),
    });
    this.toolbar = new Toolbar(this);
    this.menus = new Menus(this);
    this.dialogs = new Dialogs(this);
    this.requests = new RequestBar(this);
    this.downloads = new DownloadPanel(this);
    this.findBars = new FindBars(this.document);
    this.fullscreen = new Fullscreen(this);

    this.#connectEngine();
    this.#connectKeys();
    this.#connectDrops();
    for (const sign of ["mouseover", "focusin"]) {
      this.document.getElementById("toolbox").addEventListener(sign, () => SpareProcess.expect());
    }
    window.addEventListener("activate", () => (this.lastUsed = Date.now()));
    window.addEventListener("AppCommand", event => this.#onSideButton(event), true);
    window.addEventListener("sizemodechange", () => this.#onVisibility());
    window.addEventListener("occlusionstatechange", () => this.#onVisibility());
    const pages = this.document.getElementById("pages");
    pages.addEventListener("DoZoomEnlarge", event => this.#onWheelZoom(event, 1));
    pages.addEventListener("DoZoomReduce", event => this.#onWheelZoom(event, -1));
    window.addEventListener("load", () => this.#onWindowShown(), { once: true });
    window.addEventListener("unload", () => this.#stop(), { once: true });
    window.addEventListener("close", event => this.mayClose() || event.preventDefault());

    this.bookmarksChanged = () => {
      this.toolbar.showBookmarks(Bookmarks);
      this.toolbar.showStar(Bookmarks.has(this.tabs.active?.url));
    };
    Bookmarks.listeners.add(this.bookmarksChanged);
    Bookmarks.load();
    this.shieldChanged = () => this.toolbar.showShield(this.tabs.active);
    Shield.listeners.add(this.shieldChanged);
    this.vpnChanged = () => this.#onVpn();
    Vpn.listeners.add(this.vpnChanged);
    this.updateReady = () => this.toolbar.showUpdate(Updates.ready);
    Updates.listeners.add(this.updateReady);
    this.updateReady();

    this.#openFirstTabs();
    this.bookmarksChanged();
    if (/^https?:/.test(this.tabs.active.url)) {
      FirstRequest.letOut(this.document);
    }
  }

  #onWindowShown() {
    const { window } = this;
    App.windowShown(window);
    window.requestIdleCallback(
      () => {
        this.downloads.start().catch(console.error);
        // The words of the engine's own question before a page may paste.
        window.MozXULElement.insertFTLIfNeeded("toolkit/global/textActions.ftl");
      },
      { timeout: 3000 }
    );
  }

  #stop() {
    this.downloads.stop();
    Bookmarks.listeners.delete(this.bookmarksChanged);
    Shield.listeners.delete(this.shieldChanged);
    Vpn.listeners.delete(this.vpnChanged);
    this.tabs.list.forEach(tab => Vpn.release(tab));
    Updates.listeners.delete(this.updateReady);
    this.window.browserDOMWindow = null;
    Session.changed();
  }

  /** Gives the pages that want it the chance to ask. */
  mayClose() {
    const asking = this.tabs.list.filter(({ page }) => page?.isRemoteBrowser && page.hasBeforeUnload);
    return asking.every(({ page }) => page.permitUnload().permitUnload);
  }

  // ---- The engine's side ----

  #connectEngine() {
    const { window, document } = this;
    window.browserDOMWindow = new PageOpener(this);
    const appWindow = window.docShell.treeOwner
      .QueryInterface(Ci.nsIInterfaceRequestor)
      .getInterface(Ci.nsIAppWindow);
    this.openWindowInfo = appWindow.initialOpenWindowInfo;
    const tooltip = document.getElementById("engine-tooltip");
    this.status = {
      QueryInterface: ChromeUtils.generateQI(["nsIXULBrowserWindow"]),
      setOverLink: link => {
        this.toolbar.showStatus(link);
        if (link) {
          SpareProcess.expect(link, this.tabs.active.page?.currentURI);
        }
      },
      showTooltip: (x, y, text, direction) => {
        if (Services.focus.activeWindow === window) {
          tooltip.label = text;
          tooltip.style.direction = direction;
          tooltip.openPopupAtScreen(x, y, false, null);
        }
      },
      hideTooltip: () => tooltip.hidePopup(),
    };
    appWindow.XULBrowserWindow = this.status;

    // Names under which the engine's own code (find bar, prompts, picture-in-picture,
    // fullscreen) looks for parts of a browser window.
    window.FullScreen = this.fullscreen;
    window.PointerlockFsWarning = {
      showFullScreen: page => this.toolbar.showNotice(page, "fullscreen"),
      showPointerLock: page => this.toolbar.showNotice(page, "pointer"),
      close: () => this.toolbar.hideNotice(),
    };
    const { tabs } = this;
    ChromeUtils.defineESModuleGetters(window, {
      AppConstants: "resource://gre/modules/AppConstants.sys.mjs",
      XPCOMUtils: "resource://gre/modules/XPCOMUtils.sys.mjs",
    });
    window.gBrowser = {
      get selectedBrowser() {
        return tabs.active?.page ?? null;
      },
      get browsers() {
        return tabs.list.map(tab => tab.page).filter(Boolean);
      },
      get tabs() {
        return tabs.list;
      },
      get selectedTab() {
        return tabs.active;
      },
      set selectedTab(tab) {
        tabs.show(tab);
      },
      getTabForBrowser: page => tabs.forPage(page),
      getBrowserForTab: tab => tab.page,
      shouldActivateDocShell: page => tabs.isSeen(tabs.forPage(page) ?? tabs.active),
      tabContainer: new window.EventTarget(),
      getCachedFindBar: tab => tab.findbar,
      getFindBar: async tab => (tab?.page ? this.findBars.of(tab) : null),
      getTabDialogBox: page => PageDialogs.of(tabs.forPage(page)),
    };
    const open = (principal, url, where, { inBackground = false } = {}) =>
      this.openLink(url, { principal, where: where === "window" ? where : inBackground ? "tab" : "tabshifted" });
    const { scriptSecurityManager } = Services;
    window.openTrustedLinkIn = (...link) => open(scriptSecurityManager.getSystemPrincipal(), ...link);
    window.openWebLinkIn = (...link) => open(scriptSecurityManager.createNullPrincipal({}), ...link);
    lazy.XPCOMUtils.defineLazyScriptGetter(
      window,
      ["saveURL", "saveBrowser"],
      "chrome://global/content/contentAreaUtils.js"
    );
    lazy.XPCOMUtils.defineLazyScriptGetter(window, "PrintUtils", "chrome://global/content/printUtils.js");
  }

  /** Whether this is a small window that a page opened. */
  get isPopup() {
    return !!this.openWindowInfo;
  }

  /** Whether that page fills it from outside, such as with a small player. It stays on top. */
  get isSmall() {
    return this.window.browsingContext.isDocumentPiP;
  }

  // ---- What the first tabs show ----

  #openFirstTabs() {
    if (this.openWindowInfo) {
      // A page opened this window and loads it itself, or even fills it from outside.
      this.document.documentElement.classList.add("popup");
      this.document.documentElement.classList.toggle("small", this.isSmall);
      this.tabs.open({ openWindowInfo: this.openWindowInfo });
      return;
    }
    const { tabs = [], active = 0 } = this.window.arguments?.[0]?.wrappedJSObject ?? {};
    this.tabs.open(tabs[active] ?? { url: HOME_URL });
    for (const [index, tab] of tabs.entries()) {
      if (index !== active) {
        this.tabs.open({ ...tab, index, background: true });
      }
    }
  }

  /** Opens what another program asked for, and brings the window up. */
  openFromOutside(tabs) {
    for (const tab of tabs) {
      this.tabs.open(tab);
    }
    if (this.window.windowState === this.window.STATE_MINIMIZED) {
      this.window.restore();
    }
    this.window.focus();
  }

  // ---- Showing what changed ----

  #onTabs() {
    this.toolbar.showTabs(this.tabs);
    Session.changed();
  }

  #onActive() {
    Session.changed();
    this.fullscreen.exit();
    this.findBars.showFor(this.tabs.active);
    this.toolbar.hideNotice();
    this.toolbar.showPage(this.tabs.active, { newTab: true });
    this.#showTitle();
    this.toolbar.showStar(Bookmarks.has(this.tabs.active.url));
    PageDialogs.showFor(this.tabs.active);
    if (this.tabs.active.empty) {
      this.toolbar.focusAddress();
    } else {
      this.focusPage();
    }
    this.requests.showFor(this.tabs.active);
    this.dialogs.showFor(this.tabs.active);
  }

  #onNewPage(tab) {
    this.#restoreZoom(tab);
    this.requests.pageGone(tab);
    tab.dialogs?.pageGone();
  }

  #onVpn() {
    // There is no tab yet if the first one that comes back is a VPN tab.
    if (this.tabs.active) {
      this.toolbar.showVpn(this.tabs.active);
    }
    for (const tab of this.tabs.list) {
      if (tab.vpn && Vpn.state === "failed") {
        this.#offerWithoutVpn(tab).catch(console.error);
      } else {
        this.requests.withdraw(tab, "vpn");
      }
    }
  }

  async #offerWithoutVpn(tab) {
    const answer = await this.requests.ask(tab, {
      id: "vpn",
      text: "The VPN isn't connected, so nothing is loaded in this tab.",
      buttons: [["Try again", "again"], ["Turn the VPN off", "off"]],
      stays: true,
    });
    if (answer === "again") {
      this.tabs.reload(tab);
    } else if (answer === "off") {
      await this.tabs.setVpn(tab, false);
    }
  }

  async #offerPopups(tab) {
    const blocker = tab.page.popupAndRedirectBlocker;
    const count = blocker.getBlockedPopupCount();
    if (!count) {
      this.requests.withdraw(tab, "popup");
      return;
    }
    const open = await this.requests.ask(tab, {
      id: "popup",
      text: count === 1 ? "This page tried to open a pop-up window." : `This page tried to open ${count} pop-up windows.`,
      buttons: [["Open", true]],
    });
    if (open) {
      await blocker.unblockAllPopups();
    }
  }

  #onPage(tab) {
    Session.changed();
    this.toolbar.showTab(tab);
    if (tab === this.tabs.active) {
      if (tab.loading) {
        SpareProcess.expect(); // people who go somewhere often go on from there
      }
      this.toolbar.showPage(tab);
      this.toolbar.showStar(Bookmarks.has(tab.url));
      this.#showTitle();
    }
  }

  #showTitle() {
    const { page, title, url } = this.tabs.active;
    const name = this.isSmall ? page.contentPrincipal.hostPort : title || url;
    this.document.title = name ? `${name} - TyTon Browser` : "TyTon Browser";
  }

  #onVisibility() {
    const { window } = this;
    this.tabs.windowHidden = window.windowState === window.STATE_MINIMIZED || window.isFullyOccluded;
  }

  /** The side buttons of the mouse and the browser keys on some keyboards. */
  #onSideButton(event) {
    const run = {
      Back: "back",
      Forward: "forward",
      Reload: "reload",
      Stop: "stop",
      Home: "home",
      Search: "address",
      Bookmarks: "bookmarks-bar",
      New: "new-tab",
      Close: "close-tab",
      Find: "find",
      Print: "print",
    }[event.command];
    if (run) {
      event.stopPropagation();
      event.preventDefault();
      this.commands[run]();
    }
  }

  /** Gives the keyboard to the page. One that isn't drawn yet gets it when it shows. */
  focusPage() {
    const { page, dialogs } = this.tabs.active;
    if (dialogs?.any) {
      dialogs.focus();
    } else if (page?.classList.contains("showing")) {
      page.focus();
    } else {
      this.document.activeElement?.blur();
    }
  }

  #onShown() {
    const { activeElement, body } = this.document;
    if (activeElement === body) {
      this.focusPage(); // unless the user already went on to the address field, for example
    }
  }

  // ---- Commands ----

  navigate(text, { inNewTab = false } = {}) {
    const url = toAddress(text);
    if (!url) {
      return;
    }
    if (inNewTab) {
      this.tabs.open({ url });
    } else {
      this.tabs.load(this.tabs.active, url);
    }
    this.focusPage();
  }

  /**
   * Opens a link from a page.
   * @param {"tab" | "tabshifted" | "window"} where - "tab" stays in the background.
   * @param {nsIPrincipal} principal - Who wants to open it; a website can't open local files.
   */
  openLink(url, { where = "tab", principal, referrerInfo }) {
    checkLink(url, principal);
    const load = { triggeringPrincipal: principal, referrerInfo };
    if (where === "window") {
      App.openWindow({ tabs: [{ url, load, vpn: this.tabs.active.vpn }] });
    } else {
      this.tabs.open({ url, load, opener: this.tabs.active, background: where === "tab" });
    }
  }

  /** Links and files can be dropped on the tabs and beside the address, not only on a page. */
  #connectDrops() {
    const toolbox = this.document.getElementById("toolbox");
    const { droppedLinkHandler } = Services;
    toolbox.addEventListener("dragover", event => {
      if (event.target.localName !== "input" && droppedLinkHandler.canDropLink(event, true)) {
        event.preventDefault();
      }
    });
    toolbox.addEventListener("drop", event => {
      if (event.target.localName !== "input") {
        event.preventDefault();
        const links = droppedLinkHandler.dropLinks(event, true);
        this.#openDropped(links, droppedLinkHandler.getTriggeringPrincipal(event));
      }
    });
  }

  /** In new tabs, so that a page isn't lost when something misses its upload field. */
  #openDropped(links, principal) {
    for (const { url } of links) {
      this.openLink(url, { principal, where: "tabshifted" });
    }
  }

  toggleBookmark() {
    const { url, title, iconOfUrl } = this.tabs.active;
    if (url) {
      Bookmarks.toggle({ url, title, icon: iconOfUrl });
    }
  }

  zoom(step) {
    const { page } = this.tabs.active;
    if (!page) {
      return;
    }
    const current = page.browsingContext.fullZoom;
    const next = step ? Math.round((current + step * (current >= 2 ? 0.25 : 0.1)) * 100) / 100 : 1;
    const zoom = Math.min(LARGEST_ZOOM, Math.max(SMALLEST_ZOOM, next));
    page.browsingContext.fullZoom = zoom;
    App.zooms.set(hostOf(page), zoom);
  }

  /** The mouse wheel with Ctrl held, over the page and not over its print preview. */
  #onWheelZoom({ target }, step) {
    if (target === this.tabs.active.page) {
      this.zoom(step);
    }
  }

  #restoreZoom(tab) {
    const zoom = App.zooms.get(hostOf(tab.page));
    if (tab.page.browsingContext.fullZoom !== zoom) {
      tab.page.browsingContext.fullZoom = zoom;
    }
  }

  /** The find bar of the active tab, if it has one. */
  get findbar() {
    return this.tabs.active.findbar;
  }

  find(command = "onFindCommand") {
    const { active } = this.tabs;
    if (active.page) {
      this.findBars.of(active)[command]();
      this.findBars.showFor(active);
    }
  }

  closeFind() {
    this.findbar?.close(true);
  }

  #connectKeys() {
    const { window, tabs } = this;
    const commands = {
      "new-tab": () => tabs.open(),
      "new-window": () => App.openWindow(),
      "close-tab": () => tabs.close(tabs.active),
      "reopen-tab": () => tabs.reopen(),
      "next-tab": () => tabs.showNext(1),
      "previous-tab": () => tabs.showNext(-1),
      "last-tab": () => tabs.show(tabs.list.at(-1)),
      "address": () => this.toolbar.focusAddress(),
      "back": () => this.back(),
      "forward": () => this.forward(),
      "reload": () => tabs.reload(tabs.active),
      "reload-fresh": () => tabs.reload(tabs.active, { fresh: true }),
      "stop": () => tabs.active.page?.stop(),
      "home": () => this.home(),
      "bookmark": () => this.toggleBookmark(),
      "bookmarks-bar": () => Bookmarks.toggleBar(),
      "zoom-in": () => this.zoom(1),
      "zoom-out": () => this.zoom(-1),
      "zoom-reset": () => this.zoom(0),
      "find": () => this.find(),
      "find-next": () => this.find("onFindAgainCommand"),
      "fullscreen": () => {
        window.fullScreen = !window.fullScreen;
      },
      "view-source": () => {
        if (tabs.active.url) {
          tabs.open({ url: `view-source:${tabs.active.url}`, opener: tabs.active });
        }
      },
      "picture-in-picture": () => lazy.PictureInPicture.onCommand({ target: this.document.documentElement }),
      "save": () => this.save(),
      "print": () => this.print(),
      "downloads": () => this.downloads.open(),
    };
    for (let number = 1; number <= 8; number++) {
      commands[`tab-${number}`] = () => {
        if (tabs.list[number - 1]) {
          tabs.show(tabs.list[number - 1]);
        }
      };
    }
    this.document.getElementById("keys").addEventListener("command", event => {
      SpareProcess.expect();
      commands[event.target.dataset.run]?.();
    });
    this.commands = commands;
  }

  back() {
    this.tabs.active.page?.goBack();
  }

  forward() {
    this.tabs.active.page?.goForward();
  }

  home() {
    this.navigate(HOME_URL);
  }

  /** Saves the page as a file. */
  save() {
    const { page } = this.tabs.active;
    if (page) {
      this.window.saveBrowser(page);
    }
  }

  print() {
    const { page } = this.tabs.active;
    if (page) {
      this.window.PrintUtils.startPrintWindow(page.browsingContext);
    }
  }
}

function hostOf(page) {
  try {
    return page.currentURI.host || page.currentURI.spec;
  } catch (error) {
    return page.currentURI?.spec ?? "";
  }
}
