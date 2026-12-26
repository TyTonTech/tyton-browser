/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/**
 * New versions. The starter program (launcher/ in the source), beside this version's folder,
 * looks for them and puts them next to this one while TyTon runs. The next start has the new
 * version; a button in the toolbar offers to do that now.
 */

import { AppConstants } from "resource://gre/modules/AppConstants.sys.mjs";

const lazy = {};
ChromeUtils.defineESModuleGetters(lazy, {
  Session: "resource://tyton/modules/Session.sys.mjs",
});

/** The starter's answer when a newer version waits for the next start. */
const NEWER_IS_READY = 10;

export const Updates = {
  /**
   * Whether this version came as a small update and hasn't shown yet that it works. Its first
   * look for a newer one shows that; without it, a later start goes back to the version before.
   */
  get onTrial() {
    const mark = versionFolder();
    mark.append("on-trial");
    return mark.exists();
  },

  ready: false,
  /** Called once a new version is ready. */
  listeners: new Set(),

  async look() {
    if (this.ready) {
      return;
    }
    const answer = await askStarter("--update", runningVersion());
    if (answer === NEWER_IS_READY) {
      this.ready = true;
      for (const listener of this.listeners) {
        listener();
      }
    }
  },

  /** Ends this version and starts the new one with the same tabs, if no page wants to stay. */
  async restart() {
    const windows = [...Services.wm.getEnumerator("navigator:browser")];
    if (windows.every(({ tyton }) => tyton.mayClose())) {
      await lazy.Session.keep();
      runStarter("--after", Services.appinfo.processID); // it waits for this one to end
      Services.startup.quit(Ci.nsIAppStartup.eForceQuit);
    }
  },
};

function versionFolder() {
  return Services.dirsvc.get("XREExeF", Ci.nsIFile).parent;
}

/**
 * The folder "engine-0.5.3" says it. The engine only knows the version that it was built for,
 * and a small update keeps the engine.
 */
function runningVersion() {
  return versionFolder().leafName.match(/^engine-(\d+\.\d+\.\d+)$/)?.[1] ?? Services.appinfo.version;
}

/** The starter, ready to run. Null for a copy of TyTon that wasn't installed. */
function starterProcess() {
  const starter = versionFolder().parent;
  starter.append(AppConstants.platform === "win" ? "tyton-browser.exe" : "tyton-browser");
  if (!starter.exists()) {
    return null;
  }
  const process = Cc["@mozilla.org/process/util;1"].createInstance(Ci.nsIProcess);
  process.init(starter);
  process.noShell = true;
  return process;
}

function runStarter(...options) {
  starterProcess().runw(false, options.map(String), options.length);
}

/** @returns {Promise<number|null>} The starter's exit code; null if there is no starter. */
function askStarter(...options) {
  const process = starterProcess();
  return new Promise(resolve => {
    if (!process) {
      resolve(null);
      return;
    }
    process.runwAsync(options.map(String), options.length, () => resolve(process.exitValue));
  });
}
