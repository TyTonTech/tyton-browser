/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/** Fields whose text nobody minds losing. */
const SEARCH = /search|query|^q$/i;

/**
 * Tells what a page would lose if its tab went to sleep, and tidies up when nobody sees it.
 * The user's first click or key in a page brings it up. Before that, it takes no part in
 * what websites do with their fields, which can be hundreds of changes at once.
 */
export class SleepChild extends JSWindowActorChild {
  /** The fields that the user has written in, without keeping them in memory. */
  #written = [];
  #known = new WeakSet();

  handleEvent({ type, composedTarget: field }) {
    if (type !== "input" || this.#known.has(field)) {
      return;
    }
    this.#known.add(field);
    if (!isSearch(field)) {
      this.#written.push(Cu.getWeakReference(field));
    }
  }

  receiveMessage({ name }) {
    return name === "State" ? this.#state() : tidyUp();
  }

  #state() {
    const { contentWindow: window, document } = this;
    const written = this.#written
      .map(field => field.get())
      .some(field => field?.isConnected && (field.value ?? field.textContent).trim());
    // Also without sound: some like to be counted as a viewer. Videos that repeat are decoration.
    const plays = [...document.querySelectorAll("video, audio")].some(({ paused, ended, loop }) => !paused && !ended && !loop);
    return {
      busy: written || plays,
      scroll: SessionStoreUtils.collectScrollPosition(window)?.scroll,
      storage: storageOf(window),
    };
  }
}

/** Everything in this process goes that can be made again: rubbish of scripts, drawn pictures and the like. */
function tidyUp() {
  Cc["@mozilla.org/memory-reporter-manager;1"].getService(Ci.nsIMemoryReporterManager).minimizeMemoryUsage(() => {});
}

function isSearch(field) {
  return (
    ["name", "id", "type", "role", "class", "enterkeyhint"].some(name => SEARCH.test(field.getAttribute?.(name) ?? "")) ||
    !!field.closest?.("search, [role=search]")
  );
}

/** What the website has put aside for as long as the tab is open. */
function storageOf(window) {
  try {
    return { ...window.sessionStorage };
  } catch (error) {
    return null; // the page may not store anything
  }
}
