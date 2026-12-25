/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

export class PointerLockParent extends JSWindowActorParent {
  receiveMessage({ name }) {
    const toolbar = this.browsingContext.top.embedderElement?.documentGlobal?.tyton?.toolbar;
    if (name === "Entered") {
      toolbar?.showNotice(this.browsingContext, "pointer");
    } else {
      toolbar?.hideNotice();
    }
  }
}
