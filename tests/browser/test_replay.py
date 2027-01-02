import re
from datetime import timedelta

import pytest
from pages import morning
from playwright.sync_api import expect
from replays import across_180, cameras, finish, labels, ready, staged_end

from flattop.geo import destination
from flattop.model import StrikeMission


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
            for _ in range(5):  # a slow computer joins some turns of the wheel into one
                for _ in range(12):
                    page.mouse.wheel(0, turn)
                    page.wait_for_timeout(20)
                page.wait_for_function("!Replay.shown().some((m) => m.map.isMoving())")
                if abs(cameras(page)[0]["zoom"] - limit) <= 0.6:
                    break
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


def strikes(out: bool):
    """A strike of 12 planes from TF 16 that is in the air for the whole last hour."""
    def change(s):
        tf = s.tf("TF16")
        long = {"arrive_at": s.time + timedelta(hours=3)} if out else {"arrive_at": s.time, "return_at": s.time + timedelta(hours=3), "phase": "inbound"}
        s.strikes.append(StrikeMission(id="A-K9", side="allied", source_id="TF16", aircraft={"SBD": 12}, aim=destination(tf.pos, 0, 150),
                                       launched_at=s.time - timedelta(minutes=10), **long))
    return change


@pytest.mark.parametrize("out", [True, False])
def test_only_a_strike_on_its_way_out_has_a_line(open_page, site, out):
    page = ready(open_page(f"/replay.html?seat={staged_end(site, strikes(out))}"))
    flight = page.locator('.pane[data-kind="allied"] .rm.flight')
    expect(flight).to_have_count(1)
    expect(flight.locator(".lab")).to_have_text("12 planes")
    assert page.evaluate("Replay.maps.allied.lines.filter((l) => !l.join).length") == int(out)
    seen = float(flight.locator("i").evaluate("(e) => getComputedStyle(e).opacity"))
    assert seen == 1 if out else 0.7 <= seen < 1


def test_the_error_of_a_report_does_not_look_like_a_flight(open_page, over):
    page = ready(open_page(over))
    error, flight = page.evaluate("""() => ["r-errors", "r-lines"].map((id) => { const m = Replay.maps.true.map;
      return { dash: m.getPaintProperty(id, "line-dasharray"), filter: m.getFilter(id) }; })""")
    assert error["dash"] != flight["dash"]
    assert (error["filter"][-1], flight["filter"][-1]) == (True, False)


def test_the_searches_can_be_hidden(open_page, over):
    page = ready(open_page(over))
    page.evaluate("Replay.set({ time: Date.parse('1942-08-23T07:00Z') })")
    wedges = "Replay.maps.japan.areas.length"
    assert page.evaluate(wedges) > 0
    button = page.get_by_role("button", name="Show searches")
    expect(button).to_have_attribute("aria-pressed", "true")
    button.click()
    expect(button).to_have_attribute("aria-pressed", "false")
    assert page.evaluate(wedges) == 0


def test_the_key_explains_what_the_picture_has(open_page, over):
    page = ready(open_page(over))
    key = page.locator("#legend")
    expect(key).to_be_hidden()
    page.get_by_role("button", name="Show key").click()
    expect(key).to_be_visible()
    expect(key).to_contain_text("Report: where one side thinks they are")
    expect(key).to_contain_text("Area that search planes look at")
    expect(key).not_to_contain_text("How wrong the report is")
    page.evaluate("Replay.set({ truePositions: true, searches: false })")
    expect(key).to_contain_text("How wrong the report is")
    expect(key).to_contain_text("Enemy ships that this side cannot see")
    expect(key).not_to_contain_text("search planes")
    page.evaluate("Replay.set({ truePositions: false, layout: 'true' })")
    expect(key).to_contain_text("How wrong the report is")
    expect(key).not_to_contain_text("cannot see")


@pytest.mark.parametrize("shape", ["wide", "tall"])
def test_the_key_covers_no_text(open_page, over, shape):
    page = ready(open_page(over))
    for layout in ("both", "truth", "allied", "japan", "true"):
        for t in ("23T12:00", "24T09:00"):
            page.evaluate("([layout, format, t]) => Replay.set({ layout, format, legend: true, truePositions: true, time: Date.parse(`1942-08-${t}Z`) })", [layout, shape, t])
            covered = page.evaluate("""() => { const k = document.querySelector('#legend').getBoundingClientRect(), s = document.querySelector('#stage').getBoundingClientRect();
              const out = [...document.querySelectorAll('.pane:not(.away) :is(.name, .note, .wind, .rm .lab.on), #clock')].filter((e) => { const r = e.getBoundingClientRect();
                return r.width && r.x < k.right - 1 && k.x < r.right - 1 && r.y < k.bottom - 1 && k.y < r.bottom - 1; }).map((e) => e.className || e.id);
              return k.x < s.x || k.right > s.right || k.y < s.y || k.bottom > s.bottom ? [...out, "outside"] : out; }""")
            assert covered == [], (layout, t)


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


def test_a_group_is_not_labelled_with_a_carrier_that_sank(open_page, site):
    def sink(s):
        ship = next(x for x in s.tf("TF16").ships if x.name == "Enterprise")
        ship.damage = ship.ratings.capacity

    page = ready(open_page(f"/replay.html?seat={staged_end(site, sink)}"))
    page.evaluate("Replay.set({ layout: 'truth' })")
    for kind in ("true", "allied"):
        assert {"TF 16", "Saratoga"} <= labels(page, kind)
        assert not any("Enterprise" in x for x in labels(page, kind))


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
    sizes = page.evaluate("[...document.querySelectorAll('.rm .lab, .name, .note, #clock *, #legend')].map((e) => parseFloat(getComputedStyle(e).fontSize))")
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
    page.evaluate("(layout) => Replay.set({ layout, format: 'tall', legend: true, truePositions: true, time: Date.parse('1942-08-23T14:00Z') })", layout)
    low = page.evaluate("""() => { const s = document.querySelector('#stage').getBoundingClientRect();
      return [...document.querySelectorAll('.name, .note, #clock, #legend')].filter((e) => e.offsetParent && getComputedStyle(e).visibility === 'visible' && e.textContent)
        .map((e) => (e.getBoundingClientRect().bottom - s.y) / s.height); }""")
    assert low and max(low) <= 0.8


def test_a_game_that_is_not_over_has_a_clear_message(open_page, site):
    seat = site.new_game(mode="solo", solo_side="allied")["allied"]
    page = open_page(f"/replay.html?seat={seat}")
    expect(page.locator("#message")).to_contain_text("The replay is available when the scenario ends and no battle awaits a result.")
    page.get_by_role("link", name="Back to the game").click()
    expect(page).to_have_url(re.compile(rf"/\?seat={re.escape(seat)}$"))


def fail_from(page, request: int, *, until: list[bool]) -> None:
    """Refuse each part of the recording from this request on, until `until[0]` is false."""
    count = [0]

    def answer(route):
        count[0] += 1
        if count[0] >= request and until[0]:
            route.fulfill(status=502, body="Bad Gateway")
        else:
            route.continue_()

    page.route("**/replay/moments*", answer)


def test_a_part_that_fails_leaves_the_picture_and_can_be_loaded_again(open_page, over):
    page = open_page("/guide.html")
    page.add_init_script("window.addEventListener('DOMContentLoaded', () => { Replay.waits = [10, 10]; })")
    down = [True]
    fail_from(page, 3, until=down)
    page.goto(page.url.replace("/guide.html", over))
    again = page.get_by_role("button", name="Try again")
    expect(again).to_be_visible()
    expect(page.locator("#stage")).to_be_visible()
    expect(page.locator("#loading")).to_contain_text("The replay is loaded only to 23 August")
    page.evaluate("Replay.set({ time: Date.parse('1942-08-25T10:00Z') })")  # a time that is not here yet
    down[0] = False
    again.click()
    page.wait_for_function("Replay.loaded")
    expect(page.locator("#loading")).to_be_hidden()
    assert page.evaluate("Replay.state.time") == page.evaluate("Date.parse('1942-08-25T10:00Z')")


def test_one_short_fault_does_not_show(open_page, over):
    page = open_page("/guide.html")
    page.add_init_script("window.addEventListener('DOMContentLoaded', () => { Replay.waits = [10, 10]; })")
    count = [0]

    def answer(route):
        count[0] += 1
        route.fulfill(status=502, body="Bad Gateway") if count[0] == 3 else route.continue_()

    page.route("**/replay/moments*", answer)
    page.goto(page.url.replace("/guide.html", over))
    ready(page)
    expect(page.locator("#loading")).to_be_hidden()


@pytest.mark.parametrize("shape", ["wide", "tall"])
def test_the_clock_never_covers_a_report(open_page, over, shape):
    page = ready(open_page(over))
    covered = page.evaluate("""(format) => { const out = [];
      for (const layout of ["both", "truth", "allied", "japan"]) {
        Replay.set({ layout, format });
        const c = document.querySelector("#clock").getBoundingClientRect();
        for (const m of Replay.shown().filter((m) => m.side)) for (const r of Replay.info.reports) {
          const note = m.el.querySelector(".note"); note.textContent = `0000 ${r.text}`;
          const n = note.getBoundingClientRect();
          if (n.x < c.right && c.x < n.right && n.y < c.bottom && c.y < n.bottom) out.push([layout, m.kind, r.text]);
        } }
      return out; }""", shape)
    assert covered == []


def test_ships_that_sink_together_are_named_together(open_page, over):
    page = ready(open_page(over))
    said = page.evaluate("""() => { const t = Replay.info.reports[0].time, sunk = (n) => ({ time: t, kind: "ship_sunk", text: `${n} sinks.`, sides: ["japan"] });
      Replay.info.reports = [{ time: t, kind: "attack", text: "18 planes attack.", sides: ["japan"] }, sunk("Kagero"), sunk("Jintsu"), sunk("Ryujo")];
      const three = Replay.news("japan", Date.parse(t + "Z")); Replay.info.reports.length = 2;
      return [three, Replay.news("japan", Date.parse(t + "Z"))].map((x) => x.slice(5)); }""")
    assert said == ["Kagero, Jintsu and Ryujo sink.", "Kagero sinks."]


FRAMES = """() => { const queue = []; window.requestAnimationFrame = (f) => queue.push(f); const set = (playing) => Replay.set({ playing });
  const frame = (ms) => { const now = performance.now() + ms; for (const f of queue.splice(0)) f(now); };"""


def test_play_pressed_twice_keeps_the_speed(open_page, over):
    page = ready(open_page(over))
    assert page.evaluate(FRAMES + "set(true); set(false); set(true); const t = Replay.state.time; frame(60); return (Replay.state.time - t) / 60e3; }") == pytest.approx(0.6, abs=0.15)


def test_the_clock_does_not_jump_after_the_window_was_covered(open_page, over):
    page = ready(open_page(over))
    minutes = page.evaluate(FRAMES + "set(true); const t = Replay.state.time; frame(30_000); return (Replay.state.time - t) / 60e3; }")
    assert 0 < minutes <= 1


def test_the_picture_fills_its_room_when_the_controls_change(open_page, over):
    page = ready(open_page(over))
    page.evaluate("document.querySelector('#controls').append(Object.assign(document.createElement('div'), { style: 'height: 120px' }))")
    page.wait_for_timeout(200)
    room, stage = page.locator("#fit").bounding_box(), page.locator("#stage").bounding_box()
    assert stage["height"] <= room["height"] + 1 and stage["width"] <= room["width"] + 1
    assert min(room["width"] - stage["width"], room["height"] - stage["height"]) == pytest.approx(0, abs=1)
