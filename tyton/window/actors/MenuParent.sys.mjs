/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

export class MenuParent extends JSWindowActorParent {
  receiveMessage({ data }) {
    const page = this.browsingContext.top.embedderElement;
    const tyton = page?.documentGlobal?.tyton;
    if (tyton && page === tyton.tabs.active.page) {
      tyton.menus.openForPage(this, data);
    }
  }
}
