/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

//! Lists have parts for certain browsers only, between `!#if` and `!#endif`.

/// What is true for TyTon, with the names uBlock Origin gives it.
/// https://github.com/gorhill/uBlock/wiki/Static-filter-syntax#if-condition
const TRUE_HERE: &[&str] = &["true", "ext_ublock", "env_firefox", "cap_user_stylesheet"];

/// The lines of a list that are meant for TyTon, without comments.
pub fn rules(list: &str) -> impl Iterator<Item = &str> {
    // For each open `!#if`: whether its current part counts, and whether it did around it
    let mut open: Vec<(bool, bool)> = Vec::new();
    list.lines().map(str::trim).filter(move |line| {
        let counts = open.last().is_none_or(|(counts, _)| *counts);
        if let Some(directive) = line.strip_prefix("!#") {
            if let Some(condition) = directive.strip_prefix("if ") {
                open.push((counts && is_true(condition), counts));
            } else if directive == "else" {
                if let Some((counts, around)) = open.last_mut() {
                    *counts = *around && !*counts;
                }
            } else if directive == "endif" {
                open.pop();
            }
            return false;
        }
        counts && !line.is_empty() && !line.starts_with('!')
    })
}

/// Works out a condition such as `(ext_ublock || adguard) && !env_mobile`.
fn is_true(condition: &str) -> bool {
    let condition = condition.trim();
    if let Some((left, right)) = split_at(condition, "||") {
        return is_true(left) || is_true(right);
    }
    if let Some((left, right)) = split_at(condition, "&&") {
        return is_true(left) && is_true(right);
    }
    if let Some(rest) = condition.strip_prefix('!') {
        return !is_true(rest);
    }
    match condition.strip_prefix('(').and_then(|rest| rest.strip_suffix(')')) {
        Some(inside) => is_true(inside),
        None => TRUE_HERE.contains(&condition),
    }
}

/// Splits at the first `operator` that isn't in brackets.
fn split_at<'a>(condition: &'a str, operator: &str) -> Option<(&'a str, &'a str)> {
    let mut depth = 0;
    for (index, byte) in condition.bytes().enumerate() {
        match byte {
            b'(' => depth += 1,
            b')' => depth -= 1,
            _ if depth == 0 && condition.as_bytes()[index..].starts_with(operator.as_bytes()) => {
                return Some((&condition[..index], &condition[index + operator.len()..]));
            }
            _ => {}
        }
    }
    None
}
