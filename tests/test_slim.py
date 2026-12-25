"""What TyTon doesn't use memory for."""

import glob
import time

import pytest

from driver import Browser


def kinds(browser):
    return sorted(browser.value("ChromeUtils.requestProcInfo().then(info => info.children.map(child => child.type))"))


def test_a_page_without_video_needs_few_processes(browser):
    browser.wait(lambda: "preallocated" in kinds(browser), "the process that waits for the next page")
    time.sleep(6)  # more would come one after the other
    assert kinds(browser) == ["preallocated", "webIsolated"]


def test_the_process_for_video_comes_with_the_first_video(browser):
    assert browser.in_page("""document.createElement("video").canPlayType('video/webm; codecs="vp9"')""") == "probably"
    browser.wait(lambda: "rdd" in kinds(browser), "the process for video")


def test_only_a_few_left_pages_stay_in_memory(browser, site):
    """Going back to them is instant, but each one costs as much as a tab."""
    for _ in range(2):
        browser.js("tyton.tabs.open();")
        for number in range(4):
            browser.js("tyton.navigate(args[0]);", f"{site}two.html?{number}")
            browser.wait_loaded(f"{site}two.html?{number}")
    kept = browser.js("""
      return tyton.tabs.list.map(({ page }) => {
        const { sessionHistory } = page.browsingContext;
        return Array.from({ length: sessionHistory.count }, (_, index) => sessionHistory.getEntryAtIndex(index).isInBFCache);
      });""")
    assert sum(sum(tab) for tab in kept) == 2
    assert kept[-1][-2], "the page before this one"


@pytest.fixture(scope="module")
def tidy(site):
    """TyTon with little patience for pages that nobody sees."""
    with Browser(site + "heavy.html", prefs={"tyton.sleep.tidy_after": 1}) as browser:
        browser.wait_loaded(site + "heavy.html")
        yield browser


def memory_of(browser, tab):
    """What the tab's process holds for itself, in MB."""
    return browser.value("""ChromeUtils.requestProcInfo().then(info =>
      info.children.find(({ pid }) => pid === tyton.tabs.list[args[0]].page.frameLoader.remoteTab.osPid).memory / 1e6)""", tab)


def test_a_page_out_of_sight_tidies_up(tidy):
    before = memory_of(tidy, 0)
    tidy.js("tyton.tabs.open();")
    tidy.wait(lambda: memory_of(tidy, 0) < before - 20, f"less than {before} MB", 6)


def test_a_page_that_opened_out_of_sight_does_so_too(tidy, site):
    tab = tidy.js("return tyton.tabs.list.indexOf(tyton.tabs.open({ url: args[0], background: true }));",
                  site.replace("127.0.0.1", "localhost") + "heavy.html")
    tidy.wait_js("tyton.tabs.list[args[0]].title === 'Heavy' && !tyton.tabs.list[args[0]].loading", tab)
    before = memory_of(tidy, tab)
    tidy.wait(lambda: memory_of(tidy, tab) < before - 20, f"less than {before} MB", 6)


def test_the_first_pages_process_starts_before_the_window(site):
    """The two can get ready at the same time."""
    with Browser(site + "two.html") as browser:
        browser.wait_loaded(site + "two.html")
        page = browser.value("tyton.tabs.active.page.frameLoader.remoteTab.osPid")
        with open("/proc/uptime") as uptime, open(f"/proc/{page}/stat") as stat:
            started = time.time() - float(uptime.read().split()[0]) + int(stat.read().rsplit(")", 1)[1].split()[19]) / 100
        window = browser.value("Services.startup.getStartupInfo().createTopLevelWindow.getTime()") / 1000
        assert started < window


@pytest.fixture(scope="module")
def recorded_start(site):
    """What the main process notes while TyTon starts, with a process that draws (as on Windows): (from, to, name, data)."""
    with pytest.MonkeyPatch.context() as environment:
        for name, value in {"": "1", "_FEATURES": "ipcmessages,nostacksampling", "_FILTERS": "GeckoMain", "_ENTRIES": "1000000"}.items():
            environment.setenv("MOZ_PROFILER_STARTUP" + name, value)
        with Browser(site + "two.html", prefs={"layers.gpu-process.enabled": True, "layers.gpu-process.force-enabled": True}) as browser:
            browser.wait_loaded(site + "two.html")
            assert "gpu" in kinds(browser)
            return browser.js("""
              const { threads: [{ markers, stringTable }] } = await Services.profiler.getProfileDataAsync();
              const { name, startTime, endTime, data } = markers.schema;
              return markers.data.map(one => [one[startTime], one[endTime], stringTable[one[name]], one[data]]);""")


def orders(recorded, kind):
    """When the main process sent messages of this kind."""
    return [start for start, _, _, data in recorded if data and data.get("messageType") == kind and data["phase"] == "endpoint"]


def test_the_graphics_card_gets_ready_while_the_rest_starts(recorded_start):
    """The process that draws would get its first order when the main one has done everything else. Then the window
    waits for the graphics driver: 60 ms on Windows."""
    graphics = next(end for _, end, name, _ in recorded_start if name == "gfxPlatform")
    assert orders(recorded_start, "PGPU::Msg_Init")[0] <= graphics


def test_the_window_does_not_wait_for_the_first_pages_process(recorded_start):
    """That one is told what the graphics card can do. The main process would stand still until the driver has
    answered: 45 ms on Windows, in which the window can load."""
    assert not orders(recorded_start, "PGPU::Msg_GetDeviceStatus")


@pytest.fixture(scope="module")
def reading(site):
    """TyTon while somebody reads: the empty process for the next website, 25 MB on Windows, stays for 2 seconds only."""
    with Browser(site + "index.html", prefs={"tyton.spare_process.stay": 2}) as browser:
        browser.wait_loaded(site + "index.html")
        browser.in_page("document.querySelector('#blank').href = %r" % (site.replace("127.0.0.1", "localhost") + "two.html"))
        browser.wait(lambda: "preallocated" in kinds(browser), "the first empty process")
        yield browser


def rest(browser):
    """The mouse on the page's text, until the empty process is gone."""
    browser.xdo("mousemove", *browser.center_in_page("#words"))
    browser.wait(lambda: "preallocated" not in kinds(browser), "the empty process to go", 8)


@pytest.mark.parametrize("place", ["#address", "#tabs"])
def test_the_empty_process_is_there_when_the_mouse_comes_to_the_windows_bars(reading, place):
    rest(reading)
    reading.xdo("mousemove", *reading.center(place))
    reading.wait(lambda: "preallocated" in kinds(reading), "a process for the next website", 2)


def test_the_empty_process_is_there_for_the_windows_keys(reading):
    rest(reading)
    reading.key("ctrl+l")
    reading.wait(lambda: "preallocated" in kinds(reading), "a process for the next website", 2)
    reading.key("Escape")


def test_the_empty_process_is_there_when_the_mouse_is_on_a_link_to_another_website(reading):
    rest(reading)
    reading.xdo("mousemove", *reading.center_in_page("#blank"))
    reading.wait(lambda: "preallocated" in kinds(reading), "a process for the next website", 2)


def test_a_link_within_the_website_needs_no_other_process(reading):
    rest(reading)
    reading.xdo("mousemove", *reading.center_in_page("#same"))
    reading.wait_js("document.querySelector('#status').textContent.includes('two.html')")
    time.sleep(1.5)
    assert "preallocated" not in kinds(reading)


def test_a_websites_background_script_shares_the_process_of_its_pages(site):
    """An empty process costs about 14 MB on Windows, and most big websites have such a script."""
    with Browser(site + "background.html") as browser:
        browser.wait(lambda: browser.in_page("document.title") == "Ready", "the background script")
        assert browser.in_page("fetch('from-the-background-script').then(answer => answer.text())") == "answered"
        assert "webServiceWorker" not in kinds(browser)


def test_a_still_window_gives_the_graphics_drivers_buffers_back(site, monkeypatch):
    """A driver keeps what it used for drawing, in case there is more to draw. (Only on Windows it can be asked.)"""
    monkeypatch.setenv("MOZ_LOG", "RenderThread:4")
    with Browser(site + "two.html") as browser:
        browser.wait_loaded(site + "two.html")
        browser.wait(lambda: "RenderThread::Trim()" in browser.log_text(), "the drawing to be over", 8)


def test_a_moving_page_keeps_the_graphics_drivers_buffers(site, monkeypatch):
    monkeypatch.setenv("MOZ_LOG", "RenderThread:4")
    with Browser(site + "moving.html") as browser:
        browser.wait_loaded(site + "moving.html")
        time.sleep(8)
        assert "RenderThread::UpdateAndRender()" in browser.log_text()
        assert "RenderThread::Trim()" not in browser.log_text()


FILM = "(({ buffered, currentTime }) => [buffered.length, buffered.start(0), currentTime, buffered.end(0)])(document.querySelector('video'))"


def test_video_that_was_shown_leaves_the_memory(site):
    """The engine would keep up to 150 MB of it."""
    with Browser(site + "film.html", prefs={"media.mediasource.eviction_threshold.shown": 2_000_000}) as browser:
        browser.wait(lambda: browser.in_page("document.querySelector('video').currentTime > 12"), "12 seconds of the film", 20)
        size, (parts, start, now, end) = browser.in_page("pieceSize"), browser.in_page(FILM)
        assert parts == 1
        assert now - 2_000_000 / size - 3 < start < now - 2_000_000 / size + 1.5
        assert end > now + 3  # what comes next is all there


def test_the_last_minute_or_so_stays_for_going_back(site):
    with Browser(site + "film.html") as browser:
        browser.wait(lambda: browser.in_page("document.querySelector('video').currentTime > 12"), "12 seconds of the film", 20)
        parts, start, now, _ = browser.in_page(FILM)
        assert (parts, round(start)) == (1, 0)
        browser.in_page("document.querySelector('video').currentTime = 1")
        browser.wait(lambda: 1 < browser.in_page("document.querySelector('video').currentTime") < now, "the film to go on from there", 3)


def wake_ups(browser, thread):
    """How often a thread of the main process, which draws here, has gone to work so far."""
    for task in glob.glob(f"/proc/{browser.value('Services.appinfo.processID')}/task/*/"):
        with open(task + "comm") as name, open(task + "status") as status:
            if name.read().strip() == thread:
                return int(status.read().split("\nvoluntary_ctxt_switches:")[1].split()[0])


def test_drawing_a_video_takes_a_look_per_picture_not_per_refresh_of_the_screen(site):
    """Some screens refresh 540 times a second. The film has about 20 pictures."""
    threads = ["Compositor", "WRScene~ilder#0", "WRRende~ckend#0"]
    with Browser(site + "film.html?1", prefs={"layout.frame_rate": 540}) as browser:
        def count():
            pictures = browser.in_page("""(video => [video.mozPaintedFrames, video.getVideoPlaybackQuality().totalVideoFrames])
                                          (document.querySelector('video'))""")
            return pictures + [wake_ups(browser, thread) for thread in threads]

        browser.wait(lambda: browser.in_page("document.querySelector('video').currentTime > 2"), "the film", 10)
        before = count()
        time.sleep(4)
        shown, decoded, *woken = [late - early for early, late in zip(before, count())]
        assert shown > 0.9 * decoded > 40
        assert max(woken) < 4 * 250
