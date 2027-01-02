"""The How to play page."""

import urllib.request
from itertools import pairwise

from playwright.sync_api import expect


def test_the_video_plays_and_has_captions(open_page):
    page = open_page("/guide.html")
    video = page.locator("video")
    expect(video).to_be_visible()
    assert video.evaluate("v => v.paused && v.controls && v.preload === 'none'")  # nothing loads until the player asks
    video.evaluate("async v => { v.muted = true; await v.play(); }")
    page.wait_for_function("document.querySelector('video').currentTime > 0.3")
    assert video.evaluate("v => [v.videoWidth, v.videoHeight, Math.round(v.duration)]") == [1920, 1080, 277]
    video.evaluate("v => { v.textTracks[0].mode = 'showing'; v.currentTime = 200; }")
    page.wait_for_function("document.querySelector('video').textTracks[0].activeCues?.length === 1 && !document.querySelector('video').seeking")
    cues = video.evaluate("v => [...v.textTracks[0].cues].map(c => [c.startTime, c.endTime])")
    assert all(a < b for a, b in cues) and all(x[1] <= y[0] for x, y in pairwise(cues)) and cues[-1][1] < 277


def test_the_video_fits_a_phone(open_page):
    page = open_page("/guide.html", width=390, height=800)
    box = page.locator("video").bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= 390
    assert page.evaluate("document.documentElement.scrollWidth") <= 390


def test_a_browser_can_ask_for_a_part_of_the_video(site):
    """Safari plays a video only when the server sends parts of it."""
    r = urllib.request.urlopen(urllib.request.Request(f"{site.url}/how-to-play.mp4", headers={"Range": "bytes=0-99"}))
    assert r.status == 206 and len(r.read()) == 100 and r.headers["Content-Type"] == "video/mp4"
