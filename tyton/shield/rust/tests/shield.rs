/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

//! Run with tools/test-shield.sh.

use tyton_shield::{hash_of, List, PageRules, Shield, Verdict};

/// Compiles rules as one of uBlock Origin's own lists.
fn shield(rules: &str) -> Shield {
    compile(rules, true)
}

fn compile(rules: &str, trusted: bool) -> Shield {
    tyton_shield::set_site_finder(Box::new(|host| {
        // Enough of the list of public suffixes for these tests
        let labels = if host.ends_with(".co.uk") { 3 } else { 2 };
        host.rsplitn(labels + 1, '.').take(labels).map(|label| label.len() + 1).sum::<usize>() - 1
    }));
    let mut shield = Shield::compile(&[List { text: rules, trusted }]);
    shield.use_stand_ins(STAND_INS).unwrap();
    shield
}

/// What happens to a script from `url` on a page of news.example.
fn script(shield: &Shield, url: &str) -> Verdict {
    let host = url.split('/').nth(2).unwrap();
    shield.check(url, host, "news.example", "script", host != "news.example")
}

fn blocked(shield: &Shield, url: &str) -> bool {
    script(shield, url) == Verdict::Block
}

fn page(shield: &Shield, url: &str) -> PageRules {
    shield.page(url)
}

/// `return 0;`, and a scriptlet that needs trust
const STAND_INS: &str = r#"[
    {"name": "noop.js", "aliases": ["noopjs"], "kind": {"mime": "application/javascript"}, "content": "KGZ1bmN0aW9uKCkge30pKCk7"},
    {"name": "set-constant.js", "aliases": ["set.js"], "kind": {"mime": "application/javascript"}, "content": "ZnVuY3Rpb24gc2V0Q29uc3RhbnQobmFtZSwgdmFsdWUpIHsgd2luZG93W25hbWVdID0gdmFsdWU7IH0="},
    {"name": "trusted-set.js", "aliases": [], "kind": {"mime": "application/javascript"}, "content": "ZnVuY3Rpb24gdHJ1c3RlZFNldChuYW1lKSB7IHdpbmRvd1tuYW1lXSA9IDE7IH0=", "permission": 1}
]"#;

#[test]
fn requests_of_ads_are_blocked() {
    let shield = shield("||ads.example^\n/banner/*/ad.\n||news.example/own-ads.js$script");
    assert!(blocked(&shield, "https://ads.example/x.js"));
    assert!(blocked(&shield, "https://cdn.ads.example/x.js"));
    assert!(blocked(&shield, "https://cdn.example/banner/300/ad.js"));
    assert!(blocked(&shield, "https://news.example/own-ads.js"));
    assert!(!blocked(&shield, "https://news.example/app.js"));
    assert!(!blocked(&shield, "https://notads.example/x.js"));
}

#[test]
fn exceptions_let_requests_through() {
    let shield = shield("||ads.example^\n@@||ads.example/needed.js$script,domain=news.example\n||ads.example/worst.js$important\n@@||ads.example/worst.js");
    assert!(!blocked(&shield, "https://ads.example/needed.js"));
    assert!(blocked(&shield, "https://ads.example/other.js"));
    assert!(blocked(&shield, "https://ads.example/worst.js"));
}

#[test]
fn a_blocked_script_can_have_a_stand_in() {
    let shield = shield("||ads.example/player.js$script,redirect=noopjs");
    assert_eq!(
        script(&shield, "https://ads.example/player.js"),
        Verdict::Answer { mime: "application/javascript".into(), body: b"(function() {})();".to_vec() }
    );
}

#[test]
fn tracking_parts_are_cut_from_addresses() {
    let shield = shield("$removeparam=utm_source");
    let verdict = shield.check(
        "https://news.example/story?id=7&utm_source=mail", "news.example", "news.example", "document", false,
    );
    assert_eq!(verdict, Verdict::GoTo("https://news.example/story?id=7".into()));
}

#[test]
fn an_address_without_tracking_parts_stays_as_it_is() {
    let shield = shield("$removeparam=utm_source");
    let verdict = shield.check("https://news.example/story?id=7", "news.example", "news.example", "document", false);
    assert_eq!(verdict, Verdict::Pass);
}

#[test]
fn names_with_a_hide_rule_can_be_told_from_others() {
    let shield = shield("##.ad-box\n###sponsor\n##.promo > a[href]\n##.md\\:ad");
    for name in ["ad-box", "sponsor", "promo", "md:ad"] {
        assert!(shield.may_hide(name), "{name}");
    }
    let others = (0..10_000).filter(|number| shield.may_hide(&format!("name-{number}"))).count();
    assert!(others < 5, "{others} of 10000 names looked like ads");
}

#[test]
fn hash_is_the_same_as_the_engines() {
    // What mozilla::HashString in mfbt/HashFunctions.h gives, which every nsAtom has at hand
    for (name, hash) in [
        ("", 0),
        ("a", 0x632985ce),
        ("ad", 0x7f491f19),
        ("AdBox", 0x330fe8c6),
        ("ad-box", 0x3ffbf831),
        ("werbung-größe", 0x34495e4d),
        ("\u{1F980}", 0xb1a392ce),
    ] {
        assert_eq!(hash_of(name), hash, "{name}");
    }
}

#[test]
fn rules_for_all_sites_come_when_their_name_shows_up() {
    let shield = shield("##.ad-box\n###sponsor\n##.promo > a[href]");
    let css = shield.hide(&["ad-box", "text"], &["main"], "https://news.example/");
    assert_eq!(css, ".ad-box{display:none!important}");
    let css = shield.hide(&["promo"], &["sponsor"], "https://news.example/");
    assert_eq!(css, ".promo > a[href]{display:none!important}\n#sponsor{display:none!important}");
}

#[test]
fn a_site_can_be_spared_from_a_rule_for_all_sites() {
    let shield = shield("##.ad-box\nnews.example#@#.ad-box\n~shop.example##.promo\n##.other");
    assert_eq!(shield.hide(&["ad-box"], &[], "https://news.example/"), "");
    assert_ne!(shield.hide(&["ad-box"], &[], "https://shop.example/"), "");
    assert_ne!(shield.hide(&["promo"], &[], "https://news.example/"), "");
    assert_eq!(shield.hide(&["promo"], &[], "https://shop.example/"), "");
}

#[test]
fn a_rule_for_all_sites_can_be_taken_back() {
    let shield = shield("##.ad-box\n##[data-ad]\n#@#.ad-box\n#@#[data-ad]");
    assert!(!shield.may_hide("ad-box"));
    assert_eq!(shield.hide(&["ad-box"], &[], "https://news.example/"), "");
    assert_eq!(shield.everywhere(), "");
}

#[test]
fn rules_without_a_name_are_one_sheet_for_all_pages() {
    let shield = shield("##[data-ad]\n##a[href^=\"https://ads.example/\"]\n##[data-ad]\n##.ad-box");
    assert_eq!(
        shield.everywhere(),
        "[data-ad]{display:none!important}\na[href^=\"https://ads.example/\"]{display:none!important}"
    );
    let rules = page(&shield, "https://news.example/");
    assert!(rules.everywhere && rules.names);
    assert_eq!(rules.css, "");
}

#[test]
fn a_site_spared_from_the_shared_sheet_gets_its_own() {
    let shield = shield("##[data-ad]\n##[data-promo]\nnews.example#@#[data-ad]");
    let rules = page(&shield, "https://news.example/");
    assert!(!rules.everywhere);
    assert!(rules.names);
    assert_eq!(rules.css, "[data-promo]{display:none!important}");
}

#[test]
fn a_page_can_be_spared_from_all_general_rules() {
    let shield = shield("##[data-ad]\n##.ad-box\nnews.example##.own\n@@||news.example^$generichide");
    let rules = page(&shield, "https://news.example/");
    assert!(!rules.everywhere && !rules.names);
    assert_eq!(rules.css, ".own{display:none!important}");
    assert_eq!(shield.hide(&["ad-box"], &[], "https://news.example/"), "");
}

#[test]
fn a_list_of_selectors_counts_as_several_rules() {
    let shield = shield("##.ad-one, .ad-two:not(.a, .b), [data-ad=\",\"]");
    assert!(shield.may_hide("ad-one") && shield.may_hide("ad-two"));
    assert_eq!(shield.hide(&["ad-two"], &[], "https://news.example/"), ".ad-two:not(.a, .b){display:none!important}");
    assert_eq!(shield.everywhere(), "[data-ad=\",\"]{display:none!important}");
}

#[test]
fn rules_of_a_site_apply_there_alone() {
    let shield = shield("news.example##.own\nsport.news.example##.match\nshop.*##.offer\nnews.example##.box:style(height: 0 !important)");
    assert_eq!(
        page(&shield, "https://sport.news.example/today").css,
        ".box{height: 0 !important}\n.match{display:none!important}\n.own{display:none!important}"
    );
    assert_eq!(page(&shield, "https://shop.co.uk/").css, ".offer{display:none!important}");
    assert_eq!(page(&shield, "https://shop.example/").css, ".offer{display:none!important}");
    assert_eq!(page(&shield, "https://other.example/").css, "");
}

#[test]
fn rules_that_look_at_more_than_css_are_kept_apart() {
    let shield = shield(concat!(
        "news.example##.post:has-text(/^Sponsored/i) > .body\n",
        "news.example##.post:has(> .label:has-text(Ad))\n",
        "news.example##.post:has(> .label)\n",
        "news.example##.lock:remove-class(no-scroll)\n",
        "news.example##.gate:remove()\n",
        "news.example##.x:upward(2):style(opacity: 1)\n",
        "news.example#?#.card:-abp-has(.tag):-abp-contains(Anzeige)\n",
        "news.example##.y:has-text(\"Ad: \")\n",
        "news.example##.z:matches-attr(\"href\"=\"/^.{100,}/\")\n",
    ));
    let rules = page(&shield, "https://news.example/");
    assert_eq!(rules.css, ".post:has(> .label){display:none!important}");
    let mut found: Vec<serde_json::Value> = rules.actions.iter().map(|rule| serde_json::from_str(rule).unwrap()).collect();
    found.sort_by_key(|rule| rule.to_string());
    let mut expected = vec![
        serde_json::json!({"steps": [["css", ".post"], ["has-text", "/^Sponsored/i"], ["css", " > .body"]]}),
        serde_json::json!({"steps": [["css", ".post"], ["has", [["css", "> .label"], ["has-text", "Ad"]]]]}),
        serde_json::json!({"steps": [["css", ".lock"]], "action": ["remove-class", "no-scroll"]}),
        serde_json::json!({"steps": [["css", ".gate"]], "action": ["remove", ""]}),
        serde_json::json!({"steps": [["css", ".x"], ["upward", "2"]], "action": ["style", "opacity: 1"]}),
        serde_json::json!({"steps": [["css", ".card:has(.tag)"], ["has-text", "Anzeige"]]}),
        serde_json::json!({"steps": [["css", ".y"], ["has-text", "Ad: "]]}),
        serde_json::json!({"steps": [["css", ".z"], ["matches-attr", "\"href\"=\"/^.{100,}/\""]]}),
    ];
    expected.sort_by_key(|rule| rule.to_string());
    assert_eq!(found, expected);
}

#[test]
fn unsafe_styles_are_left_out() {
    let shield = shield(concat!(
        "news.example##.a:style(background: url(https://spy.example/) !important)\n",
        "news.example##.b:style(color: red} body {display: none)\n",
        "news.example##.c{} body\n",
        "##[d]{} body\n",
        "news.example##.e[title=\"{}\"]\n",
    ));
    assert_eq!(page(&shield, "https://news.example/").css, ".e[title=\"{}\"]{display:none!important}");
    assert_eq!(shield.everywhere(), "");
}

#[test]
fn lists_say_which_rules_are_for_which_browser() {
    let shield = shield(concat!(
        "!#if env_firefox\n##.fits\n!#else\n##.other\n!#endif\n",
        "!#if env_chromium\n##.chromium\n!#if env_firefox\n##.inside\n!#endif\n##.after\n!#endif\n",
        "!#if !env_mobile\n##.computer\n!#endif\n",
        "!#if (ext_ublock || adguard) && !cap_html_filtering\n##.both\n!#endif\n",
        "!#if something_new\n##.unknown\n!#endif\n",
        "##.end\n",
    ));
    for name in ["fits", "computer", "both", "end"] {
        assert!(shield.may_hide(name), "{name}");
    }
    for name in ["other", "chromium", "inside", "after", "unknown"] {
        assert!(!shield.may_hide(name), "{name}");
    }
}

#[test]
fn scripts_for_a_site_come_from_the_stand_ins() {
    let shield = shield("news.example##+js(set, adsOff, 1)\nnews.example,shop.example##+js(set, other, 2)\nnews.example#@#+js(set, other, 2)");
    let script = page(&shield, "https://news.example/").script;
    assert!(script.contains("function setConstant") && script.contains("adsOff"));
    assert!(script.starts_with("(function() {\nconst scriptletGlobals = {};\n") && script.ends_with("\n})();"));
    assert!(!script.contains("other"));
    assert!(page(&shield, "https://shop.example/").script.contains("other"));
    assert_eq!(page(&shield, "https://more.example/").script, "");
}

#[test]
fn powerful_scripts_are_for_trusted_lists_only() {
    let rule = "news.example##+js(trusted-set, x)";
    assert!(page(&compile(rule, true), "https://news.example/").script.contains("trustedSet"));
    assert_eq!(page(&compile(rule, false), "https://news.example/").script, "");
}

#[test]
fn extra_security_rules_of_a_page_are_passed_on() {
    let shield = shield("||news.example^$csp=script-src 'self'");
    let csp = |url, host| shield.csp(url, host, host, "document", false);
    assert_eq!(csp("https://news.example/", "news.example").as_deref(), Some("script-src 'self'"));
    assert_eq!(csp("https://shop.example/", "shop.example"), None);
}

#[test]
fn a_saved_shield_works_like_the_first_one() {
    let first = shield("||ads.example^\n##.ad-box\n##[data-ad]\nnews.example##.own");
    let mut second = Shield::open(first.save()).expect("opens");
    second.use_stand_ins(STAND_INS).unwrap();
    assert!(blocked(&second, "https://ads.example/x.js"));
    assert!(second.may_hide("ad-box") && !second.may_hide("content"));
    assert_eq!(second.everywhere(), first.everywhere());
    assert_eq!(page(&second, "https://news.example/"), page(&first, "https://news.example/"));
}

#[test]
fn a_damaged_file_is_not_opened() {
    let saved = shield("||ads.example^\n##.ad-box\n##[data-ad]").save();
    assert!(Shield::open(Vec::new()).is_none());
    assert!(Shield::open(b"something else entirely, but long enough to look at".to_vec()).is_none());
    for length in (0..saved.len()).step_by(7) {
        assert!(Shield::open(saved[..length].to_vec()).is_none(), "cut off at {length}");
    }
    let mut changed = saved.clone();
    let middle = changed.len() / 2;
    changed[middle] ^= 0xff;
    assert!(Shield::open(changed).is_none());
}

/// With the real lists: SHIELD_LISTS=<folder> tools/test-shield.sh --release -- --ignored --nocapture
#[test]
#[ignore]
fn real_lists() {
    fn timed<T>(what: &str, times: u32, mut work: impl FnMut() -> T) -> T {
        let start = std::time::Instant::now();
        let mut result = work();
        for _ in 1..times {
            result = work();
        }
        println!("{what}: {:?}", start.elapsed() / times);
        result
    }
    shield("");
    let folder = std::env::var("SHIELD_LISTS").expect("SHIELD_LISTS names the folder with the lists");
    let files: Vec<(String, bool)> = std::fs::read_dir(folder).unwrap()
        .map(|entry| entry.unwrap().path())
        .filter(|path| path.extension().is_some_and(|end| end == "txt"))
        .map(|path| (std::fs::read_to_string(&path).unwrap(), !path.to_string_lossy().contains("easy")))
        .collect();
    let lists: Vec<List> = files.iter().map(|(text, trusted)| List { text, trusted: *trusted }).collect();

    let first = timed("compile", 1, || Shield::compile(&lists));
    let saved = timed("save", 1, || first.save());
    let mut shield = timed("open", 5, || Shield::open(saved.clone()).unwrap());
    let stand_ins = std::fs::read_to_string(concat!(env!("CARGO_MANIFEST_DIR"), "/../stand-ins.json")).unwrap();
    timed("stand-ins", 1, || shield.use_stand_ins(&stand_ins).unwrap());
    println!(
        "file {} KB, sheet for all pages {} KB with {} rules, table {} KB, {} of {} slots used",
        saved.len() / 1024,
        shield.everywhere().len() / 1024,
        shield.everywhere().lines().count(),
        shield.names().len() * 2 / 1024,
        shield.names().iter().filter(|slot| **slot != 0).count(),
        shield.names().len(),
    );

    let check = |url: &str, kind: &str| shield.check(url, url.split('/').nth(2).unwrap(), "www.nytimes.com", kind, true);
    let ad = "https://securepubads.g.doubleclick.net/tag/js/gpt.js?network-code=29390238";
    let image = "https://static01.nyt.com/images/2026/12/24/multimedia/24xmas-photo/24xmas-photo-threeByTwoSmallAt2X.jpg?quality=75&auto=webp";
    timed("check an ad", 1000, || check(ad, "script"));
    timed("check an image", 1000, || check(image, "image"));
    assert!(matches!(check(ad, "script"), Verdict::Answer { .. }));
    assert_eq!(check(image, "image"), Verdict::Pass);

    for url in ["https://www.youtube.com/watch?v=1", "https://www.twitch.tv/", "https://www.nytimes.com/", "https://en.wikipedia.org/wiki/Ad", "https://www.reddit.com/", "https://www.google.com/search?q=shoes"] {
        let rules = timed(url, 100, || shield.page(url));
        println!(
            "    css {} B in {} rules, script {} KB, {} other rules, shared sheet: {}",
            rules.css.len(), rules.css.lines().count(), rules.script.len() / 1024, rules.actions.len(), rules.everywhere,
        );
        for rule in rules.actions.iter().take(3) {
            println!("        {rule}");
        }
    }
    timed("rules for a name", 1000, || shield.hide(&["ad-box", "ad-container"], &["ads"], "https://en.wikipedia.org/wiki/Ad"));
    let youtube = shield.page("https://www.youtube.com/watch?v=1");
    assert!(youtube.script.contains("adPlacements"));
    let mut every: Vec<&str> = files.iter().flat_map(|(text, _)| text.lines()).filter(|line| line.contains("##") || line.contains("#?#")).collect();
    every.dedup();
    println!("{} hide rules in the lists", every.len());
}
