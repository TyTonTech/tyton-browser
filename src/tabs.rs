//! The order of the open tabs and which one is showing.
//!
//! Knows nothing about web pages, so its rules (where a new tab goes, which tab
//! shows after one closes) can be tested on any system.

pub type TabId = u32;

struct Entry<T> {
    id: TabId,
    /// The tab whose link opened this one.
    opener: Option<TabId>,
    tab: T,
}

/// The open tabs, left to right.
pub struct Tabs<T> {
    entries: Vec<Entry<T>>,
    active: TabId,
}

impl<T> Tabs<T> {
    pub fn new(id: TabId, tab: T) -> Self {
        Self {
            entries: vec![Entry {
                id,
                opener: None,
                tab,
            }],
            active: id,
        }
    }

    /// Adds a tab at the end.
    pub fn push(&mut self, id: TabId, tab: T) {
        self.insert(self.entries.len(), id, tab);
    }

    /// Adds a tab at a position, or at the end if there are fewer tabs than that.
    pub fn insert(&mut self, index: usize, id: TabId, tab: T) {
        let entry = Entry {
            id,
            opener: None,
            tab,
        };
        self.entries.insert(index.min(self.entries.len()), entry);
    }

    /// Adds a tab opened by a link: right of the tab it came from, after any others
    /// that tab already opened there.
    pub fn insert_from(&mut self, opener: TabId, id: TabId, tab: T) {
        let index = match self.position(opener) {
            Some(position) => {
                let siblings = self.entries[position + 1..]
                    .iter()
                    .take_while(|entry| entry.opener == Some(opener))
                    .count();
                position + 1 + siblings
            }
            None => self.entries.len(),
        };
        let entry = Entry {
            id,
            opener: Some(opener),
            tab,
        };
        self.entries.insert(index, entry);
    }

    /// Takes a tab out and returns it with the position it had. If it was showing, the
    /// next one opened from the same page shows, else the page that opened it, else its
    /// right or left neighbour. The last tab can't be removed.
    pub fn remove(&mut self, id: TabId) -> Option<(usize, T)> {
        if self.entries.len() < 2 {
            return None;
        }
        let index = self.position(id)?;
        let removed = self.entries.remove(index);
        if self.active == id {
            let right = self.entries.get(index);
            let sibling =
                right.filter(|entry| removed.opener.is_some() && entry.opener == removed.opener);
            let opener = removed.opener.filter(|&opener| self.get(opener).is_some());
            self.active = sibling
                .map(|entry| entry.id)
                .or(opener)
                .or(right.map(|entry| entry.id))
                .unwrap_or(self.entries[self.entries.len() - 1].id);
        }
        Some((index, removed.tab))
    }

    /// Moves a tab to a position, counted without the tab itself.
    pub fn move_to(&mut self, id: TabId, index: usize) {
        if let Some(from) = self.position(id) {
            let entry = self.entries.remove(from);
            self.entries.insert(index.min(self.entries.len()), entry);
        }
    }

    /// Makes a tab the showing one. False if there is no such tab.
    pub fn activate(&mut self, id: TabId) -> bool {
        let exists = self.position(id).is_some();
        if exists {
            self.active = id;
        }
        exists
    }

    pub fn active_id(&self) -> TabId {
        self.active
    }

    pub fn active(&self) -> &T {
        self.get(self.active).expect("the active tab is open")
    }

    pub fn get(&self, id: TabId) -> Option<&T> {
        self.position(id).map(|index| &self.entries[index].tab)
    }

    pub fn get_mut(&mut self, id: TabId) -> Option<&mut T> {
        self.position(id).map(|index| &mut self.entries[index].tab)
    }

    pub fn len(&self) -> usize {
        self.entries.len()
    }

    pub fn iter(&self) -> impl Iterator<Item = (TabId, &T)> {
        self.entries.iter().map(|entry| (entry.id, &entry.tab))
    }

    /// The tab right of the showing one, or left of it, going around at the ends.
    pub fn neighbour(&self, forward: bool) -> TabId {
        let count = self.entries.len();
        let current = self.position(self.active).unwrap_or(0);
        let step = if forward { 1 } else { count - 1 };
        self.entries[(current + step) % count].id
    }

    /// The tab for Ctrl+1 to Ctrl+9: that position, except that 9 is always the last tab.
    pub fn numbered(&self, number: usize) -> Option<TabId> {
        let entry = match number {
            9 => self.entries.last(),
            _ => self.entries.get(number.checked_sub(1)?),
        };
        entry.map(|entry| entry.id)
    }

    fn position(&self, id: TabId) -> Option<usize> {
        self.entries.iter().position(|entry| entry.id == id)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tabs(count: u32) -> Tabs<()> {
        let mut tabs = Tabs::new(1, ());
        for id in 2..=count {
            tabs.push(id, ());
        }
        tabs
    }

    fn order(tabs: &Tabs<()>) -> Vec<TabId> {
        tabs.iter().map(|(id, _)| id).collect()
    }

    #[test]
    fn link_tabs_open_beside_their_page_in_order() {
        let mut tabs = tabs(2);
        tabs.insert_from(1, 10, ());
        tabs.insert_from(1, 11, ());
        assert_eq!(order(&tabs), [1, 10, 11, 2]);
        tabs.insert_from(99, 12, ());
        assert_eq!(order(&tabs), [1, 10, 11, 2, 12]);
    }

    #[test]
    fn closing_the_showing_tab_picks_a_neighbour() {
        let mut tabs = tabs(3);
        tabs.activate(2);
        assert_eq!(tabs.remove(2).map(|(index, _)| index), Some(1));
        assert_eq!(tabs.active_id(), 3);
        tabs.remove(3);
        assert_eq!(tabs.active_id(), 1);
    }

    #[test]
    fn closing_link_tabs_goes_through_siblings_then_back() {
        let mut tabs = tabs(2);
        tabs.insert_from(1, 10, ());
        tabs.insert_from(1, 11, ());
        tabs.activate(10);
        tabs.remove(10);
        assert_eq!(tabs.active_id(), 11);
        tabs.remove(11);
        assert_eq!(tabs.active_id(), 1);
    }

    #[test]
    fn closing_another_tab_keeps_the_showing_one() {
        let mut tabs = tabs(3);
        tabs.activate(3);
        tabs.remove(1);
        assert_eq!(tabs.active_id(), 3);
        assert_eq!(order(&tabs), [2, 3]);
    }

    #[test]
    fn the_last_tab_stays() {
        let mut tabs = tabs(1);
        assert!(tabs.remove(1).is_none());
        assert_eq!(tabs.len(), 1);
    }

    #[test]
    fn moving_and_reopening() {
        let mut tabs = tabs(4);
        tabs.move_to(1, 2);
        assert_eq!(order(&tabs), [2, 3, 1, 4]);
        tabs.move_to(4, 0);
        assert_eq!(order(&tabs), [4, 2, 3, 1]);
        tabs.move_to(4, 50);
        assert_eq!(order(&tabs), [2, 3, 1, 4]);
        tabs.insert(50, 9, ());
        tabs.insert(1, 8, ());
        assert_eq!(order(&tabs), [2, 8, 3, 1, 4, 9]);
    }

    #[test]
    fn keyboard_switching() {
        let mut tabs = tabs(3);
        assert_eq!(tabs.neighbour(true), 2);
        assert_eq!(tabs.neighbour(false), 3);
        tabs.activate(3);
        assert_eq!(tabs.neighbour(true), 1);
        assert_eq!(tabs.numbered(1), Some(1));
        assert_eq!(tabs.numbered(9), Some(3));
        assert_eq!(tabs.numbered(4), None);
        assert_eq!(tabs.numbered(0), None);
        assert!(!tabs.activate(7));
        assert_eq!(tabs.active_id(), 3);
    }
}
