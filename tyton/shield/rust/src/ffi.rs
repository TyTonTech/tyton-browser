/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

//! What Shield.cpp calls. Functions on an open shield belong on the main thread; opening one
//! belongs on another, since that takes a while.

use std::path::PathBuf;

use nsstring::{nsACString, nsAString, nsCString};
use thin_vec::ThinVec;

use crate::{Shield, Verdict};

/// uBlock Origin's scripts and stand-in files, which the lists refer to by name.
static STAND_INS: &str = include_str!("../../stand-ins.json");

/// `finder` gets a host (text and length) and tells how many bytes of its end are one
/// owner's: 9 for `www.bbc.co.uk`, because of `bbc.co.uk`.
#[no_mangle]
pub extern "C" fn tyton_shield_set_site_finder(finder: extern "C" fn(*const u8, usize) -> usize) {
    crate::set_site_finder(Box::new(move |host| finder(host.as_ptr(), host.len())));
}

/// Opens the lists in a folder, or null if there are none. They are compiled if one of them is
/// newer than the last time.
#[no_mangle]
pub extern "C" fn tyton_shield_open(folder: &nsAString) -> *mut Shield {
    let folder = PathBuf::from(folder.to_string());
    Shield::open_folder(&folder).map_or(std::ptr::null_mut(), |mut shield| {
        if let Err(error) = shield.use_stand_ins(STAND_INS) {
            eprintln!("TyTon: the blocker's stand-ins can't be read: {error}");
        }
        Box::into_raw(Box::new(shield))
    })
}

/// # Safety
/// `shield` has to come from `tyton_shield_open`, and this has to be its last use.
#[no_mangle]
pub unsafe extern "C" fn tyton_shield_close(shield: *mut Shield) {
    if !shield.is_null() {
        drop(Box::from_raw(shield));
    }
}

/// See `Verdict`, which has the same names.
#[repr(u8)]
pub enum TytonVerdict {
    Pass,
    Block,
    Answer,
    GoTo,
}

/// Looks at one request. `detail` gets the file to answer with, whose type goes to
/// `detail_mime`, or the address to go to.
#[no_mangle]
pub extern "C" fn tyton_shield_check(
    shield: &Shield,
    url: &nsACString,
    host: &nsACString,
    from: &nsACString,
    kind: &nsACString,
    third_party: bool,
    detail: &mut nsACString,
    detail_mime: &mut nsACString,
) -> TytonVerdict {
    match shield.check(&url.to_utf8(), &host.to_utf8(), &from.to_utf8(), &kind.to_utf8(), third_party) {
        Verdict::Pass => TytonVerdict::Pass,
        Verdict::Block => TytonVerdict::Block,
        Verdict::Answer { mime, body } => {
            detail.assign(&body);
            detail_mime.assign(&mime);
            TytonVerdict::Answer
        }
        Verdict::GoTo(url) => {
            detail.assign(&url);
            TytonVerdict::GoTo
        }
    }
}

/// Frees what can be made again.
#[no_mangle]
pub extern "C" fn tyton_shield_forget_patterns(shield: &mut Shield) {
    shield.forget_patterns();
}

/// Security rules for a page on top of its own, empty if there are none.
#[no_mangle]
pub extern "C" fn tyton_shield_csp(
    shield: &Shield,
    url: &nsACString,
    host: &nsACString,
    from: &nsACString,
    kind: &nsACString,
    third_party: bool,
    csp: &mut nsACString,
) {
    let found =
        shield.csp(&url.to_utf8(), &host.to_utf8(), &from.to_utf8(), &kind.to_utf8(), third_party);
    csp.assign(found.as_deref().unwrap_or_default());
}

/// What a page needs from the start, see `PageRules`.
#[no_mangle]
pub extern "C" fn tyton_shield_page(
    shield: &Shield,
    url: &nsACString,
    css: &mut nsACString,
    script: &mut nsACString,
    actions: &mut ThinVec<nsCString>,
    everywhere: &mut bool,
    names: &mut bool,
) {
    let rules = shield.page(&url.to_utf8());
    css.assign(&rules.css);
    script.assign(&rules.script);
    actions.extend(rules.actions.iter().map(nsCString::from));
    *everywhere = rules.everywhere;
    *names = rules.names;
}

/// The hide rules for classes and ids that turned up on a page.
#[no_mangle]
pub extern "C" fn tyton_shield_hide(
    shield: &Shield,
    classes: &ThinVec<nsCString>,
    ids: &ThinVec<nsCString>,
    url: &nsACString,
    css: &mut nsACString,
) {
    let classes: Vec<_> = classes.iter().map(|name| name.to_utf8()).collect();
    let ids: Vec<_> = ids.iter().map(|name| name.to_utf8()).collect();
    let classes: Vec<&str> = classes.iter().map(|name| &**name).collect();
    let ids: Vec<&str> = ids.iter().map(|name| &**name).collect();
    css.assign(&shield.hide(&classes, &ids, &url.to_utf8()));
}

/// The style sheet for all pages.
#[no_mangle]
pub extern "C" fn tyton_shield_everywhere(shield: &Shield, css: &mut nsACString) {
    css.assign(&shield.everywhere());
}

/// The table of names, see names.rs. Belongs to the shield.
#[no_mangle]
pub extern "C" fn tyton_shield_names(shield: &Shield, length: &mut usize) -> *const u16 {
    let slots = shield.names();
    *length = slots.len();
    slots.as_ptr()
}
