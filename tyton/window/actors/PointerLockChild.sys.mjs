/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/** Tells the window when a page hides the mouse pointer and takes over its movements. */
export class PointerLockChild extends JSWindowActorChild {
  handleEvent({ type }) {
    this.sendAsyncMessage(type === "MozDOMPointerLock:Entered" ? "Entered" : "Exited");
  }
}
