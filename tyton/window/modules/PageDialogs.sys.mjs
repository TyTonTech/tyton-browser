/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/**
 * Dialogs that the engine brings along, shown over the page they belong to: the print
 * preview, and whether a link may open another program. TyTon's own are in Dialogs.
 */

const lazy = {};
ChromeUtils.defineESModuleGetters(lazy, {
  SubDialogManager: "resource://gre/modules/SubDialog.sys.mjs",
});

/** The dialogs of one tab. The engine calls this a tab dialog box. */
export class PageDialogs {
  /** @param {Tab} tab */
  constructor(tab) {
    this.tab = tab;
    this.document = tab.page.ownerDocument;
    tab.documentGlobal.MozXULElement.insertFTLIfNeeded("toolkit/printing/printUI.ftl"); // the print preview's words
    const { content } = this.document.getElementById("page-dialogs-template");
    this.stack = this.document.importNode(content.firstElementChild, true);
    this.document.getElementById("pages").append(this.stack);
    this.manager = new lazy.SubDialogManager({
      dialogStack: this.stack,
      dialogTemplate: this.stack.firstElementChild,
      orderType: lazy.SubDialogManager.ORDER_QUEUE,
      allowDuplicateDialogs: true,
      dialogOptions: { consumeOutsideClicks: false },
    });
  }

  static of(tab) {
    return (tab.dialogs ??= new PageDialogs(tab));
  }

  /** Shows the active tab's dialogs and no others. */
  static showFor(tab) {
    for (const stack of tab.documentGlobal.document.querySelectorAll("#pages > .dialogStack")) {
      stack.classList.toggle("showing", stack === tab.dialogs?.stack);
    }
  }

  // ---- What the engine calls ----

  open(url, { features, allowDuplicateDialogs, sizeTo, keepOpenSameOriginNav: staysOnWebsite } = {}, ...args) {
    const { promise: closedPromise, resolve: closedCallback } = Promise.withResolvers();
    const dialog = this.manager.open(url, { features, allowDuplicateDialogs, sizeTo, closedCallback }, ...args);
    if (dialog) {
      dialog.staysOn = staysOnWebsite ? this.tab.page.contentPrincipal : null;
    }
    return { closedPromise, dialog };
  }

  getTabDialogManager() {
    return this.manager;
  }

  // ---- What the tab does ----

  get any() {
    return this.manager.hasDialogs;
  }

  focus() {
    this.manager.focusTopDialog();
  }

  /** The page went on to another one, so what was asked for the old one is over. */
  pageGone() {
    const { currentURI } = this.tab.page;
    this.#abort(({ staysOn }) => !staysOn?.isSameOrigin(currentURI, false));
  }

  remove() {
    this.#abort();
    this.stack.remove();
  }

  /** Without giving the keyboard to the page behind, unless the dialog had it. */
  #abort(filter) {
    const { activeElement } = this.document;
    const hadKeyboard = this.stack.contains(activeElement);
    this.manager.abortDialogs(filter);
    if (!hadKeyboard && this.document.activeElement !== activeElement) {
      activeElement.focus();
    }
  }
}
