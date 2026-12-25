/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/**
 * Clicks on links that should open somewhere else: with the middle button, Ctrl or Shift.
 * The engine follows all others itself. (Firefox: ClickHandlerChild.)
 */

const lazy = {};
ChromeUtils.defineESModuleGetters(lazy, {
  BrowserUtils: "resource://gre/modules/BrowserUtils.sys.mjs",
  E10SUtils: "resource://gre/modules/E10SUtils.sys.mjs",
});

export class LinkChild extends JSWindowActorChild {
  handleEvent({ sourceEvent: event }) {
    if (event.defaultPrevented || event.button >= 2) {
      return;
    }
    const where = lazy.BrowserUtils.whereToOpenLink(event);
    const target = event.composedTarget;
    const { ownerDocument } = event.originalTarget;
    if (
      where === "current" ||
      !ownerDocument ||
      target.isContentEditable ||
      target.ownerDocument?.designMode === "on" ||
      /^(input|textarea)$/.test(target.localName)
    ) {
      return;
    }
    // A script may only do this while handling a real click.
    if (!event.isTrusted && !ownerDocument.hasValidTransientUserGestureActivation) {
      return;
    }
    const [url, link] = lazy.BrowserUtils.hrefAndLinkNodeForClickEvent(event);
    if (!url || /^javascript:/i.test(url)) {
      return;
    }
    if (!event.isTrusted) {
      ownerDocument.consumeTransientUserGestureActivation();
    }
    const referrerInfo = Cc["@mozilla.org/referrer-info;1"].createInstance(Ci.nsIReferrerInfo);
    if (link) {
      referrerInfo.initWithElement(link);
    } else {
      referrerInfo.initWithDocument(ownerDocument);
    }
    event.preventMultipleActions();
    this.sendAsyncMessage("Link", {
      url,
      where,
      referrerInfo: lazy.E10SUtils.serializeReferrerInfo(referrerInfo),
    });
  }
}
