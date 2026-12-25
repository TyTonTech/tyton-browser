/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/** Brings questions from a page to its tab. The engine calls it by this name (Prompter). */
export class PromptParent extends JSWindowActorParent {
  gone = new AbortController();

  receiveMessage({ name, data: args }) {
    const page = this.browsingContext.top.embedderElement;
    const tyton = page?.documentGlobal?.tyton;
    const tab = tyton?.tabs.forPage(page);
    if (name !== "Prompt:Open" || !tab || !this.windowContext.isActiveInTab) {
      return undefined;
    }
    return tyton.dialogs.ask(tab, args, this.gone.signal);
  }

  didDestroy() {
    this.gone.abort();
  }
}
