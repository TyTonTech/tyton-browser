/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/**
 * The row between the toolbar and the page where a website's wishes appear: to show
 * notifications, to open a pop-up, to have its password saved... Unlike a dialog it doesn't
 * keep anyone from using the page. Each wish belongs to one tab.
 */
/**
 * How long a question takes no answer after it came into view, in ms. Otherwise a page could
 * make it appear just where the user is about to click.
 */
export const QUIET_TIME = 500;

export class RequestBar {
  #requests = new Map(); // tab -> its rows, oldest first
  #readyAt = 0;

  /** @param {BrowserWindow} tyton */
  constructor(tyton) {
    this.tyton = tyton;
    this.document = tyton.document;
    this.container = this.document.getElementById("requests");
    tyton.window.addEventListener("activate", () => this.cameIntoView());
  }

  cameIntoView() {
    this.#readyAt = this.tyton.window.performance.now() + QUIET_TIME;
  }

  /** Whether the questions that show take an answer now. */
  get ready() {
    return this.tyton.window.performance.now() >= this.#readyAt;
  }

  /**
   * @param {Tab} tab
   * @param {object} request
   * @param {string} request.id - A new request replaces the tab's older one with the same id.
   * @param {string} request.text
   * @param {[string, any][]} request.buttons - Each button's label and the answer it gives,
   *   or a function that makes the answer from the chosen place in the list of choices.
   *   The first button is the main one.
   * @param {string[]} [request.choices] - A list to choose from.
   * @param {boolean} [request.stays] - Whether it outlives the page, as when signing in
   *   leads to the next page.
   * @returns {Promise<any>} the answer, or null if there was none
   */
  ask(tab, { id, text, buttons, choices, stays = false }) {
    this.withdraw(tab, id);
    const template = this.document.getElementById("request-template");
    const row = this.document.importNode(template.content.firstElementChild, true);
    row.querySelector(".text").textContent = text;
    const answered = new Promise(resolve => {
      const close = row.querySelector(".close");
      close.addEventListener("click", () => resolve(null));
      const list = row.querySelector("select");
      list.hidden = !choices;
      list.append(...(choices ?? []).map(choice => new this.tyton.window.Option(choice)));
      for (const [label, answer] of buttons) {
        const button = this.document.createElement("button");
        button.textContent = label;
        button.classList.toggle("default", label === buttons[0][0]);
        button.addEventListener("click", () => {
          if (this.ready) {
            resolve(typeof answer === "function" ? answer(list.selectedIndex) : answer);
          }
        });
        close.before(button);
      }
      Object.assign(row, { requestId: id, stays, answer: resolve });
    });
    this.#requests.set(tab, [...(this.#requests.get(tab) ?? []), row]);
    this.container.append(row);
    this.showFor(this.tyton.tabs.active);
    return answered.then(answer => {
      row.remove();
      this.cameIntoView(); // another one may have moved up to its place
      const left = (this.#requests.get(tab) ?? []).filter(other => other !== row);
      if (left.length) {
        this.#requests.set(tab, left);
      } else {
        this.#requests.delete(tab);
      }
      return answer;
    });
  }

  withdraw(tab, id) {
    this.#requests.get(tab)?.find(row => row.requestId === id)?.answer(null);
  }

  /** The tab shows another page now, or none at all. */
  pageGone(tab, { closed = false } = {}) {
    for (const row of this.#requests.get(tab) ?? []) {
      if (closed || !row.stays) {
        row.answer(null);
      }
    }
  }

  showFor(tab) {
    const rows = this.#requests.get(tab) ?? [];
    for (const row of this.container.children) {
      row.hidden = !rows.includes(row);
    }
    if (rows.length) {
      this.cameIntoView();
    }
  }
}
