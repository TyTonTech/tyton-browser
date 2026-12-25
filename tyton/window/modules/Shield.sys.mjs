/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/**
 * TyTon's ad and tracker blocker, as the window sees it. The engine does the work
 * (tyton/shield): it looks at each request, and knows what to hide on a page. This part hands
 * it the lists, passes its answers on to the pages' side (actors/ShieldChild.sys.mjs), and
 * switches it off for single websites.
 */

const lazy = {};
ChromeUtils.defineESModuleGetters(lazy, {
  FilterLists: "resource://tyton/modules/FilterLists.sys.mjs",
});

const engine = Cc["@tyton/shield;1"].getService(Ci.nsITytonShield);
const FOLDER = PathUtils.join(PathUtils.profileDir, "shield");

/** The permission by which the engine knows websites where nothing is to be blocked. */
const SWITCHED_OFF = "trackingprotection";

/** Goes up with every new set of lists, so that websites' processes notice. */
let version = 0;

/** What the pages' side asks. It waits for the answer, so these have to be quick. */
const ANSWERS = {
  "Shield:Page"({ url, version: theirs }) {
    if (!version) {
      return null;
    }
    const { css, script, actions, everywhere, names } = engine.page(url);
    const shared = theirs !== version && {
      version,
      everywhere: engine.everywhere,
      names: new Uint16Array(engine.names),
    };
    return { css, script, actions, everywhere, names, shared };
  },

  "Shield:Hide": ({ classes, ids, url }) => engine.hide(classes, ids, url),
};

export const Shield = {
  /** Called when there are new lists, or more blocked requests. */
  listeners: new Set(),

  /** Whether there are lists. */
  get isOn() {
    return version > 0;
  },

  /** Requests of pages wait until this has opened the lists, which takes a moment. */
  async start() {
    for (const [name, answer] of Object.entries(ANSWERS)) {
      Services.ppmm.addMessageListener(name, ({ data }) => answer(data));
    }
    Services.obs.addObserver(tell, "tyton-blocked");
    await open();
    if (!this.isOn) {
      await this.renew();
    }
  },

  /** Gets the lists again that are too old. */
  async renew() {
    if (await lazy.FilterLists.renew(FOLDER)) {
      await open();
    }
  },

  /** Whether a tab shows a website, where the shield can be switched off. */
  worksFor(tab) {
    return this.isOn && !!websiteOf(tab);
  },

  isOnFor(tab) {
    const website = websiteOf(tab);
    return (
      this.isOn &&
      !!website &&
      Services.perms.testExactPermissionFromPrincipal(website, SWITCHED_OFF) !== Services.perms.ALLOW_ACTION
    );
  },

  /** Switches the shield on or off for the website in a tab, and loads it again. */
  setOn(tab, on) {
    if (on) {
      Services.perms.removeFromPrincipal(websiteOf(tab), SWITCHED_OFF);
    } else {
      Services.perms.addFromPrincipal(websiteOf(tab), SWITCHED_OFF, Services.perms.ALLOW_ACTION);
    }
    tab.page.reload();
  },

  /** Opens a website that was stopped as harmful. The shield stays off there until TyTon closes. */
  openAnyway(tab) {
    const { currentURI, browsingContext } = tab.page;
    const page = Services.scriptSecurityManager.createContentPrincipal(currentURI, browsingContext.originAttributes);
    const exceptions = Cc["@mozilla.org/content-blocking-allow-list;1"].getService(Ci.nsIContentBlockingAllowList);
    const website = exceptions.computeContentBlockingAllowListPrincipal(page);
    const { ALLOW_ACTION, EXPIRE_SESSION } = Services.perms;
    Services.perms.addFromPrincipal(website, SWITCHED_OFF, ALLOW_ACTION, EXPIRE_SESSION);
    tab.page.reload();
  },

  /** How many requests of a tab's page were blocked. */
  blockedIn(tab) {
    return websiteOf(tab) ? engine.blocked(tab.page.browsingContext.id) : 0;
  },
};

/** Stands for the website in a tab. Null for empty tabs and pages of the browser itself. */
function websiteOf(tab) {
  const principal = tab.page?.browsingContext?.currentWindowGlobal?.contentBlockingAllowListPrincipal;
  return principal?.schemeIs("https") || principal?.schemeIs("http") ? principal : null;
}

async function open() {
  if (await engine.open(FOLDER)) {
    version++;
    tell();
  }
}

function tell() {
  for (const listener of Shield.listeners) {
    listener();
  }
}
