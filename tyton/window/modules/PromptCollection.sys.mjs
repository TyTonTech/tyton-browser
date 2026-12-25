/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/**
 * The questions the engine itself asks before it does something for a page. It calls these
 * functions from every process (see components.conf); the answers come from a dialog inside
 * the tab (Dialogs.sys.mjs).
 */

const { prompt } = Services;

/** The flags for two buttons with names of their own. */
const TWO_BUTTONS =
  prompt.BUTTON_TITLE_IS_STRING * prompt.BUTTON_POS_0 + prompt.BUTTON_TITLE_IS_STRING * prompt.BUTTON_POS_1;

export class PromptCollection {
  QueryInterface = ChromeUtils.generateQI(["nsIPromptCollection"]);

  /** Before closing or leaving a page that says it has unsaved changes. */
  async asyncBeforeUnloadCheck(browsingContext) {
    if (!browsingContext.ancestorsAreCurrent) {
      return true; // the page is already gone
    }
    return ask(browsingContext, {
      title: "Leave this page?",
      text: "What you entered here may be lost.",
      buttons: ["Leave", "Stay"],
      details: { inPermitUnload: true },
    });
  }

  /** Before loading a page again that came as the answer to a form. */
  confirmRepost(browsingContext) {
    return askAndWait(browsingContext, {
      title: "Send the form again?",
      text:
        "This page is the answer to a form you sent. Loading it again sends the form again, " +
        "which can repeat a search or an order.",
      buttons: ["Send again", "Cancel"],
    });
  }

  /** Before a page gets every file of a folder. */
  confirmFolderUpload(browsingContext, folder) {
    return askAndWait(browsingContext, {
      title: "Upload this folder?",
      text: `The website gets every file in "${folder}". Only do this if you trust it.`,
      buttons: ["Upload", "Cancel"],
      // Nobody should agree by accident: Cancel is chosen, and Upload works after a moment.
      flags: prompt.BUTTON_POS_1_DEFAULT + Ci.nsIPrompt.BUTTON_DELAY_ENABLE,
    });
  }
}

/** Resolves to whether the user chose the first button. */
async function ask(browsingContext, { title, text, buttons, flags = 0, details }) {
  const answer = await prompt.asyncConfirmEx(
    browsingContext,
    prompt.MODAL_TYPE_CONTENT,
    title,
    text,
    TWO_BUTTONS + flags,
    ...buttons,
    null,
    null,
    false,
    { fromBrowser: true, ...details }
  );
  return answer.QueryInterface(Ci.nsIPropertyBag2).get("buttonNumClicked") === 0;
}

/** For callers in the engine that can't wait for a promise. Everything else goes on meanwhile. */
function askAndWait(browsingContext, question) {
  let answer = null;
  ask(browsingContext, question).then(
    yes => (answer = yes),
    error => {
      console.error(error);
      answer = false;
    }
  );
  Services.tm.spinEventLoopUntilOrQuit("PromptCollection.askAndWait", () => answer !== null);
  return !!answer;
}
