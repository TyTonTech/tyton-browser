/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/**
 * What tyton.exe was started with. While TyTon runs, a second start (a link in another
 * program, a file in the folder view) hands its command line over to the first and ends.
 */

import { App } from "resource://tyton/modules/App.sys.mjs";
import { Session } from "resource://tyton/modules/Session.sys.mjs";
import { toAddress } from "resource://tyton/modules/Address.sys.mjs";

export class CommandLine {
  QueryInterface = ChromeUtils.generateQI(["nsICommandLineHandler"]);
  helpInfo = "  <address or file>  Opens it, in the running window if there is one.\n";

  handle(commandLine) {
    commandLine.preventDefault = true;
    const tabs = addressesIn(commandLine).map(url => ({ url }));
    if (commandLine.state === commandLine.STATE_INITIAL_LAUNCH) {
      const [first = { tabs: [] }, ...others] = Session.takeLast();
      if (tabs.length) {
        first.active = first.tabs.length;
      }
      others.forEach(window => App.openWindow(window));
      App.openWindow({ ...first, tabs: [...first.tabs, ...tabs] });
      return;
    }
    const running = Services.wm.getMostRecentWindow("navigator:browser");
    if (running && tabs.length) {
      running.tyton.openFromOutside(tabs);
    } else {
      App.openWindow({ tabs });
    }
  }
}

function addressesIn(commandLine) {
  // Windows hands a link over as -osint -url <link>.
  commandLine.handleFlag("osint", false);
  const texts = [];
  for (let text; (text = commandLine.handleFlagWithParam("url", false)); ) {
    texts.push(text);
  }
  for (let index = 0; index < commandLine.length; index++) {
    const text = commandLine.getArgument(index);
    if (!text.startsWith("-")) {
      texts.push(text);
    }
  }
  return (
    texts
      .map(text => fileAddress(commandLine, text) ?? toAddress(text))
      // The browser's own pages may do anything, so other programs can't open them.
      .filter(url => url && !/^chrome:/i.test(url))
  );
}

/** The address of a file, given with its path or by its name in the folder of the other program. */
function fileAddress(commandLine, text) {
  try {
    const file = commandLine.resolveFile(text);
    return file.exists() ? Services.io.newFileURI(file).spec : null;
  } catch {
    return null; // a website's address isn't a possible file name
  }
}
