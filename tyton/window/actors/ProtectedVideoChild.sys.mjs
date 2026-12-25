/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/** Notices when a website asks for protected video and the engine has no part that plays it. */
export class ProtectedVideoChild extends JSWindowActorChild {
  observe(window, topic, request) {
    if (window === this.contentWindow && JSON.parse(request).status === "cdm-not-installed") {
      this.sendAsyncMessage("Missing");
    }
  }
}
