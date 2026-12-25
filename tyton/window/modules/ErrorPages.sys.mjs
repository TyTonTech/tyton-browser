/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/**
 * Pages that the engine shows in place of a website, but leaves to the browser around it.
 * It only knows them by name, such as about:certerror.
 */
const PAGES = {
  // A website with a bad certificate. The engine has a page for that itself.
  certerror: "chrome://global/content/aboutNetError.html",
  // A website that the shield knows as harmful. The window says so, on top of this page.
  blocked: "chrome://tyton/content/stopped.html",
};

export class ErrorPages {
  QueryInterface = ChromeUtils.generateQI(["nsIAboutModule"]);

  getURIFlags() {
    const { ALLOW_SCRIPT, HIDE_FROM_ABOUTABOUT, URI_IS_ERROR_PAGE, URI_SAFE_FOR_UNTRUSTED_CONTENT } = Ci.nsIAboutModule;
    return ALLOW_SCRIPT | HIDE_FROM_ABOUTABOUT | URI_IS_ERROR_PAGE | URI_SAFE_FOR_UNTRUSTED_CONTENT;
  }

  getChromeURI(uri) {
    const [name] = uri.filePath.split(/[?#]/);
    return Services.io.newURI(PAGES[name]);
  }

  newChannel(uri, loadInfo) {
    const channel = Services.io.newChannelFromURIWithLoadInfo(this.getChromeURI(uri), loadInfo);
    channel.originalURI = uri;
    return channel;
  }
}
