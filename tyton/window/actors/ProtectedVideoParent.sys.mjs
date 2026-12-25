/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/**
 * Google's part for protected video (Widevine), which may not come with a browser. The engine
 * fetches it the first time that a website asks for protected video, and keeps it in the
 * profile. The website's question waits meanwhile, and goes on once the engine knows the part.
 */

const lazy = {};
ChromeUtils.defineESModuleGetters(lazy, {
  GMPInstallManager: "resource://gre/modules/GMPInstallManager.sys.mjs",
});

const NAME = "gmp-widevinecdm";
const VERSION = `media.${NAME}.version`;
const FOLDER = PathUtils.join(PathUtils.profileDir, NAME); // one folder in it for each version

/** The version that the engine knows since the start of the program. */
let known = "";
let work = Promise.resolve();

export class ProtectedVideoParent extends JSWindowActorParent {
  receiveMessage() {
    work = work.then(provide).catch(console.error); // several pages may ask at once
  }
}

async function provide() {
  if (known) {
    return;
  }
  if (!(await isThere())) {
    Services.prefs.clearUserPref(VERSION);
    Services.prefs.clearUserPref("media.gmp-manager.lastCheck"); // looks once a day otherwise
    const manager = new lazy.GMPInstallManager();
    await manager.simpleCheckAndInstall().finally(() => manager.uninit());
  }
  if (await isThere()) {
    known = Services.prefs.getStringPref(VERSION);
    const parts = Cc["@mozilla.org/gecko-media-plugin-service;1"].getService(Ci.mozIGeckoMediaPluginChromeService);
    parts.addPluginDirectory(PathUtils.join(FOLDER, known));
    for (const path of await IOUtils.getChildren(FOLDER)) {
      if (PathUtils.filename(path) !== known) {
        await IOUtils.remove(path, { recursive: true });
      }
    }
  }
}

async function isThere() {
  const version = Services.prefs.getStringPref(VERSION, "");
  return !!version && IOUtils.exists(PathUtils.join(FOLDER, version, "manifest.json"));
}
