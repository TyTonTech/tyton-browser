/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/** The engine's find bars below the page. Each tab gets its own when it first needs one. */
export class FindBars {
  /** @param {Document} document - A window's. */
  constructor(document) {
    this.document = document;
    this.place = document.getElementById("find");
  }

  of(tab) {
    if (!tab.findbar) {
      tab.findbar = this.document.createXULElement("findbar");
      this.place.append(tab.findbar);
      tab.findbar.browser = tab.page;
      tab.dispatchEvent(new Event("TabFindInitialized")); // the PDF viewer waits for this
    }
    return tab.findbar;
  }

  /** Shows the bar of the active tab, if that has an open one. */
  showFor(tab) {
    for (const bar of this.place.children) {
      bar.classList.toggle("active", bar === tab.findbar);
    }
  }
}
