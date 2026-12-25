/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/**
 * A page doesn't react to anything while one of its scripts runs. When somebody clicks or
 * types there in vain, the engine reports it after a while (dom.max_script_run_time), again
 * and again, until the script is done.
 */

const ID = "busy";
const asked = new WeakSet(); // the tabs whose present trouble was already brought up

export const BusyPages = {
  observe(report, topic) {
    const page = report.QueryInterface(Ci.nsIHangReport).scriptBrowser;
    const tyton = page?.documentGlobal?.tyton;
    const tab = tyton?.tabs.forPage(page);
    if (!tab) {
      return;
    }
    if (topic === "clear-hang-report") {
      asked.delete(tab);
      tyton.requests.withdraw(tab, ID);
    } else if (!asked.has(tab)) {
      asked.add(tab);
      tyton.requests
        .ask(tab, {
          id: ID,
          text: "This page isn't responding because one of its scripts is still running.",
          buttons: [["Stop the script", true]],
        })
        .then(stop => stop && report.terminateScript())
        .catch(console.error);
    }
  },
};
