/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/**
 * The engine asks this object (window.browserDOMWindow) where to put a page that a link or a
 * script wants to open, or that another program opens. Pop-ups with a size of their own
 * don't come here: the engine opens a window for them.
 */
export class PageOpener {
  QueryInterface = ChromeUtils.generateQI(["nsIBrowserDOMWindow"]);

  /** @param {BrowserWindow} tyton */
  constructor(tyton) {
    this.tyton = tyton;
  }

  get tabCount() {
    return this.tyton.tabs.list.length;
  }

  canClose() {
    return true;
  }

  createContentWindow(_uri, info, where, flags, principal, policy) {
    return this.#open(null, info, where, flags, principal, policy)?.browsingContext ?? null;
  }

  openURI(uri, info, where, flags, principal, policy) {
    return this.#open(uri, info, where, flags, principal, policy)?.browsingContext ?? null;
  }

  createContentWindowInFrame(_uri, params, where, _flags, name) {
    return this.#openInTab(null, { ...pick(params), where, name });
  }

  openURIInFrame(uri, params, where, _flags, name) {
    return this.#openInTab(uri, { ...pick(params), where, name });
  }

  #open(uri, openWindowInfo, where, flags, triggeringPrincipal, policyContainer) {
    const external = !!(flags & Ci.nsIBrowserDOMWindow.OPEN_EXTERNAL);
    if (external && uri?.schemeIs("chrome")) {
      return null;
    }
    if (where === Ci.nsIBrowserDOMWindow.OPEN_CURRENTWINDOW && uri) {
      const { tabs } = this.tyton;
      tabs.load(tabs.active, uri.spec, { triggeringPrincipal, policyContainer });
      return tabs.active.page;
    }
    return this.#openInTab(uri, { openWindowInfo, triggeringPrincipal, policyContainer, where, external });
  }

  #openInTab(uri, { openWindowInfo, openerBrowser, triggeringPrincipal, policyContainer, referrerInfo, where, name, external }) {
    const { tabs, window } = this.tyton;
    if (where === Ci.nsIBrowserDOMWindow.OPEN_PRINT_BROWSER) {
      return window.PrintUtils.handleStaticCloneCreatedForPrint(openWindowInfo); // a copy of the page, to print
    }
    const openerPage = openerBrowser ?? openWindowInfo?.parent?.top.embedderElement;
    const tab = tabs.open({
      url: uri?.spec ?? "",
      load: { triggeringPrincipal, policyContainer, referrerInfo },
      opener: openerPage ? tabs.forPage(openerPage) : null,
      background: where === Ci.nsIBrowserDOMWindow.OPEN_NEWTAB_BACKGROUND,
      openWindowInfo,
      name,
    });
    if (external) {
      window.focus();
    }
    return tab.page;
  }
}

function pick({ openWindowInfo, openerBrowser, triggeringPrincipal, policyContainer, referrerInfo }) {
  return { openWindowInfo, openerBrowser, triggeringPrincipal, policyContainer, referrerInfo };
}
