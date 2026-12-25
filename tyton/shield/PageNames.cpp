/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

#include "PageNames.h"

#include <bit>

#include "mozilla/ClearOnShutdown.h"
#include "mozilla/StaticPtr.h"
#include "mozilla/dom/Document.h"
#include "mozilla/dom/Element.h"
#include "mozilla/dom/ShadowRoot.h"
#include "nsAttrValue.h"
#include "nsContentUtils.h"
#include "nsITytonShield.h"

namespace mozilla::tyton {

// The same for all pages of a process
static StaticAutoPtr<nsTArray<uint16_t>> sTable;
static StaticRefPtr<nsITytonNamesFound> sCallback;

NS_IMPL_ISUPPORTS(PageNames, nsIMutationObserver)

/* static */
void PageNames::Prepare(const nsTArray<uint16_t>& aTable, nsITytonNamesFound* aCallback) {
  // The search below needs a power of two, and an empty slot to stop at.
  if (!std::has_single_bit(aTable.Length()) || !aTable.Contains(0)) {
    sTable = nullptr;
    return;
  }
  if (!sCallback) {
    ClearOnShutdown(&sTable);
    ClearOnShutdown(&sCallback);
  }
  sTable = new nsTArray<uint16_t>(aTable.Clone());
  sCallback = aCallback;
}

/** Whether a name may have a hide rule. rust/src/names.rs fills the table to match. */
static bool MayHaveRule(const nsAtom* aName) {
  const uint32_t hash = aName->hash();
  const uint16_t mark = std::max<uint16_t>(hash & 0xffff, 1);
  const nsTArray<uint16_t>& table = *sTable;
  const size_t last = table.Length() - 1;
  for (size_t slot = (hash >> 16) & last; table[slot]; slot = (slot + 1) & last) {
    if (table[slot] == mark) {
      return true;
    }
  }
  return false;
}

/* static */
void PageNames::Watch(dom::Document& aPage) {
  if (!sTable || !sCallback) {
    return;
  }
  RefPtr<PageNames> names = new PageNames(aPage);
  names->SetEnabledCallbacks(kAttributeChanged | kContentAppended | kContentInserted |
                             kNodeWillBeDestroyed);
  aPage.AddMutationObserver(names);
  NS_ADDREF(names.get());  // until NodeWillBeDestroyed
  names->LookFrom(aPage.GetFirstChild());
}

void PageNames::NodeWillBeDestroyed(nsINode*) {
  mPage = nullptr;
  NS_RELEASE_THIS();
}

void PageNames::ContentAppended(nsIContent* aFirstNewContent, const ContentAppendInfo&) {
  LookFrom(aFirstNewContent);
}

void PageNames::ContentInserted(nsIContent* aChild, const ContentInsertInfo&) {
  LookInside(*aChild);
}

void PageNames::AttributeChanged(dom::Element* aElement, int32_t aNameSpaceID, nsAtom* aAttribute,
                                 AttrModType, const nsAttrValue*) {
  if (aNameSpaceID != kNameSpaceID_None || !sTable) {
    return;
  }
  if (aAttribute == nsGkAtoms::_class) {
    LookAtClasses(*aElement);
  } else if (aAttribute == nsGkAtoms::id) {
    LookAtId(*aElement);
  }
}

/** Looks at a node, all siblings after it, and everything inside of them. */
void PageNames::LookFrom(nsIContent* aFirst) {
  for (nsIContent* node = aFirst; node; node = node->GetNextSibling()) {
    LookInside(*node);
  }
}

/** Looks at a node and everything inside of it. */
void PageNames::LookInside(nsIContent& aNode) {
  if (!sTable) {
    return;
  }
  for (nsIContent* node = &aNode; node; node = node->GetNextNode(&aNode)) {
    const auto* element = dom::Element::FromNode(node);
    if (!element) {
      continue;
    }
    LookAtClasses(*element);
    LookAtId(*element);
    if (dom::ShadowRoot* tree = element->GetShadowRoot()) {
      LookFrom(tree->GetFirstChild());
    }
  }
}

void PageNames::LookAtClasses(const dom::Element& aElement) {
  if (const nsAttrValue* classes = aElement.GetClasses()) {
    for (uint32_t i = 0, count = classes->GetAtomCount(); i < count; ++i) {
      Note(classes->AtomAt(i), mKnownClasses, mClasses);
    }
  }
}

void PageNames::LookAtId(const dom::Element& aElement) {
  if (nsAtom* id = aElement.GetID()) {
    Note(id, mKnownIds, mIds);
  }
}

void PageNames::Note(nsAtom* aName, nsTHashSet<nsAtomHashKey>& aKnown,
                     nsTArray<nsString>& aFound) {
  if (!MayHaveRule(aName) || !aKnown.EnsureInserted(aName)) {
    return;
  }
  if (mClasses.IsEmpty() && mIds.IsEmpty()) {
    // Before anything gets painted, but not while the page is being changed
    nsContentUtils::AddScriptRunner(NewRunnableMethod("tyton::PageNames::Report", this, &PageNames::Report));
  }
  aFound.AppendElement(nsDependentAtomString(aName));
}

void PageNames::Report() {
  const nsTArray<nsString> classes = std::move(mClasses);
  const nsTArray<nsString> ids = std::move(mIds);
  const RefPtr<dom::Document> page = mPage;
  const RefPtr<nsITytonNamesFound> callback = sCallback.get();
  if (page && callback) {
    callback->Found(page, classes, ids);
  }
}

}  // namespace mozilla::tyton
