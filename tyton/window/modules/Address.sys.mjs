/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/**
 * Turns what is typed into the address bar into something to load. Text that looks like
 * an address is loaded directly (with https:// if no scheme is given); anything else
 * becomes a web search.
 */

/** What a new window shows. */
export const HOME_URL = "https://www.google.com/";

/** Where searches go. The typed text is appended, percent-encoded. */
const SEARCH_URL = "https://www.google.com/search?q=";

/** javascript: and data: are deliberately not here. */
const ALLOWED_SCHEMES =
  /^(https?:\/\/|file:\/\/|about:|view-source:|chrome:\/\/)/i;

/** The address to load for the text, or null if it is blank. */
export function toAddress(input) {
  const text = input.trim();
  if (!text) {
    return null;
  }
  return (
    asAddress(text) ??
    SEARCH_URL + encodeURIComponent(text).replaceAll("%20", "+")
  );
}

function asAddress(text) {
  if (/\s/.test(text)) {
    return null;
  }
  if (ALLOWED_SCHEMES.test(text)) {
    return text;
  }
  const hostAndPort = text.split(/[/?#]/, 1)[0];
  const [, host, port] = /^(.*?)(?::(.*))?$/.exec(hostAndPort);
  // A colon that isn't a port, such as "mailto:x" or "word:thing".
  if (port !== undefined && !/^\d+$/.test(port)) {
    return null;
  }
  // Local addresses are usually plain http.
  if (/^localhost$/i.test(host) || isIPv4(host)) {
    return `http://${text}`;
  }
  return looksLikeDomain(host) ? `https://${text}` : null;
}

/**
 * "example.com", "my-site.co.uk": labels separated by dots, with a top-level domain that
 * contains a letter (so "3.5" is a search).
 */
function looksLikeDomain(host) {
  const labels = host.split(".");
  return (
    labels.length > 1 &&
    labels.every(label => /^[\p{L}\p{N}](?:[\p{L}\p{N}-]*[\p{L}\p{N}])?$/u.test(label)) &&
    /\p{L}/u.test(labels.at(-1))
  );
}

function isIPv4(host) {
  const parts = host.split(".");
  return (
    parts.length === 4 &&
    parts.every(part => /^\d{1,3}$/.test(part) && Number(part) < 256)
  );
}

/**
 * Where in an address it says whose website it is: [start, end] of "example.co.uk" in
 * "https://www.example.co.uk/page". Null for addresses that aren't a website's.
 */
export function websiteIn(address) {
  const [, before, host] = /^((?:[a-z-]+:)?https?:\/\/(?:[^/?#]*@)?)([^/?#]*?)(?::\d*)?(?:[/?#]|$)/i.exec(address) ?? [];
  if (!host) {
    return null;
  }
  let labels = Infinity; // of a number, or a name in the own network, all of it counts
  try {
    labels = Services.eTLD.getBaseDomainFromHost(host).split(".").length;
  } catch {}
  const end = before.length + host.length;
  return [end - host.split(".").slice(-labels).join(".").length, end];
}

/** Throws if a page may not lead to this address. A website can't open local files, for one. */
export function checkLink(url, principal) {
  const { scriptSecurityManager } = Services;
  scriptSecurityManager.checkLoadURIStrWithPrincipal(principal, url, scriptSecurityManager.STANDARD);
}
