/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

export class FormHintParent extends JSWindowActorParent {
  receiveMessage({ name, data }) {
    const page = this.browsingContext.top.embedderElement;
    const tyton = page?.documentGlobal?.tyton;
    if (!tyton) {
      return;
    }
    if (name === "Show" && page === tyton.tabs.active.page) {
      tyton.toolbar.showFormHint(page, data);
    } else {
      tyton.toolbar.hideFormHint();
    }
  }

  didDestroy() {
    this.receiveMessage({ name: "Hide" });
  }
}
