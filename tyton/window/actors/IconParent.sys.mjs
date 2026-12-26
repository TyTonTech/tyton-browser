/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

export class IconParent extends JSWindowActorParent {
  receiveMessage({ data: { icon } }) {
    if (!this.manager.isCurrentGlobal) {
      return; // the tab shows another page by now
    }
    const page = this.browsingContext.top.embedderElement;
    const tabs = page?.documentGlobal?.tyton?.tabs;
    const tab = tabs?.forPage(page);
    // Only a picture made by redraw() in IconChild is shown, never an address.
    if (tab && (icon === "" || /^data:image\/png;base64,[\w+/=]+$/.test(icon))) {
      tabs.setIcon(tab, icon);
    }
  }
}
