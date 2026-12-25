/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/**
 * The ad blocker's side in the processes of websites: puts a page's rules in place at its very
 * beginning. The main process (modules/Shield.sys.mjs) knows them, and the page waits for its
 * answer, since nothing of the page may run or show before.
 */

const lazy = {};
ChromeUtils.defineESModuleGetters(lazy, {
  ShieldRules: "resource://tyton/modules/ShieldRules.sys.mjs",
});

const engine = Cc["@tyton/shield;1"].getService(Ci.nsITytonShield);

/** Which lists the part that all pages of this process share is from. */
let version = 0;

const done = new WeakSet();

export class ShieldChild extends JSWindowActorChild {
  /**
   * A frame without an address starts with an empty document, and its real one gets the same
   * window. The window's scripts are in place then, but the new document still needs its styles.
   */
  handleEvent({ type, target: document }) {
    if (done.has(document)) {
      return;
    }
    done.add(document);
    const url = addressOf(document);
    if (!url || document.cookieJarSettings.isOnContentBlockingAllowList) {
      return;
    }
    const [rules] = Services.cpmm.sendSyncMessage("Shield:Page", { url, version });
    if (!rules) {
      return; // no lists yet
    }
    if (rules.shared) {
      engine.prepare(rules.shared.everywhere, rules.shared.names, hide);
      version = rules.shared.version;
    }
    const script = type === "DOMWindowCreated" ? rules.script : "";
    engine.start(document, rules.css, script, rules.everywhere, rules.names);
    if (rules.actions.length) {
      lazy.ShieldRules.start(document, rules.actions);
    }
  }
}

/** Hides elements by classes and ids that just turned up and have a rule. */
function hide(document, classes, ids) {
  const [css] = Services.cpmm.sendSyncMessage("Shield:Hide", { classes, ids, url: addressOf(document) });
  if (css) {
    engine.addStyle(document, css);
  }
}

/** The address whose rules count. A frame without its own belongs to the page that made it. */
function addressOf(document) {
  if (/^https?:/.test(document.documentURI)) {
    return document.documentURI;
  }
  const { nodePrincipal } = document;
  const { asciiSpec = "" } = (nodePrincipal.isNullPrincipal ? nodePrincipal.precursorPrincipal : nodePrincipal) ?? {};
  return /^https?:/.test(asciiSpec) ? asciiSpec : "";
}
