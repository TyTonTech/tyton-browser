/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/**
 * Asks the user when a website wants the camera, the microphone or a picture of the screen,
 * and shows in the tab what is in use. See DevicesChild.
 */

const { ALLOW_ACTION, DENY_ACTION, EXPIRE_SESSION } = Ci.nsIPermissionManager;

export class DevicesParent extends JSProcessActorParent {
  async receiveMessage({ name, data }) {
    const window = WindowGlobalParent.getByInnerWindowId(data.innerWindowID);
    const page = window?.browsingContext?.top.embedderElement;
    const tyton = page?.documentGlobal?.tyton;
    const tab = tyton?.tabs.forPage(page);
    if (!tab || window.domProcess !== this.manager) {
      return null;
    }
    if (name === "Ask") {
      const { names } = data;
      const chosen = await (names.screen || names.sound ? askForScreen : askForDevices)(tyton, tab, window, names);
      if (chosen && (names.camera || names.screen)) {
        // The engine's own check, before it hands out any picture. Holds for one time.
        Services.perms.addFromPrincipal(principalOf(window), "MediaManagerVideo", ALLOW_ACTION, EXPIRE_SESSION);
      }
      return chosen;
    }
    const { innerWindowID, uses } = data;
    tyton.tabs.setUses(tab, innerWindowID, uses, () => this.sendAsyncMessage("Stop", { innerWindowID }));
    return null;
  }
}

/** The websites inside a page use its permissions. */
function principalOf(window) {
  return window.browsingContext.top.currentWindowGlobal.documentPrincipal;
}

/** The answer is remembered for the website. Of several cameras it gets the one that suits it best. */
async function askForDevices(tyton, tab, window, names) {
  const kinds = ["camera", "microphone"].filter(kind => kind in names); // no other permissions
  if (!kinds.length) {
    return null;
  }
  const principal = principalOf(window);
  const saved = kinds.map(kind => Services.perms.testExactPermissionFromPrincipal(principal, kind));
  if (saved.includes(DENY_ACTION)) {
    return null;
  }
  const open = kinds.filter((_, index) => saved[index] !== ALLOW_ACTION);
  if (open.length) {
    const allowed = await tyton.requests.ask(tab, {
      id: "devices",
      text: `${principal.host} wants to use your ${kinds.join(" and ")}.`,
      buttons: [
        ["Allow", true],
        ["Block", false],
      ],
    });
    for (const kind of allowed === null ? [] : open) {
      Services.perms.addFromPrincipal(principal, kind, allowed ? ALLOW_ACTION : DENY_ACTION);
    }
    if (!allowed) {
      return null;
    }
  }
  return Object.fromEntries(kinds.map(kind => [kind, 0]));
}

/** Nothing is remembered here: the user chooses each time what to show. */
async function askForScreen(tyton, tab, window, { screen, ...others }) {
  const { host } = principalOf(window);
  const chosen = await tyton.requests.ask(tab, {
    id: "devices",
    text: screen
      ? `${host} wants to see your screen or a window. Which one?`
      : `${host} wants to hear the sound of this computer.`,
    choices: screen,
    buttons: [
      ["Share", choice => choice],
      ["Block", null],
    ],
  });
  return chosen === null ? null : { ...(screen && { screen: chosen }), ...Object.fromEntries(Object.keys(others).map(kind => [kind, 0])) };
}
