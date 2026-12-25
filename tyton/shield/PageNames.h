/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

#ifndef mozilla_tyton_PageNames_h
#define mozilla_tyton_PageNames_h

#include "nsAtomHashKeys.h"
#include "nsStubMutationObserver.h"
#include "nsTArray.h"
#include "nsTHashSet.h"

class nsITytonNamesFound;

namespace mozilla::dom {
class Document;
class Element;
}  // namespace mozilla::dom

namespace mozilla::tyton {

/**
 * Looks up each class and id of a page in the table of names that have a hide rule
 * (rust/src/names.rs), as elements come in, and reports the few that are there. Shadow trees
 * belong to it too. Lives as long as the page.
 */
class PageNames final : public nsStubMutationObserver {
 public:
  NS_DECL_ISUPPORTS
  NS_DECL_NSIMUTATIONOBSERVER_ATTRIBUTECHANGED
  NS_DECL_NSIMUTATIONOBSERVER_CONTENTAPPENDED
  NS_DECL_NSIMUTATIONOBSERVER_CONTENTINSERTED
  NS_DECL_NSIMUTATIONOBSERVER_NODEWILLBEDESTROYED

  /** Takes the table, and who wants to hear of names in it. */
  static void Prepare(const nsTArray<uint16_t>& aTable, nsITytonNamesFound* aCallback);

  static void Watch(dom::Document& aPage);

 private:
  explicit PageNames(dom::Document& aPage) : mPage(&aPage) {}
  ~PageNames() = default;

  void LookFrom(nsIContent* aFirst);
  void LookInside(nsIContent& aNode);
  void LookAtClasses(const dom::Element& aElement);
  void LookAtId(const dom::Element& aElement);
  void Note(nsAtom* aName, nsTHashSet<nsAtomHashKey>& aKnown, nsTArray<nsString>& aFound);
  MOZ_CAN_RUN_SCRIPT_BOUNDARY void Report();

  dom::Document* mPage;  // gone after NodeWillBeDestroyed

  // Names that were reported before
  nsTHashSet<nsAtomHashKey> mKnownClasses;
  nsTHashSet<nsAtomHashKey> mKnownIds;

  // Names to report, once the page isn't in the middle of a change
  nsTArray<nsString> mClasses;
  nsTArray<nsString> mIds;
};

}  // namespace mozilla::tyton

#endif  // mozilla_tyton_PageNames_h
