/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/**
 * What the address bar suggests while the user types: visited pages and bookmarks in a list
 * below it, and the rest of a known website's name in the bar itself. Everything comes from
 * the user's own files; what is typed isn't sent anywhere.
 */

import { Bookmarks } from "resource://tyton/modules/Bookmarks.sys.mjs";

const lazy = {};
ChromeUtils.defineESModuleGetters(lazy, {
  PlacesUtils: "resource://gre/modules/PlacesUtils.sys.mjs",
});

const MOST = 8;
const MOST_BOOKMARKS = 3;

const { MATCH_BOUNDARY, BEHAVIOR_HISTORY } = Ci.mozIPlacesAutoComplete;

/** Pages where each typed word begins a word of the title or address, most used first. */
const PAGES = `
  SELECT url, title FROM moz_places
  WHERE visit_count > 0 AND hidden = 0 AND AUTOCOMPLETE_MATCH(
    :text, url, title, NULL, visit_count, typed, 0, 0, ${MATCH_BOUNDARY}, ${BEHAVIOR_HISTORY}, NULL)
  ORDER BY frecency DESC, id DESC
  LIMIT ${MOST}`;

/** The most used website whose name begins with the typed text, with or without "www.". */
const WEBSITE = `
  SELECT o.prefix, o.host FROM moz_origins o JOIN moz_places p ON p.origin_id = o.id
  WHERE p.visit_count > 0 AND p.hidden = 0
    AND (o.host BETWEEN :text AND :text || X'FFFF' OR o.host BETWEEN 'www.' || :text AND 'www.' || :text || X'FFFF')
  GROUP BY o.id
  ORDER BY SUM(p.frecency) DESC
  LIMIT 1`;

export class Suggestions {
  #searches = 0;
  #typed = "";
  #found = [];
  #selected = -1;
  /** What the bar was completed to: the text in it, and the address that this stands for. */
  #completed = null;

  /** @param {BrowserWindow} tyton */
  constructor(tyton) {
    this.tyton = tyton;
    this.document = tyton.document;
    this.address = this.document.getElementById("address");
    this.list = this.document.getElementById("suggestions");
    // The address bar keeps the keyboard while the mouse is used in the list.
    this.list.addEventListener("mousedown", event => event.preventDefault());
    for (const type of ["click", "auxclick"]) {
      this.list.addEventListener(type, event => this.#clicked(event));
    }
  }

  get #open() {
    return this.list.matches(":popover-open");
  }

  /** What Enter opens now. */
  get target() {
    if (this.#selected >= 0) {
      return this.#found[this.#selected].url;
    }
    const { value } = this.address;
    return value === this.#completed?.text ? this.#completed.url : value;
  }

  close() {
    this.#searches++;
    this.#found = [];
    this.#selected = -1;
    this.#completed = null;
    if (this.#open) {
      this.list.hidePopover();
    }
  }

  /** The user changed the text in the address bar. */
  async typed({ inputType, isComposing }) {
    const { address } = this;
    const text = address.value;
    const search = ++this.#searches;
    const before = this.#completed;
    this.#typed = text;
    this.#selected = -1;
    this.#completed = null;
    if (!text.trim()) {
      this.close();
      return;
    }
    const completes = inputType.startsWith("insert") && !isComposing && address.selectionEnd === text.length;
    // Who types on along the name that the bar was completed to keeps it, without waiting.
    if (completes && before?.text.length > text.length && before.text.toLowerCase().startsWith(text.toLowerCase())) {
      this.#complete(text, { rest: before.text.slice(text.length), url: before.url });
    }
    const [website, found] = await Promise.all([completes && findWebsite(text), find(text)]);
    if (search !== this.#searches) {
      return; // the user typed on, or left the address bar
    }
    this.#found = found;
    this.#show();
    if (completes && website?.url !== this.#completed?.url) {
      this.#complete(text, website);
    }
  }

  /** Completes what was typed to the name of a website, or takes that back without one. */
  #complete(text, website) {
    this.#completed = website && { text: text + website.rest, url: website.url };
    this.address.value = this.#completed?.text ?? text;
    this.address.setSelectionRange(text.length, this.address.value.length);
  }

  /** Whether the list used the key. */
  keyPressed(event) {
    if (!this.#open) {
      return false;
    }
    switch (event.key) {
      case "ArrowDown":
        this.#select(this.#selected + 1);
        return true;
      case "ArrowUp":
        this.#select(this.#selected - 1);
        return true;
      case "Escape":
        this.close();
        this.address.value = this.#typed;
        return true;
      case "Delete":
        if (event.shiftKey && this.#selected >= 0) {
          this.#forget(this.#found[this.#selected]);
          return true;
        }
    }
    return false;
  }

  /** Marks a suggestion and shows its address in the bar. Between the last and the first is what was typed. */
  #select(index) {
    const { length } = this.#found;
    this.#selected = index < -1 ? length - 1 : index >= length ? -1 : index;
    for (const [position, row] of [...this.list.children].entries()) {
      row.setAttribute("aria-selected", position === this.#selected);
    }
    this.#completed = null;
    this.address.value = this.#found[this.#selected]?.url ?? this.#typed;
  }

  async #forget({ url }) {
    const { address } = this;
    address.value = this.#typed;
    await lazy.PlacesUtils.history.remove(url);
    if (address.value === this.#typed) {
      await this.typed({ inputType: "deleteContent" });
    }
  }

  #clicked(event) {
    const index = [...this.list.children].indexOf(event.target.closest("li"));
    const url = this.#found[index]?.url;
    if (!url || event.button === 2) {
      return;
    }
    if (event.button === 1 || event.ctrlKey) {
      this.tyton.tabs.open({ url, background: true });
    } else {
      this.close();
      this.tyton.navigate(url);
    }
  }

  #show() {
    if (!this.#found.length) {
      if (this.#open) {
        this.list.hidePopover();
      }
      return;
    }
    const template = this.document.getElementById("suggestion-template").content.firstElementChild;
    this.list.replaceChildren(
      ...this.#found.map(({ title, url, bookmark }) => {
        const row = this.document.importNode(template, true);
        const [titlePart, addressPart] = row.querySelectorAll("span");
        addressPart.textContent = short(url);
        titlePart.textContent = title || addressPart.textContent;
        row.classList.toggle("bookmark", bookmark);
        return row;
      })
    );
    if (!this.#open) {
      this.list.showPopover();
    }
  }
}

async function find(text) {
  const words = text.trim().toLowerCase().split(/\s+/);
  const bookmarks = Bookmarks.items
    .filter(({ title, url }) => {
      const both = `${title} ${short(url)}`.toLowerCase();
      return words.every(word => both.includes(word));
    })
    .slice(0, MOST_BOOKMARKS)
    .map(({ title, url }) => ({ title, url, bookmark: true }));
  const pages = (await query(PAGES, { text: text.trim() }))
    .map(row => ({ url: row.getResultByIndex(0), title: row.getResultByIndex(1), bookmark: false }))
    .filter(({ url }) => !bookmarks.some(bookmark => bookmark.url === url));
  return [...bookmarks, ...pages].slice(0, MOST);
}

/** The website that the text is the beginning of: what is missing of its name, and its address. */
async function findWebsite(text) {
  if (!/^[^\s/?#@]+$/.test(text)) {
    return null;
  }
  const start = text.toLowerCase();
  const [row] = await query(WEBSITE, { text: start });
  let url = row && row.getResultByIndex(0) + row.getResultByIndex(1) + "/";
  url ??= Bookmarks.items.map(item => URL.parse(item.url)).find(one => one && nameFor(one, start))?.origin + "/";
  const website = URL.parse(url);
  const name = website && nameFor(website, start);
  return name && name !== start ? { rest: name.slice(start.length), url } : null;
}

/** The website's name if it begins with the text, without "www." where the text is without it. */
function nameFor({ host }, start) {
  return [host, host.replace(/^www\./, "")].find(name => name.startsWith(start)) ?? null;
}

async function query(sql, values) {
  const connection = await lazy.PlacesUtils.promiseDBConnection();
  return connection.executeCached(sql, values);
}

/** An address as people read it. */
function short(url) {
  return Services.textToSubURI.unEscapeURIForUI(url).replace(/^https?:\/\/(www\.)?/, "").replace(/^([^/]+)\/$/, "$1");
}
