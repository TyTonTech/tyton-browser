/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/**
 * The VPN, which the user switches on for single tabs. Everything that these tabs load goes to a
 * small program of TyTon's (vpn/ in the source), which passes it on through the Tor network, so
 * websites see the address of a volunteer's computer there. The program is fetched the first
 * time and only runs while there are such tabs.
 *
 * Nothing of a VPN tab may ever be loaded without the VPN. So whatever goes wrong here ends in
 * NOWHERE, a place where nobody answers, and never in the engine's own choice.
 */

import { clearTimeout, setTimeout } from "resource://gre/modules/Timer.sys.mjs";
import { VPN_CONTAINER } from "resource://tyton/modules/VpnContainer.sys.mjs";

const lazy = {};
ChromeUtils.defineESModuleGetters(lazy, {
  Subprocess: "resource://gre/modules/Subprocess.sys.mjs",
});

/** Where the program comes from: { address, sha256 }. */
const PROGRAM = "tyton.vpn.program";
/** Seconds that connecting may take without any progress, and that the program stays after the last tab. */
const PATIENCE = "tyton.vpn.patience";
const STAY = "tyton.vpn.stay";

const FOLDER = PathUtils.join(PathUtils.profileDir, "vpn");
const proxyService = Cc["@mozilla.org/network/protocol-proxy-service;1"].getService(Ci.nsIProtocolProxyService);
const { TRANSPARENT_PROXY_RESOLVES_HOST } = Ci.nsIProxyInfo;
const { TYPE_WEB_TRANSPORT, TYPE_SAVEAS_DOWNLOAD } = Ci.nsIContentPolicy;

/** Nobody listens on port 1. */
const NOWHERE = proxyTo(1, "", "");

const tabs = new Set();
/** What waits for the connection: functions that take whether there is one. */
let waiting = [];
let attempt = {}; // the present one to connect
let running = null; // the program: { process, port, secret }
let patience = 0;
let leaving = 0;
/** Addresses of files that were saved from VPN tabs. */
const saved = new Set();

export const Vpn = {
  /** Called when the state or the progress changes. */
  listeners: new Set(),

  /** "off", "connecting", "on" or "failed". */
  state: "off",
  /** How far connecting is, in percent. */
  progress: 0,

  /** A tab is a VPN tab from now on. */
  use(tab) {
    if (!tabs.size && !this.filtering) {
      this.filtering = true;
      proxyService.registerChannelFilter(filter, 0);
    }
    keepToProxy(true);
    tabs.add(tab);
    clearTimeout(leaving);
    this.connect();
  },

  /** A tab was closed, or isn't a VPN tab any longer. */
  release(tab) {
    if (tabs.delete(tab) && !tabs.size) {
      clearTimeout(leaving);
      leaving = setTimeout(() => {
        keepToProxy(false);
        end("off");
      }, Services.prefs.getIntPref(STAY) * 1000);
    }
  },

  /** Connects, unless it already does. */
  connect() {
    if (this.state === "on" || this.state === "connecting") {
      return;
    }
    const mine = (attempt = {});
    change("connecting", 0);
    begin(mine).catch(error => {
      console.error(error);
      if (attempt === mine) {
        end("failed");
      }
    });
  },

  /** Loading a file again would leave out that it came through the VPN. */
  prepareAgain({ source }) {
    if (source.userContextId === VPN_CONTAINER || saved.has(source.url)) {
      const uri = Services.io.newURI(source.url);
      source.loadingPrincipal = Services.scriptSecurityManager.createContentPrincipal(uri, { userContextId: VPN_CONTAINER });
      this.connect();
    }
  },
};

/** What the engine must not do as long as there are VPN tabs, because it would go past the proxy. */
const SETTINGS = {
  // Looks up the addresses of links in advance.
  "network.dns.disablePrefetch": true,
  // Looks up a website's address while it is still waiting to hear which proxy to take.
  "dom.security.https_only_mode_send_http_background_request": false,
  // DevicesChild refuses calls in VPN tabs. Should one begin all the same, it only uses the proxy.
  "media.peerconnection.ice.proxy_only_if_behind_proxy": true,
};
const usual = new Map();

function keepToProxy(on) {
  const settings = Services.prefs.getDefaultBranch("");
  for (const [name, value] of Object.entries(SETTINGS)) {
    if (!usual.has(name)) {
      usual.set(name, settings.getBoolPref(name, !value));
    }
    settings.setBoolPref(name, on ? value : usual.get(name));
  }
}

/** The engine asks this for each request, whether and which proxy it takes. */
const filter = {
  QueryInterface: ChromeUtils.generateQI(["nsIProtocolProxyChannelFilter"]),

  applyFilter(channel, other, answer) {
    const { loadInfo } = channel;
    if (loadInfo.originAttributes.userContextId !== VPN_CONTAINER) {
      answer.onProxyFilterResult(other);
      return;
    }
    if (loadInfo.externalContentPolicyType === TYPE_WEB_TRANSPORT) {
      channel.cancel(Cr.NS_ERROR_CONNECTION_REFUSED); // knows no proxies
      answer.onProxyFilterResult(NOWHERE);
      return;
    }
    if (loadInfo.externalContentPolicyType === TYPE_SAVEAS_DOWNLOAD) {
      saved.add(channel.URI.spec);
    }
    const go = connected => {
      let proxy = NOWHERE;
      try {
        if (connected) {
          proxy = proxyTo(running.port, websiteOf(channel), running.secret);
        }
      } catch (error) {
        console.error(error);
      }
      answer.onProxyFilterResult(proxy);
    };
    if (Vpn.state === "connecting") {
      waiting.push(go);
    } else {
      go(Vpn.state === "on");
    }
  },
};

/** Names go to the proxy as they are, so nobody else is asked for their addresses. */
function proxyTo(port, website, secret) {
  const FOREVER = 0xffffffff;
  return proxyService.newProxyInfoWithAuth(
    "socks", "127.0.0.1", port, website, secret, "", website, TRANSPARENT_PROXY_RESOLVES_HOST, FOREVER, null
  );
}

/** The website in the tab that a request belongs to. Each one gets its own way through the network. */
function websiteOf({ loadInfo, URI }) {
  const [, website] = /^\((?:\w+),([^,)]+)/.exec(loadInfo.cookieJarSettings?.partitionKey ?? "") ?? [];
  if (website) {
    return website;
  }
  try {
    return Services.eTLD.getBaseDomain(URI);
  } catch {
    return URI.host.slice(0, 255); // an address of numbers
  }
}

async function begin(mine) {
  const program = await fetchProgram();
  const secret = crypto.randomUUID();
  if (attempt !== mine) {
    return;
  }
  const process = await lazy.Subprocess.call({
    command: program,
    arguments: [PathUtils.join(FOLDER, "network")],
    // Otherwise it gets TyTon's own. Opened from the desktop, TyTon has none, and then Windows
    // gives the program nothing at all, not even what is written to it.
    stderr: "stdout",
  });
  if (attempt !== mine) {
    process.kill();
    return;
  }
  running = { process, port: 0, secret };
  await process.stdin.write(`${secret}\n`);
  waitOn();
  let text = "";
  for (let part; (part = await process.stdout.readString()); ) {
    const lines = (text + part).split("\n");
    text = lines.pop();
    for (const line of lines) {
      if (attempt === mine) {
        hear(line.trim());
      }
    }
  }
  if (attempt === mine) {
    end("failed"); // it isn't there any longer
  }
}

function hear(line) {
  const [word, value] = line.split(" ");
  if (word === "port") {
    running.port = Number(value);
  } else if (word === "progress" && Vpn.state === "connecting") {
    change("connecting", Number(value));
    waitOn();
  } else if (word === "ready" && running.port) {
    clearTimeout(patience);
    change("on", 100);
  } else if (word === "failed") {
    console.error(`VPN: ${line}`);
  }
}

function waitOn() {
  clearTimeout(patience);
  patience = setTimeout(() => end("failed"), Services.prefs.getIntPref(PATIENCE) * 1000);
}

function end(state) {
  clearTimeout(patience);
  const { process } = running ?? {};
  running = null;
  attempt = {};
  process?.kill(); // connections that are open end with it
  change(state, 0);
}

function change(state, progress) {
  Object.assign(Vpn, { state, progress });
  if (state !== "connecting") {
    const all = waiting;
    waiting = [];
    all.forEach(go => go(state === "on"));
  }
  for (const listener of Vpn.listeners) {
    listener();
  }
}

/** Gets the program if it isn't there yet. Only the very one that this version of TyTon knows. */
async function fetchProgram() {
  const { address, sha256 } = JSON.parse(Services.prefs.getStringPref(PROGRAM));
  const path = PathUtils.join(FOLDER, `tyton-vpn-${sha256.slice(0, 12)}.exe`);
  const isRight = async file => (await IOUtils.exists(file)) && (await IOUtils.computeHexDigest(file, "sha256")) === sha256;
  if (await isRight(path)) {
    return path;
  }
  const answer = await fetch(address, { cache: "no-store", credentials: "omit" });
  if (!answer.ok) {
    throw new Error(`The VPN's program: ${answer.status}`);
  }
  const bytes = new Uint8Array(await answer.arrayBuffer());
  await IOUtils.remove(FOLDER, { recursive: true, ignoreAbsent: true }); // an older one
  await IOUtils.makeDirectory(FOLDER);
  await IOUtils.write(`${path}.tmp`, bytes);
  if (!(await isRight(`${path}.tmp`))) {
    await IOUtils.remove(`${path}.tmp`);
    throw new Error("The VPN's program isn't the right one");
  }
  await IOUtils.setPermissions(`${path}.tmp`, 0o700);
  await IOUtils.move(`${path}.tmp`, path);
  return path;
}
