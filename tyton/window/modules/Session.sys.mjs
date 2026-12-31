/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/**
 * The open tabs, in a small file for as long as TyTon runs. They come back when TyTon didn't end
 * the normal way: after a crash, after Windows was shut down with TyTon open, and after an update.
 * Closing TyTon deletes the file, so the next start is fresh.
 */

import { clearTimeout, setTimeout } from "resource://gre/modules/Timer.sys.mjs";

const lazy = {};
ChromeUtils.defineESModuleGetters(lazy, {
  Sleep: "resource://tyton/modules/Sleep.sys.mjs",
});

/** How long changes are collected before they are written, in milliseconds. */
const SAVE_AFTER = "tyton.session.save_after";
/** So many pages before and after the current one are kept for each tab. */
const HISTORY_KEPT = 10;
/** After so many starts that ended before anything could be saved, no page loads by itself. */
const STARTS_TRIED = 2;

const NAME = "session.json";
const file = PathUtils.join(PathUtils.profileDir, NAME);
let timer = 0;
let ending = false;
let keep = false;

export const Session = {
  /**
   * What was open if TyTon ended without being closed.
   * @returns {{ tabs: object[], active: number }[]} One for each window. The tabs are for Tabs.open.
   */
  takeLast() {
    Services.obs.addObserver(onEnd, "quit-application-granted");
    const last = readLast();
    if (!last) {
      return [];
    }
    last.starts = (last.starts ?? 0) + 1;
    IOUtils.writeJSON(file, last).catch(console.error);
    restoreCookies(last.cookies ?? []);
    const windows = last.windows.filter(({ tabs }) => tabs.length);
    if (last.starts > STARTS_TRIED) {
      for (const window of windows) {
        window.active = window.tabs.push({ url: "" }) - 1;
      }
    }
    return windows;
  },

  /** Something changed in a window: writes it down soon. */
  changed() {
    if (!timer && !ending) {
      timer = setTimeout(() => save().catch(console.error), Services.prefs.getIntPref(SAVE_AFTER));
    }
  },

  /**
   * Just before TyTon ends: everything stays for the next start, also what only the pages know,
   * such as the scrolling.
   */
  async keep() {
    keep = ending = true;
    clearTimeout(timer);
    await save({ askPages: true });
  },
};

/** Before the first window, so it can't wait. Usually there is no such file. */
function readLast() {
  const path = Services.dirsvc.get("ProfD", Ci.nsIFile);
  path.append(NAME);
  try {
    return path.exists() ? JSON.parse(Cu.readUTF8File(path)) : null;
  } catch (error) {
    console.error(error);
    return null;
  }
}

/** The engine is about to close all windows. */
function onEnd(_subject, _topic, reason) {
  ending = true;
  if (reason === "syncShutdown") {
    keep = true; // Windows shuts down, or an installer closes TyTon
    if (timer) {
      save().catch(console.error);
    }
  }
  clearTimeout(timer);
  if (!keep) {
    IOUtils.remove(file, { ignoreAbsent: true }).catch(console.error);
  }
}

async function save({ askPages = false } = {}) {
  timer = 0;
  const windows = await Promise.all(
    [...Services.wm.getEnumerator("navigator:browser")]
      .map(window => window.tyton)
      .filter(one => one?.tabs?.active && !one.isPopup)
      .map(async ({ tabs }) => ({
        active: tabs.list.indexOf(tabs.active),
        tabs: await Promise.all(tabs.list.map(tab => describe(tabs, tab, askPages))),
      }))
  );
  if (windows.length) {
    await IOUtils.writeJSON(file, { windows, cookies: sessionCookies() }, { tmpPath: `${file}.tmp` });
  }
}

/** A tab as Tabs.open can open it again. */
async function describe(tabs, tab, askPages) {
  const { url, title, icon, vpn } = tab;
  let history = tabs.historyOf(tab);
  const state = tab.page && askPages ? await lazy.Sleep.stateOf(tab.page) : tab.state;
  if (history) {
    const { entries, index } = history; // counted from 1
    const first = Math.max(0, index - 1 - HISTORY_KEPT);
    history = { entries: entries.slice(first, index + HISTORY_KEPT), index: index - first };
  }
  return { url, title, icon, vpn, history, state, asleep: true };
}

/** Many logins are cookies that only last until the browser ends. */
function sessionCookies() {
  return Services.cookies.sessionCookies.map(
    ({ host, path, name, value, isSecure, isHttpOnly, originAttributes, sameSite, schemeMap, isPartitioned }) => ({
      host, path, name, value, isSecure, isHttpOnly, originAttributes, sameSite, schemeMap, isPartitioned,
    })
  );
}

function restoreCookies(cookies) {
  for (const one of cookies) {
    try {
      Services.cookies.add(
        one.host, one.path, one.name, one.value, one.isSecure, one.isHttpOnly, true, Number.MAX_SAFE_INTEGER,
        one.originAttributes, one.sameSite, one.schemeMap, one.isPartitioned
      );
    } catch (error) {
      console.error(error);
    }
  }
}
