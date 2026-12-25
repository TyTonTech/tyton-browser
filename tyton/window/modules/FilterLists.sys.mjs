/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/**
 * The ad blocker's lists: where they come from, and when it is time to get them again. Each
 * is a file in the shield's folder. Only loaded while that is being looked after.
 */

import { clearTimeout, setTimeout } from "resource://gre/modules/Timer.sys.mjs";

/** The places where uBlock Origin has its lists. The next one is asked if one fails. */
const PLACES = [
  "https://ublockorigin.github.io/uAssetsCDN/",
  "https://ublockorigin.pages.dev/",
  "https://cdn.jsdelivr.net/gh/uBlockOrigin/uAssetsCDN@main/",
];
const at = path => PLACES.map(place => place + path);

/**
 * Rules of trusted lists may use powerful scripts. Lists of harmful websites only name them;
 * TyTon doesn't open these at all without asking.
 */
const LISTS = [
  { name: "ublock-filters", trusted: true, addresses: at("filters/filters.min.txt") },
  { name: "ublock-privacy", trusted: true, addresses: at("filters/privacy.min.txt") },
  { name: "ublock-quick-fixes", trusted: true, addresses: at("filters/quick-fixes.min.txt") },
  { name: "ublock-unbreak", trusted: true, addresses: at("filters/unbreak.min.txt") },
  { name: "ublock-badware", trusted: true, addresses: at("filters/badware.min.txt") },
  { name: "easylist", addresses: at("thirdparties/easylist.txt") },
  { name: "easyprivacy", addresses: at("thirdparties/easyprivacy.txt") },
  {
    name: "peter-lowe",
    addresses: [
      "https://pgl.yoyo.org/adservers/serverlist.php?hostformat=adblockplus&showintro=1&mimetype=plaintext",
    ],
  },
  {
    name: "urlhaus", // websites that spread malware at the moment
    harmful: true,
    addresses: [
      "https://malware-filter.gitlab.io/urlhaus-filter/urlhaus-filter-agh-online.txt",
      "https://curbengh.github.io/malware-filter/urlhaus-filter-agh-online.txt",
    ],
  },
  {
    name: "phishing", // copies of other websites that steal logins
    harmful: true,
    addresses: [
      "https://malware-filter.gitlab.io/malware-filter/phishing-filter-agh.txt",
      "https://curbengh.github.io/malware-filter/phishing-filter-agh.txt",
    ],
  },
];

const HOUR = 3_600_000;
const LONGEST_DOWNLOAD = 60_000;

export const FilterLists = {
  /**
   * Gets the lists that are missing or too old, and deletes files that aren't needed any more.
   * Resolves to whether anything changed.
   */
  async renew(folder) {
    const chosen = Services.prefs.getStringPref("tyton.shield.lists", "");
    const lists = chosen ? JSON.parse(chosen) : LISTS;
    const files = lists.map(({ name, trusted, ...list }) => ({
      path: PathUtils.join(folder, trusted ? "trusted" : "other", `${name}.txt`),
      ...list,
    }));
    const removed = await removeOthers(folder, new Set(files.map(file => file.path)));
    const renewed = await Promise.all(files.map(renewFile));
    return removed || renewed.includes(true);
  },
};

async function removeOthers(folder, paths) {
  let removed = false;
  for (const name of ["trusted", "other"]) {
    const directory = PathUtils.join(folder, name);
    await IOUtils.makeDirectory(directory);
    for (const path of await IOUtils.getChildren(directory)) {
      if (!paths.has(path)) {
        await IOUtils.remove(path);
        removed = true;
      }
    }
  }
  return removed;
}

async function renewFile({ path, addresses, harmful }) {
  if (!(await isOld(path))) {
    return false;
  }
  for (const address of addresses) {
    try {
      const text = await download(address);
      if (isList(text)) {
        // "||example.com^" alone only stops what other websites load from there.
        const rules = harmful ? text.replace(/^\|\|[^$\s]+\^$/gm, "$&$$all") : text;
        await IOUtils.writeUTF8(path, rules, { tmpPath: `${path}.tmp` });
        return true;
      }
    } catch (error) {
      console.warn(`Could not get ${address}:`, error); // the next address may work
    }
  }
  return false; // the old file stays, and the next look tries again
}

async function download(address) {
  const stop = new AbortController(); // AbortSignal.timeout only works in windows
  const timer = setTimeout(() => stop.abort(), LONGEST_DOWNLOAD);
  try {
    const answer = await fetch(address, { cache: "no-cache", credentials: "omit", signal: stop.signal });
    return answer.ok ? await answer.text() : "";
  } finally {
    clearTimeout(timer);
  }
}

/** Lists say themselves how long they are good for: "! Expires: 5 days". */
async function isOld(path) {
  try {
    const { lastModified } = await IOUtils.stat(path);
    const start = new TextDecoder().decode(await IOUtils.read(path, { maxBytes: 4096 }));
    const [, count, unit] = /^!\s*Expires:\s*(\d+)\s*([hd])/im.exec(start) ?? [null, 5, "d"];
    return Date.now() - lastModified > count * (unit.toLowerCase() === "h" ? HOUR : 24 * HOUR);
  } catch (error) {
    return true; // not there yet
  }
}

/** Whether a download is a list, and not the login page of a hotel, for example. */
function isList(text) {
  return text.length > 1000 && text.split("\n", 51).length > 50 && !/^\s*</.test(text);
}
