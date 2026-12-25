/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/**
 * Keeps pages that nobody looks at small. Soon after a tab is out of sight, its page tidies up:
 * it goes on running, without what it can make again. Tabs unused for longer sleep and give all
 * of their memory back, unless they still do something for the user.
 */

import { clearTimeout, setInterval, setTimeout } from "resource://gre/modules/Timer.sys.mjs";

/** Minutes until an unused tab sleeps, and seconds between two looks. */
const AFTER = "tyton.sleep.after";
const LOOK_EVERY = "tyton.sleep.look_every";
/** Seconds until a page out of sight tidies up. */
const TIDY_AFTER = "tyton.sleep.tidy_after";

/** How long a page may take to answer. One that hangs doesn't. */
const LONGEST_ANSWER = 3000;

export const Sleep = {
  QueryInterface: ChromeUtils.generateQI(["nsITabUnloader"]),

  start() {
    setInterval(() => this.look().catch(console.error), Services.prefs.getIntPref(LOOK_EVERY) * 1000);
    memoryWatcher().registerTabUnloader(this);
  },

  async look() {
    const latest = Date.now() - Services.prefs.getIntPref(AFTER) * 60_000;
    for (const { tabs, tab } of unused()) {
      if (tab.lastShown <= latest) {
        await sleepIfDone(tabs, tab);
      }
    }
  },

  /** The tab may have gone out of sight, or its page has finished loading there. */
  outOfSight(tabs, tab) {
    clearTimeout(tab.tidying);
    tab.tidying = setTimeout(() => tidyUp(tabs, tab), Services.prefs.getIntPref(TIDY_AFTER) * 1000);
  },

  /** The engine calls this while the computer has too little memory. One tab goes each time. */
  async unloadTabAsync() {
    let result = Cr.NS_ERROR_NOT_AVAILABLE;
    for (const { tabs, tab } of unused()) {
      if (await sleepIfDone(tabs, tab)) {
        result = Cr.NS_OK;
        break;
      }
    }
    memoryWatcher().onUnloadAttemptCompleted(result);
  },

  /**
   * What the page only has while it is there: { busy, scroll, storage }, that is, whether the
   * user wrote something in it or it plays a video, how far it is scrolled, and what its
   * websites have put aside for this tab. Null if it doesn't answer.
   */
  async stateOf(page) {
    const state = { busy: false, scroll: null, storage: {} };
    const answers = page.browsingContext.getAllBrowsingContextsInSubtree().map(async context => {
      const window = context.currentWindowGlobal;
      const { busy, scroll, storage } = await window.getActor("Sleep").sendQuery("State");
      state.busy ||= busy;
      if (context === page.browsingContext) {
        state.scroll = scroll;
      }
      if (storage && Object.keys(storage).length) {
        state.storage[window.documentStoragePrincipal.origin] = storage;
      }
    });
    const late = new Promise(resolve => setTimeout(resolve, LONGEST_ANSWER, "late"));
    return (await Promise.race([Promise.allSettled(answers), late])) === "late" ? null : state;
  },
};

/** Tells the page's processes to tidy up. Not those that also work for a page in sight or for sound. */
function tidyUp(tabs, tab) {
  const isBusy = (tabs, tab) => tabs.isSeen(tab) || tab.audible || tab.loading;
  if (!tab.page || isBusy(tabs, tab)) {
    return;
  }
  const processes = processesOf(tab.page);
  for (const { tyton } of Services.wm.getEnumerator("navigator:browser")) {
    for (const other of tyton?.tabs?.list ?? []) {
      if (other.page && isBusy(tyton.tabs, other)) {
        processesOf(other.page).forEach((_window, id) => processes.delete(id));
      }
    }
  }
  for (const window of processes.values()) {
    window.getActor("Sleep").sendAsyncMessage("TidyUp");
  }
}

/** The processes that draw a page and the frames in it, each with one of its windows. */
function processesOf(page) {
  const windows = page.browsingContext.getAllBrowsingContextsInSubtree().map(one => one.currentWindowGlobal);
  return new Map(windows.filter(window => window?.domProcess).map(window => [window.domProcess.childID, window]));
}

function memoryWatcher() {
  return Cc["@mozilla.org/xpcom/memory-watcher;1"].getService(Ci.nsIAvailableMemoryWatcherBase);
}

/** The tabs in all windows that have a page and don't show it, the longest unused first. */
function unused() {
  return [...Services.wm.getEnumerator("navigator:browser")]
    .flatMap(({ tyton }) => tyton?.tabs?.list.map(tab => ({ tabs: tyton.tabs, tab })) ?? [])
    .filter(({ tabs, tab }) => tab.page && tab !== tabs.active)
    .sort((one, other) => one.tab.lastShown - other.tab.lastShown);
}

async function sleepIfDone(tabs, tab) {
  if (isNeeded(tab) || (await wantsToStay(tab.page))) {
    return false;
  }
  return tabs.sleep(tab, { unlessBusy: true });
}

function isNeeded({ page, asking, dialogs, loading, audible, recording, marks }) {
  const { browsingContext, contentPrincipal } = page;
  return (
    asking ||
    dialogs?.any ||
    loading ||
    audible ||
    recording.size ||
    marks.has("pictureinpicture") ||
    browsingContext.mediaController?.isPlaying ||
    browsingContext.getAllBrowsingContextsInSubtree().some(one => one.currentWindowGlobal?.hasActivePeerConnections()) ||
    // Mail and chats that may tell the user about something new.
    Services.perms.testPermissionFromPrincipal(contentPrincipal, "desktop-notification") === Services.perms.ALLOW_ACTION
  );
}

/** Whether the page would ask the user to stay if the tab were closed. */
async function wantsToStay(page) {
  return page.isRemoteBrowser && page.hasBeforeUnload && !(await page.asyncPermitUnload("dontUnload")).permitUnload;
}
