/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/**
 * Asks the user when a website wants to do something it needs permission for. The engine
 * calls prompt() for every wish. Allow and Block are remembered for the website, and can be
 * changed in the shield button's menu.
 */

const { ALLOW_ACTION, DENY_ACTION } = Ci.nsIPermissionManager;

/** What the website wants, as the end of "example.com wants to ...". */
const WISHES = {
  "desktop-notification": "show notifications",
  "geolocation": "know where you are",
  "storage-access": "use its cookies while you are on",
  "loopback-network": "connect to programs on this computer",
  "local-network": "connect to devices on your network",
  "midi": "use your MIDI devices",
  "midi-sysex": "use your MIDI devices",
};
/** These are asked for by DevicesParent. */
const DEVICES = {
  "camera": "use your camera",
  "microphone": "use your microphone",
};
/** Harmless, so nobody is bothered with it: the website's saved data isn't thrown away. */
const GRANTED = new Set(["persistent-storage"]);

export const Permissions = {
  QueryInterface: ChromeUtils.generateQI(["nsIContentPermissionPrompt"]),

  /** What the user answered a website before: { type, wish, allowed }. */
  answersFor(principal) {
    const wishes = { ...WISHES, ...DEVICES };
    return Services.perms
      .getAllForPrincipal(principal)
      .filter(({ type, capability }) => type in wishes && (capability === ALLOW_ACTION || capability === DENY_ACTION))
      .map(({ type, capability }) => ({ type, wish: wishes[type], allowed: capability === ALLOW_ACTION }));
  },

  prompt(request) {
    this.answer(request).then(
      allowed => (allowed ? request.allow() : request.cancel()),
      error => {
        console.error(error);
        request.cancel();
      }
    );
  },

  async answer(request) {
    if (request.types.length !== 1) {
      return false;
    }
    const { type } = request.types.queryElementAt(0, Ci.nsIContentPermissionType);
    if (GRANTED.has(type)) {
      return true;
    }
    const page = request.element;
    const tyton = page?.documentGlobal?.tyton;
    const tab = tyton?.tabs.forPage(page);
    if (!tab || !(type in WISHES) || request.isRequestDelegatedToUnsafeThirdParty) {
      return false;
    }
    // Websites may only ask about notifications after the user did something there.
    if (type === "desktop-notification" && !request.hasValidTransientUserGestureActivation) {
      return false;
    }
    // Here the wish comes from another website inside the page, and the engine itself
    // remembers for which pair of websites it was allowed.
    const fromInside = type === "storage-access";
    const principal = fromInside ? request.principal : request.getDelegatePrincipal(type);
    const saved = Services.perms.testExactPermissionFromPrincipal(principal, type);
    if (!fromInside && (saved === ALLOW_ACTION || saved === DENY_ACTION)) {
      return saved === ALLOW_ACTION;
    }
    request.notifyShown();
    const where = fromInside ? ` ${request.topLevelPrincipal.host}` : "";
    const allowed = await tyton.requests.ask(tab, {
      id: type,
      text: `${principal.host} wants to ${WISHES[type]}${where}.`,
      buttons: [
        ["Allow", true],
        ["Block", false],
      ],
    });
    if (allowed !== null && !fromInside) {
      Services.perms.addFromPrincipal(principal, type, allowed ? ALLOW_ACTION : DENY_ACTION);
    }
    return !!allowed;
  },
};
