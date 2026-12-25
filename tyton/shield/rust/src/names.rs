/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

//! The class names and ids that some hide rule starts with, about 13,000 of them.
//!
//! Every page's process has a copy of this table, and looks up each class and id a page uses.
//! Only for the few it finds here does it ask for the rules themselves. A slot holds a part of
//! a name's hash, so about 1 in 50,000 other names looks like a hit; asking settles it.

/// The hash that every name in the engine (nsAtom) already carries: mozilla::HashString. It takes
/// two UTF-16 units at a time, and one that is left over as two bytes.
pub fn hash_of(name: &str) -> u32 {
    let add = |hash: u32, value: u32| 0x9E37_79B9u32.wrapping_mul(hash.rotate_left(5) ^ value);
    let mut units = name.encode_utf16().map(u32::from);
    let mut hash = 0;
    while let Some(first) = units.next() {
        hash = match units.next() {
            Some(second) => add(hash, first | second << 16),
            None => add(add(hash, first & 0xff), first >> 8),
        };
    }
    hash
}

/// What a slot holds for a hash. An empty slot is 0. Shield.cpp does the same.
fn mark(hash: u32) -> u16 {
    ((hash & 0xffff) as u16).max(1)
}

/// The slot where the search for a hash begins. Shield.cpp does the same.
fn first_slot(hash: u32, slots: usize) -> usize {
    (hash >> 16) as usize & (slots - 1)
}

/// The smallest table: 64 KB, less than half full with today's lists.
const SLOTS: usize = 1 << 15;

#[derive(Debug, PartialEq)]
pub struct Names(Vec<u16>);

impl Names {
    pub fn new<'a>(names: impl ExactSizeIterator<Item = &'a str>) -> Self {
        let mut slots = vec![0; SLOTS.max((names.len() * 2).next_power_of_two())];
        for name in names {
            let hash = hash_of(name);
            let mut slot = first_slot(hash, slots.len());
            while slots[slot] != 0 && slots[slot] != mark(hash) {
                slot = (slot + 1) & (slots.len() - 1);
            }
            slots[slot] = mark(hash);
        }
        Self(slots)
    }

    pub fn may_have(&self, name: &str) -> bool {
        let hash = hash_of(name);
        let mut slot = first_slot(hash, self.0.len());
        while self.0[slot] != 0 {
            if self.0[slot] == mark(hash) {
                return true;
            }
            slot = (slot + 1) & (self.0.len() - 1);
        }
        false
    }

    pub fn slots(&self) -> &[u16] {
        &self.0
    }

    /// `None` if a search could run in circles.
    pub fn from_slots(slots: Vec<u16>) -> Option<Self> {
        (slots.len().is_power_of_two() && slots.contains(&0)).then_some(Self(slots))
    }
}
