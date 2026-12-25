/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

#ifndef mozilla_tyton_Shield_h
#define mozilla_tyton_Shield_h

#include <functional>
#include <utility>

#include "nsIObserver.h"
#include "nsITytonShield.h"
#include "nsTArray.h"
#include "nsTHashMap.h"

class nsILoadInfo;
class nsINode;
struct TytonShieldRules;

namespace mozilla::net {
class nsHttpChannel;
}

namespace mozilla::tyton {

/**
 * TyTon's ad and tracker blocker, as far as it has to be C++. The rules are Rust's job
 * (rust/). Their downloads and the page's side are that of window/modules/Shield.sys.mjs and
 * window/actors/ShieldChild.sys.mjs.
 */
class Shield final : public nsITytonShield, public nsIObserver {
 public:
  NS_DECL_ISUPPORTS
  NS_DECL_NSITYTONSHIELD
  NS_DECL_NSIOBSERVER

  static already_AddRefed<Shield> GetSingleton();

  /**
   * Looks at a request before anything of it leaves the computer. Blocks it, answers it with
   * a stand-in, or calls `aGoOn`: at once, or after the lists are open if that is still to
   * come. Takes a few microseconds, so the request doesn't have to wait for another thread.
   */
  static void Check(net::nsHttpChannel* aChannel, std::function<void()>&& aGoOn);

  /** Hides the empty box that a blocked picture or frame leaves on its page. */
  static void HideBlocked(nsINode& aNode);

 private:
  Shield() = default;
  ~Shield();

  bool LetsGo(net::nsHttpChannel* aChannel);
  void Count(nsILoadInfo& aLoadInfo);
  void TellCount();
  void OnOpened(TytonShieldRules* aRules);

  TytonShieldRules* mRules = nullptr;

  // Requests that came before the lists were open
  bool mOpening = false;
  nsTArray<std::pair<RefPtr<net::nsHttpChannel>, std::function<void()>>> mWaiting;

  // Blocked requests of the page in each tab
  nsTHashMap<uint64_t, uint32_t> mBlocked;
  bool mTelling = false;
};

}  // namespace mozilla::tyton

#endif  // mozilla_tyton_Shield_h
