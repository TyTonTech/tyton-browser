/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/** The menu button's menu, and the right-click menus of pages, tabs, bookmarks and the shield button. */

import { Bookmarks } from "resource://tyton/modules/Bookmarks.sys.mjs";
import { checkLink } from "resource://tyton/modules/Address.sys.mjs";
import { Permissions } from "resource://tyton/modules/Permissions.sys.mjs";

const lazy = {};
ChromeUtils.defineESModuleGetters(lazy, {
  PasswordImport: "resource://tyton/modules/PasswordImport.sys.mjs",
});

const LONGEST_LABEL = 40;
const SEARCH_URL = "https://www.google.com/search?q=";

const ReferrerInfo = Components.Constructor("@mozilla.org/referrer-info;1", "nsIReferrerInfo", "init");

export class Menus {
  /** @param {BrowserWindow} tyton */
  constructor(tyton) {
    this.tyton = tyton;
    this.window = tyton.window;
    this.document = tyton.document;
    this.menu = this.document.getElementById("menu");
  }

  /** @param {(false | null | "-" | [string, Function, object?])[]} items - "-" is a line. */
  #open(items, x, y, event) {
    const nodes = [];
    for (const item of items) {
      if (item === "-") {
        if (nodes.length && nodes.at(-1).localName !== "menuseparator") {
          nodes.push(this.document.createXULElement("menuseparator"));
        }
      } else if (item) {
        const [label, run, { disabled = false, checked = false } = {}] = item;
        const node = this.document.createXULElement("menuitem");
        node.setAttribute("label", label);
        if (disabled) {
          node.setAttribute("disabled", "true");
        }
        if (checked) {
          node.setAttribute("type", "checkbox");
          node.setAttribute("checked", "true");
        }
        node.addEventListener("command", run);
        nodes.push(node);
      }
    }
    if (nodes.at(-1)?.localName === "menuseparator") {
      nodes.pop();
    }
    this.menu.replaceChildren(...nodes);
    this.menu.openPopupAtScreen(x, y, true, event);
  }

  #openBelow(button, items) {
    const { left, bottom } = this.document.getElementById(button).getBoundingClientRect();
    this.#open(items, this.window.mozInnerScreenX + left, this.window.mozInnerScreenY + bottom, null);
  }

  openForPage(actor, { x, y, frame, link, image, media, editable, password, misspelled, selection, hasSelection }) {
    const { tyton, window } = this;
    const { tabs } = tyton;
    const { page } = tabs.active;
    const edit = (label, command, options) => [label, () => window.goDoCommand(command), options];
    const { documentPrincipal: principal, documentURI, cookieJarSettings } = actor.manager;
    const referrerInfo = new ReferrerInfo(Ci.nsIReferrerInfo.EMPTY, !link?.noReferrer, documentURI);
    const open = (url, where) => () => tyton.openLink(url, { principal, referrerInfo, where });
    const save = (url, title) => () => {
      checkLink(url, principal);
      window.saveURL(url, null, null, title, false, false, referrerInfo, cookieJarSettings, null, false, principal);
    };
    const canOpen = link && !/^(javascript|mailto|tel):/i.test(link.url);
    this.#open(
      [
        ...(misspelled?.suggestions ?? []).map(word => [word, () => actor.sendAsyncMessage("Correct", { word })]),
        misspelled && ["Add to dictionary", () => learn(misspelled.word, actor)],
        "-",
        canOpen && ["Open link in new tab", open(link.url)],
        canOpen && ["Open link in new window", open(link.url, "window")],
        "-",
        canOpen && ["Save link as...", save(link.url, "SaveLinkTitle")],
        link && ["Copy link address", () => copy(link.url)],
        link && ["Copy link text", () => copy(link.text), { disabled: !link.text }],
        "-",
        image && ["Open image in new tab", open(image)],
        image && ["Save image as...", save(image, "SaveImageTitle")],
        image && ["Copy image", () => window.goDoCommand("cmd_copyImage")],
        image && ["Copy image address", () => copy(image)],
        "-",
        media && [media.paused ? "Play" : "Pause", () => actor.sendAsyncMessage("Media", { action: "play" })],
        media && ["Mute", () => actor.sendAsyncMessage("Media", { action: "mute" }), { checked: media.muted }],
        media && ["Loop", () => actor.sendAsyncMessage("Media", { action: "loop" }), { checked: media.loop }],
        media && ["Show controls", () => actor.sendAsyncMessage("Media", { action: "controls" }), { checked: media.controls }],
        media?.video && ["Picture in picture", () => actor.sendAsyncMessage("Media", { action: "picture-in-picture" })],
        /^https?:/.test(media?.url) && [
          media.video ? "Save video as..." : "Save audio as...",
          save(media.url, media.video ? "SaveVideoTitle" : "SaveAudioTitle"),
        ],
        "-",
        editable && edit("Undo", "cmd_undo"),
        editable && edit("Redo", "cmd_redo"),
        "-",
        editable && edit("Cut", "cmd_cut", { disabled: !hasSelection || password }),
        (editable || selection) && edit("Copy", "cmd_copy", { disabled: !hasSelection || password }),
        editable && edit("Paste", "cmd_paste"),
        editable && edit("Select all", "cmd_selectAll"),
        selection && [`Search Google for "${shorten(selection)}"`, () => tabs.open({ url: SEARCH_URL + encodeURIComponent(selection), opener: tabs.active })],
        "-",
        ...(link || image || media || editable || selection
          ? []
          : [
              ["Back", () => tyton.back(), { disabled: !page.canGoBack }],
              ["Forward", () => tyton.forward(), { disabled: !page.canGoForward }],
              ["Reload", () => tabs.reload(tabs.active)],
              "-",
              ["Bookmark this page", () => tyton.toggleBookmark(), { checked: Bookmarks.has(tabs.active.url) }],
              edit("Select all", "cmd_selectAll"),
              ["Save page as...", () => tyton.save()],
              ["Print...", () => tyton.print()],
              "-",
              ["View page source", () => tyton.commands["view-source"]()],
            ]),
        frame && !link && !image && ["Reload frame", () => actor.browsingContext.reload(Ci.nsIWebNavigation.LOAD_FLAGS_NONE)],
      ],
      x,
      y,
      null
    );
  }

  openForTab(event, tab) {
    const { tabs } = this.tyton;
    const others = tabs.list.filter(other => other !== tab);
    const right = tabs.list.slice(tabs.list.indexOf(tab) + 1);
    const closeAll = async list => {
      for (const other of list) {
        await tabs.close(other);
      }
    };
    this.#open(
      [
        ["New tab", () => tabs.open()],
        "-",
        ["Reload", () => tabs.reload(tab)],
        ["Duplicate", () => tabs.open({ url: tab.url, opener: tab }), { disabled: !tab.url }],
        [tab.muted ? "Unmute" : "Mute", () => tabs.toggleMute(tab), { disabled: !tab.page }],
        ["Put to sleep", () => tabs.sleep(tab), { disabled: !tab.page || tab === tabs.active }],
        "-",
        ["Close", () => tabs.close(tab)],
        ["Close other tabs", () => closeAll(others), { disabled: !others.length }],
        ["Close tabs to the right", () => closeAll(right), { disabled: !right.length }],
        ["Reopen closed tab", () => tabs.reopen(), { disabled: !tabs.closed.length }],
      ],
      event.screenX,
      event.screenY,
      event
    );
  }

  openForBookmark(event, index) {
    const { url } = Bookmarks.items[index];
    this.#open(
      [
        ["Open in new tab", () => this.tyton.navigate(url, { inNewTab: true })],
        "-",
        ["Rename", () => this.tyton.toolbar.renameBookmark(index)],
        ["Delete", () => Bookmarks.remove(index)],
      ],
      event.screenX,
      event.screenY,
      event
    );
  }

  /** Shows below the menu button. */
  openForBrowser() {
    const { tyton } = this;
    this.#openBelow("options", [
      ["New window", () => tyton.commands["new-window"]()],
      "-",
      ["Downloads", () => tyton.downloads.open()],
      ["Find on page...", () => tyton.find()],
      ["Print...", () => tyton.print(), { disabled: !tyton.tabs.active.page }],
      "-",
      ["Import passwords...", () => lazy.PasswordImport.start(tyton).catch(console.error)],
    ]);
  }

  /** What a website may do, as the user answered it before. Shows below the shield button. */
  openForWebsite(principal) {
    const { ALLOW_ACTION, DENY_ACTION } = Services.perms;
    const answers = Permissions.answersFor(principal);
    this.#openBelow("shield", [
      [answers.length ? `What ${principal.host} may do` : `${principal.host} hasn't asked for anything yet`, null, { disabled: true }],
      "-",
      ...answers.map(({ type, wish, allowed }) => [
        `${wish[0].toUpperCase()}${wish.slice(1)}: ${allowed ? "allowed" : "blocked"}`,
        () => Services.perms.addFromPrincipal(principal, type, allowed ? DENY_ACTION : ALLOW_ACTION),
      ]),
      "-",
      answers.length && ["Forget these answers", () => answers.forEach(({ type }) => Services.perms.removeFromPrincipal(principal, type))],
    ]);
  }

  openAllBookmarks(event) {
    this.#open(
      Bookmarks.items.map(({ title, url }) => [shorten(title, 60), () => this.tyton.navigate(url)]),
      event.screenX,
      event.screenY,
      event
    );
  }
}

function learn(word, actor) {
  Cc["@mozilla.org/spellchecker/personaldictionary;1"].getService(Ci.mozIPersonalDictionary).addWord(word);
  actor.sendAsyncMessage("CheckAgain");
}

function copy(text) {
  Cc["@mozilla.org/widget/clipboardhelper;1"].getService(Ci.nsIClipboardHelper).copyString(text);
}

function shorten(text, length = LONGEST_LABEL) {
  return text.length > length ? `${text.slice(0, length - 1)}…` : text;
}
