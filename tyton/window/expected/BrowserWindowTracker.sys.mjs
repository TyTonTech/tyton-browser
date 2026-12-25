/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/** Under this name, parts of the engine look for the browser's windows and tabs. */
export const BrowserWindowTracker = {
  QueryInterface: ChromeUtils.generateQI(["nsIBrowserWindowTracker"]),

  /** All windows, the most recently used one first. */
  get orderedWindows() {
    return [...Services.wm.getEnumerator("navigator:browser")]
      .filter(window => window.tyton)
      .sort((one, other) => other.tyton.lastUsed - one.tyton.lastUsed);
  },

  getTopWindow({ allowPopups = false } = {}) {
    return this.orderedWindows.find(window => allowPopups || !window.tyton.isPopup) ?? null;
  },

  // ---- nsIBrowserWindowTracker ----

  getAllVisibleTabs() {
    return this.orderedWindows.flatMap(window =>
      window.gBrowser.browsers.map(({ contentTitle, browserId }) => ({ contentTitle, browserId }))
    );
  },

  getBrowserById(id) {
    return this.orderedWindows.flatMap(window => window.gBrowser.browsers).find(page => page.browserId === id) ?? null;
  },
};
