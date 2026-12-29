"""Browser tests: the real server, the real pages and the installed Chrome.

Nothing but the pinned map libraries comes from outside. Map tiles and coastlines are blank.
"""

import json
import os
import re
import sqlite3
import struct
import threading
import time
import urllib.request
import zlib
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
import uvicorn
from playwright.sync_api import Browser, Error, Page, Route, expect, sync_playwright

from flattop.model import GameState
from flattop.server import create_app

TIMEOUT_MS = 30_000 if os.environ.get("CI") else 8_000  # CI draws the map with no graphics card
LIBRARIES = re.compile(r"^https://unpkg\.com/(maplibre-gl|topojson-client)@")
NO_LAND = {"type": "Topology", "arcs": [], "objects": {"land": {"type": "GeometryCollection", "geometries": []}}}


def _sea_tile() -> bytes:
    """A 256 px elevation tile at sea level."""
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    rows = (b"\0" + b"\x80\0\0" * 256) * 256
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 256, 256, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


SEA_TILE = _sea_tile()
_library_cache: dict[str, tuple[bytes, str]] = {}


def _library(url: str) -> tuple[bytes, str]:
    if url not in _library_cache:
        for attempt in range(4):
            try:
                with urllib.request.urlopen(url, timeout=10) as r:
                    _library_cache[url] = (r.read(), r.headers["content-type"])
                break
            except OSError:
                if attempt == 3:
                    raise
                time.sleep(1 + attempt)
    return _library_cache[url]


def _outside(route: Route) -> None:
    """Answer each request that would leave this computer."""
    url, cors = route.request.url, {"access-control-allow-origin": "*"}
    if LIBRARIES.match(url):
        body, kind = _library(url)
        route.fulfill(body=body, content_type=kind, headers=cors)
    elif "world-atlas" in url:
        route.fulfill(json=NO_LAND, headers=cors)
    elif url.endswith(".png"):
        route.fulfill(body=SEA_TILE, content_type="image/png", headers=cors)
    else:
        route.fulfill(body="", content_type="text/css", headers=cors)  # web fonts


class Site:
    """The running app, and the shortcuts that tests use to stage a position."""

    def __init__(self, url: str, db: str):
        self.url, self.db = url, db

    def new_game(self, **cfg: object) -> dict[str, str]:
        """Seat tokens by role."""
        r = urllib.request.Request(f"{self.url}/api/games", json.dumps(cfg).encode(), {"content-type": "application/json"})
        with urllib.request.urlopen(r) as answer:
            return json.load(answer)["seats"]

    def put(self, seat: str, state: GameState) -> None:
        with sqlite3.connect(self.db) as c:
            c.execute("UPDATE games SET state_json = ? WHERE id = (SELECT game_id FROM seats WHERE token = ?)",
                      (state.model_dump_json(), seat))

    def view(self, seat: str) -> dict:
        with urllib.request.urlopen(f"{self.url}/api/seats/{seat}") as r:
            return json.load(r)["view"]


@pytest.fixture(scope="session")
def site(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Site]:
    db = str(Path(tmp_path_factory.mktemp("site")) / "t.db")
    server = uvicorn.Server(uvicorn.Config(create_app(db), port=0, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    until = time.monotonic() + 10
    while not server.started:
        assert thread.is_alive() and time.monotonic() < until, "the server did not start"
        time.sleep(0.02)
    yield Site(f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}", db)
    server.should_exit = True
    thread.join(5)


@pytest.fixture(scope="session")
def chrome() -> Iterator[Browser]:
    expect.set_options(timeout=TIMEOUT_MS)
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(channel="chrome", args=["--enable-unsafe-swiftshader"])
        except Error as e:
            if os.environ.get("CI"):
                raise
            pytest.skip(f"Chrome is not installed: {e.message.splitlines()[0]}")
        yield browser
        browser.close()


OpenPage = Callable[..., Page]


@pytest.fixture
def open_page(site: Site, chrome: Browser) -> Iterator[OpenPage]:
    """Open a page of the site. A script error on any page fails the test at its end."""
    contexts, errors = [], []

    def open_(path: str, width: int = 1280, height: int = 900, **kw: object) -> Page:
        context = chrome.new_context(viewport={"width": width, "height": height}, **kw)
        contexts.append(context)
        context.route(lambda url: not url.startswith(site.url), _outside)
        page = context.new_page()
        page.set_default_timeout(TIMEOUT_MS)
        page.on("pageerror", lambda e: errors.append(f"{path}: {e}"))
        # A refused request also logs an error. Tests that expect a refusal check it on the page.
        page.on("console", lambda m: m.type == "error" and "Failed to load resource" not in m.text and errors.append(f"{path}: {m.text}"))
        page.goto(site.url + path)
        return page

    yield open_
    for c in contexts:
        c.close()
    assert errors == []
