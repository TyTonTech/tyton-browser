/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/**
 * The ad blocker's rules that CSS can't express, such as "the card around a label that says
 * Ad". Runs beside a page, in its process, and is only loaded for pages that have such rules.
 *
 * A rule is { steps, action }. The steps lead from the page to elements: each one takes the
 * elements found so far, and gives others or fewer. shield/rust/src/selectors.rs makes them.
 */

const engine = Cc["@tyton/shield;1"].getService(Ci.nsITytonShield);

/** After a run, the page gets at least this many times as long for itself. */
const PAUSE = 10;

// ---- Steps ----

/** For a text: whether it is somewhere in another. For a /pattern/: whether that fits. */
function contains(text) {
  return pattern(text) ?? (other => other.includes(text));
}

function equals(text) {
  return pattern(text) ?? (other => other === text);
}

function pattern(text) {
  const [, source, flags] = /^\/(.+)\/([imsu]*)$/s.exec(text) ?? [];
  if (!source) {
    return null;
  }
  const regex = new RegExp(source, flags);
  return other => regex.test(other);
}

/** Takes `name="value"` apart. Each may be in quotes, and may be a /pattern/. */
function pair(argument) {
  const [, name, value] = /^("[^"]*"|\/(?:[^/\\]|\\.)*\/|[^=]*)(?:=(.*))?$/s.exec(argument);
  return [name, value].map(part => part?.replace(/^(["'])(.*)\1$/s, "$2"));
}

const keep = fits => nodes => nodes.filter(fits);

const keepByStyle = pseudo => argument => {
  const [, name, value] = /^\s*([\w-]+)\s*:\s*(.*?)\s*$/s.exec(argument);
  const fits = equals(value);
  return keep(node => fits(node.documentGlobal.getComputedStyle(node, pseudo).getPropertyValue(name)));
};

const STEPS = {
  css: selector => nodes => nodes.flatMap(node => [...select(node, selector)]),

  has(steps) {
    const inside = follow(steps, { nested: true });
    return keep(node => inside([node]).length);
  },

  not(steps) {
    const inside = follow(steps, { nested: true });
    return keep(node => !inside([node]).length);
  },

  "has-text"(text) {
    const fits = contains(text);
    return keep(node => fits(node.textContent ?? ""));
  },

  "matches-attr"(argument) {
    const [name, value] = pair(argument);
    const fitsName = equals(name);
    const fitsValue = value === undefined ? () => true : equals(value);
    return keep(node => [...node.attributes].some(({ name, value }) => fitsName(name) && fitsValue(value)));
  },

  "matches-css": keepByStyle(null),
  "matches-css-before": keepByStyle("::before"),
  "matches-css-after": keepByStyle("::after"),

  "matches-media": query => keep(node => node.documentGlobal.matchMedia(query).matches),

  "matches-path"(text) {
    const fits = contains(text);
    return keep(({ documentGlobal: { location } }) => fits(location.pathname + location.search));
  },

  /** Everything but the elements found, what is in them, and what they are in. */
  others: () => nodes => {
    const kept = new Set(nodes);
    const outermost = nodes.filter(node => {
      let around = node.parentElement;
      while (around && !kept.has(around)) {
        around = around.parentElement;
      }
      return !around;
    });
    for (let node of outermost) {
      while ((node = node.parentElement)) {
        kept.add(node);
      }
    }
    const others = new Set();
    for (let node of outermost) {
      for (; node.parentElement?.closest("body"); node = node.parentElement) {
        for (const beside of node.parentElement.children) {
          if (!kept.has(beside)) {
            others.add(beside);
          }
        }
      }
    }
    return [...others];
  },

  shadow: selector => nodes =>
    nodes.flatMap(node => [...(node.openOrClosedShadowRoot?.querySelectorAll(selector) ?? [])]),

  upward(argument) {
    const count = Number(argument);
    return nodes => [
      ...new Set(
        nodes
          .map(node => {
            if (!count) {
              return node.parentElement?.closest(argument);
            }
            for (let i = 0; node && i < count; i++) {
              node = node.parentElement;
            }
            return node;
          })
          .filter(Boolean)
      ),
    ];
  },

  "watch-attr": () => nodes => nodes, // see Page

  xpath: path => nodes =>
    nodes.flatMap(node => {
      const document = node.ownerDocument ?? node;
      const { XPathResult } = document.documentGlobal;
      const result = document.evaluate(path, node, null, XPathResult.ORDERED_NODE_SNAPSHOT_TYPE);
      return Array.from({ length: result.snapshotLength }, (_, i) => result.snapshotItem(i)).filter(
        found => found.nodeType === found.ELEMENT_NODE
      );
    }),
};

/**
 * The elements a selector leads to from another one: ` > a` to those in it, ` + a` to those
 * after it, and `:not(.b)` to itself, if it fits.
 */
function select(node, selector) {
  if (node.nodeType === node.DOCUMENT_NODE) {
    return node.querySelectorAll(selector);
  }
  if (/^\s+[^+~\s]/.test(selector)) {
    return node.querySelectorAll(`:scope${selector}`);
  }
  if (!/[\s>+~]/.test(selector.replace(/\([^)]*\)|\[[^\]]*\]/g, ""))) {
    return node.matches(selector) ? [node] : [];
  }
  if (!node.parentElement) {
    return [];
  }
  const place = [...node.parentElement.children].indexOf(node) + 1;
  return node.parentElement.querySelectorAll(`:scope > :nth-child(${place})${selector}`);
}

/** All steps in one. Throws if there is one that TyTon doesn't know. */
function follow(steps, { nested = false } = {}) {
  const all = steps.map(([name, argument], index) =>
    // In `:has(a)`, `a` is meant to be somewhere inside.
    STEPS[name](nested && name === "css" && !index ? ` ${argument}` : argument)
  );
  return nodes => all.reduce((found, step) => (found.length ? step(found) : found), nodes);
}

// ---- What happens to the elements found ----

const ACTIONS = {
  remove: () => element => element.remove(),

  "remove-attr"(argument) {
    const fits = equals(argument);
    return element => {
      for (const name of element.getAttributeNames()) {
        if (fits(name)) {
          element.removeAttribute(name);
        }
      }
    };
  },

  "remove-class"(argument) {
    const fits = equals(argument);
    return element => {
      const names = [...element.classList].filter(fits);
      if (names.length) {
        element.classList.remove(...names);
      }
    };
  },

  style(declarations) {
    const done = new WeakSet();
    return element => {
      if (!done.has(element)) {
        done.add(element);
        element.style.cssText += `;${declarations}`;
      }
    };
  },
};

/** The rules of one page. They run when something was added, before it is painted. */
class Page {
  #rules = new Set();
  #hidden = new Set();
  #planned = false;
  #cost = 0; // of the last run, in milliseconds
  #last = 0;

  constructor(document, rules) {
    this.document = document;
    this.view = document.defaultView;
    const attributes = new Set();
    for (const rule of rules) {
      const { steps, action } = JSON.parse(rule);
      try {
        this.#rules.add({ find: follow(steps), act: action && ACTIONS[action[0]](action[1]) });
      } catch (error) {
        continue; // meant for another version of the lists' language
      }
      for (const [name, argument] of steps) {
        if (name === "watch-attr") {
          argument.split(",").forEach(attribute => attributes.add(attribute.trim()));
        }
      }
    }
    new this.view.MutationObserver(() => this.#plan()).observe(document, {
      childList: true,
      subtree: true,
      ...(attributes.size && { attributeFilter: [...attributes] }),
    });
  }

  #plan() {
    if (this.#planned) {
      return;
    }
    this.#planned = true;
    const pause = this.#last + this.#cost * PAUSE - ChromeUtils.now();
    if (pause > 0) {
      this.view.setTimeout(() => this.#run(), pause);
    } else {
      this.view.requestAnimationFrame(() => this.#run()); // in hidden tabs, once they show
    }
  }

  #run() {
    const start = ChromeUtils.now();
    this.#planned = false;
    const hidden = new Set();
    for (const rule of this.#rules) {
      try {
        const found = rule.find([this.document]);
        found.forEach(rule.act ?? (element => hidden.add(element)));
      } catch (error) {
        this.#rules.delete(rule); // such as a selector that isn't valid
      }
    }
    for (const element of this.#hidden) {
      if (!hidden.has(element)) {
        engine.setHidden(element, false);
      }
    }
    for (const element of hidden) {
      if (!this.#hidden.has(element)) {
        engine.setHidden(element, true);
      }
    }
    this.#hidden = hidden;
    this.#last = ChromeUtils.now();
    this.#cost = this.#last - start;
  }
}

export const ShieldRules = {
  /**
   * @param {Document} document - A page that has just begun.
   * @param {string[]} rules - In JSON.
   */
  start(document, rules) {
    new Page(document, rules);
  },
};
