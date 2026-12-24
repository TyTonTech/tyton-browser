//! The built-in ad and tracker blocker.
//!
//! Uses Brave's open-source blocking engine (`adblock` crate) with the filter lists
//! uBlock Origin turns on by default. The lists are downloaded into the browser's data
//! folder and refreshed every few days, and the compiled engine is cached next to them
//! so startup stays quick.
//!
//! Three things happen per page:
//! - every request the page makes is checked, and ad/tracker requests are refused;
//! - site-specific "hide this element" rules are applied as a style sheet;
//! - site-specific scriptlets (for example the ones that strip YouTube's video ads)
//!   run before the page's own scripts.
//!
//! The scriptlets come from uBlock Origin (GPLv3) and are bundled in the program.

use std::collections::HashSet;
use std::path::{Path, PathBuf};
use std::time::{Duration, SystemTime};

use adblock::lists::{FilterSet, ParseOptions};
use adblock::request::Request;
use adblock::resources::{PermissionMask, Resource};
use adblock::Engine;
use base64::Engine as _;

/// Lists are fetched again once they are older than this.
pub const REFRESH_AFTER: Duration = Duration::from_secs(4 * 24 * 60 * 60);

/// Name of the cached, compiled engine in the filters folder.
const ENGINE_CACHE: &str = "engine.dat";

/// A file the blocker downloads.
pub struct Download {
    /// File name in the filters folder.
    pub file: &'static str,
    /// Where to get it, tried in order.
    pub urls: &'static [&'static str],
    /// uBlock Origin's own lists may use its "trusted" scriptlets.
    pub trusted: bool,
}

/// uBlock Origin's default lists, from its own servers and mirrors.
pub const FILTER_LISTS: &[Download] = &[
    Download {
        file: "ublock-filters.txt",
        urls: &[
            "https://ublockorigin.github.io/uAssetsCDN/filters/filters.min.txt",
            "https://ublockorigin.pages.dev/filters/filters.min.txt",
            "https://cdn.jsdelivr.net/gh/uBlockOrigin/uAssetsCDN@main/filters/filters.min.txt",
        ],
        trusted: true,
    },
    Download {
        file: "ublock-privacy.txt",
        urls: &[
            "https://ublockorigin.github.io/uAssetsCDN/filters/privacy.min.txt",
            "https://ublockorigin.pages.dev/filters/privacy.min.txt",
            "https://cdn.jsdelivr.net/gh/uBlockOrigin/uAssetsCDN@main/filters/privacy.min.txt",
        ],
        trusted: true,
    },
    Download {
        file: "ublock-quick-fixes.txt",
        urls: &[
            "https://ublockorigin.github.io/uAssetsCDN/filters/quick-fixes.min.txt",
            "https://ublockorigin.pages.dev/filters/quick-fixes.min.txt",
            "https://cdn.jsdelivr.net/gh/uBlockOrigin/uAssetsCDN@main/filters/quick-fixes.min.txt",
        ],
        trusted: true,
    },
    Download {
        file: "ublock-unbreak.txt",
        urls: &[
            "https://ublockorigin.github.io/uAssetsCDN/filters/unbreak.min.txt",
            "https://ublockorigin.pages.dev/filters/unbreak.min.txt",
            "https://cdn.jsdelivr.net/gh/uBlockOrigin/uAssetsCDN@main/filters/unbreak.min.txt",
        ],
        trusted: true,
    },
    Download {
        file: "ublock-badware.txt",
        urls: &[
            "https://ublockorigin.github.io/uAssetsCDN/filters/badware.min.txt",
            "https://ublockorigin.pages.dev/filters/badware.min.txt",
            "https://cdn.jsdelivr.net/gh/uBlockOrigin/uAssetsCDN@main/filters/badware.min.txt",
        ],
        trusted: true,
    },
    Download {
        file: "easylist.txt",
        urls: &[
            "https://ublockorigin.github.io/uAssets/thirdparties/easylist.txt",
            "https://cdn.jsdelivr.net/gh/uBlockOrigin/uAssetsCDN@main/thirdparties/easylist.txt",
            "https://ublockorigin.pages.dev/thirdparties/easylist.txt",
        ],
        trusted: false,
    },
    Download {
        file: "easyprivacy.txt",
        urls: &[
            "https://ublockorigin.github.io/uAssets/thirdparties/easyprivacy.txt",
            "https://cdn.jsdelivr.net/gh/uBlockOrigin/uAssetsCDN@main/thirdparties/easyprivacy.txt",
            "https://ublockorigin.pages.dev/thirdparties/easyprivacy.txt",
        ],
        trusted: false,
    },
];

/// uBlock Origin's scriptlets and stand-in files, which the lists refer to by name.
/// Built from uBlock Origin's source by `tools/build_ubo_resources.py`.
const UBO_RESOURCES: &str = include_str!("ubo-resources.json");

/// What to do with a network request.
#[derive(Debug, PartialEq)]
pub enum Verdict {
    Allow,
    Block,
    /// Answer with this harmless stand-in instead (e.g. an empty script).
    Replace {
        content_type: String,
        body: Vec<u8>,
    },
}

pub struct Blocker {
    engine: Engine,
    /// Sites (host names) where the user turned blocking off.
    allowed_sites: HashSet<String>,
    allowlist_file: PathBuf,
}

impl Blocker {
    /// Loads the blocker from the lists in `folder`. Returns `None` until lists are downloaded.
    pub fn load(folder: &Path, allowlist_file: PathBuf) -> Option<Self> {
        let mut engine = load_engine(folder)?;
        engine.use_resources(bundled_resources());
        let allowed_sites = std::fs::read_to_string(&allowlist_file)
            .unwrap_or_default()
            .lines()
            .map(|line| line.trim().to_ascii_lowercase())
            .filter(|line| !line.is_empty())
            .collect();
        Some(Self {
            engine,
            allowed_sites,
            allowlist_file,
        })
    }

    /// Decides what to do with a request for `url` made by the page at `page_url`.
    /// `request_type` uses the engine's names: "script", "image", "sub_frame", ...
    pub fn check(&self, url: &str, page_url: &str, request_type: &str, method: &str) -> Verdict {
        if !self.is_on_for(page_url) {
            return Verdict::Allow;
        }
        let Ok(request) = Request::new(url, page_url, request_type, method) else {
            return Verdict::Allow;
        };
        let result = self.engine.check_network_request(&request);
        if !result.should_block() {
            return Verdict::Allow;
        }
        match result.redirect.as_deref().and_then(decode_data_url) {
            Some((content_type, body)) => Verdict::Replace { content_type, body },
            None => Verdict::Block,
        }
    }

    /// JavaScript to run in the page before its own scripts: the site's hide rules as a
    /// style sheet, plus its scriptlets. `None` when the site has no rules.
    pub fn page_script(&self, page_url: &str) -> Option<String> {
        if !self.is_on_for(page_url) {
            return None;
        }
        let host = host_of(page_url)?;
        let resources = self.engine.url_cosmetic_resources(page_url);
        if resources.hide_selectors.is_empty() && resources.injected_script.trim().is_empty() {
            return None;
        }

        // One rule per selector, so one selector the browser doesn't understand
        // can't cancel the others.
        let mut selectors: Vec<&str> = resources
            .hide_selectors
            .iter()
            .map(String::as_str)
            .collect();
        selectors.sort_unstable();
        let css: String = selectors
            .iter()
            .map(|selector| format!("{selector}{{display:none!important}}\n"))
            .collect();

        Some(format!(
            r#"(function () {{
  var site = {site};
  if (location.hostname !== site) return;
  var css = {css};
  if (css) {{
    var addStyle = function () {{
      var root = document.documentElement;
      if (!root) return false;
      var style = document.createElement("style");
      style.textContent = css;
      (document.head || root).appendChild(style);
      return true;
    }};
    if (!addStyle()) {{
      new MutationObserver(function (_, observer) {{
        if (addStyle()) observer.disconnect();
      }}).observe(document, {{ childList: true }});
    }}
  }}
  // uBlock Origin's scriptlets share this object; its own injector defines it the same way.
  const scriptletGlobals = {{}};
  try {{
{scriptlets}
  }} catch (error) {{}}
}})();"#,
            site = js_string(&host),
            css = js_string(&css),
            scriptlets = resources.injected_script,
        ))
    }

    /// Whether blocking is on for the site showing `page_url`.
    pub fn is_on_for(&self, page_url: &str) -> bool {
        host_of(page_url).is_none_or(|host| !self.allowed_sites.contains(&host))
    }

    /// Turns blocking off for the page's site if it was on, or back on if it was off,
    /// and remembers the choice. Returns whether blocking is now on for the site.
    pub fn toggle_site(&mut self, page_url: &str) -> bool {
        let Some(host) = host_of(page_url) else {
            return true;
        };
        let now_on = if self.allowed_sites.remove(&host) {
            true
        } else {
            self.allowed_sites.insert(host);
            false
        };
        let mut sites: Vec<&str> = self.allowed_sites.iter().map(String::as_str).collect();
        sites.sort_unstable();
        let _ = std::fs::write(&self.allowlist_file, sites.join("\n"));
        now_on
    }
}

/// Keeps track of the page scripts registered with the browser engine.
///
/// WebView2 only runs a script once it has finished registering it, so a script registered
/// while a page is already starting to load can miss that page. The browser therefore keeps
/// the scripts of the last few sites registered (each script checks that it is on its own
/// site), and holds a page back while its site's script is being registered.
#[derive(Default)]
pub struct PageScripts {
    /// Site, fingerprint of its script, and the engine's id for it. Least recently used first.
    registered: Vec<(String, u64, String)>,
}

/// What has to happen before a page can load with the right script.
#[derive(Debug, PartialEq)]
pub enum ScriptChange {
    /// The page's script is already in place, or it needs none.
    None,
    /// Unregister the scripts with these ids, then register `add` (site, script), if any.
    Update {
        remove: Vec<String>,
        add: Option<(String, String)>,
    },
}

impl PageScripts {
    /// How many sites keep their script registered.
    pub const KEEP: usize = 3;

    /// Works out the change needed before the page at `url` loads, given the script it
    /// should get (`None` for none). Unregistrations are recorded right away;
    /// registrations once [`PageScripts::added`] reports them done.
    pub fn plan(&mut self, url: &str, script: Option<String>) -> ScriptChange {
        let Some(site) = host_of(url) else {
            return ScriptChange::None;
        };
        let position = self.registered.iter().position(|(s, _, _)| *s == site);
        let Some(script) = script else {
            return match position {
                Some(index) => ScriptChange::Update {
                    remove: vec![self.registered.remove(index).2],
                    add: None,
                },
                None => ScriptChange::None,
            };
        };

        let mut remove = Vec::new();
        if let Some(index) = position {
            let entry = self.registered.remove(index);
            if entry.1 == fingerprint(&script) {
                self.registered.push(entry);
                return ScriptChange::None;
            }
            remove.push(entry.2);
        }
        while self.registered.len() >= Self::KEEP {
            remove.push(self.registered.remove(0).2);
        }
        ScriptChange::Update {
            remove,
            add: Some((site, script)),
        }
    }

    /// The engine finished registering `script` for `site` under `id`.
    pub fn added(&mut self, site: String, script: &str, id: String) {
        self.registered.push((site, fingerprint(script), id));
    }
}

/// The same for every script made of the same lines: the blocking engine puts a site's
/// scriptlets in a different order each time it is asked, which changes nothing.
fn fingerprint(script: &str) -> u64 {
    use std::hash::{Hash, Hasher};
    let mut lines: Vec<&str> = script.lines().collect();
    lines.sort_unstable();
    let mut hasher = std::collections::hash_map::DefaultHasher::new();
    lines.hash(&mut hasher);
    hasher.finish()
}

/// Loads the compiled engine from the cache if it is up to date, otherwise compiles
/// the downloaded lists (and caches the result). `None` if no lists are downloaded yet.
pub fn load_engine(folder: &Path) -> Option<Engine> {
    let cache = folder.join(ENGINE_CACHE);
    if cache_is_current(folder) {
        if let Ok(bytes) = std::fs::read(&cache) {
            let mut engine = Engine::default();
            if engine.deserialize(&bytes).is_ok() {
                return Some(engine);
            }
        }
    }
    let engine = compile_lists(folder)?;
    let _ = write_atomically(&cache, &engine.serialize());
    Some(engine)
}

/// Compiles every downloaded list in `folder` into one engine.
pub fn compile_lists(folder: &Path) -> Option<Engine> {
    let mut set = FilterSet::new(false);
    let mut found = false;
    for list in FILTER_LISTS {
        let Ok(text) = std::fs::read_to_string(folder.join(list.file)) else {
            continue;
        };
        let options = ParseOptions {
            permissions: PermissionMask::from_bits(if list.trusted { 1 } else { 0 }),
            ..ParseOptions::default()
        };
        set.add_filter_list(text, options);
        found = true;
    }
    found.then(|| Engine::new_with_filter_set(set))
}

fn bundled_resources() -> Vec<Resource> {
    serde_json::from_str(UBO_RESOURCES).unwrap_or_default()
}

/// The cache is current when it is newer than every downloaded list.
fn cache_is_current(folder: &Path) -> bool {
    let Some(cached_at) = modified(&folder.join(ENGINE_CACHE)) else {
        return false;
    };
    FILTER_LISTS
        .iter()
        .all(|list| modified(&folder.join(list.file)).is_none_or(|changed| changed <= cached_at))
}

/// Files that are missing or older than [`REFRESH_AFTER`].
pub fn stale_downloads(folder: &Path, now: SystemTime) -> Vec<&'static Download> {
    FILTER_LISTS
        .iter()
        .filter(|download| match modified(&folder.join(download.file)) {
            Some(changed) => now
                .duration_since(changed)
                .is_ok_and(|age| age > REFRESH_AFTER),
            None => true,
        })
        .collect()
}

/// Guards against saving an error page or a cut-off file as a filter list.
pub fn looks_valid(body: &str) -> bool {
    let start = body.trim_start();
    body.len() > 1_000 && !start.starts_with('<') && body.lines().count() > 50
}

/// Writes through a temporary file so a crash never leaves half a file behind.
pub fn write_atomically(path: &Path, contents: &[u8]) -> std::io::Result<()> {
    let temporary = path.with_extension("tmp");
    std::fs::write(&temporary, contents)?;
    std::fs::rename(&temporary, path)
}

/// Downloads files over https, with Windows' own TLS and certificates.
#[cfg(windows)]
pub fn web_agent(timeout: Duration) -> ureq::Agent {
    use ureq::tls::{RootCerts, TlsConfig, TlsProvider};

    ureq::Agent::config_builder()
        .tls_config(
            TlsConfig::builder()
                .provider(TlsProvider::NativeTls)
                .root_certs(RootCerts::PlatformVerifier)
                .build(),
        )
        .https_only(true)
        .timeout_global(Some(timeout))
        .build()
        .into()
}

/// Downloads any missing or outdated lists. Returns true if anything new was saved.
#[cfg(windows)]
pub fn download_stale(folder: &Path) -> bool {
    let stale = stale_downloads(folder, SystemTime::now());
    if stale.is_empty() || std::fs::create_dir_all(folder).is_err() {
        return false;
    }

    let agent = web_agent(Duration::from_secs(60));

    let mut saved_any = false;
    for download in stale {
        for url in download.urls {
            let body = agent.get(*url).call().and_then(|mut response| {
                response
                    .body_mut()
                    .with_config()
                    .limit(64 * 1024 * 1024)
                    .read_to_string()
            });
            if let Ok(body) = body {
                if looks_valid(&body)
                    && write_atomically(&folder.join(download.file), body.as_bytes()).is_ok()
                {
                    saved_any = true;
                    break;
                }
            }
        }
    }
    saved_any
}

/// The lower-cased host name of an http(s) URL.
pub fn host_of(url: &str) -> Option<String> {
    let rest = url
        .strip_prefix("https://")
        .or_else(|| url.strip_prefix("http://"))?;
    let authority = rest.split(['/', '?', '#']).next()?;
    let host_and_port = authority.rsplit('@').next()?;
    let host = if host_and_port.starts_with('[') {
        host_and_port.split(']').next()?.trim_start_matches('[')
    } else {
        host_and_port.split(':').next()?
    };
    (!host.is_empty()).then(|| host.to_ascii_lowercase())
}

/// Splits a `data:<type>;base64,<data>` URL into its content type and bytes.
fn decode_data_url(url: &str) -> Option<(String, Vec<u8>)> {
    let (header, data) = url.strip_prefix("data:")?.split_once(',')?;
    match header.strip_suffix(";base64") {
        Some(content_type) => {
            let body = base64::engine::general_purpose::STANDARD
                .decode(data)
                .ok()?;
            Some((content_type.to_string(), body))
        }
        None => Some((header.to_string(), data.as_bytes().to_vec())),
    }
}

fn modified(path: &Path) -> Option<SystemTime> {
    std::fs::metadata(path)
        .and_then(|meta| meta.modified())
        .ok()
}

/// Quotes a string for use in JavaScript.
pub fn js_string(value: &str) -> String {
    serde_json::to_string(value).unwrap_or_else(|_| "\"\"".into())
}

#[cfg(test)]
mod tests {
    use super::*;

    const TEST_LIST: &str = "\
! Title: test list
||ads.example^
||tracker.example^$third-party
||cdn.example/ad.js$script,redirect=noopjs
@@||ads.example/allowed.js
example.org##.ad-banner
example.org###sponsored
";

    fn temp_folder(name: &str) -> PathBuf {
        let folder = std::env::temp_dir().join(format!("pb-adblock-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&folder);
        std::fs::create_dir_all(&folder).unwrap();
        folder
    }

    fn blocker(name: &str) -> (Blocker, PathBuf) {
        let folder = temp_folder(name);
        std::fs::write(folder.join("easylist.txt"), TEST_LIST).unwrap();
        let allowlist = folder.join("allowlist.txt");
        (
            Blocker::load(&folder, allowlist).expect("lists present"),
            folder,
        )
    }

    #[test]
    fn no_lists_means_no_blocker_yet() {
        let folder = temp_folder("empty");
        assert!(Blocker::load(&folder, folder.join("allow.txt")).is_none());
    }

    #[test]
    fn blocks_listed_requests_and_allows_the_rest() {
        let (blocker, _) = blocker("block");
        let page = "https://news.example.net/article";
        assert_eq!(
            blocker.check("https://ads.example/banner.png", page, "image", "GET"),
            Verdict::Block
        );
        assert_eq!(
            blocker.check("https://news.example.net/logo.png", page, "image", "GET"),
            Verdict::Allow
        );
        assert_eq!(
            blocker.check("https://ads.example/allowed.js", page, "script", "GET"),
            Verdict::Allow
        );
    }

    #[test]
    fn third_party_rules_only_apply_to_other_sites() {
        let (blocker, _) = blocker("third");
        assert_eq!(
            blocker.check(
                "https://tracker.example/pixel",
                "https://shop.example.net/",
                "image",
                "GET"
            ),
            Verdict::Block
        );
        assert_eq!(
            blocker.check(
                "https://tracker.example/pixel",
                "https://tracker.example/",
                "image",
                "GET"
            ),
            Verdict::Allow
        );
    }

    #[test]
    fn redirect_rules_answer_with_a_stand_in() {
        let (blocker, _) = blocker("redirect");
        match blocker.check(
            "https://cdn.example/ad.js",
            "https://site.example.net/",
            "script",
            "GET",
        ) {
            Verdict::Replace { content_type, body } => {
                assert_eq!(content_type, "application/javascript");
                assert!(String::from_utf8(body).unwrap().contains("use strict"));
            }
            other => panic!("expected a stand-in, got {other:?}"),
        }
    }

    #[test]
    fn site_rules_become_a_page_script() {
        let (blocker, _) = blocker("cosmetic");
        let script = blocker
            .page_script("https://www.example.org/page")
            .expect("site has rules");
        assert!(script.contains(".ad-banner{display:none!important}"));
        assert!(script.contains("#sponsored{display:none!important}"));
        assert!(script.contains(r#"var site = "www.example.org";"#));
        // Each script runs only on its own site, so several can stay registered at once.
        assert!(script.contains("if (location.hostname !== site) return;"));
        assert!(blocker.page_script("https://other.example.net/").is_none());
    }

    fn update(remove: &[&str], add: Option<(&str, &str)>) -> ScriptChange {
        ScriptChange::Update {
            remove: remove.iter().map(|id| id.to_string()).collect(),
            add: add.map(|(site, script)| (site.to_string(), script.to_string())),
        }
    }

    #[test]
    fn a_site_script_is_registered_before_its_first_page() {
        let mut scripts = PageScripts::default();
        let change = scripts.plan("https://www.youtube.com/watch?v=x", Some("S".into()));
        assert_eq!(change, update(&[], Some(("www.youtube.com", "S"))));
    }

    #[test]
    fn a_registered_script_is_reused_when_its_scriptlets_change_order() {
        let folder = temp_folder("order");
        let mut list = TEST_LIST.to_string();
        for name in ["aaa", "bbb", "ccc", "ddd", "eee", "fff"] {
            list += &format!("example.org##+js(set, {name}, noopFunc)\n");
            list += &format!("example.org##+js(aopr, {name})\n");
        }
        list += "example.org##+js(nostif, x)\nexample.org##+js(json-prune, y)\n";
        std::fs::write(folder.join("easylist.txt"), list).unwrap();
        let blocker = Blocker::load(&folder, folder.join("allowlist.txt")).unwrap();
        let url = "https://example.org/page";
        let first = blocker.page_script(url).unwrap();
        assert!(first.contains("noopFunc"));

        let mut scripts = PageScripts::default();
        scripts.added("example.org".into(), &first, "id1".into());
        for _ in 0..20 {
            let change = scripts.plan(url, blocker.page_script(url));
            assert_eq!(change, ScriptChange::None);
        }
    }

    #[test]
    fn a_registered_script_is_reused() {
        let mut scripts = PageScripts::default();
        scripts.added("www.youtube.com".into(), "S", "id1".into());
        let change = scripts.plan("https://www.youtube.com/results", Some("S".into()));
        assert_eq!(change, ScriptChange::None);
    }

    #[test]
    fn changed_rules_replace_the_old_script() {
        let mut scripts = PageScripts::default();
        scripts.added("www.youtube.com".into(), "old", "id1".into());
        let change = scripts.plan("https://www.youtube.com/", Some("new".into()));
        assert_eq!(change, update(&["id1"], Some(("www.youtube.com", "new"))));
    }

    #[test]
    fn turning_a_site_off_removes_its_script() {
        let mut scripts = PageScripts::default();
        scripts.added("www.youtube.com".into(), "S", "id1".into());
        assert_eq!(
            scripts.plan("https://www.youtube.com/", None),
            update(&["id1"], None)
        );
        // Once removed, nothing more needs to change there.
        assert_eq!(
            scripts.plan("https://www.youtube.com/", None),
            ScriptChange::None
        );
    }

    #[test]
    fn sites_without_rules_and_other_pages_change_nothing() {
        let mut scripts = PageScripts::default();
        scripts.added("www.youtube.com".into(), "S", "id1".into());
        assert_eq!(
            scripts.plan("https://example.com/", None),
            ScriptChange::None
        );
        assert_eq!(
            scripts.plan("about:blank", Some("S".into())),
            ScriptChange::None
        );
    }

    #[test]
    fn only_the_most_recent_sites_stay_registered() {
        let mut scripts = PageScripts::default();
        scripts.added("a.example".into(), "A", "id-a".into());
        scripts.added("b.example".into(), "B", "id-b".into());
        scripts.added("c.example".into(), "C", "id-c".into());
        // Visiting a.example again makes it the most recent, so b.example goes first.
        assert_eq!(
            scripts.plan("https://a.example/", Some("A".into())),
            ScriptChange::None
        );
        let change = scripts.plan("https://d.example/", Some("D".into()));
        assert_eq!(change, update(&["id-b"], Some(("d.example", "D"))));
    }

    #[test]
    fn sites_can_be_turned_off_and_on_and_it_is_remembered() {
        let (mut blocker, folder) = blocker("toggle");
        let page = "https://news.example.net/a";
        assert!(blocker.is_on_for(page));
        assert!(!blocker.toggle_site(page));
        assert!(!blocker.is_on_for(page));
        assert_eq!(
            blocker.check("https://ads.example/x.png", page, "image", "GET"),
            Verdict::Allow
        );
        assert!(blocker.page_script("https://news.example.net/b").is_none());

        // A fresh blocker reads the saved choice.
        let reloaded = Blocker::load(&folder, folder.join("allowlist.txt")).unwrap();
        assert!(!reloaded.is_on_for(page));
        assert!(reloaded.is_on_for("https://other.example.net/"));

        assert!(blocker.toggle_site(page));
        assert!(blocker.is_on_for(page));
    }

    #[test]
    fn compiled_engine_is_cached_and_reused() {
        let (_, folder) = blocker("cache");
        assert!(folder.join(ENGINE_CACHE).exists());
        assert!(cache_is_current(&folder));
        // Loading again uses the cache and still blocks.
        let again = Blocker::load(&folder, folder.join("allowlist.txt")).unwrap();
        assert_eq!(
            again.check(
                "https://ads.example/x.png",
                "https://a.example.net/",
                "image",
                "GET"
            ),
            Verdict::Block
        );
    }

    #[test]
    fn missing_and_old_files_are_stale() {
        let (_, folder) = blocker("stale");
        let now = SystemTime::now();
        let stale: Vec<&str> = stale_downloads(&folder, now)
            .iter()
            .map(|d| d.file)
            .collect();
        assert!(!stale.contains(&"easylist.txt"));
        assert!(stale.contains(&"ublock-filters.txt"));

        let later = now + REFRESH_AFTER + Duration::from_secs(60);
        assert_eq!(stale_downloads(&folder, later).len(), FILTER_LISTS.len());
    }

    #[test]
    fn error_pages_are_not_saved_as_lists() {
        assert!(!looks_valid("<!doctype html><html>Not found</html>"));
        assert!(!looks_valid("||short.example^"));
        let real = (0..100)
            .map(|i| format!("||ads{i}.example^\n"))
            .collect::<String>();
        assert!(looks_valid(&real));
    }

    #[test]
    fn bundled_scriptlets_load() {
        let resources = bundled_resources();
        let names: Vec<&str> = resources.iter().map(|r| r.name.as_str()).collect();
        for needed in [
            "json-prune.js",
            "set-constant.js",
            "safe-self.fn",
            "noop.js",
            "google-ima.js",
        ] {
            assert!(names.contains(&needed), "missing {needed}");
        }
    }

    #[test]
    fn scriptlet_rules_inject_code() {
        let folder = temp_folder("scriptlets");
        std::fs::write(
            folder.join("ublock-filters.txt"),
            "! Title: test\nexample.com##+js(set-constant, adsEnabled, false)\n",
        )
        .unwrap();
        let blocker = Blocker::load(&folder, folder.join("allowlist.txt")).unwrap();
        let script = blocker
            .page_script("https://www.example.com/")
            .expect("has a scriptlet");
        assert!(script.contains("adsEnabled"));
        assert!(script.contains("function setConstant"));
    }

    #[test]
    fn scriptlets_get_the_shared_globals_they_expect() {
        // uBlock Origin's scriptlets read a `scriptletGlobals` object that its own
        // injector defines. Without it, every scriptlet using `safeSelf` throws.
        let folder = temp_folder("scriptlet-globals");
        std::fs::write(
            folder.join("ublock-filters.txt"),
            "! Title: test\nexample.com##+js(set-constant, adsEnabled, false)\n",
        )
        .unwrap();
        let blocker = Blocker::load(&folder, folder.join("allowlist.txt")).unwrap();
        let script = blocker.page_script("https://www.example.com/").unwrap();
        let defined = script
            .find("const scriptletGlobals = {};")
            .expect("globals are defined");
        let used = script
            .find("scriptletGlobals.bcSecret")
            .expect("safeSelf reads them");
        assert!(defined < used);
    }

    #[test]
    fn host_names_are_extracted() {
        assert_eq!(
            host_of("https://www.YouTube.com/watch?v=1").as_deref(),
            Some("www.youtube.com")
        );
        assert_eq!(
            host_of("http://user:pw@example.com:8080/x").as_deref(),
            Some("example.com")
        );
        assert_eq!(host_of("https://[::1]:3000/").as_deref(), Some("::1"));
        assert_eq!(host_of("about:blank"), None);
        assert_eq!(host_of("https:///nohost"), None);
    }

    /// Runs against real downloaded lists when ADBLOCK_LISTS points at a folder of them:
    /// `ADBLOCK_LISTS=/path cargo test real_lists -- --nocapture --ignored`
    #[test]
    #[ignore]
    fn real_lists() {
        let folder = PathBuf::from(std::env::var("ADBLOCK_LISTS").expect("set ADBLOCK_LISTS"));
        let _ = std::fs::remove_file(folder.join(ENGINE_CACHE));

        let started = std::time::Instant::now();
        let blocker = Blocker::load(&folder, folder.join("allowlist.txt")).unwrap();
        println!("compiled in {:?}", started.elapsed());
        println!(
            "cache size: {} KB",
            std::fs::metadata(folder.join(ENGINE_CACHE)).unwrap().len() / 1024
        );

        let started = std::time::Instant::now();
        let _cached = Blocker::load(&folder, folder.join("allowlist.txt")).unwrap();
        println!("loaded from cache in {:?}", started.elapsed());

        let checks = [
            (
                "https://securepubads.g.doubleclick.net/tag/js/gpt.js",
                "https://www.cnn.com/",
                "script",
            ),
            (
                "https://www.google-analytics.com/analytics.js",
                "https://www.example.com/",
                "script",
            ),
            (
                "https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js",
                "https://www.example.com/",
                "script",
            ),
            (
                "https://www.youtube.com/pagead/viewthroughconversion/123/",
                "https://www.youtube.com/watch?v=x",
                "xmlhttprequest",
            ),
            (
                "https://www.youtube.com/api/stats/ads?ver=2",
                "https://www.youtube.com/watch?v=x",
                "xmlhttprequest",
            ),
            (
                "https://rr3---sn-abc.googlevideo.com/videoplayback?expire=1",
                "https://www.youtube.com/watch?v=x",
                "xmlhttprequest",
            ),
            (
                "https://www.youtube.com/s/player/abc/player_ias.vflset/en_US/base.js",
                "https://www.youtube.com/watch?v=x",
                "script",
            ),
            (
                "https://static.twitchcdn.net/assets/core.js",
                "https://www.twitch.tv/",
                "script",
            ),
            (
                "https://video-weaver.example.hls.ttvnw.net/v1/playlist/abc.m3u8",
                "https://www.twitch.tv/",
                "xmlhttprequest",
            ),
            (
                "https://spade.twitch.tv/track",
                "https://www.twitch.tv/",
                "xmlhttprequest",
            ),
        ];
        let started = std::time::Instant::now();
        for (url, page, kind) in checks {
            let verdict = match blocker.check(url, page, kind, "GET") {
                Verdict::Allow => "allow".to_string(),
                Verdict::Block => "BLOCK".to_string(),
                Verdict::Replace { content_type, body } => {
                    format!("STAND-IN {content_type} {} bytes", body.len())
                }
            };
            println!("{verdict}  {kind}  {url}");
        }
        println!("{} checks in {:?}", checks.len(), started.elapsed());

        for page in [
            "https://www.youtube.com/watch?v=x",
            "https://www.twitch.tv/somechannel",
        ] {
            let resources = blocker.engine.url_cosmetic_resources(page);
            println!(
                "{page}: {} hide rules, {} procedural rules, scriptlets {} bytes",
                resources.hide_selectors.len(),
                resources.procedural_actions.len(),
                resources.injected_script.len()
            );
            let script = blocker.page_script(page).unwrap_or_default();
            let path = std::env::temp_dir().join(format!("{}.js", host_of(page).unwrap()));
            std::fs::write(&path, &script).unwrap();
            println!(
                "  page script: {} bytes -> {}",
                script.len(),
                path.display()
            );
        }
    }
}
