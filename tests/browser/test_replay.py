import re

import pytest
from pages import morning
from playwright.sync_api import expect
from replays import across_180, cameras, finish, labels, ready, staged_end


@pytest.fixture(scope="module")
def over(site) -> str:
    """The page of a finished game of the computer against an idle player."""
    seat = site.new_game(mode="solo", solo_side="allied")["allied"]
    finish(site, seat)
    return f"/replay.html?seat={seat}"


def agree(page) -> None:
    cs = cameras(page)
    assert len(cs) >= 2
    for c in cs[1:]:
        assert (c["lon"], c["lat"]) == pytest.approx((cs[0]["lon"], cs[0]["lat"]), abs=0.001), cs
        assert c["zoom"] == pytest.approx(cs[0]["zoom"], abs=0.001), cs


@pytest.mark.parametrize(("layout", "kinds"), [("both", ["allied", "japan"]), ("truth", ["true", "allied", "japan"])])
@pytest.mark.parametrize("shape", ["wide", "tall"])
def test_the_maps_follow_one_camera(open_page, over, layout, kinds, shape):
    page = ready(open_page(over))
    page.evaluate("([layout, format]) => Replay.set({ layout, format })", [layout, shape])
    assert [c["kind"] for c in cameras(page)] == kinds
    agree(page)
    for kind in kinds:
        box = page.locator(f'.pane[data-kind="{kind}"]').bounding_box()
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] * 0.6
        before = cameras(page)[0]
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + 40, y + 25, steps=4)
        agree(page)
        page.mouse.up()
        page.wait_for_function("!Replay.shown().some((m) => m.map.isMoving())")
        assert cameras(page)[0]["lon"] < before["lon"]
        for turn, limit in ((-600, 11), (600, 3)):
            for _ in range(12):
                page.mouse.wheel(0, turn)
                page.wait_for_timeout(20)
            page.wait_for_function("!Replay.shown().some((m) => m.map.isMoving())")
            agree(page)
            assert cameras(page)[0]["zoom"] == pytest.approx(limit, abs=0.6)
        page.evaluate("Replay.set({ camera: { center: [161, -8], zoom: 6.5 } })")


def test_quick_switch_keeps_time_and_camera(open_page, over):
    page = ready(open_page(over))
    page.evaluate("Replay.set({ time: Date.parse('1942-08-23T11:55Z'), camera: { center: [160, -7], zoom: 7 } })")
    page.get_by_role("button", name="Truth and both views").click()
    assert [c["kind"] for c in cameras(page)] == ["true", "allied", "japan"]
    agree(page)
    c = cameras(page)[0]
    assert (c["lon"], c["lat"], c["zoom"]) == pytest.approx((160, -7, 7), abs=0.001)
    expect(page.locator("#clock")).to_contain_text("1155")
    page.get_by_role("button", name="Both views", exact=True).click()
    assert [c["kind"] for c in cameras(page)] == ["allied", "japan"]


def test_one_map_fills_the_picture(open_page, over):
    page = ready(open_page(over))
    for name, kind in (("Allied", "allied"), ("Japanese", "japan"), ("True", "true")):
        page.get_by_role("button", name=name, exact=True).click()
        assert [c["kind"] for c in cameras(page)] == [kind]
        stage, pane = page.locator("#stage").bounding_box(), page.locator(f'.pane[data-kind="{kind}"]').bounding_box()
        assert pane == pytest.approx(stage, abs=1)
        ghosts = page.evaluate("""() => [...document.querySelectorAll('.pane.away .lab, .pane.away .place')]
          .filter((e) => e.textContent && e.checkVisibility({ opacityProperty: true, visibilityProperty: true })).map((e) => e.textContent)""")
        assert ghosts == []


def test_each_map_shows_only_its_side(open_page, site):
    seat = staged_end(site, lambda s: None)
    page = ready(open_page(f"/replay.html?seat={seat}"))
    page.evaluate("Replay.set({ layout: 'truth' })")
    own, enemy = {"Saratoga", "Enterprise"}, {"Kido Butai", "Ryujo"}
    assert own <= labels(page, "allied") and not enemy & labels(page, "allied")
    assert enemy <= labels(page, "japan") and not own & labels(page, "japan")
    assert own | enemy <= labels(page, "true")


def test_true_positions_show_on_both_sides(open_page, site):
    def seen(s):
        s.contacts = morning().contacts
        for c in s.contacts:
            c.reported_at = s.time

    seat = staged_end(site, seen)
    page = ready(open_page(f"/replay.html?seat={seat}"))
    joins = "() => Replay.maps.allied.lines.filter((l) => l.join).length"
    outlines = page.locator('.pane[data-kind="allied"] .rm.outline')
    expect(outlines).to_have_count(0)
    assert page.evaluate(joins) == 0
    page.get_by_role("button", name="Show true positions").click()
    expect(outlines).to_have_count(3)
    assert outlines.first.locator("i").evaluate("(e) => getComputedStyle(e).backgroundColor") == "rgba(0, 0, 0, 0)"
    assert page.evaluate(joins) == 1
    page.evaluate("Replay.set({ truePositions: false, layout: 'truth' })")
    assert page.evaluate("() => Replay.maps.true.lines.filter((l) => l.join).length") == 1


def where(page, kind: str, id_: str) -> list[float]:
    return page.evaluate("([k, id]) => { const p = Replay.maps[k].marks.get(id).at; return [p.lon, p.lat]; }", [kind, id_])


def test_the_clock_drives_every_map(open_page, over):
    page = ready(open_page(over))
    page.evaluate("Replay.set({ layout: 'truth' })")
    # A moment from which Kido Butai is under way.
    t = page.evaluate("""() => { const kb = (m) => m.sides.japan.groups.find((g) => g.id === "KB").pos.lat, ms = Replay.moments;
      return Date.parse(ms[ms.findIndex((m, i) => i > 3 && Math.abs(kb(ms[i + 1]) - kb(m)) > 0.02)].time + "Z"); }""")
    at = []
    for minutes in (0, 10, 5):
        page.evaluate("(time) => Replay.set({ time })", t + minutes * 60_000)
        at.append(where(page, "true", "KB"))
        assert where(page, "japan", "KB") == at[-1]
    a, b, half = at
    assert a != b
    assert half == pytest.approx([(a[0] + b[0]) / 2, (a[1] + b[1]) / 2], abs=1e-6)
    page.evaluate("Replay.set({ time: Date.parse('1942-08-23T10:05Z') })")
    expect(page.locator("#clock")).to_contain_text("1005")
    expect(page.locator("#clock")).to_contain_text("23 August 1942")


def test_the_short_way_over_180(open_page, site):
    page = ready(open_page(f"/replay.html?seat={staged_end(site, across_180)}"))
    lons = []
    for i in range(25):
        page.evaluate("(i) => Replay.set({ time: Replay.start + i * 150e3 })", i)
        lons.append(where(page, "allied", "TF16")[0] % 360)
    assert lons == sorted(lons) and 0.3 < lons[-1] - lons[0] < 1
    x = page.evaluate("Replay.maps.allied.point(Replay.maps.allied.marks.get('TF16').at).x")
    assert 0 < x < 957


def test_a_late_recording_says_where_it_starts(open_page, site):
    def late(s):
        s.tick, s.time = 30, s.time.replace(hour=9, minute=0)

    page = ready(open_page(f"/replay.html?seat={staged_end(site, late)}"))
    expect(page.locator("#from")).to_have_text("The recording starts at 23 August, 09:00.")


def test_the_newest_report_of_each_side_shows(open_page, over):
    page = ready(open_page(over))
    reports = page.evaluate("Replay.info.reports")
    for side in ("allied", "japan"):
        note = page.locator(f'.pane[data-kind="{side}"] .note')
        mine = [r for r in reports if side in r["sides"]]
        t = mine[3]["time"]
        page.evaluate("(t) => Replay.set({ time: Date.parse(t + 'Z') + 1000 })", t)
        texts = [r["text"] for r in mine if r["time"] == t]
        shown = note.text_content()
        assert any(shown.endswith(x) for x in texts), (shown, texts)
        assert shown.startswith(t[11:13] + t[14:16])
    page.evaluate("Replay.set({ time: Replay.start })")
    assert page.locator('.pane[data-kind="allied"] .note').text_content() == ""


def test_a_sunk_group_is_a_wreck_on_the_true_map(open_page, site):
    def sink(s):
        for ship in s.tf("DET").ships if s.tf("DET") else next(t for t in s.task_forces if "Ryujo" in t.name).ships:
            ship.damage = ship.ratings.capacity

    page = ready(open_page(f"/replay.html?seat={staged_end(site, sink)}"))
    page.evaluate("Replay.set({ layout: 'truth' })")
    expect(page.locator('.pane[data-kind="true"] .rm.wreck')).to_have_count(1)
    assert "Ryujo sunk" in labels(page, "true")
    assert not any("Ryujo" in x for x in labels(page, "japan"))


def test_play_and_pause(open_page, over):
    page = ready(open_page(over))
    page.get_by_role("button", name="Play").click()
    page.wait_for_function("Replay.state.time > Replay.start + 5 * 60e3")
    page.get_by_role("button", name="Pause").click()
    t = page.evaluate("Replay.state.time")
    page.wait_for_timeout(200)
    assert page.evaluate("Replay.state.time") == t


def test_playback_can_stop_at_each_report(open_page, over):
    page = ready(open_page(over))
    page.get_by_label("Stop at reports").check()
    page.get_by_label("Speed").select_option("60")
    times = sorted({r["time"] for r in page.evaluate("Replay.info.reports")})
    for t in times[:2]:
        page.get_by_role("button", name="Play").click()
        expect(page.get_by_role("button", name="Play")).to_be_visible(timeout=20_000)
        assert page.evaluate("Replay.state.time") == page.evaluate("(t) => Date.parse(t + 'Z')", t)


def test_labels_are_large_and_apart(open_page, over):
    page = ready(open_page(over))
    page.evaluate("Replay.set({ layout: 'truth', time: Date.parse('1942-08-23T12:00Z') })")
    sizes = page.evaluate("[...document.querySelectorAll('.rm .lab, .name, .note, #clock *')].map((e) => parseFloat(getComputedStyle(e).fontSize))")
    assert sizes and min(sizes) >= 24
    overlaps = page.evaluate("""() => Replay.shown().flatMap((m) => {
      const rs = [...m.el.querySelectorAll('.rm .lab')].filter((e) => getComputedStyle(e).visibility === 'visible').map((e) => [e.textContent, e.getBoundingClientRect()]);
      return rs.flatMap(([a, r], i) => rs.slice(i + 1).filter(([, q]) => r.x < q.right - 1 && q.x < r.right - 1 && r.y < q.bottom - 1 && q.y < r.bottom - 1).map(([b]) => [m.kind, a, b])); })""")
    assert overlaps == []


@pytest.mark.parametrize("shape", ["wide", "tall"])
def test_no_label_is_cut_at_the_edge_of_its_map(open_page, over, shape):
    page = ready(open_page(over))
    for t in ("23T11:50", "24T09:00", "25T10:00"):
        page.evaluate("([format, t]) => Replay.set({ layout: 'truth', format, time: Date.parse(`1942-08-${t}Z`) })", [shape, t])
        cut = page.evaluate("""() => Replay.shown().flatMap((m) => { const p = m.el.getBoundingClientRect();
          return [...m.el.querySelectorAll('.rm .lab.on')].filter((e) => { const r = e.getBoundingClientRect();
            return r.x < p.x - 1 || r.y < p.y - 1 || r.right > p.right + 1 || r.bottom > p.bottom + 1; }).map((e) => [m.kind, e.textContent]); })""")
        assert cut == [], t


@pytest.mark.parametrize("layout", ["both", "truth", "allied", "japan", "true"])
def test_a_short_keeps_its_lowest_fifth_clear(open_page, over, layout):
    page = ready(open_page(over))
    page.evaluate("(layout) => Replay.set({ layout, format: 'tall', time: Date.parse('1942-08-23T14:00Z') })", layout)
    low = page.evaluate("""() => { const s = document.querySelector('#stage').getBoundingClientRect();
      return [...document.querySelectorAll('.name, .note, #clock')].filter((e) => e.offsetParent && getComputedStyle(e).visibility === 'visible' && e.textContent)
        .map((e) => (e.getBoundingClientRect().bottom - s.y) / s.height); }""")
    assert low and max(low) <= 0.8


def test_a_game_that_is_not_over_has_a_clear_message(open_page, site):
    seat = site.new_game(mode="solo", solo_side="allied")["allied"]
    page = open_page(f"/replay.html?seat={seat}")
    expect(page.locator("#message")).to_contain_text("The replay is available when the scenario ends and no battle awaits a result.")
    page.get_by_role("link", name="Back to the game").click()
    expect(page).to_have_url(re.compile(rf"/\?seat={re.escape(seat)}$"))
