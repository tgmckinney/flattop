import pytest
from playwright.sync_api import Page, expect
from replays import cameras, finish, ready


@pytest.fixture(scope="module")
def seat(site) -> str:
    seat = site.new_game(mode="solo", solo_side="allied")["allied"]
    finish(site, seat)
    return seat


@pytest.fixture
def page(open_page, seat) -> Page:
    """The replay of a finished game that has no shots yet."""
    page = open_page(f"/replay.html?seat={seat}")
    page.evaluate("""async (s) => { const url = `/api/seats/${s}/shots`, { version } = await (await fetch(url)).json();
      await fetch(url, { method: "PUT", body: JSON.stringify({ version, shots: [] }), headers: { "content-type": "application/json" } }); }""", seat)
    page.reload()
    return ready(page)


def state(page: Page) -> dict:
    return page.evaluate("({ ...Replay.state })")


def saved(page: Page, seat: str) -> list[dict]:
    page.evaluate("Shots.saving")
    return page.evaluate("async (s) => (await (await fetch(`/api/seats/${s}/shots`)).json()).shots", seat)


def still(page: Page) -> None:
    page.wait_for_function("!Replay.gliding")


def names(page: Page) -> list[str]:
    return page.locator("#shots input").evaluate_all("(es) => es.map((e) => e.value)")


def at(page: Page, time: str, **more) -> None:
    page.evaluate("([t, more]) => Replay.set({ time: Date.parse(`1942-08-23T${t}Z`), ...more })", [time, more])


def test_a_shot_brings_back_the_picture(page):
    at(page, "12:30", layout="truth", format="tall", truePositions=True, searches=False, legend=True, camera={"center": [162, -7.5], "zoom": 7.25})
    page.get_by_role("button", name="Add shot").click()
    page.evaluate("Shots.saving")
    page.reload()
    ready(page)
    page.get_by_role("button", name="Show shot 1").click()
    still(page)
    s = state(page)
    assert (s["layout"], s["format"], s["truePositions"], s["playing"]) == ("truth", "tall", True, False)
    assert (s["searches"], s["legend"]) == (False, True)
    assert s["time"] == page.evaluate("Date.parse('1942-08-23T12:30Z')")
    for c in cameras(page):
        assert (c["lon"], c["lat"], c["zoom"]) == pytest.approx((162, -7.5, 7.25), abs=0.001)


def test_the_camera_moves_smoothly_to_the_next_shot_and_the_time_cuts(page):
    at(page, "06:00", camera={"center": [158, -8], "zoom": 6})
    page.evaluate("Shots.add()")
    at(page, "12:00", camera={"center": [164, -8], "zoom": 6})
    page.evaluate("Shots.add(); Shots.previous()")
    still(page)
    between = page.evaluate("""() => new Promise((done) => { const seen = []; Shots.next(); const t = Replay.state.time;
      const look = () => { seen.push(Replay.camera.center[0]); Replay.gliding ? requestAnimationFrame(look) : done({ t, seen }); }; requestAnimationFrame(look); })""")
    assert between["t"] == page.evaluate("Date.parse('1942-08-23T12:00Z')")
    seen = between["seen"]
    assert seen == sorted(seen) and any(159 < x < 163 for x in seen) and seen[-1] == pytest.approx(164)


def test_shots_can_be_renamed_moved_replaced_and_deleted(page, seat):
    for t in ("05:00", "06:00", "07:00"):
        at(page, t)
        page.get_by_role("button", name="Add shot").click()
    for i, name in enumerate(("Dawn", "Search", "Strike"), 1):
        page.get_by_label(f"Name of shot {i}").fill(name)
        page.get_by_label(f"Name of shot {i}").press("Enter")
    assert [s["name"] for s in saved(page, seat)] == ["Dawn", "Search", "Strike"]
    page.get_by_role("button", name="Move shot 3 up").click()
    assert names(page) == ["Dawn", "Strike", "Search"]
    at(page, "09:00", layout="japan")
    page.get_by_role("button", name="Replace shot 1").click()
    page.get_by_role("button", name="Delete shot 2").click()
    assert names(page) == ["Dawn", "Search"]
    first, second = saved(page, seat)
    assert (first["name"], first["time"][11:16], first["layout"]) == ("Dawn", "09:00", "japan")
    assert (second["name"], second["time"][11:16]) == ("Search", "06:00")
    page.get_by_label("Name of shot 2").fill("  ")
    page.get_by_label("Name of shot 2").press("Enter")
    assert names(page) == ["Dawn", "Search"]


def test_keys(page):
    key = page.keyboard.press
    minute = 60_000
    at(page, "08:00")
    t = state(page)["time"]
    for k, minutes in (("ArrowRight", 10), ("Shift+ArrowRight", 70), ("ArrowLeft", 60), ("Shift+ArrowLeft", 0)):
        key(k)
        assert (state(page)["time"] - t) / minute == minutes
    for i, layout in enumerate(("both", "truth", "allied", "japan", "true"), 1):
        key(str(i))
        assert state(page)["layout"] == layout
    for layout in ("both", "truth", "both"):
        key("t")
        assert state(page)["layout"] == layout
    key("p")
    assert state(page)["truePositions"]
    key("s")
    assert not state(page)["searches"]
    key("k")
    assert state(page)["legend"]
    expect(page.locator("#legend")).to_be_visible()
    key("k")
    expect(page.locator("#legend")).to_be_hidden()
    key("Space")
    assert state(page)["playing"]
    key("Space")
    assert not state(page)["playing"]
    at(page, "05:00")
    page.evaluate("Shots.add()")
    at(page, "06:00")
    page.evaluate("Shots.add()")
    key("PageUp")
    assert page.locator("#clock").text_content().startswith("0500")
    key("PageDown")
    assert page.locator("#clock").text_content().startswith("0600")
    key("Tab")  # the controls show: the focus moves
    assert page.evaluate("document.activeElement !== document.body") and state(page)["layout"] == "both"
    key("h")
    expect(page.locator("#controls")).to_be_hidden()
    key("Tab")
    assert state(page)["layout"] == "truth"
    key("h")
    expect(page.locator("#controls")).to_be_visible()


def test_a_click_on_a_button_does_not_take_the_space_key(page):
    page.get_by_role("button", name="Add shot").click()
    page.get_by_label("Clouds").check()
    page.keyboard.press("Space")
    assert state(page)["playing"] and state(page)["clouds"]
    assert len(names(page)) == 1


def test_typing_a_name_does_not_press_keys(page):
    page.get_by_role("button", name="Add shot").click()
    before = state(page)
    name = page.get_by_label("Name of shot 1")
    name.click()
    name.press("ControlOrMeta+a")
    page.keyboard.type("Shot 1 at dawn, top")
    expect(name).to_have_value("Shot 1 at dawn, top")
    assert state(page) == before


@pytest.mark.parametrize(("shape", "ratio"), [("wide", 16 / 9), ("tall", 9 / 16)])
def test_hidden_controls_leave_only_the_picture(page, shape, ratio):
    page.evaluate("(format) => Replay.set({ format })", shape)
    page.get_by_role("button", name="Hide controls").click()
    stage, window = page.locator("#stage").bounding_box(), page.viewport_size
    assert stage["width"] / stage["height"] == pytest.approx(ratio, abs=0.001)
    assert min(window["width"] - stage["width"], window["height"] - stage["height"]) == pytest.approx(0, abs=1)
    outside = page.evaluate("""() => [...document.querySelectorAll('body *')].filter((e) => !e.closest('#fit') && e.checkVisibility() && e.getBoundingClientRect().height).map((e) => e.outerHTML.slice(0, 80))""")
    assert outside == []
    cursor = "getComputedStyle(document.querySelector('.pane:not(.away) .maplibregl-canvas-container')).cursor"
    page.mouse.move(400, 300)
    assert page.evaluate(cursor) != "none"
    page.wait_for_function(f"{cursor} === 'none'", timeout=4000)
    page.mouse.move(420, 310)
    assert page.evaluate(cursor) != "none"


def test_a_shot_that_cannot_be_saved_says_so(page):
    page.route("**/shots", lambda r: r.fulfill(status=503, json={"detail": "The server is busy."}) if r.request.method == "PUT" else r.continue_())
    page.get_by_role("button", name="Add shot").click()
    expect(page.locator("#toast")).to_have_text("The shots are not saved: The server is busy.")
    assert names(page) == ["Shot 1"]


def test_copy_map_credits(page):
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    page.get_by_role("button", name="Copy map credits").click()
    expect(page.locator("#toast")).to_have_text("The map credits are on the clipboard.")
    assert "GeoNames" in page.evaluate("navigator.clipboard.readText()")


def test_a_failed_load_does_not_lose_the_saved_shots(page, seat):
    at(page, "05:00")
    page.evaluate("Shots.add(); Shots.add()")
    assert len(saved(page, seat)) == 2
    down = [True]
    page.route("**/shots", lambda r: r.fulfill(status=502, body="Bad Gateway") if down[0] and r.request.method == "GET" else r.continue_())
    page.reload()
    ready(page)
    again = page.get_by_role("button", name="Load the shots again")
    expect(again).to_be_visible()
    page.get_by_role("button", name="Add shot").click()
    down[0] = False
    assert len(saved(page, seat)) == 2
    again.click()
    expect(page.locator("#shots input")).to_have_count(2)
    page.get_by_role("button", name="Add shot").click()
    assert len(saved(page, seat)) == 3


def test_an_old_page_does_not_remove_shots_that_another_page_added(page, open_page, seat):
    page.evaluate("Shots.add()")
    assert len(saved(page, seat)) == 1
    other = ready(open_page(f"/replay.html?seat={seat}"))
    expect(other.locator("#shots input")).to_have_count(1)
    other.evaluate("Shots.add()")
    assert len(saved(other, seat)) == 2
    page.get_by_role("button", name="Delete shot 1").click()
    expect(page.locator("#toast")).to_contain_text("changed on another page")
    expect(page.locator("#shots input")).to_have_count(2)
    assert len(saved(page, seat)) == 2
