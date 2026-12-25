"""Calls, the camera, the microphone, and sharing the screen."""

import contextlib

import pytest

from driver import Browser
from test_extras import answer, request_text

PREFS = {
    "media.navigator.streams.fake": True,  # a camera and a microphone that don't exist...
    "media.navigator.permission.fake": True,  # ...but need permission like real ones
    "media.getusermedia.camera.fake.force": True,  # another one, which the engine handles like a real camera
    "media.peerconnection.ice.loopback": True,
}
TITLE = "tyton.tabs.active.title === args[0]"


@contextlib.contextmanager
def only_the_camera_like_real_ones(browser):
    """At each change of this setting the engine looks for devices again, and stops those that are gone."""
    browser.js('Services.prefs.setBoolPref("media.navigator.streams.fake", false);')
    yield
    browser.js('Services.prefs.setBoolPref("media.navigator.streams.fake", true);')


@pytest.fixture(scope="module")
def shared(site):
    with Browser(site + "index.html", prefs=PREFS) as browser:
        browser.wait_loaded(site + "index.html")
        yield browser


@pytest.fixture
def camera(browser):
    """ask(what) in the page's window asks for devices, and shows in the page's title what comes of it."""
    browser.js("Services.perms.removeAll();")
    browser.in_page("""(() => {
      window.ask = what => {
        document.title = "asked";
        navigator.mediaDevices.getUserMedia(what).then(
          stream => { window.stream = stream; document.title = stream.getTracks().map(track => track.kind).sort().join(" and "); },
          error => { document.title = error.name; });
      };
    })()""")
    return browser


def test_a_call_connects(browser):
    assert browser.in_page("""(async () => {
      const [one, other] = window.call = [new RTCPeerConnection(), new RTCPeerConnection()];
      one.onicecandidate = event => event.candidate && other.addIceCandidate(event.candidate);
      other.onicecandidate = event => event.candidate && one.addIceCandidate(event.candidate);
      const channel = one.createDataChannel("words");
      const heard = new Promise(resolve => {
        other.ondatachannel = event => { event.channel.onmessage = message => resolve(message.data); };
        setTimeout(resolve, 8000, "nothing");
      });
      channel.onopen = () => channel.send("hello");
      const limit = promise => Promise.race([promise, new Promise((_, reject) => setTimeout(reject, 5000, "late"))]);
      await limit(one.setLocalDescription());
      await limit(other.setRemoteDescription(one.localDescription));
      await limit(other.setLocalDescription());
      await limit(one.setRemoteDescription(other.localDescription));
      return heard;
    })()""") == "hello"


def test_camera_and_microphone_need_permission(camera):
    camera.in_page("ask({ video: true, audio: true })")
    assert request_text(camera) == "127.0.0.1 wants to use your camera and microphone."
    answer(camera, "Allow")
    camera.wait_js(TITLE, "audio and video")
    camera.in_page("ask({ video: true })")  # remembered
    camera.wait_js(TITLE, "video")


def test_block_is_remembered_too(camera):
    camera.in_page("ask({ video: true })")
    assert request_text(camera) == "127.0.0.1 wants to use your camera."
    answer(camera, "Block")
    camera.wait_js(TITLE, "NotAllowedError")
    camera.in_page("ask({ video: true, audio: true })")
    camera.wait_js(TITLE, "NotAllowedError")
    camera.in_page("ask({ audio: true })")
    assert request_text(camera) == "127.0.0.1 wants to use your microphone."


def test_the_question_goes_with_the_page(camera, site):
    camera.in_page("ask({ video: true })")
    request_text(camera)
    camera.js("tyton.navigate(args[0]);", site + "two.html")
    camera.wait_js("document.getElementById('requests').children.length === 0")


def test_the_tab_shows_a_running_camera_and_can_stop_it(camera, site):
    camera.in_page("ask({ video: true, audio: true })")
    request_text(camera)
    answer(camera, "Allow")
    dot = "document.querySelector('.tab.recording .recording')"
    camera.wait_js(f"{dot}?.title === 'This tab uses your camera and microphone. Click to stop it.'")
    camera.shot("/tmp/recording.png")
    camera.click(".tab.recording .recording")
    camera.wait(lambda: camera.in_page("stream.getTracks().every(track => track.readyState === 'ended')"), "the end")
    camera.wait_js(f"!{dot}")


def test_a_running_camera_keeps_the_tab_awake(camera):
    from test_sleep import leave, look

    with only_the_camera_like_real_ones(camera):
        camera.in_page("ask({ video: true })")
        request_text(camera)
        answer(camera, "Allow")
        camera.wait_js(TITLE, "video")
        camera.wait_js("document.querySelector('.tab.recording')")
        leave(camera)
        assert look(camera) == [False, False]


def test_sharing_the_screen(camera):
    camera.in_page("""(() => {
      onclick = () => navigator.mediaDevices.getDisplayMedia({ video: true }).then(
        stream => { document.title = stream.getVideoTracks()[0].readyState; },
        error => { document.title = error.name; });
    })()""")
    camera.click_at(700, 700)
    assert request_text(camera) == "127.0.0.1 wants to see your screen or a window. Which one?"
    choices = camera.value("[...document.querySelectorAll('#requests select option')].map(option => option.textContent)")
    assert "Page one - TyTon Browser" in choices and len(choices) > 1
    camera.shot("/tmp/share.png")
    camera.js("""const list = document.querySelector('#requests select');
                 list.selectedIndex = [...list.options].findIndex(option => /screen|monitor/i.test(option.textContent));""")
    answer(camera, "Share")
    camera.wait_js(TITLE, "live")
    camera.wait_js("document.querySelector('.tab.recording .recording').title === 'This tab sees your screen. Click to stop it.'")
