/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/**
 * The tabs of one window: which there are, in which order, which one shows, and the page
 * (a <browser> element, drawn by a process of its own) that belongs to each.
 *
 * A tab has a page only while it needs one. A new tab is empty and starts no process, and a
 * sleeping tab keeps its history but gives its memory back.
 */

import { Shield } from "resource://tyton/modules/Shield.sys.mjs";
import { Vpn } from "resource://tyton/modules/Vpn.sys.mjs";
import { VPN_CONTAINER } from "resource://tyton/modules/VpnContainer.sys.mjs";

const lazy = {};
ChromeUtils.defineESModuleGetters(lazy, {
  SessionHistory: "resource://gre/modules/sessionstore/SessionHistory.sys.mjs",
  Sleep: "resource://tyton/modules/Sleep.sys.mjs",
});

const CLOSED_TABS_KEPT = 25;
/** How long a switched-to page may take to draw before it is shown anyway. */
const LONGEST_SWITCH = 300;

const {
  STATE_START,
  STATE_STOP,
  STATE_IS_NETWORK,
  LOCATION_CHANGE_SAME_DOCUMENT,
  LOCATION_CHANGE_ERROR_PAGE,
} = Ci.nsIWebProgressListener;

export class Tab extends EventTarget {
  static #last = 0;

  id = ++Tab.#last;
  title = "";
  icon = "";
  loading = false;
  /** The address of the page, or of the one that is on its way. */
  url = "";
  /**
   * The address that was asked for, until its page has told its icon: { url, arrived }. The
   * page may be at another one by then, such as x.com for twitter.com.
   */
  asked = null;
  /** The tab whose link opened this one. */
  opener = null;
  /** The <browser> that shows the page. Null for empty and sleeping tabs. */
  page = null;
  /** Its find bar, once that was needed. See FindBars. */
  findbar = null;
  /** The engine's dialogs over it, once there were any. See PageDialogs. */
  dialogs = null;
  /** History of a tab without a page: { entries, index } from SessionHistory. */
  history = null;
  /** What else a sleeping tab's page gets back, see Sleep.stateOf. */
  state = null;
  crashed = false;
  /** Whether everything it loads goes through the VPN. */
  vpn = false;
  audible = false;
  muted = false;
  /** Which of its windows use the camera and the like now: inner window id -> { uses, stop }. */
  recording = new Map();
  /** What the engine's own parts say about the tab. "pictureinpicture": a video of it plays in a small window. */
  marks = new Set();
  lastShown = Date.now();

  get empty() {
    return !this.page && !this.history && !this.url;
  }

  get asleep() {
    return !this.page && !this.empty;
  }

  /** Whether the shield didn't open the tab's website because it is known as harmful. */
  get stopped() {
    return !!this.page?.documentURI?.spec.startsWith("about:blocked");
  }

  /** The icon, if it is the one of `url`. While that is on its way, the page before still shows. */
  get iconOfUrl() {
    return this.page && addressOf(this.page.currentURI) !== this.url ? "" : this.icon;
  }

  /** The page, by the name that the engine's own parts know. */
  get linkedBrowser() {
    return this.page;
  }

  // The engine's own parts expect an element with attributes.
  setAttribute(name) {
    this.marks.add(name);
  }

  removeAttribute(name) {
    this.marks.delete(name);
  }

  /** How many requests of its page the shield has blocked. */
  get blocked() {
    return Shield.blockedIn(this);
  }
}

export class Tabs {
  list = [];
  active = null;
  /** Closed tabs, newest last: { index, title, icon, url, history }. */
  closed = [];

  /**
   * @param {Window} window
   * @param {object} events - Called when something changes: onTabs() for the list, onActive()
   *   for which tab is active, onShown() once its page is drawn, onPage(tab) for a tab's
   *   title, address and so on, onIcon(tab, urls) when the icon of the page at these addresses
   *   is known, onNewPage(tab) when it went to another page,
   *   onPopupsBlocked(tab), onDrop(links, principal), onClosed(tab) and onEmptied().
   */
  constructor(window, events) {
    this.window = window;
    this.document = window.document;
    this.container = this.document.getElementById("pages");
    this.events = events;
  }

  // ---- Order ----

  /** Right of the tab it came from, after any others that tab already opened there. */
  #indexAfter(opener) {
    let index = this.list.indexOf(opener) + 1;
    if (!index) {
      return this.list.length;
    }
    while (this.list[index]?.opener === opener) {
      index++;
    }
    return index;
  }

  /**
   * The tab to show when `tab` closes: the next one opened from the same page, else the page
   * that opened it, else its right or left neighbour.
   */
  #successor(tab) {
    const index = this.list.indexOf(tab);
    const right = this.list[index + 1];
    if (tab.opener && right?.opener === tab.opener) {
      return right;
    }
    if (tab.opener && this.list.includes(tab.opener)) {
      return tab.opener;
    }
    return right ?? this.list[index - 1] ?? null;
  }

  move(tab, index) {
    this.list.splice(this.list.indexOf(tab), 1);
    this.list.splice(index, 0, tab);
    this.events.onTabs();
  }

  forPage(page) {
    return this.list.find(tab => tab.page === page) ?? null;
  }

  // ---- Opening and closing ----

  /**
   * @param {object} [options]
   * @param {string} [options.url] - What to load. Without it the tab stays empty.
   * @param {object} [options.load] - Extra parameters for the load (principal, referrer...).
   * @param {Tab} [options.opener] - The tab whose link opened this one.
   * @param {number} [options.index] - Its place, if not beside the opener or at the end.
   * @param {boolean} [options.background]
   * @param {object} [options.history] - Its back and forward pages, from `historyOf`.
   * @param {object} [options.state] - What else its page gets back, see Sleep.stateOf.
   * @param {boolean} [options.asleep] - Loads only once the tab shows, as it does with history.
   * @param {boolean} [options.vpn] - Whether it is a VPN tab. Otherwise it is one if its opener is.
   * @param {nsIOpenWindowInfo} [options.openWindowInfo] - Set when a page opened it.
   */
  open({ url = "", load, opener = null, index, background = false, history = null, state = null, asleep = false, title = "", icon = "", vpn, openWindowInfo, name } = {}) {
    // A page that another one opened belongs to the same container, or the engine wouldn't let them talk.
    vpn = openWindowInfo ? openWindowInfo.originAttributes.userContextId === VPN_CONTAINER : (vpn ?? opener?.vpn ?? false);
    const tab = Object.assign(new Tab(), { url, title, icon, opener, history, state, vpn, documentGlobal: this.window });
    if (vpn) {
      Vpn.use(tab);
    }
    this.list.splice(index ?? this.#indexAfter(opener), 0, tab);
    if (openWindowInfo) {
      this.#createPage(tab, { openWindowInfo, name, remoteType: opener?.page?.remoteType });
    }
    if (url && !history && !asleep) {
      this.load(tab, url, load);
    }
    if (background && this.active) {
      this.events.onTabs();
    } else {
      this.show(tab);
    }
    return tab;
  }

  /** Closes a tab. The page may ask the user to stay. */
  async close(tab, { ask = true } = {}) {
    if (tab.closing) {
      return;
    }
    if (ask && !(await this.#mayLeave(tab))) {
      return;
    }
    const index = this.list.indexOf(tab);
    if (index < 0) {
      return;
    }
    if (tab.url && !tab.url.startsWith("about:blank")) {
      this.closed.push({ index, title: tab.title, icon: tab.icon, url: tab.url, vpn: tab.vpn, history: this.historyOf(tab) });
      this.closed.splice(0, this.closed.length - CLOSED_TABS_KEPT);
    }
    const next = tab === this.active ? this.#successor(tab) : null;
    if (tab === this.active && !next) {
      this.events.onEmptied();
      return;
    }
    if (next) {
      this.show(next);
    }
    this.list.splice(this.list.indexOf(tab), 1);
    this.#removePage(tab);
    Vpn.release(tab);
    this.events.onClosed(tab);
    this.events.onTabs();
  }

  /** Asks the page, if it wants that, whether the user stays. */
  async #mayLeave(tab) {
    if (!tab.page?.isRemoteBrowser || !tab.page.hasBeforeUnload) {
      return true;
    }
    tab.closing = true;
    const { permitUnload } = await tab.page.asyncPermitUnload();
    tab.closing = false;
    return permitUnload;
  }

  reopen() {
    const { index, ...tab } = this.closed.pop() ?? {};
    return tab.url ? this.open({ ...tab, index: Math.min(index, this.list.length) }) : null;
  }

  // ---- Which tab shows ----

  show(tab) {
    const previous = this.active;
    if (tab === previous) {
      return;
    }
    this.active = tab;
    tab.lastShown = Date.now();
    if (previous) {
      previous.lastShown = tab.lastShown;
      lazy.Sleep.outOfSight(this, previous);
    }
    this.wake(tab);
    this.#swapPages();
    this.events.onTabs();
    this.events.onActive(previous);
  }

  showNext(step) {
    const index = this.list.indexOf(this.active) + step;
    this.show(this.list.at(index % this.list.length));
  }

  /** Shows the active tab's page and stops drawing the others. */
  #swapPages() {
    const { page } = this.active;
    for (const { page: other } of this.list) {
      if (other !== page) {
        other?.removeAttribute("primary");
      }
    }
    page?.setAttribute("primary", "true"); // how the engine finds a window's current page
    const finish = () => {
      if (this.active.page !== page) {
        return; // switched again meanwhile
      }
      for (const tab of this.list) {
        if (tab.page && tab.page !== page) {
          tab.page.classList.remove("showing");
          tab.page.docShellIsActive = this.isSeen(tab);
        }
      }
      if (page) {
        page.classList.add("showing");
        this.events.onShown();
      }
    };
    if (!page) {
      finish();
      return;
    }
    page.docShellIsActive = this.isSeen(this.active);
    if (page.hasLayers || this.hidden || !this.list.some(tab => tab.page?.classList.contains("showing"))) {
      finish();
      return;
    }
    // The old page stays until the new one has drawn itself, so nothing flashes.
    const timer = this.window.setTimeout(finish, LONGEST_SWITCH);
    page.addEventListener(
      "MozLayerTreeReady",
      () => {
        this.window.clearTimeout(timer);
        finish();
      },
      { once: true }
    );
  }

  /** Set while the window is minimized or completely covered: then nothing is drawn. */
  set windowHidden(hidden) {
    this.hidden = hidden;
    if (this.active?.page) {
      this.active.page.docShellIsActive = this.isSeen(this.active);
      lazy.Sleep.outOfSight(this, this.active);
    }
  }

  /** Whether the user sees anything of the tab's page. Only then it has to draw. */
  isSeen(tab) {
    return (tab === this.active && !this.hidden) || tab.marks.has("pictureinpicture");
  }

  // ---- Pages ----

  /** Loads an address in a tab. */
  load(tab, url, options = {}) {
    if (tab.vpn) {
      Vpn.connect(); // again, if it had failed
    }
    if (tab.crashed) {
      this.#removePage(tab);
    }
    tab.url = url;
    tab.asked = { url, arrived: false };
    tab.history = tab.state = null;
    if (!tab.page) {
      this.#createPage(tab, { url });
    }
    tab.loading = true;
    tab.page.fixupAndLoadURIString(url, {
      ...options,
      triggeringPrincipal:
        options.triggeringPrincipal ?? Services.scriptSecurityManager.getSystemPrincipal(),
    });
    this.events.onPage(tab);
  }

  reload(tab, { fresh = false } = {}) {
    if (tab.vpn) {
      Vpn.connect();
    }
    if (tab.crashed || !tab.page) {
      if (tab.url) {
        this.load(tab, tab.url);
      }
      return;
    }
    const { LOAD_FLAGS_NONE, LOAD_FLAGS_BYPASS_CACHE, LOAD_FLAGS_BYPASS_PROXY } = Ci.nsIWebNavigation;
    tab.page.reloadWithFlags(fresh ? LOAD_FLAGS_BYPASS_CACHE | (tab.vpn ? 0 : LOAD_FLAGS_BYPASS_PROXY) : LOAD_FLAGS_NONE);
  }

  /**
   * Switches the VPN on or off for a tab, and loads its page again. That one starts anew: it
   * can't go back to the pages before, and doesn't know the user from the other tabs.
   */
  async setVpn(tab, on) {
    if (tab.vpn === on || tab.closing || !(await this.#mayLeave(tab)) || !this.list.includes(tab)) {
      return;
    }
    const { url } = tab;
    this.#removePage(tab);
    Object.assign(tab, { vpn: on, history: null, state: null, crashed: false, icon: "", asked: null });
    tab.recording.clear();
    if (on) {
      Vpn.use(tab);
    } else {
      Vpn.release(tab);
    }
    if (url && (tab === this.active || on)) {
      this.load(tab, url);
    } else if (tab === this.active) {
      this.#swapPages();
    }
    this.events.onPage(tab);
  }

  #createPage(tab, { url, openWindowInfo, name, remoteType }) {
    const page = this.document.createXULElement("browser");
    // Belongs to the system's global, so holding on to it doesn't keep this window alive.
    page.permanentKey = new (Cu.getGlobalForObject(Services).Object)();
    remoteType ??= ChromeUtils.predictRemoteTypeForURI(url || "about:blank", {
      window: this.window,
      userContextId: tab.vpn ? VPN_CONTAINER : 0,
    });
    const attributes = {
      type: "content",
      messagemanagergroup: "browsers",
      manualactiveness: "true",
      maychangeremoteness: "true",
      nodefaultsrc: "true",
      tooltip: "page-tooltip",
      ...(!this.active && { primary: "true" }),
      ...(remoteType && { remote: "true", remoteType }),
      ...(openWindowInfo?.parent && { initialBrowsingContextGroupId: openWindowInfo.parent.group.id }),
      ...(name && { name }),
      ...(tab.vpn && { usercontextid: VPN_CONTAINER }),
    };
    for (const [attribute, value] of Object.entries(attributes)) {
      page.setAttribute(attribute, value);
    }
    if (openWindowInfo) {
      page.openWindowInfo = openWindowInfo;
    }
    Object.defineProperty(page, "autoCompletePopup", { get: () => this.#suggestions() });
    page.droppedLinkHandler = (event, links, principal) => this.events.onDrop(links, principal);
    tab.page = page;
    tab.crashed = false;
    page.addEventListener("WillChangeBrowserRemoteness", () => this.#stopWatching(tab));
    page.addEventListener("DidChangeBrowserRemoteness", () => {
      this.#watch(tab);
      if (tab.findbar) {
        tab.findbar.browser = page;
      }
    });
    page.addEventListener("pagetitlechanged", () => this.#update(tab, { title: page.contentTitle }));
    page.addEventListener("oop-browser-crashed", () => this.#onCrash(tab));
    page.addEventListener("DOMAudioPlaybackStarted", () => this.#update(tab, { audible: true }));
    page.addEventListener("DOMAudioPlaybackStopped", () => this.#update(tab, { audible: false }));
    page.addEventListener("DOMUpdateBlockedPopups", () => this.events.onPopupsBlocked(tab));
    page.addEventListener("framefocusrequested", event => this.#onBringUp(tab, event));
    page.addEventListener("DOMWindowClose", event => {
      event.preventDefault(); // the page closed itself
      this.close(tab, { ask: false });
    });
    this.container.append(page);
    this.#watch(tab);
    if (tab === this.active) {
      this.#swapPages();
    }
  }

  /** The list the engine shows below a form field. */
  #suggestions() {
    const { document } = this;
    if (!document.getElementById("autocomplete")) {
      const { content } = document.getElementById("autocomplete-template");
      document.getElementById("mainPopupSet").append(document.importNode(content, true));
    }
    return document.getElementById("autocomplete");
  }

  #removePage(tab) {
    if (tab.page) {
      this.#stopWatching(tab);
      tab.findbar?.remove();
      tab.findbar = null;
      this.#removeDialogs(tab);
      tab.page.remove();
      tab.page = null;
    }
    tab.loading = false;
    tab.audible = false;
  }

  #removeDialogs(tab) {
    tab.dialogs?.remove();
    tab.dialogs = null;
  }

  #watch(tab) {
    const { page } = tab;
    tab.listener = {
      QueryInterface: ChromeUtils.generateQI(["nsIWebProgressListener", "nsISupportsWeakReference"]),
      onStateChange: (progress, _request, flags, status) => {
        if (!progress.isTopLevel || !(flags & STATE_IS_NETWORK)) {
          return;
        }
        if (flags & STATE_START) {
          // From here on it is where the user went, and not where the address led.
          if (tab.asked?.arrived && page.browsingContext.currentWindowGlobal?.hasBeenUserGestureActivated) {
            tab.asked = null;
          }
          this.#update(tab, { loading: true });
        } else if (flags & STATE_STOP) {
          // A typed address that brought no page isn't the address of the one that still shows.
          const failed = !Components.isSuccessCode(status) && status !== Cr.NS_BINDING_CANCELLED_OLD_LOAD;
          if (!tab.asked?.arrived && status !== Cr.NS_BINDING_CANCELLED_OLD_LOAD) {
            tab.asked = null; // it brought no page, such as a download
          }
          const url = (failed && addressOf(page.currentURI)) || tab.url;
          this.#update(tab, { loading: false, url });
          lazy.Sleep.outOfSight(this, tab);
        }
      },
      onLocationChange: (progress, _request, location, flags) => {
        if (!progress.isTopLevel) {
          return;
        }
        const samePage = flags & LOCATION_CHANGE_SAME_DOCUMENT;
        this.#update(tab, {
          url: addressOf(location),
          ...(!samePage && { icon: "", title: page.contentTitle }),
          // An address the engine refuses outright shows an error without any loading.
          ...(flags & LOCATION_CHANGE_ERROR_PAGE && { loading: progress.isLoadingDocument }),
        });
        if (samePage) {
          this.#tellIcon(tab);
        } else {
          if (tab.asked) {
            tab.asked.arrived = true;
          }
          tab.recording.clear();
          this.events.onNewPage(tab);
        }
      },
      onSecurityChange: progress => {
        if (progress.isTopLevel) {
          this.#update(tab, {});
        }
      },
      onProgressChange() {},
      onStatusChange() {},
      onContentBlockingEvent() {},
    };
    const { NOTIFY_STATE_NETWORK, NOTIFY_LOCATION, NOTIFY_SECURITY } = Ci.nsIWebProgress;
    page.addProgressListener(tab.listener, NOTIFY_STATE_NETWORK | NOTIFY_LOCATION | NOTIFY_SECURITY);
  }

  #stopWatching(tab) {
    if (tab.listener) {
      tab.page.removeProgressListener(tab.listener);
      tab.listener = null;
    }
  }

  #update(tab, changes) {
    Object.assign(tab, changes);
    this.events.onPage(tab);
  }

  setIcon(tab, icon) {
    this.#update(tab, { icon });
    this.#tellIcon(tab);
    if (tab.asked?.arrived) {
      tab.asked = null;
    }
  }

  #tellIcon(tab) {
    if (tab.icon) {
      const urls = [addressOf(tab.page.currentURI), ...(tab.asked?.arrived ? [tab.asked.url] : [])];
      this.events.onIcon(tab, urls);
    }
  }

  /** A click on its notification, or the page that opened it, brings up a tab. */
  #onBringUp(tab, event) {
    if (tab !== this.active) {
      event.preventDefault();
      this.show(tab);
      this.window.focus();
    }
  }

  #onCrash(tab) {
    this.#removeDialogs(tab);
    this.#update(tab, { crashed: true, loading: false, audible: false });
  }

  /** A page began or stopped using the camera, microphone or screen. */
  setUses(tab, windowId, uses, stop) {
    tab.recording.delete(windowId);
    if (uses.length) {
      tab.recording.set(windowId, { uses, stop });
    }
    this.events.onPage(tab);
  }

  stopRecording(tab) {
    for (const { stop } of tab.recording.values()) {
      stop();
    }
  }

  toggleMute(tab) {
    tab.muted = !tab.muted;
    const media = tab.page?.browsingContext?.mediaController;
    if (tab.muted) {
      media?.mute();
    } else {
      media?.unmute();
    }
    this.events.onPage(tab);
  }

  // ---- Sleeping ----

  /** What is needed to open the tab again with its back and forward pages. */
  historyOf(tab) {
    if (tab.history || !tab.page) {
      return tab.history;
    }
    const { browsingContext } = tab.page;
    if (!browsingContext?.sessionHistory?.count) {
      return null;
    }
    const { entries, index } = lazy.SessionHistory.collectFromParent(
      tab.page.currentURI.spec,
      true,
      browsingContext.sessionHistory
    );
    return { entries, index };
  }

  /**
   * Gives a tab's memory back. Its page loads again when the tab is shown.
   * @param {boolean} [options.unlessBusy] - Leaves a page alone that has something to lose, see Sleep.stateOf.
   * @returns {boolean} Whether the tab sleeps now.
   */
  async sleep(tab, { unlessBusy = false } = {}) {
    const { page } = tab;
    if (!page || tab === this.active) {
      return false;
    }
    const state = await lazy.Sleep.stateOf(page);
    if (tab.page !== page || tab === this.active || (unlessBusy && (!state || state.busy))) {
      return false;
    }
    tab.history = this.historyOf(tab);
    tab.state = state;
    this.#removePage(tab);
    this.events.onPage(tab);
    return true;
  }

  wake(tab) {
    if (tab.page || tab.empty) {
      return;
    }
    if (tab.vpn) {
      Vpn.connect();
    }
    if (!tab.history) {
      this.load(tab, tab.url);
      return;
    }
    const { history, state } = tab;
    this.#createPage(tab, { url: tab.url });
    tab.history = tab.state = null;
    const { browsingContext } = tab.page;
    lazy.SessionHistory.restoreFromParent(browsingContext.sessionHistory, history);
    if (state) {
      SessionStoreUtils.restoreSessionStorageFromParent(browsingContext, state.storage);
      const data = SessionStoreUtils.constructSessionStoreRestoreData();
      data.url = tab.url;
      data.scroll = state.scroll ?? "";
      SessionStoreUtils.initializeRestore(browsingContext, data);
    }
    tab.loading = true;
    browsingContext.sessionHistory.reloadCurrentEntry();
  }
}

/** The address of a page. Without a user name, because "https://bank.com@evil.com" isn't the bank's. */
function addressOf(uri) {
  const { displaySpec } = Services.io.createExposableURI(uri);
  return displaySpec === "about:blank" ? "" : displaySpec;
}
