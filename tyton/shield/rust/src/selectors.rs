/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

//! Selectors of hide rules: plain CSS, and what the lists add to it.

use serde::ser::{Serialize, SerializeSeq, Serializer};

/// Goes through a selector and tells what is quoted, escaped or in brackets.
struct Scanner<'a> {
    text: &'a str,
    at: usize,
    depth: usize,
    quote: Option<u8>,
}

impl<'a> Scanner<'a> {
    fn new(text: &'a str) -> Self {
        Self { text, at: 0, depth: 0, quote: None }
    }

    /// The next byte outside of quotes, with its place and the number of open brackets
    /// around it. Brackets count as inside themselves.
    fn next(&mut self) -> Option<(usize, u8, usize)> {
        let bytes = self.text.as_bytes();
        while let Some(&byte) = bytes.get(self.at) {
            let place = self.at;
            self.at += 1;
            if byte == b'\\' {
                self.at += 1;
                continue;
            }
            match (self.quote, byte) {
                (Some(quote), _) => {
                    if quote == byte {
                        self.quote = None;
                    }
                }
                (None, b'"' | b'\'') => self.quote = Some(byte),
                (None, b'(' | b'[') => {
                    self.depth += 1;
                    return Some((place, byte, self.depth));
                }
                (None, b')' | b']') => {
                    let depth = self.depth;
                    self.depth = depth.saturating_sub(1);
                    return Some((place, byte, depth));
                }
                (None, _) => return Some((place, byte, self.depth)),
            }
        }
        None
    }
}

/// Splits `a, b:not(c, d)` into the selectors `a` and `b:not(c, d)`.
pub fn split_list(list: &str) -> Vec<&str> {
    let mut parts = Vec::new();
    let mut start = 0;
    let mut scanner = Scanner::new(list);
    while let Some((place, byte, depth)) = scanner.next() {
        if byte == b',' && depth == 0 {
            parts.push(list[start..place].trim());
            start = place + 1;
        }
    }
    parts.push(list[start..].trim());
    parts.retain(|part| !part.is_empty());
    parts
}

/// Whether a style sheet with this selector would go on as meant after it.
pub fn is_closed(selector: &str) -> bool {
    let mut scanner = Scanner::new(selector);
    while let Some((_, byte, _)) = scanner.next() {
        if matches!(byte, b'{' | b'}') {
            return false;
        }
    }
    scanner.depth == 0 && scanner.quote.is_none() && !selector.contains("/*")
}

/// Whether a style from a list only changes how something looks.
pub fn is_harmless(style: &str) -> bool {
    !["{", "}", "\\", "/*", "//", "url(", "image-set("].iter().any(|part| style.contains(part))
}

/// The class name or id that a selector begins with. Must agree with the engine's own
/// `key_from_selector`, which sorts the rules by it.
pub fn name_of(selector: &str) -> Option<String> {
    let mut rest = selector.strip_prefix(['.', '#'])?;
    let mut name = String::new();
    while let Some(letter) = rest.chars().next() {
        if letter == '\\' {
            let escaped = &rest[1..];
            let digits = escaped.bytes().take_while(u8::is_ascii_hexdigit).count();
            if digits > 0 && escaped[digits..].starts_with(' ') {
                name.push(char::from_u32(u32::from_str_radix(&escaped[..digits], 16).ok()?)?);
                rest = &escaped[digits + 1..];
            } else {
                let letter = escaped.chars().next()?;
                name.push(letter);
                rest = &escaped[letter.len_utf8()..];
            }
        } else if letter.is_alphanumeric() || letter == '_' || letter == '-' {
            name.push(letter);
            rest = &rest[letter.len_utf8()..];
        } else {
            break;
        }
    }
    (!name.is_empty()).then_some(name)
}

/// One step on the way to the elements a rule means.
#[derive(Debug, PartialEq)]
pub enum Step {
    /// The elements that fit a selector, seen from the ones found so far
    Css(String),
    /// One of the lists' own operators, such as `has-text` or `upward`, and its argument
    Operator(&'static str, String),
    /// `has` or `not`, with steps of its own
    Nested(&'static str, Vec<Step>),
}

/// In JSON: `["css", ".post"]`, `["has-text", "Ad"]`, `["has", [["css", "> a"], …]]`
impl Serialize for Step {
    fn serialize<S: Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        let mut pair = serializer.serialize_seq(Some(2))?;
        match self {
            Step::Css(selector) => {
                pair.serialize_element("css")?;
                pair.serialize_element(selector)?;
            }
            Step::Operator(name, argument) => {
                pair.serialize_element(name)?;
                pair.serialize_element(argument)?;
            }
            Step::Nested(name, steps) => {
                pair.serialize_element(name)?;
                pair.serialize_element(steps)?;
            }
        }
        pair.end()
    }
}

/// What CSS doesn't know, by the names the lists use, and TyTon's name for it.
const OPERATORS: &[(&str, &str)] = &[
    ("has-text", "has-text"),
    ("contains", "has-text"),
    ("-abp-contains", "has-text"),
    ("matches-attr", "matches-attr"),
    ("matches-css", "matches-css"),
    ("matches-css-before", "matches-css-before"),
    ("matches-css-after", "matches-css-after"),
    ("matches-media", "matches-media"),
    ("matches-path", "matches-path"),
    ("matches-prop", "matches-prop"),
    ("min-text-length", "min-text-length"),
    ("nth-ancestor", "upward"),
    ("others", "others"),
    ("shadow", "shadow"),
    ("upward", "upward"),
    ("watch-attr", "watch-attr"),
    ("watch-attrs", "watch-attr"),
    ("xpath", "xpath"),
    ("-abp-properties", "unknown"),
];

/// CSS has these too. They count as steps only if there is one of the above inside.
const NESTING: &[(&str, &str)] = &[
    ("has", "has"),
    ("-abp-has", "has"),
    ("if", "has"),
    ("not", "not"),
    ("if-not", "not"),
];

/// Takes a rule's selector apart. `None` if plain CSS can do all of it, after
/// `plain` has replaced older names.
pub fn steps(selector: &str) -> Option<Vec<Step>> {
    let steps = parse(selector);
    match steps.as_slice() {
        [] | [Step::Css(_)] => None,
        _ => Some(steps),
    }
}

/// A selector with the names that CSS itself has for the same things.
pub fn plain(selector: &str) -> String {
    match parse(selector).as_slice() {
        [Step::Css(css)] => css.clone(),
        _ => selector.to_string(),
    }
}

fn parse(selector: &str) -> Vec<Step> {
    let mut steps = Vec::new();
    let mut css = String::new();
    let mut start = 0;
    let mut scanner = Scanner::new(selector);
    while let Some((place, byte, depth)) = scanner.next() {
        if byte != b':' || depth != 0 {
            continue;
        }
        let name_start = place + 1;
        let name_length = selector[name_start..]
            .bytes()
            .take_while(|byte| byte.is_ascii_alphanumeric() || *byte == b'-')
            .count();
        let name = &selector[name_start..name_start + name_length];
        let argument_start = name_start + name_length + 1;
        if selector.as_bytes().get(argument_start - 1) != Some(&b'(') {
            continue;
        }
        let Some(argument_length) = closing_bracket(&selector[argument_start..]) else {
            break;
        };
        let argument = &selector[argument_start..argument_start + argument_length];

        let step = if let Some((_, name)) = OPERATORS.iter().find(|(known, _)| *known == name) {
            Step::Operator(name, unquoted(argument).to_string())
        } else if let Some((_, name)) = NESTING.iter().find(|(known, _)| *known == name) {
            match parse(argument).as_slice() {
                [Step::Css(inside)] => Step::Css(format!(":{name}({inside})")),
                _ => Step::Nested(name, parse(argument)),
            }
        } else {
            // Something CSS knows, with brackets
            Step::Css(selector[place..argument_start + argument_length + 1].to_string())
        };
        css.push_str(&selector[start..place]);
        start = argument_start + argument_length + 1;
        if let Step::Css(more) = step {
            css.push_str(&more);
        } else {
            if !css.trim().is_empty() {
                steps.push(Step::Css(std::mem::take(&mut css)));
            }
            css.clear();
            steps.push(step);
        }
        scanner = Scanner::new(selector);
        scanner.at = start;
    }
    css.push_str(&selector[start..]);
    if !css.trim().is_empty() {
        steps.push(Step::Css(css));
    }
    steps
}

/// The place of the bracket that ends an argument.
fn closing_bracket(text: &str) -> Option<usize> {
    let mut depth = 0;
    let mut bytes = text.bytes().enumerate();
    while let Some((place, byte)) = bytes.next() {
        match byte {
            b'\\' => {
                bytes.next();
            }
            b'(' => depth += 1,
            b')' if depth == 0 => return Some(place),
            b')' => depth -= 1,
            _ => {}
        }
    }
    None
}

/// `"text"` and `'text'` mean the text alone. `"name"="value"` stays as it is.
fn unquoted(argument: &str) -> &str {
    ['"', '\'']
        .iter()
        .find_map(|quote| argument.strip_prefix(*quote)?.strip_suffix(*quote))
        .filter(|inside| !inside.contains(&argument[..1]))
        .unwrap_or(argument)
}
