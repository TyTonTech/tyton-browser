/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/**
 * The downloads button and its list. The engine downloads the files and remembers them
 * (toolkit/components/downloads); all windows show the same list.
 */

import { Vpn } from "resource://tyton/modules/Vpn.sys.mjs";

const lazy = {};
ChromeUtils.defineESModuleGetters(lazy, {
  DownloadUtils: "resource://gre/modules/DownloadUtils.sys.mjs",
  Downloads: "resource://gre/modules/Downloads.sys.mjs",
});

export class DownloadPanel {
  #rows = new Map(); // download -> its row
  #speeds = new WeakMap(); // download -> seconds left, for a calm estimate

  /** @param {BrowserWindow} tyton */
  constructor(tyton) {
    this.tyton = tyton;
    this.document = tyton.document;
    const $ = id => this.document.getElementById(id);
    this.button = $("downloads");
    this.panel = $("download-panel");
    this.list = $("download-list");
    this.progress = $("downloads-progress");
    this.button.addEventListener("click", () => this.panel.togglePopover());
    this.panel.addEventListener("toggle", ({ newState }) => {
      if (newState === "open") {
        this.button.classList.remove("unseen");
      }
    });
    $("open-download-folder").addEventListener("click", async () => {
      const folder = await lazy.Downloads.getPreferredDownloadsDirectory();
      await IOUtils.makeDirectory(folder, { createAncestors: true });
      new (Components.Constructor("@mozilla.org/file/local;1", "nsIFile", "initWithPath"))(folder).launch();
    });
  }

  /** Starts to follow the engine's list. Done late, because it isn't needed to show a page. */
  async start() {
    this.downloads = await lazy.Downloads.getList(lazy.Downloads.ALL);
    await this.downloads.addView(this);
  }

  stop() {
    this.downloads?.removeView(this);
  }

  open() {
    this.button.hidden = false;
    this.panel.showPopover();
  }

  // ---- Called by the engine's list ----

  onDownloadAdded(download) {
    const template = this.document.getElementById("download-template");
    const row = this.document.importNode(template.content.firstElementChild, true);
    row.querySelector(".open").addEventListener("click", () => {
      if (download.succeeded) {
        // Pages of PDFs are shown in a tab, everything else by the system's program for it.
        const { path } = download.target;
        if (/\.pdf$/i.test(path)) {
          this.tyton.tabs.open({ url: PathUtils.toFileURI(path) });
        } else {
          download.launch().catch(console.error);
        }
        this.panel.hidePopover();
      }
    });
    row.querySelector(".folder").addEventListener("click", () => download.showContainingDirectory().catch(console.error));
    row.querySelector(".again").addEventListener("click", () => {
      Vpn.prepareAgain(download);
      download.start().catch(() => {});
    });
    row.querySelector(".remove").addEventListener("click", () => this.#remove(download));
    this.#rows.set(download, row);
    this.list.prepend(row);
    this.onDownloadChanged(download);
  }

  onDownloadChanged(download) {
    const row = this.#rows.get(download);
    const { succeeded, stopped, canceled, error } = download;
    const done = succeeded;
    const busy = !stopped;
    if (busy && !row.classList.contains("busy")) {
      this.button.hidden = false;
    }
    if (row.classList.contains("busy") && done && !this.panel.matches(":popover-open")) {
      this.button.classList.add("unseen");
    }
    row.classList.toggle("busy", busy);
    row.classList.toggle("done", done);
    row.classList.toggle("failed", stopped && !done);
    row.querySelector(".title").textContent = PathUtils.filename(download.target.path);
    row.querySelector(".state").textContent = this.#stateOf(download, { canceled, error });
    const bar = row.querySelector("progress");
    if (download.hasProgress) {
      bar.value = download.progress;
    } else {
      bar.removeAttribute("value");
    }
    row.querySelector(".remove").title = busy ? "Stop" : "Remove from the list";
    this.#showProgress();
  }

  onDownloadRemoved(download) {
    this.#rows.get(download)?.remove();
    this.#rows.delete(download);
    this.#showProgress();
  }

  // ---- Showing ----

  #stateOf(download, { canceled, error }) {
    if (download.succeeded) {
      const [size, unit] = lazy.DownloadUtils.convertByteUnits(download.target.size);
      return `${size} ${unit} from ${sourceOf(download)}`;
    }
    if (error?.becauseBlocked) {
      return "Stopped, because it may harm your computer";
    }
    if (canceled) {
      return "Stopped";
    }
    if (error) {
      return "Didn't finish";
    }
    const total = download.hasProgress ? download.totalBytes : -1;
    const [text, left] = lazy.DownloadUtils.getDownloadStatus(
      download.currentBytes,
      total,
      download.speed,
      this.#speeds.get(download) ?? Infinity
    );
    this.#speeds.set(download, left);
    return text;
  }

  /** The button shows how far all running downloads are together. */
  #showProgress() {
    let done = 0;
    let total = 0;
    let busy = false;
    for (const download of this.#rows.keys()) {
      if (!download.stopped) {
        busy = true;
        done += download.currentBytes;
        total += download.hasProgress ? download.totalBytes : download.currentBytes;
      }
    }
    this.button.classList.toggle("busy", busy);
    this.progress.value = total ? done / total : 0;
  }

  async #remove(download) {
    if (download.stopped) {
      await this.downloads.remove(download);
    } else {
      await download.cancel();
      await download.removePartialData();
    }
  }
}

function sourceOf({ source }) {
  // A file that a page made itself has an address such as blob:https://example.com/1234.
  const url = URL.parse(source.url.replace(/^blob:/, ""));
  return url?.host || source.url.slice(0, 60);
}
