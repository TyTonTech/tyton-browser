/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/** Tells the window what was right-clicked in a page. */

const LONGEST_TEXT = 200;
const MOST_SUGGESTIONS = 5;

const lazy = {};
ChromeUtils.defineESModuleGetters(lazy, {
  BrowserUtils: "resource://gre/modules/BrowserUtils.sys.mjs",
  InlineSpellChecker: "resource://gre/modules/InlineSpellChecker.sys.mjs",
  SpellCheckHelper: "resource://gre/modules/InlineSpellChecker.sys.mjs",
});

export class MenuChild extends JSWindowActorChild {
  async handleEvent(event) {
    if (event.defaultPrevented) {
      return; // the page shows a menu of its own
    }
    const target = event.composedTarget;
    const element = target.nodeType === 1 ? target : target.flattenedTreeParentNode;
    if (!element) {
      return;
    }
    const window = element.documentGlobal;
    const [linkUrl, link] = lazy.BrowserUtils.hrefAndLinkNodeForClickEvent(event) ?? [];
    const image = element instanceof window.HTMLImageElement ? element : null;
    const media = element instanceof window.HTMLMediaElement ? element : null;
    const editFlags = lazy.SpellCheckHelper.isEditable(element, window);
    const editable = !!(
      editFlags & (lazy.SpellCheckHelper.EDITABLE | lazy.SpellCheckHelper.CONTENTEDITABLE)
    );
    this.target = Cu.getWeakReference(element);
    this.spelling = editable ? spellingAt(event, element, window) : null;
    event.preventDefault();
    const facts = {
      x: event.screenX,
      y: event.screenY,
      frame: this.browsingContext !== this.browsingContext.top,
      link: linkUrl
        ? {
            url: linkUrl,
            text: (link?.textContent ?? "").trim().slice(0, LONGEST_TEXT),
            noReferrer: !!link?.relList?.contains("noreferrer"),
          }
        : null,
      image: image?.currentSrc || image?.src || "",
      media: media
        ? {
            url: media.currentSrc,
            video: media.localName === "video",
            paused: media.paused,
            muted: media.muted,
            loop: media.loop,
            controls: media.controls,
          }
        : null,
      editable,
      password: element.type === "password",
      selection: editable ? "" : String(window.getSelection() ?? "").trim().slice(0, LONGEST_TEXT),
      hasSelection: editable
        ? element.selectionStart !== element.selectionEnd || !!String(window.getSelection() ?? "")
        : !!String(window.getSelection() ?? "").trim(),
    };
    if (this.spelling?.overMisspelling) {
      const word = this.spelling.mMisspelling;
      const checker = this.spelling.mInlineSpellChecker.spellChecker;
      facts.misspelled = { word, suggestions: await checker.suggest(word, MOST_SUGGESTIONS).catch(() => []) };
    }
    this.sendAsyncMessage("Menu", facts);
  }

  /** Does what was picked in the menu. */
  receiveMessage({ name, data }) {
    switch (name) {
      case "Media":
        this.#control(data.action);
        break;
      case "Correct":
        this.spelling.replaceMisspelling(data.word);
        break;
      case "CheckAgain":
        this.spelling.mInlineSpellChecker.enableRealTimeSpell = true;
        break;
    }
  }

  #control(action) {
    const media = this.target?.get();
    if (!media?.isConnected || !media.localName?.match(/^(video|audio)$/)) {
      return;
    }
    switch (action) {
      case "play":
        media.paused ? media.play() : media.pause();
        break;
      case "mute":
        media.muted = !media.muted;
        break;
      case "loop":
        media.loop = !media.loop;
        break;
      case "controls":
        media.controls = !media.controls;
        break;
      case "picture-in-picture": {
        const { CustomEvent, windowUtils } = this.contentWindow;
        const detail = { reason: "ContextMenu" };
        windowUtils.dispatchEventToChromeOnly(media, new CustomEvent("MozTogglePictureInPicture", { bubbles: true, detail }));
        break;
      }
    }
  }
}

/** The engine's helper for the word under the mouse. */
function spellingAt(event, element, window) {
  const editor = element.editor ?? window.docShell.editingSession.getEditorForWindow(window);
  const spelling = new lazy.InlineSpellChecker(editor);
  spelling.initFromEvent(event.rangeParent, event.rangeOffset);
  return spelling;
}
