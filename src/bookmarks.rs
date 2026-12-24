//! Bookmarks: an ordered list of pages, kept in a small JSON file.

use std::io;
use std::path::PathBuf;

use serde_json::{json, Value};

use crate::adblock::write_atomically;

/// Larger site icons aren't kept, so the file stays small.
const MAX_ICON: usize = 32 * 1024;

#[derive(Clone, Debug, PartialEq)]
pub struct Bookmark {
    pub title: String,
    pub url: String,
    /// The site's icon as a `data:` URL, or empty.
    pub icon: String,
}

pub struct Bookmarks {
    file: PathBuf,
    items: Vec<Bookmark>,
    /// Whether the bookmarks bar shows (when there is something to show).
    show_bar: bool,
    /// What the file held when it was last read or saved, to notice changes by another window.
    seen: String,
}

impl Bookmarks {
    pub fn load(file: PathBuf) -> Self {
        let mut bookmarks = Self {
            file,
            items: Vec::new(),
            show_bar: true,
            seen: String::new(),
        };
        bookmarks.refresh();
        bookmarks
    }

    /// Reads the file again if another browser window changed it. True if it did.
    pub fn refresh(&mut self) -> bool {
        let text = match std::fs::read_to_string(&self.file) {
            Ok(text) if text != self.seen => text,
            _ => return false,
        };
        let parsed = parse(&text);
        self.seen = text;
        match parsed {
            Some((items, show_bar)) => {
                self.items = items;
                self.show_bar = show_bar;
                true
            }
            None => {
                // Not readable as bookmarks: set it aside, so saving doesn't destroy it.
                let _ = std::fs::rename(&self.file, self.file.with_extension("damaged.json"));
                false
            }
        }
    }

    pub fn items(&self) -> &[Bookmark] {
        &self.items
    }

    pub fn contains(&self, url: &str) -> bool {
        self.items.iter().any(|item| item.url == url)
    }

    pub fn bar_visible(&self) -> bool {
        self.show_bar && !self.items.is_empty()
    }

    /// Bookmarks the page, or removes its bookmark if it has one.
    pub fn toggle(&mut self, title: &str, url: &str, icon: &str) -> io::Result<()> {
        self.refresh();
        if self.contains(url) {
            self.items.retain(|item| item.url != url);
        } else {
            let title = title.trim();
            self.items.push(Bookmark {
                title: if title.is_empty() { url } else { title }.to_string(),
                url: url.to_string(),
                icon: kept_icon(icon),
            });
            // Show where the new bookmark went.
            self.show_bar = true;
        }
        self.save()
    }

    pub fn remove(&mut self, index: usize) -> io::Result<()> {
        if index >= self.items.len() {
            return Ok(());
        }
        self.items.remove(index);
        self.save()
    }

    /// An empty name keeps the old one.
    pub fn rename(&mut self, index: usize, title: &str) -> io::Result<()> {
        let title = title.trim();
        match self.items.get_mut(index) {
            Some(item) if !title.is_empty() && item.title != title => {
                item.title = title.to_string();
                self.save()
            }
            _ => Ok(()),
        }
    }

    /// Moves a bookmark to a position, counted without the bookmark itself.
    pub fn move_to(&mut self, from: usize, to: usize) -> io::Result<()> {
        if from >= self.items.len() || from == to {
            return Ok(());
        }
        let item = self.items.remove(from);
        self.items.insert(to.min(self.items.len()), item);
        self.save()
    }

    pub fn toggle_bar(&mut self) -> io::Result<()> {
        self.refresh();
        self.show_bar = !self.show_bar;
        self.save()
    }

    /// Keeps the site's icon for a bookmarked page. True if the bookmarks changed.
    pub fn update_icon(&mut self, url: &str, icon: &str) -> io::Result<bool> {
        let icon = kept_icon(icon);
        let refreshed = self.refresh();
        let mut changed = false;
        for item in self.items.iter_mut().filter(|item| item.url == url) {
            if !icon.is_empty() && item.icon != icon {
                item.icon.clone_from(&icon);
                changed = true;
            }
        }
        if changed {
            self.save()?;
        }
        Ok(changed || refreshed)
    }

    fn save(&mut self) -> io::Result<()> {
        let items: Vec<Value> = self
            .items
            .iter()
            .map(|item| json!({ "title": item.title, "url": item.url, "icon": item.icon }))
            .collect();
        let text = format!(
            "{:#}\n",
            json!({ "show_bar": self.show_bar, "bookmarks": items })
        );
        write_atomically(&self.file, text.as_bytes())?;
        self.seen = text;
        Ok(())
    }
}

fn kept_icon(icon: &str) -> String {
    if icon.len() <= MAX_ICON { icon } else { "" }.to_string()
}

fn parse(text: &str) -> Option<(Vec<Bookmark>, bool)> {
    // Editors such as Notepad can add a byte order mark.
    let value: Value = serde_json::from_str(text.trim_start_matches('\u{feff}')).ok()?;
    let field = |item: &Value, name: &str| item[name].as_str().unwrap_or_default().to_string();
    let items = value["bookmarks"]
        .as_array()?
        .iter()
        .map(|item| Bookmark {
            title: field(item, "title"),
            url: field(item, "url"),
            icon: field(item, "icon"),
        })
        .filter(|item| !item.url.is_empty())
        .collect();
    Some((items, value["show_bar"].as_bool().unwrap_or(true)))
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A file in its own temporary folder, removed at the end of the test.
    struct TempFile(PathBuf);

    impl TempFile {
        fn new(name: &str) -> Self {
            let folder =
                std::env::temp_dir().join(format!("pb-bookmarks-{name}-{}", std::process::id()));
            let _ = std::fs::remove_dir_all(&folder);
            std::fs::create_dir_all(&folder).unwrap();
            Self(folder.join("bookmarks.json"))
        }
    }

    impl Drop for TempFile {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(self.0.parent().unwrap());
        }
    }

    fn titles(bookmarks: &Bookmarks) -> Vec<&str> {
        bookmarks.items().iter().map(|i| i.title.as_str()).collect()
    }

    #[test]
    fn bookmarks_survive_a_restart() {
        let file = TempFile::new("restart");
        let mut bookmarks = Bookmarks::load(file.0.clone());
        assert!(!bookmarks.bar_visible());
        bookmarks
            .toggle("Caf\u{e9} \"A\"", "https://a.example/", "data:x")
            .unwrap();
        bookmarks.toggle("  ", "https://b.example/", "").unwrap();

        let again = Bookmarks::load(file.0.clone());
        assert_eq!(again.items(), bookmarks.items());
        assert_eq!(titles(&again), ["Caf\u{e9} \"A\"", "https://b.example/"]);
        assert!(again.contains("https://a.example/"));
        assert!(again.bar_visible());
    }

    #[test]
    fn starring_twice_removes() {
        let file = TempFile::new("twice");
        let mut bookmarks = Bookmarks::load(file.0.clone());
        bookmarks.toggle("A", "https://a.example/", "").unwrap();
        bookmarks.toggle("A", "https://a.example/", "").unwrap();
        assert!(Bookmarks::load(file.0.clone()).items().is_empty());
    }

    #[test]
    fn editing() {
        let file = TempFile::new("editing");
        let mut bookmarks = Bookmarks::load(file.0.clone());
        for name in ["a", "b", "c"] {
            let url = format!("https://{name}.example/");
            bookmarks.toggle(name, &url, "").unwrap();
        }
        bookmarks.move_to(0, 2).unwrap();
        bookmarks.rename(0, " B ").unwrap();
        bookmarks.rename(1, "  ").unwrap();
        bookmarks.remove(9).unwrap();
        bookmarks.move_to(9, 0).unwrap();
        assert!(bookmarks
            .update_icon("https://c.example/", "data:c")
            .unwrap());
        assert!(!bookmarks
            .update_icon("https://c.example/", "data:c")
            .unwrap());
        bookmarks.toggle_bar().unwrap();

        let mut again = Bookmarks::load(file.0.clone());
        assert_eq!(titles(&again), ["B", "c", "a"]);
        assert_eq!(again.items()[1].icon, "data:c");
        assert!(!again.bar_visible());
        again.remove(1).unwrap();
        assert_eq!(titles(&again), ["B", "a"]);
    }

    #[test]
    fn two_open_windows_keep_each_others_bookmarks() {
        let file = TempFile::new("windows");
        let mut first = Bookmarks::load(file.0.clone());
        first.toggle("A", "https://a.example/", "").unwrap();
        let mut second = Bookmarks::load(file.0.clone());
        second.toggle("B", "https://b.example/", "").unwrap();

        // The first window hasn't seen B yet when a page's icon arrives.
        assert!(first.update_icon("https://a.example/", "data:a").unwrap());
        assert_eq!(titles(&first), ["A", "B"]);
        assert_eq!(titles(&Bookmarks::load(file.0.clone())), ["A", "B"]);

        second.toggle("C", "https://c.example/", "").unwrap();
        first.toggle_bar().unwrap();
        let after = Bookmarks::load(file.0.clone());
        assert_eq!(titles(&after), ["A", "B", "C"]);
        assert_eq!(after.items()[0].icon, "data:a");
        assert!(!after.bar_visible());
    }

    #[test]
    fn a_damaged_file_is_set_aside() {
        let file = TempFile::new("damaged");
        std::fs::write(&file.0, "{ not json").unwrap();
        let mut bookmarks = Bookmarks::load(file.0.clone());
        assert!(bookmarks.items().is_empty());
        bookmarks.toggle("A", "https://a.example/", "").unwrap();
        let kept = std::fs::read_to_string(file.0.with_extension("damaged.json")).unwrap();
        assert_eq!(kept, "{ not json");
    }

    #[test]
    fn huge_icons_are_not_kept() {
        let file = TempFile::new("icons");
        let mut bookmarks = Bookmarks::load(file.0.clone());
        let huge = "x".repeat(MAX_ICON + 1);
        bookmarks.toggle("A", "https://a.example/", &huge).unwrap();
        assert_eq!(bookmarks.items()[0].icon, "");
    }
}
