/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/**
 * The websites' side of cameras, microphones, screen sharing and calls. The engine tells one
 * helper per process about all wishes there, and waits for its answer.
 */

import { VPN_CONTAINER } from "resource://tyton/modules/VpnContainer.sys.mjs";

const lazy = {};
ChromeUtils.defineLazyGetter(lazy, "mediaManager", () =>
  Cc["@mozilla.org/mediaManagerService;1"].getService(Ci.nsIMediaManagerService)
);

/** What a device is to the user, by the engine's name for where its picture or sound comes from. */
const KINDS = {
  camera: "camera",
  microphone: "microphone",
  screen: "screen",
  window: "screen",
  audioCapture: "sound",
};

export class DevicesChild extends JSProcessActorChild {
  observe(subject, topic, data) {
    switch (topic) {
      case "PeerConnection:request":
        // Talking to another computer needs no permission. The camera or microphone in a call does.
        // But it shows the user's own address, which a VPN tab must not.
        Services.obs.notifyObservers(null, `PeerConnection:response:${isVpn(subject) ? "deny" : "allow"}`, subject.callID);
        break;
      case "getUserMedia:request":
        this.#ask(subject).catch(error => {
          console.error(error);
          respond(subject.callID, null);
        });
        break;
      case "recording-device-events":
        this.#tellUse(subject.QueryInterface(Ci.nsIPropertyBag).getProperty("window"));
        break;
      case "recording-window-ended":
        this.#tellUse(Services.wm.getOuterWindowWithId(Number(data)));
        break;
    }
  }

  receiveMessage({ data: { innerWindowID } }) {
    Services.obs.notifyObservers(null, "getUserMedia:revoke", innerWindowID);
  }

  async #ask(request) {
    const { callID, innerWindowID, windowID } = request;
    const { video, audio } = request.getConstraints();
    const wanted = new Set([
      video && (typeof video === "object" && video.mediaSource !== "camera" ? "screen" : "camera"),
      audio && (typeof audio === "object" && audio.mediaSource !== "microphone" ? "sound" : "microphone"),
    ]);
    const choices = {}; // kind -> the devices to choose from
    for (const device of request.devices) {
      const { mediaSource } = device.QueryInterface(Ci.nsIMediaDevice);
      const kind = KINDS[mediaSource];
      if (wanted.has(kind)) {
        (choices[kind] ??= []).push(device);
      }
    }
    const kinds = Object.keys(choices);
    if (!kinds.length || isForStranger(Services.wm.getOuterWindowWithId(windowID), kinds)) {
      respond(callID, null);
      return;
    }
    const names = Object.fromEntries(kinds.map(kind => [kind, choices[kind].map(device => device.rawName)]));
    const chosen = await this.sendQuery("Ask", { innerWindowID, names });
    respond(callID, chosen && kinds.map(kind => choices[kind][chosen[kind]]));
  }

  /** Reports which devices a page uses at the moment. */
  #tellUse(window) {
    const { windowGlobalChild } = window ?? {};
    if (!windowGlobalChild) {
      return;
    }
    const [camera, microphone, screen, shownWindow, page] = Array.from({ length: 5 }, () => ({}));
    lazy.mediaManager.mediaCaptureWindowState(window, camera, microphone, screen, shownWindow, page, {});
    const isUsed = state => state.value !== Ci.nsIMediaManagerService.STATE_NOCAPTURE;
    this.sendAsyncMessage("Use", {
      innerWindowID: windowGlobalChild.innerWindowId,
      uses: [
        isUsed(camera) && "camera",
        isUsed(microphone) && "microphone",
        [screen, shownWindow, page].some(isUsed) && "screen",
      ].filter(Boolean),
    });
  }
}

function isVpn({ windowID }) {
  const window = Services.wm.getOuterWindowWithId(windowID);
  return !window || window.browsingContext.originAttributes.userContextId === VPN_CONTAINER;
}

/** Whether a page lets just any website inside it use the devices. The user can't tell who that is. */
function isForStranger(window, kinds) {
  const types = kinds.map(kind => ({ camera: "camera", microphone: "microphone" })[kind] ?? "screen");
  const { permDelegateHandler } = window.document;
  return permDelegateHandler.QueryInterface(Ci.nsIPermissionDelegateHandler).maybeUnsafePermissionDelegate(types);
}

/** @param {nsIMediaDevice[]} devices - The ones that the website may use, or null for none. */
function respond(callID, devices) {
  if (!devices) {
    Services.obs.notifyObservers(null, "getUserMedia:response:deny", callID);
    return;
  }
  const list = Cc["@mozilla.org/array;1"].createInstance(Ci.nsIMutableArray);
  for (const device of devices) {
    list.appendElement(device);
  }
  Services.obs.notifyObservers(list, "getUserMedia:response:allow", callID);
}
