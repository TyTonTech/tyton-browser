/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

//! How much memory the lists take. By themselves, and one after the other, because they count all memory of the program.

use std::alloc::{GlobalAlloc, Layout, System};
use std::sync::atomic::{AtomicUsize, Ordering::Relaxed};
use std::sync::Mutex;

use tyton_shield::{List, Shield, Verdict};

static IN_USE: AtomicUsize = AtomicUsize::new(0);

struct Counting;

unsafe impl GlobalAlloc for Counting {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        IN_USE.fetch_add(layout.size(), Relaxed);
        System.alloc(layout)
    }

    unsafe fn dealloc(&self, memory: *mut u8, layout: Layout) {
        IN_USE.fetch_sub(layout.size(), Relaxed);
        System.dealloc(memory, layout)
    }
}

#[global_allocator]
static COUNTING: Counting = Counting;

static ONE_AT_A_TIME: Mutex<()> = Mutex::new(());

#[test]
fn compiled_lists_stay_in_their_file() {
    let _alone = ONE_AT_A_TIME.lock();
    tyton_shield::set_site_finder(Box::new(|host| {
        host.rsplitn(3, '.').take(2).map(|label| label.len() + 1).sum::<usize>() - 1
    }));
    let folder = std::env::temp_dir().join(format!("tyton-memory-{}", std::process::id()));
    std::fs::create_dir_all(&folder).unwrap();
    let file = folder.join("shield.dat");
    // Lengths of the part in front differ too, so that the engine's part doesn't fit by chance.
    for length in 0..8 {
        let rules: String = (0..20_000)
            .map(|number| format!("||ads{number}.example^\n##.banner-{number}\n"))
            .chain([format!("##[data-x{}]\n", "x".repeat(length))])
            .collect();
        std::fs::write(&file, Shield::compile(&[List { text: &rules, trusted: false }]).save()).unwrap();
        let size = file.metadata().unwrap().len() as usize;
        assert!(size > 1_000_000, "{size}");

        let before = IN_USE.load(Relaxed);
        let shield = Shield::open_file(&file).unwrap();
        let taken = IN_USE.load(Relaxed) - before;
        assert!(taken < size / 4, "{taken} bytes of memory for a file of {size}");
        let verdict = shield.check("https://ads19999.example/a.js", "ads19999.example", "news.example", "script", true);
        assert!(matches!(verdict, Verdict::Block));
    }
    std::fs::remove_dir_all(folder).unwrap();
}

#[test]
fn what_was_worked_out_for_requests_can_be_forgotten() {
    let _alone = ONE_AT_A_TIME.lock();
    let rules: String = (0..300).map(|number| format!("||example.com/ads{number}/*/banner^*.js\n")).collect();
    let mut shield = Shield::compile(&[List { text: &rules, trusted: false }]);
    let ask = |shield: &Shield, number| {
        shield.check(&format!("https://example.com/ads{number}/a/banner/b.js"), "example.com", "news.example", "script", true)
    };
    assert_eq!(ask(&shield, 0), Verdict::Block);

    let before = IN_USE.load(Relaxed);
    for number in 0..300 {
        assert_eq!(ask(&shield, number), Verdict::Block);
    }
    let more = IN_USE.load(Relaxed) - before;
    assert!(more > 300_000, "{more}");

    shield.forget_patterns();
    let left = IN_USE.load(Relaxed).saturating_sub(before);
    assert!(left < more / 10, "{left} of {more} bytes");
    assert_eq!(ask(&shield, 7), Verdict::Block);
}
