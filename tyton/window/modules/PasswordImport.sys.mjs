/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/**
 * Takes over the passwords that another browser wrote into a file (CSV, as Chrome, Edge, Firefox
 * and password managers export it). The user picks the file; the engine keeps the passwords
 * encrypted, like those that TyTon saves itself.
 */

import { CSV } from "resource://gre/modules/CSV.sys.mjs";
import { LoginHelper } from "resource://gre/modules/LoginHelper.sys.mjs";

const TITLE = "Import passwords";

/** The names of columns, in small letters, and what the engine calls their contents. */
const COLUMNS = new Map([
  ["url", "origin"],
  ["login_uri", "origin"],
  ["username", "username"],
  ["login_username", "username"],
  ["password", "password"],
  ["login_password", "password"],
  ["httprealm", "httpRealm"],
]);

export const PasswordImport = {
  /** @param {BrowserWindow} tyton - The window that asks for the file and shows what came of it. */
  async start(tyton) {
    const path = await pickFile(tyton.window);
    if (!path) {
      return;
    }
    const tab = tyton.tabs.active;
    const ask = question => tyton.dialogs.ask(tab, { title: TITLE, ...question }, new AbortController().signal);
    const logins = await read(path);
    if (!logins) {
      await ask({
        promptType: "alert",
        text:
          "This file doesn't have passwords in it that TyTon can read.\n\n" +
          "Choose the CSV file that you got from the other browser's \"Export passwords\".",
      });
      return;
    }
    const { ok } = await ask({
      promptType: "confirmEx",
      text:
        `${describe(await add(logins))}\n\n` +
        "The passwords in the file aren't encrypted, so anyone who opens it can read them. Delete it for good?",
      button0Label: "Delete the file",
      button1Label: "Keep the file",
      defaultButtonNum: 1,
      enableDelay: true,
    });
    if (ok) {
      await IOUtils.remove(path);
    }
  },
};

/** @returns {Promise<string?>} Null if the user picks none. */
function pickFile(window) {
  const picker = Cc["@mozilla.org/filepicker;1"].createInstance(Ci.nsIFilePicker);
  picker.init(window.browsingContext, "Choose the file with your passwords", Ci.nsIFilePicker.modeOpen);
  picker.appendFilter("Exported passwords (CSV)", "*.csv");
  picker.appendFilters(Ci.nsIFilePicker.filterAll);
  return new Promise(resolve => {
    picker.open(result => resolve(result === Ci.nsIFilePicker.returnOK ? picker.file.path : null));
  });
}

/** What each row of the file says, by the engine's names. Null if it isn't a file with passwords. */
async function read(path) {
  let header, rows;
  try {
    const text = await IOUtils.readUTF8(path);
    [header, rows] = CSV.parse(text.replace(/^\ufeff/, ""), ",");
  } catch {
    return null;
  }
  const names = new Map((header ?? []).map(column => [column, COLUMNS.get(column.trim().toLowerCase())]));
  const found = [...names.values()];
  if (!["origin", "username", "password"].every(name => found.includes(name))) {
    return null;
  }
  return rows.map(row => {
    const login = {};
    for (const [column, name] of names) {
      // Sign-ins in a window of the browser's have a realm. An empty one means a form in a page.
      if (name && (name !== "httpRealm" || row[column])) {
        login[name] = row[column];
      }
    }
    return login;
  });
}

/** Chrome also writes down passwords of Android apps, and websites where none is to be saved. */
function isUsable({ origin, password }) {
  return password && /^https?:$/.test(URL.parse(origin)?.protocol);
}

async function add(logins) {
  const usable = logins.filter(isUsable);
  const results = await LoginHelper.maybeImportLogins(usable);
  const count = (...kinds) => results.filter(({ result }) => kinds.includes(result)).length;
  const added = count("added", "modified");
  const known = count("no_change");
  return { added, known, leftOut: logins.length - added - known };
}

function describe({ added, known, leftOut }) {
  const said = [added ? `Added ${added} ${added === 1 ? "password" : "passwords"}.` : "No new passwords."];
  if (known) {
    said.push(`${known} ${known === 1 ? "was" : "were"} already saved for the same website and user name.`);
  }
  if (leftOut) {
    said.push(`${leftOut} ${leftOut === 1 ? "was" : "were"} left out: they belong to apps, or have no password or website.`);
  }
  return said.join(" ");
}
