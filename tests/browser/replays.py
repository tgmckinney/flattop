"""Steps that the replay tests share."""

import json
import urllib.request
from datetime import timedelta

from conftest import Site
from playwright.sync_api import Page

from flattop.geo import Pos, destination
from flattop.model import GameState
from flattop.scenario import load_scenario

READY = "typeof Replay !== 'undefined' && Replay.loaded && Replay.maps.true.ready && Replay.maps.allied.ready && Replay.maps.japan.ready"


def post(site: Site, path: str, body: dict) -> dict:
    r = urllib.request.Request(site.url + path, json.dumps(body).encode(), {"content-type": "application/json"})
    with urllib.request.urlopen(r) as answer:
        return json.load(answer)


def finish(site: Site, seat: str) -> None:
    while not post(site, f"/api/seats/{seat}/orders", {"orders": {}, "advance": "run"})["status"]["finished"]:
        pass


def staged_end(site: Site, change) -> str:
    """A solo game whose last hour starts from Eastern Solomons, changed by `change`. Returns the finished game's seat."""
    seat = site.new_game(mode="solo", solo_side="allied")["allied"]
    s = load_scenario("eastern_solomons")
    s.weather = []
    for tf in s.task_forces:
        tf.waypoint, tf.speed_kn = None, 0
    change(s)
    s.end = s.time + timedelta(minutes=60)
    site.put(seat, s)
    finish(site, seat)
    return seat


def across_180(s: GameState) -> None:
    from flattop.geo import Area

    s.area = Area(south=20, north=36, west=170, east=-170)
    for i, u in enumerate([*s.task_forces, *s.airbases]):
        u.pos = Pos(lat=22 + i, lon=175 if i % 2 else -175)
    tf = s.tf("TF16")
    tf.pos = Pos(lat=33, lon=179.9)
    tf.waypoint, tf.speed_kn = destination(tf.pos, 90, 200), 30


def ready(page: Page) -> Page:
    page.wait_for_function(READY)
    return page


def cameras(page: Page) -> list[dict]:
    """Center and zoom of each map in the picture. The zoom has the correction for the size of the map taken out."""
    return page.evaluate("""() => Replay.shown().map((m) => ({ kind: m.kind, lon: m.map.getCenter().lng, lat: m.map.getCenter().lat, zoom: m.map.getZoom() - m.dz }))""")


def labels(page: Page, kind: str) -> set[str]:
    return set(page.locator(f'.pane[data-kind="{kind}"] .rm .lab').all_text_contents())
