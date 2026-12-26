/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/**
 * What TyTon looks after while it runs: new versions, fresh lists for the ad blocker,
 * certificates that were withdrawn, and tidying up. Goes by the clock. The engine itself tidies up once nobody has
 * touched the computer for a few minutes, which some computers never notice.
 */

import { setInterval, setTimeout } from "resource://gre/modules/Timer.sys.mjs";

const lazy = {};
ChromeUtils.defineESModuleGetters(lazy, {
  FormHistory: "resource://gre/modules/FormHistory.sys.mjs",
  GMPInstallManager: "resource://gre/modules/GMPInstallManager.sys.mjs",
  RemoteSecuritySettings: "moz-src:///security/manager/ssl/RemoteSecuritySettings.sys.mjs",
  RemoteSettings: "resource://services-settings/remote-settings.sys.mjs",
  Shield: "resource://tyton/modules/Shield.sys.mjs",
  Updates: "resource://tyton/modules/Updates.sys.mjs",
});

const HOUR = 3600;
const DAY = 24 * HOUR;

/** When the daily part ran last, in seconds. */
const LAST = "tyton.upkeep.last";
const LAST_TIDY = "idle.lastDailyNotification"; // the engine's own

export const Upkeep = {
  /** The first look comes when starting is long over, or sooner if it has to show that this version works. */
  start() {
    const look = () => this.look().catch(console.error);
    const first = Services.prefs.getIntPref("tyton.upkeep.first_after", 60_000);
    setTimeout(look, lazy.Updates.onTrial ? Math.min(first, 10_000) : first);
    setInterval(look, HOUR * 1000);
  },

  async look() {
    lazy.Updates.look().catch(console.error);
    await lazy.Shield.renew(); // each list says how long it is good for
    if (isDue(LAST, DAY)) {
      for (const job of DAILY) {
        await job().catch(console.error);
      }
    }
  },
};

const DAILY = [
  async function withdrawnCertificates() {
    lazy.RemoteSecuritySettings.init();
    await lazy.RemoteSettings.pollChanges();
  },

  async function oldFormEntries() {
    await lazy.FormHistory.expireOldEntries();
  },

  /** Google's part for protected video, once a website has asked for it. */
  async function protectedVideo() {
    if (Services.prefs.prefHasUserValue("media.gmp-widevinecdm.version")) {
      const manager = new lazy.GMPInstallManager();
      await manager.simpleCheckAndInstall().finally(() => manager.uninit());
    }
  },

  async function tidyUp() {
    if (isDue(LAST_TIDY, 3 * DAY)) {
      Services.obs.notifyObservers(null, "idle-daily");
    }
  },
];

/** Whether it's time again, and if so, remembers now as the last time. */
function isDue(name, seconds) {
  const now = Math.floor(Date.now() / 1000);
  const last = Services.prefs.getIntPref(name, 0);
  if (last <= now && now - last < seconds) {
    return false;
  }
  Services.prefs.setIntPref(name, now);
  return true;
}
