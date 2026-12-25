/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/**
 * Every website gets a process of its own. Starting one takes a tenth of a second, so the engine keeps
 * an empty one for the next website, which costs 25 MB. Here it only does so while the user may be
 * about to go somewhere: from the first sign of it until a while after the last one.
 */

import { setTimeout } from "resource://gre/modules/Timer.sys.mjs";

/** Seconds that it stays after the last sign. */
const STAY = "tyton.spare_process.stay";

const engine = Services.prefs.getDefaultBranch("dom.ipc.processPrelaunch.");

export const SpareProcess = {
  isThere: true, // the engine starts with one
  lastSign: Date.now(),

  start() {
    this.lastSign = Date.now();
    this.watch();
  },

  /**
   * The user may open another website soon.
   *
   * @param {string} [link] - Where to, if that is known.
   * @param {nsIURI} [from] - The page with the link. Links within a website don't need another process.
   */
  expect(link, from) {
    if (link && isSameSite(link, from)) {
      return;
    }
    this.lastSign = Date.now();
    if (!this.isThere) {
      this.isThere = true;
      const delay = engine.getIntPref("delayMs");
      engine.setIntPref("delayMs", 1); // the engine waits for this long before it starts one
      engine.setBoolPref("enabled", true);
      engine.setIntPref("delayMs", delay);
      this.watch();
    }
  },

  /** Lets it go when its time is over. */
  watch() {
    const left = this.lastSign + Services.prefs.getIntPref(STAY) * 1000 - Date.now();
    if (left > 0) {
      setTimeout(() => this.watch(), left);
    } else {
      this.isThere = false;
      engine.setBoolPref("enabled", false);
    }
  },
};

function isSameSite(link, from) {
  try {
    return Services.eTLD.getSite(Services.io.newURI(link)) === Services.eTLD.getSite(from);
  } catch (error) {
    return false; // not an address that the engine knows a website for
  }
}
