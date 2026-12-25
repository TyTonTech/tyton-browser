/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

#include "mozilla/tyton/Shield.h"

#include "PageNames.h"
#include "js/CompilationAndEvaluation.h"
#include "js/SourceText.h"
#include "mozilla/BasePrincipal.h"
#include "mozilla/ClearOnShutdown.h"
#include "mozilla/Components.h"
#include "mozilla/ContentBlockingAllowList.h"
#include "mozilla/NullPrincipal.h"
#include "mozilla/ServoStyleConsts.h"
#include "mozilla/Services.h"
#include "mozilla/StaticPtr.h"
#include "mozilla/StyleSheet.h"
#include "mozilla/dom/BrowsingContext.h"
#include "mozilla/dom/Document.h"
#include "mozilla/dom/Element.h"
#include "mozilla/dom/Promise.h"
#include "mozilla/dom/ReferrerInfo.h"
#include "mozilla/dom/SRIMetadata.h"
#include "mozilla/dom/ScriptSettings.h"
#include "mozilla/tyton/shield_ffi.h"
#include "nsGlobalWindowInner.h"
#include "nsHttpChannel.h"
#include "nsHttpResponseHead.h"
#include "nsICookieJarSettings.h"
#include "nsIEffectiveTLDService.h"
#include "nsILoadInfo.h"
#include "nsIObserverService.h"
#include "nsNetUtil.h"
#include "nsStringStream.h"
#include "nsThreadUtils.h"

namespace mozilla::tyton {

static StaticRefPtr<Shield> sShield;

// The style sheet for all pages, parsed once for all pages of a process
static StaticRefPtr<StyleSheet> sEverywhere;

NS_IMPL_ISUPPORTS(Shield, nsITytonShield, nsIObserver)

/* static */
already_AddRefed<Shield> Shield::GetSingleton() {
  if (!sShield) {
    sShield = new Shield();
    ClearOnShutdown(&sShield);
    ClearOnShutdown(&sEverywhere);
  }
  return do_AddRef(sShield);
}

Shield::~Shield() { tyton_shield_close(mRules); }

// ---- Main process: opening the lists ----

/** How much of a host's end belongs to one owner, by the engine's list of such ends. */
static size_t SiteLength(const uint8_t* aHost, size_t aLength) {
  nsCOMPtr<nsIEffectiveTLDService> service = components::EffectiveTLD::Service();
  nsAutoCString site;
  if (!service || NS_FAILED(service->GetBaseDomainFromHost(
                      nsDependentCSubstring(reinterpret_cast<const char*>(aHost), aLength), 0,
                      site))) {
    return aLength;  // an IP address, or a name without dots
  }
  return std::min(site.Length(), aLength);
}

NS_IMETHODIMP
Shield::Open(const nsAString& aFolder, JSContext* aCx, dom::Promise** aPromise) {
  MOZ_ASSERT(XRE_IsParentProcess());
  static const bool sFinder = [] {
    tyton_shield_set_site_finder(SiteLength);
    return true;
  }();
  (void)sFinder;

  ErrorResult error;
  RefPtr<dom::Promise> promise = dom::Promise::Create(xpc::CurrentNativeGlobal(aCx), error);
  if (error.Failed()) {
    return error.StealNSResult();
  }
  nsMainThreadPtrHandle<dom::Promise> holder(
      new nsMainThreadPtrHolder<dom::Promise>("tyton::Shield::Open", promise));
  nsresult rv = NS_DispatchBackgroundTask(
      NS_NewRunnableFunction(
          "tyton::Shield::Open",
          [folder = nsString(aFolder), holder]() {
            TytonShieldRules* rules = tyton_shield_open(&folder);
            NS_DispatchToMainThread(
                NS_NewRunnableFunction("tyton::Shield::OnOpened", [rules, holder]() {
                  RefPtr<Shield> shield = GetSingleton();
                  shield->OnOpened(rules);
                  holder->MaybeResolve(!!rules);
                }));
          }),
      NS_DISPATCH_EVENT_MAY_BLOCK);
  NS_ENSURE_SUCCESS(rv, rv);
  mOpening = !mRules;  // new lists take the place of others without a pause
  promise.forget(aPromise);
  return NS_OK;
}

/** Memory is short, or TyTon tidies up because nobody uses it. */
NS_IMETHODIMP
Shield::Observe(nsISupports*, const char*, const char16_t*) {
  if (mRules) {
    tyton_shield_forget_patterns(mRules);
  }
  return NS_OK;
}

/** Takes new rules, or null if there are no lists. */
void Shield::OnOpened(TytonShieldRules* aRules) {
  if (aRules) {
    nsCOMPtr<nsIObserverService> observers = services::GetObserverService();
    if (!mRules && observers) {
      observers->AddObserver(this, "memory-pressure", false);
    }
    tyton_shield_close(mRules);
    mRules = aRules;
  }
  mOpening = false;
  for (auto& [channel, goOn] : std::exchange(mWaiting, {})) {
    Check(channel, std::move(goOn));
  }
}

// ---- Main process: requests ----

/** What a request is for, in the words of the lists. */
static nsLiteralCString KindOf(ExtContentPolicyType aType) {
  switch (aType) {
    case ExtContentPolicyType::TYPE_BEACON:
    case ExtContentPolicyType::TYPE_PING:
      return "ping"_ns;
    case ExtContentPolicyType::TYPE_CSP_REPORT:
      return "csp_report"_ns;
    case ExtContentPolicyType::TYPE_DOCUMENT:
      return "document"_ns;
    case ExtContentPolicyType::TYPE_FONT:
      return "font"_ns;
    case ExtContentPolicyType::TYPE_IMAGE:
    case ExtContentPolicyType::TYPE_IMAGESET:
      return "image"_ns;
    case ExtContentPolicyType::TYPE_MEDIA:
      return "media"_ns;
    case ExtContentPolicyType::TYPE_OBJECT:
      return "object"_ns;
    case ExtContentPolicyType::TYPE_SCRIPT:
      return "script"_ns;
    case ExtContentPolicyType::TYPE_STYLESHEET:
      return "stylesheet"_ns;
    case ExtContentPolicyType::TYPE_SUBDOCUMENT:
      return "subdocument"_ns;
    case ExtContentPolicyType::TYPE_WEBSOCKET:
      return "websocket"_ns;
    case ExtContentPolicyType::TYPE_FETCH:
    case ExtContentPolicyType::TYPE_XMLHTTPREQUEST:
      return "xmlhttprequest"_ns;
    default:
      return "other"_ns;
  }
}

/** The host of the page or frame that a request comes from. */
static void HostThatAsks(nsILoadInfo& aLoadInfo, nsACString& aHost) {
  nsCOMPtr<nsIPrincipal> principal = aLoadInfo.GetLoadingPrincipal();
  if (principal && principal->GetIsNullPrincipal()) {
    // A frame without a website of its own, such as one with `sandbox`
    principal = principal->GetPrecursorPrincipal();
  }
  if (principal) {
    (void)principal->GetAsciiHost(aHost);
  }
}

static bool AreOfOneSite(const nsACString& aHost, const nsACString& aOther) {
  auto site = [](const nsACString& aHost) {
    const auto* host = reinterpret_cast<const uint8_t*>(aHost.BeginReading());
    return Substring(aHost, aHost.Length() - SiteLength(host, aHost.Length()));
  };
  return aHost == aOther || site(aHost) == site(aOther);
}

/** Whether the user has switched the shield off for the website that a request belongs to. */
static bool IsSwitchedOff(nsILoadInfo& aLoadInfo, nsIURI* aPage) {
  if (aPage) {
    const OriginAttributes& attributes = aLoadInfo.GetOriginAttributes();
    nsCOMPtr<nsIPrincipal> website;
    ContentBlockingAllowList::RecomputePrincipal(aPage, attributes, getter_AddRefs(website));
    return ContentBlockingAllowList::Check(website, attributes.IsPrivateBrowsing());
  }
  nsCOMPtr<nsICookieJarSettings> settings;
  (void)aLoadInfo.GetCookieJarSettings(getter_AddRefs(settings));
  return settings && settings->GetIsOnContentBlockingAllowList();
}

/** The tab that a request belongs to. */
static uint64_t TabOf(nsILoadInfo& aLoadInfo) {
  RefPtr<dom::BrowsingContext> context = aLoadInfo.GetTargetBrowsingContext();
  if (!context) {
    context = aLoadInfo.GetAssociatedBrowsingContext();  // for a page's worker
  }
  return context ? context->Top()->Id() : 0;
}

/** Answers a request with a stand-in, as if that had come from the server. */
static nsresult Answer(net::nsHttpChannel* aChannel, const nsACString& aBody,
                       const nsACString& aMime) {
  net::nsHttpResponseHead head;
  MOZ_TRY(head.ParseStatusLine("HTTP/1.1 200 OK"_ns));
  MOZ_TRY(head.SetHeader("Content-Type"_ns, aMime));
  MOZ_TRY(head.SetHeader("Cache-Control"_ns, "no-store"_ns));
  // Any page may read it. With credentials, that takes the page's own name.
  nsAutoCString origin;
  if (NS_SUCCEEDED(aChannel->GetRequestHeader("Origin"_ns, origin)) && !origin.IsEmpty()) {
    MOZ_TRY(head.SetHeader("Access-Control-Allow-Credentials"_ns, "true"_ns));
  } else {
    origin = "*"_ns;
  }
  MOZ_TRY(head.SetHeader("Access-Control-Allow-Origin"_ns, origin));
  head.SetContentLength(static_cast<int64_t>(aBody.Length()));
  nsCOMPtr<nsIInputStream> body;
  MOZ_TRY(NS_NewCStringInputStream(getter_AddRefs(body), aBody));
  return aChannel->RedirectToInterceptedChannel(&head, body);
}

/* static */
void Shield::Check(net::nsHttpChannel* aChannel, std::function<void()>&& aGoOn) {
  MOZ_ASSERT(XRE_IsParentProcess() && NS_IsMainThread());
  if (sShield && sShield->mOpening) {
    sShield->mWaiting.EmplaceBack(aChannel, std::move(aGoOn));
  } else if (!sShield || !sShield->mRules || sShield->LetsGo(aChannel)) {
    aGoOn();
  }
}

/** Whether a request goes on as if there were no shield. If not, its end is taken care of. */
bool Shield::LetsGo(net::nsHttpChannel* aChannel) {
  nsCOMPtr<nsILoadInfo> loadInfo = aChannel->LoadInfo();
  const ExtContentPolicyType type = loadInfo->GetExternalContentPolicyType();
  const bool isPage = type == ExtContentPolicyType::TYPE_DOCUMENT;
  if (!isPage && loadInfo->TriggeringPrincipal()->IsSystemPrincipal()) {
    return true;  // not a page's request, but the browser's own
  }
  nsCOMPtr<nsIURI> uri;
  nsAutoCString url, host;
  if (NS_FAILED(aChannel->GetURI(getter_AddRefs(uri))) || NS_FAILED(uri->GetAsciiSpec(url)) ||
      NS_FAILED(uri->GetAsciiHost(host)) || host.IsEmpty()) {
    return true;
  }
  if (isPage) {
    mBlocked.Remove(TabOf(*loadInfo));
  }
  if (IsSwitchedOff(*loadInfo, isPage ? uri.get() : nullptr)) {
    return true;
  }

  nsAutoCString from;
  if (isPage) {
    from = host;
  } else {
    HostThatAsks(*loadInfo, from);
  }
  if (type == ExtContentPolicyType::TYPE_WEBSOCKET && StringBeginsWith(url, "http"_ns)) {
    url.Replace(0, 4, "ws"_ns);  // the lists know it by the address that the page used
  }
  const nsCString kind(KindOf(type));
  nsAutoCString detail, mime;
  const TytonVerdict verdict = tyton_shield_check(mRules, &url, &host, &from, &kind,
                                                  !AreOfOneSite(host, from), &detail, &mime);
  if (verdict == TytonVerdict::GoTo) {
    // The engine checks a new address as strictly as a server's redirect. A request that is
    // there to read another website's data wouldn't pass, so it stays as it is.
    nsCOMPtr<nsIURI> target;
    if (loadInfo->GetTainting() != LoadTainting::CORS &&
        NS_SUCCEEDED(NS_NewURI(getter_AddRefs(target), detail))) {
      (void)aChannel->RedirectTo(target);
    }
    return true;
  }
  if (verdict == TytonVerdict::Pass) {
    return true;
  }
  if (isPage) {
    // The engine shows its page for harmful websites then, see ErrorPages.sys.mjs.
    (void)aChannel->Cancel(NS_ERROR_HARMFUL_URI);
    return false;
  }
  Count(*loadInfo);
  if (verdict == TytonVerdict::Block || NS_FAILED(Answer(aChannel, detail, mime))) {
    (void)aChannel->CancelByURLClassifier(NS_ERROR_TRACKING_URI);
  }
  return false;
}

/** Counts a blocked request, and tells the windows once they have time for it. */
void Shield::Count(nsILoadInfo& aLoadInfo) {
  const uint64_t tab = TabOf(aLoadInfo);
  if (!tab) {
    return;
  }
  if (mBlocked.Count() > 100) {
    mBlocked.RemoveIf([](const auto& aEntry) {
      return !RefPtr<dom::BrowsingContext>(dom::BrowsingContext::Get(aEntry.Key()));
    });
  }
  ++mBlocked.LookupOrInsert(tab, 0);
  if (!mTelling) {
    mTelling = true;
    NS_DispatchToCurrentThreadQueue(
        NewRunnableMethod("tyton::Shield::TellCount", this, &Shield::TellCount), 500,
        EventQueuePriority::Idle);
  }
}

void Shield::TellCount() {
  mTelling = false;
  if (nsCOMPtr<nsIObserverService> service = services::GetObserverService()) {
    service->NotifyObservers(nullptr, "tyton-blocked", nullptr);
  }
}

NS_IMETHODIMP
Shield::Blocked(uint64_t aTab, uint32_t* aCount) {
  *aCount = mBlocked.MaybeGet(aTab).valueOr(0);
  return NS_OK;
}

// ---- Main process: rules for pages ----

namespace {

class PageRules final : public nsITytonPageRules {
 public:
  NS_DECL_ISUPPORTS
  NS_DECL_NSITYTONPAGERULES

  PageRules(const TytonShieldRules& aRules, const nsACString& aUrl) {
    tyton_shield_page(&aRules, &aUrl, &mCss, &mScript, &mActions, &mEverywhere, &mNames);
  }

 private:
  ~PageRules() = default;

  nsCString mCss;
  nsCString mScript;
  nsTArray<nsCString> mActions;
  bool mEverywhere = false;
  bool mNames = false;
};

NS_IMPL_ISUPPORTS(PageRules, nsITytonPageRules)

NS_IMETHODIMP PageRules::GetCss(nsACString& aCss) {
  aCss = mCss;
  return NS_OK;
}

NS_IMETHODIMP PageRules::GetScript(nsACString& aScript) {
  aScript = mScript;
  return NS_OK;
}

NS_IMETHODIMP PageRules::GetActions(nsTArray<nsCString>& aActions) {
  aActions = mActions.Clone();
  return NS_OK;
}

NS_IMETHODIMP PageRules::GetEverywhere(bool* aEverywhere) {
  *aEverywhere = mEverywhere;
  return NS_OK;
}

NS_IMETHODIMP PageRules::GetNames(bool* aNames) {
  *aNames = mNames;
  return NS_OK;
}

}  // namespace

NS_IMETHODIMP
Shield::Page(const nsACString& aUrl, nsITytonPageRules** aRules) {
  if (!mRules) {
    return NS_ERROR_NOT_INITIALIZED;
  }
  RefPtr<PageRules> rules = new PageRules(*mRules, aUrl);
  rules.forget(aRules);
  return NS_OK;
}

NS_IMETHODIMP
Shield::Hide(const nsTArray<nsCString>& aClasses, const nsTArray<nsCString>& aIds,
             const nsACString& aUrl, nsACString& aCss) {
  if (mRules) {
    tyton_shield_hide(mRules, &aClasses, &aIds, &aUrl, &aCss);
  }
  return NS_OK;
}

NS_IMETHODIMP
Shield::GetEverywhere(nsACString& aCss) {
  if (mRules) {
    tyton_shield_everywhere(mRules, &aCss);
  }
  return NS_OK;
}

NS_IMETHODIMP
Shield::GetNames(nsTArray<uint16_t>& aNames) {
  if (mRules) {
    size_t length = 0;
    const uint16_t* names = tyton_shield_names(mRules, &length);
    aNames.AppendElements(names, length);
  }
  return NS_OK;
}

// ---- Processes of websites ----

static already_AddRefed<StyleSheet> MakeSheet(const nsACString& aCss, StyleOrigin aOrigin) {
  nsCOMPtr<nsIURI> uri;
  MOZ_ALWAYS_SUCCEEDS(NS_NewURI(getter_AddRefs(uri), "about:shield"_ns));
  RefPtr<StyleSheet> sheet = new StyleSheet(aOrigin, CORS_NONE, dom::SRIMetadata());
  nsCOMPtr<nsIReferrerInfo> referrer = dom::ReferrerInfo::CreateForExternalCSSResources(sheet, uri);
  // The lists come from outside, so their style sheets have no rights at all.
  nsCOMPtr<nsIPrincipal> nobody = NullPrincipal::CreateWithoutOriginAttributes();
  sheet->SetURIs(uri, uri, referrer, nobody);
  sheet->ParseSheetSync(nullptr, aCss, nullptr);
  sheet->SetComplete();
  return sheet.forget();
}

NS_IMETHODIMP
Shield::Prepare(const nsACString& aEverywhere, const nsTArray<uint16_t>& aNames,
                nsITytonNamesFound* aCallback) {
  // As a part of the engine's own style sheets, it is sorted only once for all pages.
  sEverywhere = MakeSheet(aEverywhere, StyleOrigin::UserAgent);
  PageNames::Prepare(aNames, aCallback);
  return NS_OK;
}

/** Runs code as a page's own. */
static void Run(dom::Document& aPage, const nsACString& aCode) {
  nsPIDOMWindowInner* window = aPage.GetInnerWindow();
  dom::AutoEntryScript entry(nsGlobalWindowInner::Cast(window), "TyTon's shield");
  JSContext* cx = entry.cx();
  if (!xpc::Scriptability::Get(JS::CurrentGlobalOrNull(cx)).Allowed()) {
    return;
  }
  JS::CompileOptions options(cx);
  options.setFileAndLine("shield", 1).setNoScriptRval(true).setIsRunOnce(true);
  JS::SourceText<Utf8Unit> source;
  JS::Rooted<JS::Value> result(cx);
  if (source.init(cx, aCode.BeginReading(), aCode.Length(), JS::SourceOwnership::Borrowed)) {
    (void)JS::Evaluate(cx, options, source, &result);
  }
}

NS_IMETHODIMP
Shield::Start(dom::Document* aPage, const nsACString& aCss, const nsACString& aScript,
              bool aEverywhere, bool aNames) {
  if (!aPage->GetInnerWindow()) {
    return NS_ERROR_NOT_AVAILABLE;
  }
  if (aEverywhere && sEverywhere) {
    (void)aPage->AddAdditionalStyleSheet(dom::Document::eAgentSheet, sEverywhere);
  }
  if (!aCss.IsEmpty()) {
    AddStyle(aPage, aCss);
  }
  if (aNames) {
    PageNames::Watch(*aPage);
  }
  if (!aScript.IsEmpty()) {
    Run(*aPage, aScript);
  }
  return NS_OK;
}

NS_IMETHODIMP
Shield::AddStyle(dom::Document* aPage, const nsACString& aCss) {
  RefPtr<StyleSheet> sheet = MakeSheet(aCss, StyleOrigin::User);
  return aPage->AddAdditionalStyleSheet(dom::Document::eUserSheet, sheet);
}

// Two element states that no page can see, only the engine's own style sheets. Both are free on
// the elements here: one is for the root element while its style is edited, one for form fields.
// layout/style/res/ua.css hides what has them.
static constexpr dom::ElementState kFoundByRule = dom::ElementState::STYLEEDITOR_TRANSITIONING;
static constexpr dom::ElementState kBlocked = dom::ElementState::AUTOFILL_PREVIEW;

NS_IMETHODIMP
Shield::SetHidden(dom::Element* aElement, bool aHidden) {
  aElement->SetStates(kFoundByRule, aHidden);
  return NS_OK;
}

/* static */
void Shield::HideBlocked(nsINode& aNode) {
  if (aNode.IsAnyOfHTMLElements(nsGkAtoms::img, nsGkAtoms::iframe, nsGkAtoms::embed,
                                nsGkAtoms::object)) {
    aNode.AsElement()->AddStates(kBlocked);
  }
}

}  // namespace mozilla::tyton
