/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/**
 * Questions from pages and from the engine (alert, confirm, prompt, sign-in, "leave this
 * page?"), shown inside the tab they belong to. The rest of the window keeps working.
 *
 * `args` is the engine's description of the question (toolkit/components/prompts,
 * CommonDialog). The answer is written into the same object.
 */

/** How long a risky answer can't be given yet, in ms, so that nobody gives it by accident. */
const RISKY_DELAY = 1000;

const FIELDS = {
  prompt: ["value"],
  promptUserAndPass: ["user", "pass"],
  promptPassword: ["pass"],
};

export class Dialogs {
  #open = new Map(); // tab -> its dialogs, newest last

  /** @param {BrowserWindow} tyton */
  constructor(tyton) {
    this.tyton = tyton;
    this.document = tyton.document;
    this.container = this.document.getElementById("pages");
  }

  /**
   * @param {Tab} tab
   * @param {object} args
   * @param {AbortSignal} signal - Aborted when the page that asks goes away.
   * @returns {Promise<object>} args with the answer
   */
  async ask(tab, args, signal) {
    if (args.inPermitUnload) {
      this.tyton.tabs.show(tab); // the user is closing it, so its question comes first
    }
    const layer = this.#build(args);
    const dialogs = this.#open.get(tab) ?? [];
    this.#open.set(tab, [...dialogs, layer]);
    this.container.append(layer);
    const { page } = tab;
    page?.enterModalState();
    tab.asking = true;
    this.showFor(this.tyton.tabs.active);
    this.tyton.toolbar.showTab(tab);

    const button = await new Promise(resolve => {
      layer.answer = resolve;
      signal.addEventListener("abort", () => resolve(null), { once: true });
    });

    this.#open.set(tab, this.#open.get(tab).filter(other => other !== layer));
    layer.remove();
    page?.maybeLeaveModalState?.();
    if (!this.#open.get(tab).length) {
      this.#open.delete(tab);
      tab.asking = false;
      this.tyton.toolbar.showTab(tab);
    }
    if (tab === this.tyton.tabs.active) {
      this.showFor(tab);
      this.tyton.focusPage();
    }
    if (button === null) {
      return { ...args, ok: false, promptAborted: true };
    }
    return this.#answer(layer, args, button);
  }

  /** Shows only the newest question of this tab. */
  showFor(tab) {
    const newest = this.#open.get(tab)?.at(-1);
    for (const layer of this.container.querySelectorAll(".dialog-layer")) {
      layer.hidden = layer !== newest;
    }
    newest?.querySelector("[autofocus]").focus();
  }

  #answer(layer, args, button) {
    const answer = { ...args, ok: button === 0, buttonNumClicked: button };
    const check = layer.querySelector(".check input");
    if (check) {
      answer.checked = check.checked;
    }
    if (answer.ok) {
      for (const name of FIELDS[args.promptType] ?? []) {
        answer[name] = layer.querySelector(`[name=${name}]`).value;
      }
    }
    return answer;
  }

  #build(args) {
    const template = this.document.getElementById("dialog-template");
    const layer = this.document.importNode(template.content.firstElementChild, true);
    const form = layer.querySelector("form");
    form.querySelector(".from").textContent = whoAsks(args);
    form.querySelector(".text").textContent = args.text ?? "";
    form.querySelector(".insecure").hidden = !args.isInsecureAuth;

    const fields = FIELDS[args.promptType] ?? [];
    for (const label of form.querySelectorAll(".field")) {
      const input = label.querySelector("input");
      if (fields.includes(input.name)) {
        input.value = args[input.name] ?? "";
      } else {
        label.remove();
      }
    }

    const check = form.querySelector(".check");
    if (args.checkLabel) {
      check.querySelector("input").checked = !!args.checked;
      check.querySelector("span").textContent = args.checkLabel;
    } else {
      check.remove();
    }

    // Button 0 is OK, 1 is Cancel, and 2 is an extra one.
    const labels = [args.button0Label, args.button1Label, args.button2Label];
    if (args.promptType !== "confirmEx") {
      labels[0] ??= "OK";
      labels[1] ??= args.promptType.startsWith("alert") ? undefined : "Cancel";
    }
    const buttons = form.querySelector(".buttons");
    for (const number of [2, 1, 0]) {
      if (labels[number]) {
        const button = this.document.createElement("button");
        button.type = "button";
        button.textContent = labels[number].replace(/&(?=\S)/, "");
        button.addEventListener("click", () => layer.answer(number));
        buttons.append(button);
        if (number === (args.defaultButtonNum ?? 0)) {
          button.classList.add("default");
        }
        if (number === 0 && args.enableDelay) {
          button.disabled = true;
          this.tyton.window.setTimeout(() => (button.disabled = false), RISKY_DELAY);
        }
      }
    }
    const first = form.querySelector(".field input") ?? form.querySelector(".default") ?? buttons.lastElementChild;
    first.setAttribute("autofocus", "");
    if (first.localName === "input") {
      first.addEventListener("focus", () => first.select(), { once: true });
    }

    const cancel = labels[1] ? 1 : 0;
    form.addEventListener("submit", event => event.preventDefault());
    form.addEventListener("keydown", event => {
      if (event.key === "Enter" && event.target.localName === "input") {
        event.preventDefault();
        layer.answer(args.defaultButtonNum ?? 0);
      } else if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        layer.answer(cancel);
      } else if (event.key === "Tab" && !event.ctrlKey) {
        keepInside(form, event);
      }
    });
    return layer;
  }
}

/** The website that asks, so that a page can't pretend to be someone else, or TyTon's own question. */
function whoAsks({ title, authOrigin, promptPrincipal, fromBrowser, inPermitUnload }) {
  if (authOrigin) {
    return `Sign in to ${authOrigin}`;
  }
  if (promptPrincipal && !promptPrincipal.isSystemPrincipal && !fromBrowser && !inPermitUnload) {
    const host = promptPrincipal.isNullPrincipal ? "" : promptPrincipal.hostPort;
    return host ? `${host} says` : "This page says";
  }
  return title ?? "";
}

/** Tab goes round the dialog's own fields and buttons. */
function keepInside(form, event) {
  const stops = [...form.querySelectorAll("input, button")];
  const next = stops.indexOf(event.target) + (event.shiftKey ? -1 : 1);
  if (next < 0 || next >= stops.length) {
    event.preventDefault();
    stops.at(event.shiftKey ? -1 : 0).focus();
  }
}
