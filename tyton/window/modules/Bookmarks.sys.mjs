/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/**
 * Bookmarks: an ordered list of pages in a small JSON file, in the format of the first TyTon
 * Browser, whose file a new profile starts with. All windows share this list.
 */

/** Larger site icons aren't kept, so the file stays small. */
const MAX_ICON = 32 * 1024;

export const Bookmarks = {
  /** @type {{ title: string, url: string, icon: string }[]} */
  items: [],
  showBar: true,
  file: PathUtils.join(PathUtils.profileDir, "bookmarks.json"),
  listeners: new Set(),

  async load() {
    this.ready ??= this.read();
    return this.ready;
  },

  async read() {
    let text;
    try {
      if (!(await IOUtils.exists(this.file))) {
        await IOUtils.copy(fileOfFirstTyton(), this.file);
      }
      text = await IOUtils.readUTF8(this.file);
    } catch (error) {
      return; // no bookmarks yet
    }
    try {
      const saved = JSON.parse(text);
      this.items = saved.bookmarks
        .filter(item => typeof item.url === "string")
        .map(({ title, url, icon }) => ({
          title: title || url,
          url,
          icon: icon ?? "",
        }));
      this.showBar = saved.show_bar !== false;
      this.changed(false);
    } catch (error) {
      // Not readable as bookmarks: set it aside, so saving doesn't destroy it.
      console.error("The bookmarks file is damaged", error);
      await IOUtils.move(this.file, `${this.file}.damaged`);
    }
  },

  get barVisible() {
    return this.showBar && !!this.items.length;
  },

  has(url) {
    return this.items.some(item => item.url === url);
  },

  /** Adds the page, or removes it if it is a bookmark already. */
  toggle({ title, url, icon }) {
    if (this.has(url)) {
      this.items = this.items.filter(item => item.url !== url);
    } else {
      this.items.push({
        title: title || url,
        url,
        icon: icon && icon.length <= MAX_ICON ? icon : "",
      });
    }
    this.changed();
  },

  remove(index) {
    this.items.splice(index, 1);
    this.changed();
  },

  rename(index, title) {
    this.items[index].title = title;
    this.changed();
  },

  move(from, to) {
    this.items.splice(to, 0, ...this.items.splice(from, 1));
    this.changed();
  },

  toggleBar() {
    this.showBar = !this.showBar;
    this.changed();
  },

  /** Keeps a bookmark's icon up to date when its page is visited. */
  setIcon(url, icon) {
    const item = this.items.find(bookmark => bookmark.url === url);
    if (item && icon && icon !== item.icon && icon.length <= MAX_ICON) {
      item.icon = icon;
      this.changed();
    }
  },

  changed(save = true) {
    for (const listener of this.listeners) {
      listener();
    }
    if (save) {
      IOUtils.writeJSON(
        this.file,
        { show_bar: this.showBar, bookmarks: this.items },
        { tmpPath: `${this.file}.tmp` }
      ).catch(error => console.error("Couldn't save the bookmarks", error));
    }
  },
};

/** The first TyTon Browser ran on Microsoft's engine, with its files in a place of its own. */
function fileOfFirstTyton() {
  return PathUtils.join(Services.env.get("LOCALAPPDATA"), "PersonalBrowser", "bookmarks.json");
}
