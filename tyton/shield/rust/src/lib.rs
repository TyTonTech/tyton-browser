/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

//! TyTon's built-in ad and tracker blocker.
//!
//! Matching requests against 130,000 rules is the job of the engine's own copy of Brave's
//! adblock-rust. This crate puts the lists in shape for it, and splits the rules that hide
//! something on a page so that a page costs as little as possible:
//! - rules of a site come with its pages;
//! - rules for all sites that start with a class or an id are asked for only when a page has
//!   such a name, which a small table tells (names.rs);
//! - the few others are one style sheet, shared by all pages.

mod conditions;
#[cfg(feature = "gecko")]
mod ffi;
mod folder;
mod names;
mod selectors;

use std::collections::HashSet;
use std::fs::File;
use std::hash::Hasher;
use std::path::Path;
use std::time::Duration;

use base64::prelude::{Engine as _, BASE64_STANDARD};
use etp_engine::lists::{FilterSet, ParseOptions};
use etp_engine::regex_manager::RegexManagerDiscardPolicy;
use etp_engine::request::Request;
use etp_engine::resources::{PermissionMask, Resource};
use etp_engine::url_parser::{set_domain_resolver, ResolvesDomain};
use etp_engine::Engine;
use memmap2::Mmap;
use serde::{Deserialize, Serialize};

pub use names::hash_of;
use names::Names;

/// A list of rules, as downloaded.
pub struct List<'a> {
    pub text: &'a str,
    /// uBlock Origin's own lists may use its powerful scripts.
    pub trusted: bool,
}

/// What to do about a request.
#[derive(Debug, PartialEq)]
pub enum Verdict {
    /// Leave it alone
    Pass,
    Block,
    /// Answer it with this file, which keeps the page working without what it asked for
    Answer { mime: String, body: Vec<u8> },
    /// Send it to this address, which is its own without the parts for tracking
    GoTo(String),
}

/// What a page needs from the start.
#[derive(Debug, Default, PartialEq, Serialize)]
pub struct PageRules {
    /// The page's own style sheet
    pub css: String,
    /// Code that runs before the page's own
    pub script: String,
    /// Hide rules that CSS can't express, each in JSON
    pub actions: Vec<String>,
    /// Whether the style sheet for all pages belongs here
    pub everywhere: bool,
    /// Whether to look out for names with a hide rule
    pub names: bool,
}

/// Tells how much of a host's end belongs to one owner: 11 for `www.bbc.co.uk` … `bbc.co.uk`.
type SiteFinder = Box<dyn Fn(&str) -> usize + Send + Sync>;

struct Finder(SiteFinder);

impl ResolvesDomain for Finder {
    fn get_host_domain(&self, host: &str) -> (usize, usize) {
        (host.len().saturating_sub((self.0)(host)), host.len())
    }
}

/// Has to happen once, before any page is looked at.
pub fn set_site_finder(finder: SiteFinder) {
    let _ = set_domain_resolver(Box::new(Finder(finder)));
}

pub struct Shield {
    engine: Engine,
    names: Names,
    /// Selectors of the rules for all sites that don't start with a name
    everywhere: Vec<String>,
}

/// Takes a file apart that the engine hands out as `data:text/plain;base64,dGV4dA==`.
fn stand_in(url: &str) -> Option<Verdict> {
    let (mime, content) = url.strip_prefix("data:")?.split_once(";base64,")?;
    let body = BASE64_STANDARD.decode(content).ok()?;
    Some(Verdict::Answer { mime: mime.to_string(), body })
}

/// A saved shield starts with this. The number goes up when the format changes.
const FORMAT: &[u8; 8] = b"TyTonS02";

/// How many bytes to put behind the first `length` ones of a saved shield, so that the engine
/// can use its data, which follows after a header, where it is.
fn padding(length: usize) -> usize {
    let start = length + Engine::SERIALIZED_HEADER_LENGTH;
    start.next_multiple_of(8) - start
}

impl Shield {
    /// Sorts and compiles lists. Takes about a second and belongs on a background thread.
    pub fn compile(lists: &[List]) -> Self {
        // `#@#.box` takes back the rule `##.box`, wherever that is.
        let withdrawn: HashSet<&str> = lists
            .iter()
            .flat_map(|list| conditions::rules(list.text))
            .filter_map(|rule| rule.strip_prefix("#@#"))
            .collect();

        let mut set = FilterSet::new(false);
        let mut names = HashSet::new();
        let mut everywhere = Vec::new();
        let mut known = HashSet::new();
        for list in lists {
            let options = ParseOptions {
                permissions: PermissionMask::from_bits(list.trusted.into()),
                ..ParseOptions::default()
            };
            let mut rules = String::with_capacity(list.text.len());
            let mut keep = |rule: std::fmt::Arguments| {
                let _ = std::fmt::Write::write_fmt(&mut rules, rule);
                rules.push('\n');
            };
            for rule in conditions::rules(list.text) {
                let Some((spared_sites, selectors)) = rule_for_all_sites(rule) else {
                    keep(format_args!("{rule}"));
                    continue;
                };
                for selector in selectors::split_list(selectors) {
                    if withdrawn.contains(selector)
                        || withdrawn.contains(selectors)
                        || !selectors::is_closed(selector)
                        || selectors::steps(selector).is_some()
                    {
                        continue;
                    }
                    if !spared_sites.is_empty() {
                        keep(format_args!("{}#@#{selector}", spared_sites.replace('~', "")));
                    }
                    if !known.insert(selector) {
                        continue;
                    }
                    if let Some(name) = selectors::name_of(selector) {
                        names.insert(name);
                        keep(format_args!("##{selector}"));
                    } else {
                        everywhere.push(selector.to_string());
                    }
                }
            }
            set.add_filter_list(&rules, options);
        }
        Self {
            engine: Engine::from_filter_set(set, true),
            names: Names::new(names.iter().map(String::as_str)),
            everywhere,
        }
    }

    /// The compiled lists, for `open` or for a file for `open_file`.
    pub fn save(&self) -> Vec<u8> {
        let everywhere = self.everywhere.join("\n");
        let mut part = Vec::new();
        for length in [everywhere.len(), self.names.slots().len()] {
            part.extend((length as u32).to_le_bytes());
        }
        part.extend(everywhere.as_bytes());
        part.extend(self.names.slots().iter().flat_map(|slot| slot.to_le_bytes()));
        let padding = padding(FORMAT.len() + size_of::<u64>() + part.len());
        part.resize(part.len() + padding, 0);

        let mut data = FORMAT.to_vec();
        data.extend(checksum(&part).to_le_bytes());
        data.extend(part);
        data.extend(self.engine.serialize());
        data
    }

    /// Opens saved lists. `None` if they are damaged or from another version of TyTon.
    pub fn open(data: Vec<u8>) -> Option<Self> {
        Self::open_data(data)
    }

    /// Opens saved lists that stay in their file instead of filling memory: the system reads
    /// what is needed and can let go of it again. Nobody may change the file from then on.
    pub fn open_file(path: &Path) -> Option<Self> {
        let file = File::open(path).ok()?;
        // Safety: the lists' files are only ever written once, under another name (folder.rs).
        Self::open_data(unsafe { Mmap::map(&file) }.ok()?)
    }

    fn open_data(owner: impl AsRef<[u8]> + Send + Sync + 'static) -> Option<Self> {
        let data = owner.as_ref();
        let (sum, part) = data.strip_prefix(FORMAT)?.split_first_chunk()?;
        let (everywhere_length, rest) = part.split_first_chunk()?;
        let (slots_length, rest) = rest.split_first_chunk()?;
        let everywhere_length = u32::from_le_bytes(*everywhere_length) as usize;
        let slots_length = u32::from_le_bytes(*slots_length) as usize;
        let (everywhere, rest) = rest.split_at_checked(everywhere_length)?;
        let (slots, rest) = rest.split_at_checked(slots_length.checked_mul(2)?)?;
        let (_, compiled) = rest.split_at_checked(padding(data.len() - rest.len()))?;
        if checksum(&part[..part.len() - compiled.len()]) != u64::from_le_bytes(*sum) {
            return None;
        }

        let names = Names::from_slots(
            slots.chunks_exact(2).map(|slot| u16::from_le_bytes([slot[0], slot[1]])).collect(),
        )?;
        let everywhere = std::str::from_utf8(everywhere).ok()?.lines().map(str::to_string).collect();
        let start = data.len() - compiled.len();
        let mut engine = Engine::default();
        // Safety: neither a `Vec` nor a mapped file gives other bytes the next time.
        unsafe { engine.deserialize_in_place(Box::new(owner), start) }.ok()?;
        Some(Self { engine, names, everywhere })
    }

    /// Takes the files that rules refer to by name: harmless stand-ins and scripts.
    pub fn use_stand_ins(&mut self, json: &str) -> Result<(), serde_json::Error> {
        self.engine.use_resources(serde_json::from_str::<Vec<Resource>>(json)?);
        Ok(())
    }

    /// Looks at one request. `from` is the host of the page or frame that makes it, and
    /// `kind` what it is for, by the names of the webRequest interface for extensions.
    pub fn check(&self, url: &str, host: &str, from: &str, kind: &str, third_party: bool) -> Verdict {
        let request = Request::preparsed(url, host, from, kind, third_party);
        let result = self.engine.check_network_request(&request);
        if !result.matched {
            return result.rewritten_url.map_or(Verdict::Pass, Verdict::GoTo);
        }
        result.redirect.as_deref().and_then(stand_in).unwrap_or(Verdict::Block)
    }

    /// Security rules (Content-Security-Policy) that a page gets on top of its own.
    pub fn csp(&self, url: &str, host: &str, from: &str, kind: &str, third_party: bool) -> Option<String> {
        self.engine.get_csp_directives(&Request::preparsed(url, host, from, kind, third_party))
    }

    /// Frees what was worked out for matching requests quickly, several MB after a while. The
    /// engine makes again what it needs.
    pub fn forget_patterns(&mut self) {
        self.engine.set_regex_discard_policy(RegexManagerDiscardPolicy {
            cleanup_interval: Duration::from_nanos(1),
            discard_unused_time: Duration::ZERO,
        });
        // Each call first tidies up as the last one said.
        self.engine.set_regex_discard_policy(RegexManagerDiscardPolicy::default());
    }

    /// What the page at `url` needs from the start.
    pub fn page(&self, url: &str) -> PageRules {
        let found = self.engine.url_cosmetic_resources(url);
        let mut css = Vec::new();
        let mut actions = Vec::new();
        for selector in &found.hide_selectors {
            match selectors::steps(selector) {
                None => css.extend(hide(&selectors::plain(selector))),
                Some(steps) => actions.push(Rule { steps, action: None }.to_json()),
            }
        }
        for rule in &found.procedural_actions {
            let Ok(CompiledRule { selector, action }) = serde_json::from_str(rule) else {
                continue;
            };
            let [Part { arg: selector }] = selector.as_slice() else {
                continue;
            };
            let argument = action.arg.unwrap_or_default();
            if action.kind == "style" && !selectors::is_harmless(&argument) {
                continue;
            }
            match selectors::steps(selector) {
                None if action.kind == "style" => {
                    let selector = selectors::plain(selector);
                    if selectors::is_closed(&selector) {
                        css.push(format!("{selector}{{{argument}}}"));
                    }
                }
                steps => actions.push(
                    Rule {
                        steps: steps.unwrap_or_else(|| {
                            vec![selectors::Step::Css(selectors::plain(selector))]
                        }),
                        action: Some((action.kind, argument)),
                    }
                    .to_json(),
                ),
            }
        }

        // A site that needs one of the rules for all sites to stay away has a sheet of its own.
        let spared = self.everywhere.iter().any(|selector| found.exceptions.contains(selector));
        if spared && !found.generichide {
            css.extend(
                self.everywhere
                    .iter()
                    .filter(|selector| !found.exceptions.contains(*selector))
                    .filter_map(|selector| hide(selector)),
            );
        }
        css.sort_unstable();
        actions.sort_unstable();
        PageRules {
            css: css.join("\n"),
            script: apart(&found.injected_script),
            actions,
            everywhere: !found.generichide && !spared,
            names: !found.generichide,
        }
    }

    /// The style sheet for all pages.
    pub fn everywhere(&self) -> String {
        let rules: Vec<_> = self.everywhere.iter().filter_map(|selector| hide(selector)).collect();
        rules.join("\n")
    }

    /// The table for pages to look up their classes and ids in, see names.rs.
    pub fn names(&self) -> &[u16] {
        self.names.slots()
    }

    /// Whether there is a rule for a class name or an id, by the table.
    pub fn may_hide(&self, name: &str) -> bool {
        self.names.may_have(name)
    }

    /// The rules for all sites that start with one of these names, as far as the page at
    /// `url` isn't spared from them.
    pub fn hide(&self, classes: &[&str], ids: &[&str], url: &str) -> String {
        let page = self.engine.url_cosmetic_resources(url);
        if page.generichide {
            return String::new();
        }
        let selectors = self.engine.hidden_class_id_selectors(classes, ids, &page.exceptions);
        let rules: Vec<_> = selectors.iter().filter_map(|selector| hide(selector)).collect();
        rules.join("\n")
    }
}

/// Takes `##.box` and `~a.example##.box` apart, into the sites that don't want the rule
/// and the selector. `None` for all other rules.
fn rule_for_all_sites(rule: &str) -> Option<(&str, &str)> {
    let (sites, rest) = rule.split_at(rule.find('#')?);
    let selector = rest.strip_prefix("##").or_else(|| rest.strip_prefix("#?#"))?.trim();
    let for_all = sites.is_empty() || sites.split(',').all(|site| site.trim().starts_with('~'));
    let is_other = selector.starts_with("+js(")
        || selector.starts_with('^')
        || [":style(", ":remove(", ":remove-attr(", ":remove-class("]
            .iter()
            .any(|action| selector.contains(action));
    (for_all && !is_other).then_some((sites, selector))
}

/// A rule that hides what a selector finds.
fn hide(selector: &str) -> Option<String> {
    selectors::is_closed(selector).then(|| format!("{selector}{{display:none!important}}"))
}

fn checksum(data: &[u8]) -> u64 {
    let mut hasher = std::collections::hash_map::DefaultHasher::new();
    hasher.write(data);
    hasher.finish()
}

/// Scripts share some functions and one object, all out of the page's sight.
fn apart(scripts: &str) -> String {
    if scripts.is_empty() {
        return String::new();
    }
    format!("(function() {{\nconst scriptletGlobals = {{}};\n{scripts}\n}})();")
}

/// A rule for the part of TyTon that runs beside a page, see ShieldRules.sys.mjs.
#[derive(Serialize)]
struct Rule {
    steps: Vec<selectors::Step>,
    /// What to do other than hide, and its argument
    #[serde(skip_serializing_if = "Option::is_none")]
    action: Option<(String, String)>,
}

impl Rule {
    fn to_json(&self) -> String {
        serde_json::to_string(self).unwrap_or_default()
    }
}

/// How the engine keeps a rule with an action.
#[derive(Deserialize)]
struct CompiledRule {
    selector: Vec<Part>,
    action: Action,
}

#[derive(Deserialize)]
struct Part {
    arg: String,
}

#[derive(Deserialize)]
struct Action {
    #[serde(rename = "type")]
    kind: String,
    arg: Option<String>,
}
