//! Turns what the user types into the address bar into a URL to load.
//!
//! Text that looks like an address is loaded directly (adding `https://` when no
//! scheme is given); anything else becomes a web search.

/// Where searches go. The typed text is appended, percent-encoded.
pub const SEARCH_URL: &str = "https://www.google.com/search?q=";

/// Schemes that may be typed into the address bar and loaded as-is.
/// `javascript:` and `data:` are deliberately not here.
const ALLOWED_SCHEMES: &[&str] = &[
    "http://",
    "https://",
    "file://",
    "about:",
    "edge://",
    "view-source:",
];

/// Returns the URL to load for the address bar text, or `None` if it is blank.
pub fn to_url(input: &str) -> Option<String> {
    let text = input.trim();
    if text.is_empty() {
        return None;
    }
    if let Some(url) = as_address(text) {
        return Some(url);
    }
    Some(format!("{SEARCH_URL}{}", encode_query(text)))
}

/// Returns a loadable URL if `text` looks like an address rather than a search.
fn as_address(text: &str) -> Option<String> {
    if text.chars().any(char::is_whitespace) {
        return None;
    }

    let lower = text.to_ascii_lowercase();
    if ALLOWED_SCHEMES
        .iter()
        .any(|scheme| lower.starts_with(scheme))
    {
        return Some(text.to_string());
    }

    // Split off the host (and optional port) from any path, query or fragment.
    let host_end = text.find(['/', '?', '#']).unwrap_or(text.len());
    let host_and_port = &text[..host_end];
    let host = match host_and_port.rsplit_once(':') {
        Some((host, port)) if !port.is_empty() && port.chars().all(|c| c.is_ascii_digit()) => host,
        Some(_) => return None, // a colon that isn't a port, e.g. "mailto:x" or "word:thing"
        None => host_and_port,
    };

    // Local addresses are usually plain http.
    if host.eq_ignore_ascii_case("localhost") || is_ipv4(host) {
        return Some(format!("http://{text}"));
    }

    if looks_like_domain(host) {
        return Some(format!("https://{text}"));
    }

    None
}

/// "example.com", "www.youtube.com", "my-site.co.uk": labels separated by dots,
/// with a top-level domain that contains a letter (so "3.5" is a search).
fn looks_like_domain(host: &str) -> bool {
    let labels: Vec<&str> = host.split('.').collect();
    if labels.len() < 2 {
        return false;
    }
    let valid_labels = labels.iter().all(|label| {
        !label.is_empty()
            && !label.starts_with('-')
            && !label.ends_with('-')
            && label.chars().all(|c| c.is_alphanumeric() || c == '-')
    });
    let tld = labels[labels.len() - 1];
    valid_labels && tld.chars().any(char::is_alphabetic)
}

fn is_ipv4(host: &str) -> bool {
    host.parse::<std::net::Ipv4Addr>().is_ok()
}

/// Percent-encodes a search query (spaces become `+`).
fn encode_query(text: &str) -> String {
    let mut out = String::with_capacity(text.len() * 3);
    for byte in text.bytes() {
        match byte {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'-' | b'_' | b'.' | b'~' => {
                out.push(byte as char)
            }
            b' ' => out.push('+'),
            _ => out.push_str(&format!("%{byte:02X}")),
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    fn url(text: &str) -> String {
        to_url(text).expect("expected a URL")
    }

    fn search(query: &str) -> String {
        format!("{SEARCH_URL}{query}")
    }

    #[test]
    fn blank_input_does_nothing() {
        assert_eq!(to_url(""), None);
        assert_eq!(to_url("   "), None);
    }

    #[test]
    fn full_urls_are_kept() {
        assert_eq!(
            url("https://www.youtube.com/watch?v=abc"),
            "https://www.youtube.com/watch?v=abc"
        );
        assert_eq!(url("http://example.com"), "http://example.com");
        assert_eq!(url("  https://twitch.tv  "), "https://twitch.tv");
        assert_eq!(url("HTTPS://EXAMPLE.COM"), "HTTPS://EXAMPLE.COM");
        assert_eq!(url("about:blank"), "about:blank");
        assert_eq!(url("edge://gpu"), "edge://gpu");
        assert_eq!(
            url("file:///C:/Users/me/page.html"),
            "file:///C:/Users/me/page.html"
        );
    }

    #[test]
    fn bare_domains_get_https() {
        assert_eq!(url("youtube.com"), "https://youtube.com");
        assert_eq!(
            url("www.twitch.tv/directory"),
            "https://www.twitch.tv/directory"
        );
        assert_eq!(url("example.co.uk?x=1"), "https://example.co.uk?x=1");
        assert_eq!(
            url("example.com:8443/path"),
            "https://example.com:8443/path"
        );
        assert_eq!(url("my-site.dev#top"), "https://my-site.dev#top");
    }

    #[test]
    fn local_addresses_get_http() {
        assert_eq!(url("localhost"), "http://localhost");
        assert_eq!(url("localhost:3000"), "http://localhost:3000");
        assert_eq!(url("localhost:3000/app"), "http://localhost:3000/app");
        assert_eq!(url("192.168.1.1"), "http://192.168.1.1");
        assert_eq!(url("127.0.0.1:8080/x"), "http://127.0.0.1:8080/x");
    }

    #[test]
    fn everything_else_is_a_search() {
        assert_eq!(url("rust"), search("rust"));
        assert_eq!(url("how to cook rice"), search("how+to+cook+rice"));
        assert_eq!(url("3.5"), search("3.5"));
        assert_eq!(url("c++ & rust?"), search("c%2B%2B+%26+rust%3F"));
        assert_eq!(url("youtube.com cats"), search("youtube.com+cats"));
        assert_eq!(url("café"), search("caf%C3%A9"));
    }

    #[test]
    fn unsafe_schemes_are_searched_not_run() {
        assert!(url("javascript:alert(1)").starts_with(SEARCH_URL));
        assert!(url("data:text/html,hi").starts_with(SEARCH_URL));
    }

    #[test]
    fn malformed_hosts_are_searched() {
        assert_eq!(url(".com"), search(".com"));
        assert_eq!(url("example."), search("example."));
        assert_eq!(url("-bad.com"), search("-bad.com"));
    }
}
