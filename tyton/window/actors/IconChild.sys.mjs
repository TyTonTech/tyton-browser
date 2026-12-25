/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/** Tells the window which icon a page has. */

/** Icons are redrawn at this size, so the window only ever gets a small PNG picture. */
const ICON_SIZE = 32;

export class IconChild extends JSWindowActorChild {
  handleEvent() {
    // Only the page itself has an icon in its tab, not the frames inside it. And pages tend
    // to add several icons one after another, so it waits until they are done.
    if (this.queued || this.browsingContext !== this.browsingContext.top) {
      return;
    }
    this.queued = true;
    this.contentWindow.setTimeout(() => {
      this.queued = false;
      this.findIcon();
    }, 100);
  }

  didDestroy() {
    this.request?.abort();
  }

  async findIcon() {
    const { document } = this;
    if (!/^https?:$/.test(document?.location?.protocol)) {
      return;
    }
    const url = bestIcon(document) ?? new URL("/favicon.ico", document.location.href).href;
    if (url === this.url) {
      return;
    }
    this.url = url;
    this.request?.abort();
    const request = (this.request = new AbortController());
    let icon = "";
    try {
      const { bytes, type } = await fetchIcon(document, url, request.signal);
      icon = await redraw(document.defaultView, bytes, type);
    } catch (error) {
      // No icon, or not a picture: the tab shows the general one.
    }
    if (!request.signal.aborted) {
      try {
        this.sendAsyncMessage("Icon", { icon });
      } catch (error) {
        // The page is closing, which nothing says beforehand in every case.
      }
    }
  }
}

/** The address of the icon closest to the size it is shown at, or undefined. */
function bestIcon(document) {
  let best;
  let bestScore = -Infinity;
  for (const link of document.querySelectorAll('head > link[rel~="icon" i][href]')) {
    if (link.relList.contains("mask-icon")) {
      continue;
    }
    const size = Math.max(0, ...[...link.sizes].map(value => parseInt(value) || 0));
    // The right size or a little bigger is best; a drawing (SVG) fits any size.
    const score = link.type === "image/svg+xml" ? 50 : size ? 100 - Math.abs(size - ICON_SIZE) : 0;
    if (score > bestScore) {
      bestScore = score;
      best = link.href;
    }
  }
  return best;
}

/** Loads the icon the way the page itself would, with its cookies and rules. */
function fetchIcon(document, url, signal) {
  const channel = Services.io.newChannelFromURI(
    Services.io.newURI(url),
    document,
    document.nodePrincipal,
    document.nodePrincipal,
    Ci.nsILoadInfo.SEC_ALLOW_CROSS_ORIGIN_INHERITS_SEC_CONTEXT |
      Ci.nsILoadInfo.SEC_ALLOW_CHROME |
      Ci.nsILoadInfo.SEC_DISALLOW_SCRIPT,
    Ci.nsIContentPolicy.TYPE_INTERNAL_IMAGE_FAVICON
  );
  channel.loadFlags |= Ci.nsIRequest.LOAD_BACKGROUND;
  channel.loadGroup = document.documentLoadGroup;
  signal.addEventListener("abort", () => channel.cancel(Cr.NS_BINDING_ABORTED), { once: true });
  return new Promise((resolve, reject) => {
    const listener = Cc["@mozilla.org/network/stream-loader;1"].createInstance(Ci.nsIStreamLoader);
    listener.init({
      onStreamComplete(_loader, _context, status, _length, bytes) {
        if (!Components.isSuccessCode(status) || !bytes.length) {
          reject(new Error("no icon"));
        } else if (channel instanceof Ci.nsIHttpChannel && !channel.requestSucceeded) {
          reject(new Error("no icon"));
        } else {
          resolve({ bytes: new Uint8Array(bytes), type: channel.contentType });
        }
      },
    });
    channel.asyncOpen(listener);
  });
}

/** Draws the icon again as a small PNG picture. */
async function redraw(window, bytes, type) {
  const blob = new window.Blob([Cu.cloneInto(bytes, window)], Cu.cloneInto({ type }, window));
  const picture = await decode(window, blob);
  // A drawing without a size of its own fills the space.
  const width = picture.naturalWidth || picture.width || ICON_SIZE;
  const height = picture.naturalHeight || picture.height || ICON_SIZE;
  const scale = ICON_SIZE / Math.max(width, height);
  const canvas = window.document.createElement("canvas");
  canvas.width = canvas.height = ICON_SIZE;
  const context = canvas.getContext("2d");
  context.imageSmoothingQuality = "high";
  context.drawImage(
    picture,
    (ICON_SIZE - width * scale) / 2,
    (ICON_SIZE - height * scale) / 2,
    width * scale,
    height * scale
  );
  return canvas.toDataURL("image/png");
}

async function decode(window, blob) {
  if (blob.type !== "image/svg+xml") {
    return window.createImageBitmap(blob);
  }
  const url = window.URL.createObjectURL(blob);
  try {
    const image = new window.Image();
    image.src = url;
    await image.decode();
    return image;
  } finally {
    window.URL.revokeObjectURL(url);
  }
}
