/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

const lazy = {};
ChromeUtils.defineESModuleGetters(lazy, {
  E10SUtils: "resource://gre/modules/E10SUtils.sys.mjs",
});

export class LinkParent extends JSWindowActorParent {
  receiveMessage({ data: { url, where, referrerInfo } }) {
    const page = this.browsingContext.top.embedderElement;
    page?.documentGlobal?.tyton?.openLink(url, {
      where,
      principal: this.manager.documentPrincipal,
      referrerInfo: lazy.E10SUtils.deserializeReferrerInfo(referrerInfo),
    });
  }
}
