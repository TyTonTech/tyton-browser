/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/** The top of the window: tab strip, buttons, address bar and bookmarks bar. */

import { Bookmarks } from "resource://tyton/modules/Bookmarks.sys.mjs";
import { Shield } from "resource://tyton/modules/Shield.sys.mjs";
import { Updates } from "resource://tyton/modules/Updates.sys.mjs";
import { Vpn } from "resource://tyton/modules/Vpn.sys.mjs";
import { QUIET_TIME } from "resource://tyton/modules/RequestBar.sys.mjs";
import { websiteIn } from "resource://tyton/modules/Address.sys.mjs";

const lazy = {};
ChromeUtils.defineESModuleGetters(lazy, {
  Suggestions: "resource://tyton/modules/Suggestions.sys.mjs",
});

/** How far the mouse moves with the button down before a tab or bookmark is dragged. */
const DRAG_DISTANCE = 6;
const NOTICE_TIME = 3000;
const MORE = "\nRight-click to see what this site may do, such as use your camera.";

export class Toolbar {
  #elements = new Map(); // tab id -> its element
  #dragging = null;
  #justDragged = false;
  #suggestions = null; // from the first letter that is typed
  #stoppedAt = 0; // when the warning before a harmful website appeared

  /** @param {BrowserWindow} tyton */
  constructor(tyton) {
    this.tyton = tyton;
    this.window = tyton.window;
    this.document = tyton.document;
    const $ = (this.$ = id => this.document.getElementById(id));
    this.address = $("address");
    this.tabStrip = $("tabs");
    this.bookmarkRow = $("items");

    $("new-tab").addEventListener("click", () => tyton.tabs.open());
    $("back").addEventListener("click", () => tyton.back());
    $("forward").addEventListener("click", () => tyton.forward());
    $("home").addEventListener("click", () => tyton.home());
    $("reload").addEventListener("click", event => {
      if (tyton.tabs.active.loading) {
        tyton.tabs.active.page?.stop();
      } else {
        tyton.tabs.reload(tyton.tabs.active, { fresh: event.shiftKey });
      }
    });
    $("star").addEventListener("click", () => tyton.toggleBookmark());
    $("update").addEventListener("click", () => Updates.restart().catch(console.error));
    $("options").addEventListener("click", () => tyton.menus.openForBrowser());
    $("vpn").addEventListener("click", () => {
      const { active } = tyton.tabs;
      tyton.tabs.setVpn(active, !active.vpn).catch(console.error);
    });
    $("shield").addEventListener("click", () => {
      Shield.setOn(tyton.tabs.active, !Shield.isOnFor(tyton.tabs.active));
    });
    $("shield").addEventListener("contextmenu", () => tyton.menus.openForWebsite(tyton.tabs.active.page.contentPrincipal));
    $("leave-stopped").addEventListener("click", () => {
      if (tyton.tabs.active.page.canGoBack) {
        tyton.back();
      } else {
        tyton.home();
      }
    });
    $("open-stopped").addEventListener("click", () => {
      if (this.window.performance.now() - this.#stoppedAt > QUIET_TIME) {
        Shield.openAnyway(tyton.tabs.active);
      }
    });
    this.#connectAddress();
    this.#connectTabs();
    this.#connectBookmarks();
    // Only text fields have a right-click menu of their own.
    $("toolbox").addEventListener("contextmenu", event => {
      if (!event.target.closest("input")) {
        event.preventDefault();
      }
    });
    this.window.addEventListener("resize", () => {
      this.#fitTabs();
      this.#fitBookmarks();
      this.#bringOutWebsite();
    });
  }

  // ---- Address bar ----

  #connectAddress() {
    const { address } = this;
    let selectAll = false;
    address.addEventListener("mousedown", () => {
      selectAll = this.document.activeElement !== address;
    });
    address.addEventListener("mouseup", event => {
      // A first click selects the whole address, unless it marked a part of it.
      if (selectAll && address.selectionStart === address.selectionEnd) {
        event.preventDefault();
        address.select();
      }
      selectAll = false;
    });
    address.addEventListener("focus", () => this.#bringOutWebsite());
    address.addEventListener("blur", () => {
      // What was typed stays while the user looks something up in another program.
      if (Services.focus.activeWindow === this.window) {
        address.value = this.#shownUrl(this.tyton.tabs.active);
      }
      address.scrollLeft = 0;
      this.#bringOutWebsite();
      this.#suggestions?.close();
    });
    address.addEventListener("input", event => {
      this.#suggestions ??= new lazy.Suggestions(this.tyton);
      this.#suggestions.typed(event);
    });
    address.addEventListener("keydown", event => {
      if (this.#suggestions?.keyPressed(event)) {
        event.preventDefault();
      } else if (event.key === "Enter") {
        event.preventDefault();
        const text = this.#suggestions?.target ?? address.value;
        this.#suggestions?.close();
        this.tyton.navigate(text, { inNewTab: event.altKey });
      } else if (event.key === "Escape") {
        event.preventDefault();
        address.value = this.#shownUrl(this.tyton.tabs.active);
        address.select();
      }
    });
  }

  #shownUrl(tab) {
    // An empty page has no address, unless a website filled it.
    return tab.url || (tab.page?.contentPrincipal?.isContentPrincipal ? "about:blank" : "");
  }

  /**
   * Shows the name that says whose website it is brighter than the rest of the address, and
   * scrolls to the end of a website's name that is too long for the field. Not while typing.
   */
  #bringOutWebsite() {
    if (this.document.readyState !== "complete") {
      this.window.addEventListener("load", () => this.window.requestIdleCallback(() => this.#bringOutWebsite()), { once: true });
      return;
    }
    const { address } = this;
    if (!address.clientWidth) {
      return; // a small window without a toolbar
    }
    const { selectionController, rootElement } = address.editor;
    const pale = selectionController.getSelection(selectionController.SELECTION_URLSECONDARY);
    pale.removeAllRanges();
    const website = !this.typing && websiteIn(address.value);
    if (!website) {
      return;
    }
    const text = rootElement.firstChild;
    const part = (from, to) => {
      const range = this.document.createRange();
      range.setStart(text, from);
      range.setEnd(text, to);
      return range;
    };
    const [start, end] = website;
    for (const range of [part(0, start), part(end, text.length)]) {
      if (!range.collapsed) {
        pale.addRange(range);
      }
    }
    const { paddingLeft, paddingRight } = this.window.getComputedStyle(address);
    const room = address.clientWidth - parseFloat(paddingLeft) - parseFloat(paddingRight);
    address.scrollLeft = Math.max(0, part(0, end).getBoundingClientRect().width - room);
  }

  get typing() {
    return this.document.activeElement === this.address;
  }

  focusAddress() {
    this.address.focus();
    this.address.select();
  }

  /** Shows everything about the active tab except its place in the strip. */
  showPage(tab, { newTab = false } = {}) {
    // What is being typed isn't replaced, unless it was typed for another tab.
    if (newTab || !this.typing) {
      const url = this.#shownUrl(tab);
      if (this.address.value !== url || newTab) {
        this.address.value = url;
        this.#bringOutWebsite();
      }
      this.#suggestions?.close();
    }
    this.$("back").disabled = !tab.page?.canGoBack;
    this.$("forward").disabled = !tab.page?.canGoForward;
    const reload = this.$("reload");
    reload.classList.toggle("loading", tab.loading);
    reload.title = tab.loading ? "Stop (Esc)" : "Reload (F5)";
    this.$("insecure").hidden = !this.#insecure(tab);
    this.showShield(tab);
    this.showVpn(tab);
    this.#showProgress(tab);
    this.$("crashed").hidden = !tab.crashed;
    if (tab.stopped && this.$("stopped").hidden) {
      this.#stoppedAt = this.window.performance.now();
    }
    this.$("stopped").hidden = !tab.stopped;
    this.document.querySelector("#stopped b").textContent = tab.stopped ? tab.page.currentURI.displayHost : "";
  }

  /** Whether others could read or change this page on its way here. */
  #insecure(tab) {
    if (!tab.url.startsWith("http://") || tab.loading) {
      return false;
    }
    const state = tab.page?.securityUI?.state ?? 0;
    return !(state & Ci.nsIWebProgressListener.STATE_IS_SECURE) && !/^http:\/\/(localhost|127\.)/.test(tab.url);
  }

  #showProgress(tab) {
    const progress = this.$("progress");
    if (tab.loading && this.progressTab !== tab) {
      progress.classList.remove("loading");
      void progress.offsetWidth; // starts the animation again
      progress.classList.add("loading");
      this.progressTab = tab;
    } else if (!tab.loading) {
      progress.classList.remove("loading");
      this.progressTab = null;
    }
  }

  showStar(marked) {
    const star = this.$("star");
    star.classList.toggle("on", marked);
    star.title = marked ? "Remove this bookmark (Ctrl+D)" : "Bookmark this page (Ctrl+D)";
    star.setAttribute("aria-pressed", marked);
  }

  showUpdate(ready) {
    this.$("update").hidden = !ready;
  }

  /** Whether the ad blocker works on this tab's page, and what it has blocked there. */
  showShield(tab) {
    const shield = this.$("shield");
    const works = Shield.worksFor(tab);
    const on = Shield.isOnFor(tab);
    const { blocked } = tab;
    shield.disabled = !works;
    shield.classList.toggle("on", on);
    shield.classList.toggle("off", works && !on);
    this.$("blocked").textContent = !on || !blocked ? "" : blocked > 999 ? "999+" : blocked;
    if (!Shield.isOn) {
      shield.title = "Ad blocker is getting its filter lists ready";
    } else if (!works) {
      shield.title = "Ad blocker";
    } else if (on) {
      shield.title = `Ad blocker is on: ${blocked} blocked on this page. Click to turn it off for this site.${MORE}`;
    } else {
      shield.title = `Ad blocker is off for this site. Click to turn it back on.${MORE}`;
    }
  }

  showVpn({ vpn }) {
    const button = this.$("vpn");
    const { state, progress } = Vpn;
    button.classList.toggle("on", vpn);
    button.classList.toggle("connecting", vpn && state === "connecting");
    button.classList.toggle("failed", vpn && state === "failed");
    button.setAttribute("aria-pressed", vpn);
    this.$("vpn-progress").textContent = vpn && state === "connecting" ? `${progress}%` : "";
    if (!vpn) {
      button.title = "VPN: hides your address from the websites in this tab. Slower, and you'll be signed out here. Click to turn it on.";
    } else if (state === "connecting") {
      button.title = "The VPN is connecting. Click to turn it off for this tab.";
    } else if (state === "failed") {
      button.title = "The VPN isn't connected, so nothing is loaded in this tab. Click to turn it off.";
    } else {
      button.title = "VPN is on: websites in this tab don't see your address. Click to turn it off.";
    }
  }

  /** The address of the link under the mouse, or "" for none. */
  showStatus(text) {
    const status = this.$("status");
    status.textContent = text;
    status.hidden = !text;
  }

  /** Says who took over the screen or the mouse, over the page, for a moment. */
  showNotice(browsingContext, kind) {
    const notice = this.$("notice");
    let host = "This page";
    try {
      host = browsingContext.top.currentWindowGlobal.documentURI.host || host;
    } catch (error) {
      // Pages such as about: ones have no host.
    }
    notice.textContent = kind === "fullscreen" ? `${host} is now full screen. Press Esc to leave.` : `${host} hides your mouse pointer. Press Esc to get it back.`;
    if (!notice.matches(":popover-open")) {
      notice.showPopover();
    }
    this.window.clearTimeout(this.noticeTimer);
    this.noticeTimer = this.window.setTimeout(() => this.hideNotice(), NOTICE_TIME);
  }

  hideNotice() {
    const notice = this.$("notice");
    if (notice.matches(":popover-open")) {
      notice.hidePopover();
    }
  }

  /** Says why a form can't be sent, below the field with these edges on the screen. */
  showFormHint(page, { text, left, top, width, height }) {
    const hint = this.$("form-hint");
    this.$("form-hint-text").textContent = text;
    page.constrainPopup(hint); // it can't cover the toolbar
    if (hint.state !== "open" && hint.state !== "showing") {
      hint.openPopupAtScreenRect("after_start", left, top, width, height, false, false);
    }
  }

  hideFormHint() {
    this.$("form-hint").hidePopup();
  }

  // ---- Tabs ----

  #connectTabs() {
    const strip = this.tabStrip;
    const tabFor = element => this.tyton.tabs.list.find(tab => String(tab.id) === element.dataset.id);
    const tabOf = event => {
      const element = event.target.closest(".tab");
      return element && tabFor(element);
    };
    this.#makeSortable(strip, (element, index) => this.tyton.tabs.move(tabFor(element), index));
    strip.addEventListener("mousedown", event => {
      const tab = tabOf(event);
      if (event.button === 1) {
        event.preventDefault(); // no scrolling mode
      }
      if (tab && event.button === 0 && !event.target.closest("button")) {
        this.tyton.tabs.show(tab);
      }
    });
    strip.addEventListener("click", event => {
      const tab = tabOf(event);
      if (tab && event.target.closest(".close")) {
        this.tyton.tabs.close(tab);
      } else if (tab && event.target.closest(".sound")) {
        this.tyton.tabs.toggleMute(tab);
      } else if (tab && event.target.closest(".recording:not(.tab)")) {
        this.tyton.tabs.stopRecording(tab);
      }
    });
    strip.addEventListener("auxclick", event => {
      const tab = tabOf(event);
      if (tab && event.button === 1) {
        this.tyton.tabs.close(tab);
      }
    });
    strip.addEventListener("contextmenu", event => {
      const tab = tabOf(event);
      if (tab) {
        this.tyton.menus.openForTab(event, tab);
      }
    });
    this.$("strip").addEventListener("dblclick", event => {
      if (event.target.id === "strip") {
        this.tyton.tabs.open();
      }
    });
  }

  showTabs({ list }) {
    const ids = new Set(list.map(tab => tab.id));
    for (const [id, element] of this.#elements) {
      if (!ids.has(id)) {
        element.remove();
        this.#elements.delete(id);
      }
    }
    list.forEach((tab, index) => {
      const element = this.showTab(tab);
      // The order stays as it is while a tab is being dragged.
      if (!this.#dragging && this.tabStrip.children[index] !== element) {
        this.tabStrip.insertBefore(element, this.tabStrip.children[index] ?? null);
      }
    });
    this.#fitTabs();
    this.#elements.get(this.tyton.tabs.active?.id)?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }

  showTab(tab) {
    let element = this.#elements.get(tab.id);
    if (!element) {
      element = this.#copyOf("tab-template");
      element.dataset.id = tab.id;
      this.#elements.set(tab.id, element);
    }
    const active = tab === this.tyton.tabs.active;
    const title = tab.title || tab.url || "New tab";
    element.querySelector(".title").textContent = title;
    element.title = title;
    element.classList.toggle("loading", tab.loading);
    element.classList.toggle("active", active);
    element.classList.toggle("asleep", tab.asleep);
    element.classList.toggle("asking", !!tab.asking);
    element.classList.toggle("vpn", tab.vpn);
    element.classList.toggle("audible", tab.audible || tab.muted);
    element.classList.toggle("muted", tab.muted);
    element.querySelector(".sound").title = tab.muted ? "Unmute this tab" : "Mute this tab";
    const uses = [...new Set([...tab.recording.values()].flatMap(recording => recording.uses))];
    element.classList.toggle("recording", !!uses.length);
    element.querySelector(".recording").title =
      `This tab ${uses.includes("screen") ? "sees" : "uses"} your ${uses.join(" and ")}. Click to stop it.`;
    element.setAttribute("aria-selected", active);
    setIcon(element, tab.icon);
    return element;
  }

  #fitTabs() {
    const other = this.tabStrip.querySelector(".tab:not(.active)");
    this.tabStrip.classList.toggle("narrow", !!other && other.offsetWidth < 80);
    this.tabStrip.classList.toggle("tiny", !!other && other.offsetWidth < 56);
  }

  // ---- Bookmarks bar ----

  #connectBookmarks() {
    const row = this.bookmarkRow;
    const indexOf = event => {
      const element = event.target.closest(".bookmark");
      return element ? [...row.children].indexOf(element) : -1;
    };
    this.$("more").addEventListener("click", event => this.tyton.menus.openAllBookmarks(event));
    this.#makeSortable(row, (_element, to, from) => Bookmarks.move(from, to));
    row.addEventListener("mousedown", event => {
      if (event.button === 1) {
        event.preventDefault();
      }
    });
    row.addEventListener("click", event => {
      const index = indexOf(event);
      if (index >= 0 && !this.#justDragged && !event.target.closest("input")) {
        this.tyton.navigate(Bookmarks.items[index].url, { inNewTab: event.ctrlKey });
      }
    });
    row.addEventListener("auxclick", event => {
      const index = indexOf(event);
      if (index >= 0 && event.button === 1) {
        this.tyton.navigate(Bookmarks.items[index].url, { inNewTab: true });
      }
    });
    row.addEventListener("contextmenu", event => {
      const index = indexOf(event);
      if (index >= 0 && !event.target.closest("input")) {
        this.tyton.menus.openForBookmark(event, index);
      }
    });
  }

  showBookmarks({ items, barVisible }) {
    this.bookmarkRow.replaceChildren(
      ...items.map(({ title, url, icon }) => {
        const element = this.#copyOf("bookmark-template");
        element.querySelector(".title").textContent = title;
        element.title = `${title}\n${url}`;
        setIcon(element, icon);
        return element;
      })
    );
    this.$("bookmarks").hidden = !barVisible;
    this.#fitBookmarks();
  }

  #fitBookmarks() {
    this.$("more").hidden = true;
    this.$("more").hidden = this.bookmarkRow.scrollWidth <= this.bookmarkRow.clientWidth;
  }

  /** Puts a text field in the bookmark's place to change its name. */
  renameBookmark(index) {
    const element = this.bookmarkRow.children[index];
    const title = element.querySelector(".title");
    const input = this.document.createElement("input");
    input.value = title.textContent;
    title.replaceWith(input);
    input.focus();
    input.select();
    let finished = false;
    const finish = save => {
      if (finished) {
        return; // taking the field away also makes it lose the keyboard
      }
      finished = true;
      const name = input.value.trim();
      input.replaceWith(title);
      if (save && name) {
        Bookmarks.rename(index, name);
      }
    };
    input.addEventListener("blur", () => finish(true));
    input.addEventListener("keydown", event => {
      if (event.key === "Enter" || event.key === "Escape") {
        finish(event.key === "Enter");
        this.tyton.focusPage();
      }
    });
  }

  // ---- Shared ----

  #copyOf(template) {
    return this.document.importNode(this.$(template).content.firstElementChild, true);
  }

  /** Lets a row's items be dragged to another place: dropped(element, index, from). */
  #makeSortable(row, dropped) {
    let item = null;
    let startX = 0;
    let from = 0;
    const indexOf = element => [...row.children].indexOf(element);
    row.addEventListener("pointerdown", event => {
      this.#justDragged = false;
      if (event.button !== 0 || event.target.closest("button, input")) {
        return;
      }
      item = event.target.closest(".tab, .bookmark");
      startX = event.clientX;
      from = item ? indexOf(item) : 0;
      // From the start, or a quick hand is over the page before anything is noticed. The item
      // and not the row, so that a click still says which one was meant.
      item?.setPointerCapture(event.pointerId);
    });
    row.addEventListener("pointermove", event => {
      if (!item) {
        return;
      }
      if (!(event.buttons & 1)) {
        finish(); // the button was let go where nobody told the row
        return;
      }
      if (!this.#dragging) {
        if (Math.abs(event.clientX - startX) < DRAG_DISTANCE) {
          return;
        }
        this.#dragging = item;
        item.classList.add("dragging");
      }
      // Changes places with each neighbour whose middle the mouse is past. The neighbours move,
      // because an item that is taken out of the row loses the mouse.
      const middle = element => {
        const box = element.getBoundingClientRect();
        return box.left + box.width / 2;
      };
      let neighbour;
      while ((neighbour = item.previousElementSibling) && event.clientX < middle(neighbour)) {
        item.after(neighbour);
      }
      while ((neighbour = item.nextElementSibling) && event.clientX > middle(neighbour)) {
        item.before(neighbour);
      }
    });
    const finish = () => {
      if (this.#dragging) {
        this.#dragging.classList.remove("dragging");
        this.#dragging = null;
        this.#justDragged = true;
        const index = indexOf(item);
        if (index >= 0 && index !== from) {
          dropped(item, index, from);
        }
      }
      item = null;
    };
    row.addEventListener("pointerup", finish);
    row.addEventListener("pointercancel", finish);
    // The mouse wheel reaches items that don't fit.
    row.addEventListener("wheel", event => {
      row.scrollLeft += event.deltaY || event.deltaX;
    });
  }
}

function setIcon(element, icon) {
  const image = element.querySelector(".icon img");
  if (image.getAttribute("src") === (icon || null)) {
    return;
  }
  image.hidden = !icon;
  if (icon) {
    image.src = icon;
  } else {
    image.removeAttribute("src");
  }
}
