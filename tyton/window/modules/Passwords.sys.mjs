/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/**
 * Offers to keep a password after signing in somewhere. Everything else, from recognizing
 * the form to filling it in the next time, is done by the engine (toolkit/components/
 * passwordmgr), which encrypts what it keeps.
 */
export const Passwords = {
  QueryInterface: ChromeUtils.generateQI(["nsILoginManagerPrompter"]),

  promptToSavePassword(page, login, dismissed) {
    return offer(page, login, dismissed, `Save the password for ${hostOf(login)}?`, async () => {
      await Services.logins.addLoginAsync(login);
    });
  },

  promptToChangePassword(page, oldLogin, newLogin, dismissed) {
    return offer(page, newLogin, dismissed, `Change the saved password for ${hostOf(newLogin)}?`, () =>
      change(oldLogin, newLogin)
    );
  },

  promptToChangePasswordWithUsernames(page, logins, newLogin) {
    // Without a user name on the page, the password last used here is the likely one.
    const used = login => login.QueryInterface(Ci.nsILoginMetaInfo).timeLastUsed;
    const [login] = [...logins].sort((a, b) => used(b) - used(a));
    newLogin.username = login.username;
    newLogin.usernameField = login.usernameField;
    return this.promptToChangePassword(page, login, newLogin);
  },
};

function offer(page, login, dismissed, text, save) {
  const tyton = page.documentGlobal?.tyton;
  const tab = tyton?.tabs.forPage(page);
  const id = "password";
  // `dismissed` means that nothing was sent yet, only typed.
  if (tab && !dismissed) {
    tyton.requests
      .ask(tab, {
        id,
        text: login.username ? `${text} User name: ${login.username}` : text,
        buttons: [
          ["Save", "save"],
          ["Never here", "never"],
        ],
        stays: true,
      })
      .then(async answer => {
        if (answer === "save") {
          await save();
        } else if (answer === "never") {
          Services.logins.setLoginSavingEnabled(login.origin, false);
        }
      })
      .catch(console.error);
  }
  return { dismiss: () => tyton?.requests.withdraw(tab, id) };
}

function change(oldLogin, newLogin) {
  const changes = Cc["@mozilla.org/hash-property-bag;1"].createInstance(Ci.nsIWritablePropertyBag2);
  changes.setPropertyAsAString("password", newLogin.password);
  if (newLogin.username) {
    changes.setPropertyAsAString("username", newLogin.username);
  }
  const now = Date.now();
  changes.setPropertyAsUint64("timePasswordChanged", now);
  changes.setPropertyAsUint64("timeLastUsed", now);
  return Services.logins.modifyLoginAsync(oldLogin, changes);
}

function hostOf(login) {
  return URL.parse(login.origin)?.host || login.origin;
}
