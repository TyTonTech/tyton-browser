/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/**
 * VPN tabs are apart from the others in the engine, as a "container": they have cookies of their
 * own, and everything that is loaded for them carries this number. By that the window knows what
 * has to go through the VPN (Vpn.sys.mjs), whoever asked for it.
 */
export const VPN_CONTAINER = 77;
