/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/**
 * Firefox lets companies forbid features through "enterprise policies". TyTon has none, so
 * this small part answers in place of the big one: nothing is forbidden, nothing is set.
 */
export class NoPolicies {
  QueryInterface = ChromeUtils.generateQI(["nsIEnterprisePolicies"]);
  UNINITIALIZED = Ci.nsIEnterprisePolicies.UNINITIALIZED;
  INACTIVE = Ci.nsIEnterprisePolicies.INACTIVE;
  ACTIVE = Ci.nsIEnterprisePolicies.ACTIVE;
  FAILED = Ci.nsIEnterprisePolicies.FAILED;

  status = Ci.nsIEnterprisePolicies.INACTIVE;
  isEnterprise = false;
  isAllowed = () => true;
  isAllowedForURI = () => true;
  getActivePolicies = () => null;
  getSupportMenu = () => null;
  getExtensionPolicy = () => null;
  getExtensionSettings = () => null;
  mayInstallAddon = () => true;
  isAddonRequiredByPolicy = () => false;
  allowedInstallSource = () => true;
  isExemptExecutableExtension = () => false;
  getContainerForURI = () => 0;
}
