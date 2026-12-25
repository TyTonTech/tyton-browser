/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/**
 * Lets a new window's website be asked before the window shows itself. A request needs this thread
 * once more on its way out, and showing a window for the first time keeps the thread busy for
 * about 40 ms.
 */

import { setTimeout } from "resource://gre/modules/Timer.sys.mjs";

const LONGEST_WAIT_MS = 10;

export const FirstRequest = {
  /** Holds back the document's load event, and with it the window, until its page's request is out. */
  letOut(document) {
    const activity = Cc["@mozilla.org/network/http-activity-distributor;1"].getService(
      Ci.nsIHttpActivityDistributor
    );
    let waiting = true;
    const goOn = () => {
      if (waiting) {
        waiting = false;
        activity.removeObserver(observer);
        document.blockUnblockOnload(false);
      }
    };
    const observer = {
      QueryInterface: ChromeUtils.generateQI(["nsIHttpActivityObserver"]),
      observeActivity(channel, _type, step) {
        if (
          step === Ci.nsIHttpActivityObserver.ACTIVITY_SUBTYPE_REQUEST_HEADER &&
          channel.QueryInterface(Ci.nsIHttpChannel).isMainDocumentChannel
        ) {
          goOn();
        }
      },
      observeConnectionActivity() {},
    };
    document.blockUnblockOnload(true);
    activity.addObserver(observer);
    setTimeout(goOn, LONGEST_WAIT_MS);
  },
};
