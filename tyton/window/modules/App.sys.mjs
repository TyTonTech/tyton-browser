/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/** What all windows share: the parts that run beside each page, and remembered zoom. */

import { AppConstants } from "resource://gre/modules/AppConstants.sys.mjs";
import { HOME_URL } from "resource://tyton/modules/Address.sys.mjs";
import { Shield } from "resource://tyton/modules/Shield.sys.mjs";

const lazy = {};
ChromeUtils.defineESModuleGetters(lazy, {
  BusyPages: "resource://tyton/modules/BusyPages.sys.mjs",
  Passwords: "resource://tyton/modules/Passwords.sys.mjs",
  PdfJs: "resource://pdf.js/PdfJs.sys.mjs",
  Permissions: "resource://tyton/modules/Permissions.sys.mjs",
  Sleep: "resource://tyton/modules/Sleep.sys.mjs",
  SpareProcess: "resource://tyton/modules/SpareProcess.sys.mjs",
  Upkeep: "resource://tyton/modules/Upkeep.sys.mjs",
  WindowsRegistry: "resource://gre/modules/WindowsRegistry.sys.mjs",
});

const WINDOW_URL = "chrome://tyton/content/browser.xhtml";

/**
 * Small helpers that run beside each page, in its process. Each one is only loaded when one
 * of its events happens there, so a page doesn't pay for what it doesn't use.
 */
const PAGE_HELPERS = {
  Icon: {
    events: { DOMHeadElementParsed: {}, DOMLinkAdded: {}, DOMLinkChanged: {}, pageshow: {} },
    allFrames: false,
  },
  Menu: { events: { contextmenu: { mozSystemGroup: true } } },
  Link: { events: { chromelinkclick: { capture: true, mozSystemGroup: true } } },
  FormHint: { events: { MozInvalidForm: {} } },
  Prompt: { includeChrome: true },
  ProtectedVideo: { observers: ["mediakeys-request"] },
  PointerLock: { events: { "MozDOMPointerLock:Entered": {}, "MozDOMPointerLock:Exited": {} } },
  Shield: {
    events: { DOMWindowCreated: {}, DOMDocElementInserted: {} },
    matches: ["http://*/*", "https://*/*", "about:blank", "about:srcdoc"],
    parent: undefined, // it asks the window's process directly
  },
  Sleep: {
    events: {
      mousedown: { capture: true, mozSystemGroup: true },
      keydown: { capture: true, mozSystemGroup: true },
      input: { capture: true, mozSystemGroup: true, createActor: false },
    },
  },
  PdfJs: {
    parent: { esModuleURI: "resource://pdf.js/PdfJsParent.sys.mjs" },
    child: { esModuleURI: "resource://pdf.js/PdfJsChild.sys.mjs" },
  },
  DOMFullscreen: {
    events: {
      "MozDOMFullscreen:Request": {},
      "MozDOMFullscreen:Entered": {},
      "MozDOMFullscreen:NewOrigin": {},
      "MozDOMFullscreen:Exit": {},
      "MozDOMFullscreen:Exited": {},
      "MozDOMFullscreen:UpdateKeyboardLock": {},
    },
  },
};

/** Zoom by website, kept in one small file. */
class Zooms {
  #file = PathUtils.join(PathUtils.profileDir, "zoom.json");
  #byHost = {};

  constructor() {
    IOUtils.readJSON(this.#file).then(
      saved => (this.#byHost = { ...saved, ...this.#byHost }),
      () => {} // nothing zoomed yet
    );
  }

  get(host) {
    return this.#byHost[host] ?? 1;
  }

  set(host, zoom) {
    if (zoom === 1) {
      delete this.#byHost[host];
    } else {
      this.#byHost[host] = zoom;
    }
    IOUtils.writeJSON(this.#file, this.#byHost, { tmpPath: `${this.#file}.tmp` }).catch(console.error);
  }
}

export const App = {
  start() {
    if (this.started) {
      return;
    }
    this.started = true;
    Shield.start().catch(console.error);
    // The engine's own page helpers: form fields, find, scrolling, video controls...
    ChromeUtils.importESModule("resource://gre/modules/ActorManagerParent.sys.mjs");
    for (const [name, { events, observers, ...options }] of Object.entries(PAGE_HELPERS)) {
      ChromeUtils.registerWindowActor(name, {
        parent: { esModuleURI: `resource://tyton/actors/${name}Parent.sys.mjs` },
        ...((events || observers) && {
          child: { esModuleURI: `resource://tyton/actors/${name}Child.sys.mjs`, events, observers },
        }),
        allFrames: true,
        messageManagerGroups: ["browsers"],
        ...options,
        // Their messages only carry plain facts, which the window's side checks.
        safeForUntrustedWebProcess: true,
      });
    }
    ChromeUtils.registerProcessActor("Devices", {
      parent: { esModuleURI: "resource://tyton/actors/DevicesParent.sys.mjs" },
      child: {
        esModuleURI: "resource://tyton/actors/DevicesChild.sys.mjs",
        observers: [
          "getUserMedia:request",
          "PeerConnection:request",
          "recording-device-events",
          "recording-window-ended",
        ],
      },
      safeForUntrustedWebProcess: true,
    });
    this.zooms = new Zooms();
    this.busyPages = { observe: (report, topic) => lazy.BusyPages.observe(report, topic) };
    Services.obs.addObserver(this.busyPages, "process-hang-report");
    Services.obs.addObserver(this.busyPages, "clear-hang-report");
    // Below a notification: a way to change what its website may do.
    Services.obs.addObserver(principal => {
      const { tyton } = Services.wm.getMostRecentWindow("navigator:browser");
      tyton.window.focus();
      tyton.menus.openForWebsite(principal.QueryInterface(Ci.nsIPrincipal));
    }, "notifications-open-settings");
    replaceService("@mozilla.org/content-permission/prompt;1", "{5f1f4c1e-8d0c-4b8e-9d62-6b8b0f6f0a01}", () => lazy.Permissions);
    replaceService("@mozilla.org/login-manager/prompter;1", "{5f1f4c1e-8d0c-4b8e-9d62-6b8b0f6f0a02}", () => lazy.Passwords);
  },

  /**
   * Tells the engine that starting is done, once the first page has had its turn. Parts of
   * it wait for this before they do slow work.
   */
  windowShown(window) {
    if (!this.shown) {
      this.shown = true;
      window.requestIdleCallback(() => finishStart(window), { timeout: 5000 });
    }
  },

  /**
   * @param {object[]} [first.tabs] - What to open instead of the home page, as for Tabs.open.
   * @param {number} [first.active] - Which of them shows.
   */
  openWindow(first = {}) {
    const tab = first.tabs?.[first.active ?? 0];
    if (!tab?.vpn) {
      connect(tab?.url ?? HOME_URL);
    }
    const features = "chrome,dialog=no,all,resizable";
    return Services.ww.openWindow(null, WINDOW_URL, "_blank", features, { wrappedJSObject: first });
  },
};

/** Connects to the website that a window will show first. The window itself takes a moment. */
function connect(url) {
  const address = URL.parse(url)?.URI;
  if (address) {
    void Services.dns; // starts here, or connecting waits for this thread, which builds the window first
    const website = Services.scriptSecurityManager.createContentPrincipal(address, {});
    Services.io.speculativeConnect(address, website, null, false);
  }
}

function finishStart(window) {
  if (!Services.prefs.prefHasUserValue("pdfjs.migrationVersion")) {
    lazy.PdfJs.init(true); // in a new profile: so that downloaded PDFs open here too
  }
  Services.obs.notifyObservers(window, "browser-idle-startup-tasks-finished");
  // Without a dictionary the engine doesn't look at the spelling of what the user writes.
  Cc["@mozilla.org/spellchecker/engine;1"]
    .getService(Ci.mozISpellCheckingEngine)
    .addDictionary("en-US", Services.io.newURI("resource://gre/dictionaries/en-US.aff"));
  if (AppConstants.platform === "win" && !windowsShowsNotifications()) {
    // The engine shows them in small windows of its own then.
    Services.prefs.getDefaultBranch("").setBoolPref("alerts.useSystemBackend", false);
  }
  lazy.Upkeep.start();
  lazy.Sleep.start();
  lazy.SpareProcess.start();
}

/** Some tuned copies of Windows come with its notification service switched off. */
function windowsShowsNotifications() {
  const SWITCHED_OFF = 4;
  return ["WpnService", "WpnUserService"].every(name => {
    const service = `SYSTEM\\CurrentControlSet\\Services\\${name}`;
    return lazy.WindowsRegistry.readRegKey(Ci.nsIWindowsRegKey.ROOT_KEY_LOCAL_MACHINE, service, "Start") !== SWITCHED_OFF;
  });
}

/** Puts TyTon's own part where the engine looks for one by this name. */
function replaceService(name, id, get) {
  const factory = {
    QueryInterface: ChromeUtils.generateQI(["nsIFactory"]),
    createInstance: iid => get().QueryInterface(iid),
  };
  Components.manager
    .QueryInterface(Ci.nsIComponentRegistrar)
    .registerFactory(Components.ID(id), name, name, factory);
}
