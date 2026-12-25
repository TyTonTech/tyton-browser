/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/**
 * Takes the window to fullscreen together with a video or another part of a page. A page and
 * the frames inside it may run in different processes, so each of them is told in turn,
 * from the outermost in. The actors are Firefox's DOMFullscreenChild and DOMFullscreenParent;
 * this is the window's side of their conversation (Firefox: browser-fullScreenAndPointerLock.js).
 */
export class Fullscreen {
  /** @param {BrowserWindow} tyton */
  constructor(tyton) {
    this.tyton = tyton;
    this.window = tyton.window;
    this.root = this.window.document.documentElement;
  }

  enterDomFullscreen(page, actor) {
    const { document } = this.window;
    if (!document.fullscreenElement) {
      actor.requestOrigin = null;
      return;
    }
    if (page.isRemoteBrowser) {
      const [target, frame] = nextRecipient(actor, false);
      if (!target) {
        this.#giveUp(actor);
        return;
      }
      target.waitingForChildEnterFullscreen = true;
      target.sendAsyncMessage("DOMFullscreen:Entered", { remoteFrameBC: frame });
      if (frame) {
        return; // a frame on the way; the one that asked comes later
      }
    }
    if (this.tyton.tabs.active.page !== page || Services.focus.activeWindow !== this.window) {
      this.#giveUp(actor);
      return;
    }
    this.root.setAttribute("inDOMFullscreen", "true");
    this.tyton.closeFind();
  }

  /** Returns whether a page still has to answer before fullscreen has ended. */
  cleanupDomFullscreen(actor) {
    const [target, frame] = nextRecipient(actor, true);
    if (target) {
      target.waitingForChildExitFullscreen = true;
      target.sendAsyncMessage("DOMFullscreen:CleanUp", { remoteFrameBC: frame });
      if (frame) {
        return true;
      }
    }
    this.root.removeAttribute("inDOMFullscreen");
    this.tyton.requests.cameIntoView();
    return !!target;
  }

  /** Leaves fullscreen when another tab is shown. */
  exit() {
    if (this.window.document.fullscreenElement) {
      this.window.document.exitFullscreen();
    }
  }

  #giveUp(actor) {
    // Later, because the window can't leave fullscreen while it is still entering it.
    this.window.setTimeout(() => this.exit(), 0);
    actor.requestOrigin = null;
  }
}

/**
 * The actor to talk to next: the outermost frame between the window and the page that asked
 * for fullscreen that runs in another process, or that page itself.
 */
function nextRecipient(actor, useCache) {
  if (useCache) {
    for (let next = actor.nextMsgRecipient; next; next = next[0].nextMsgRecipient) {
      if (usable(next[0])) {
        return next;
      }
    }
  }
  if (actor.hasBeenDestroyed()) {
    return [null, null];
  }
  let child = actor.browsingContext;
  let parent = child.parent;
  while (
    parent?.currentWindowGlobal &&
    child.currentWindowGlobal?.osPid === parent.currentWindowGlobal.osPid
  ) {
    child = parent;
    parent = child.parent;
  }
  if (parent?.currentWindowGlobal && child.currentWindowGlobal) {
    const target = parent.currentWindowGlobal.getActor("DOMFullscreen");
    actor.nextMsgRecipient = [target, child];
    return usable(target) ? [target, child] : [null, null];
  }
  const target = actor.requestOrigin;
  return target && usable(target) ? [target, null] : [null, null];
}

function usable(actor) {
  return !actor.hasBeenDestroyed() && !!actor.windowContext && !actor.windowContext.isInBFCache;
}
