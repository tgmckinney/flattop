import sqlite3
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from test_server import new_game, pending_air_battle, put_state, submit

from flattop import recording
from flattop.engine import step
from flattop.geo import destination, distance_nm
from flattop.model import Event, GameState, Side, StrikeMission
from flattop.replay import info, moment, sentence
from flattop.resolve import AutoResolver
from flattop.scenario import load_scenario
from flattop.server import create_app
from flattop.view import view

SHOT = {"name": "First light", "time": "1942-08-24T06:00:00", "lat": -7.5, "lon": 161.0, "zoom": 6.5, "layout": "both",
        "format": "wide", "true_positions": False, "searches": False, "legend": True}


@pytest.fixture
def db(tmp_path) -> str:
    return str(tmp_path / "t.db")


@pytest.fixture
def api(db) -> TestClient:
    return TestClient(create_app(db))


@pytest.fixture(scope="module")
def played(tmp_path_factory) -> tuple[TestClient, str, dict[str, str]]:
    """A finished solo game: the API, the database and the seats."""
    db = str(tmp_path_factory.mktemp("played") / "t.db")
    api = TestClient(create_app(db))
    seats = new_game(api, mode="solo", solo_side="allied")
    while not submit(api, seats["allied"], advance="run")["status"]["finished"]:
        pass
    return api, db, seats


def rows(db: str) -> list[GameState]:
    with sqlite3.connect(db) as c:
        c.row_factory = sqlite3.Row
        return recording.read(c, c.execute("SELECT id FROM games").fetchone()[0], limit=10_000)


def all_moments(api: TestClient, seat: str) -> list[list[dict]]:
    parts, after = [], -1
    while part := api.get(f"/api/seats/{seat}/replay/moments", params={"after": after}).json():
        parts.append(part)
        after = part[-1]["tick"]
    return parts


def refused(api: TestClient, seat: str) -> None:
    for r in (api.get(f"/api/seats/{seat}/replay"), api.get(f"/api/seats/{seat}/replay/moments"),
              api.get(f"/api/seats/{seat}/shots"), api.put(f"/api/seats/{seat}/shots", json={"version": 0, "shots": [SHOT]})):
        assert r.status_code == 409, r.text
        assert r.json()["detail"] == "The replay is available when the scenario ends and no battle awaits a result."


def test_no_seat_sees_a_replay_before_the_end(api):
    seats = new_game(api, mode="umpire")
    submit(api, seats["allied"])
    submit(api, seats["japan"])
    for seat in seats.values():
        refused(api, seat)


def test_nor_while_a_battle_waits(api, db):
    umpire, state = pending_air_battle(api, db)
    state.end = state.time
    put_state(db, umpire, state)
    refused(api, umpire)


def test_a_side_gets_what_its_view_gave(played):
    api, db, seats = played
    got = {m["tick"]: m for part in all_moments(api, seats["allied"]) for m in part}
    seen = 0
    for s in rows(db)[::20]:
        for side in Side:
            v, m = view(s, side, with_forecast=False), got[s.tick]["sides"][side]
            assert [(g["id"], g["pos"]) for g in m["groups"]] == [(t.id, t.pos.model_dump()) for t in v.task_forces]
            assert [(c["id"], c["pos"], c["age_minutes"]) for c in m["contacts"]] == \
                [(c.id, c.estimated_pos.model_dump(), c.age_minutes) for c in v.contacts]
            assert [f["id"] for f in m["flights"]] == [x.id for x in v.strikes]
            assert len(m["arcs"]) == len(v.searches)
            assert not {g["id"] for g in m["groups"]} & {t.id for t in s.task_forces if t.side is side.enemy}
            seen += len(m["contacts"]) + len(m["flights"])
    assert seen > 20


def test_about_joins_a_contact_to_its_group(played):
    api, db, seats = played
    got = {m["tick"]: m for part in all_moments(api, seats["allied"]) for m in part}
    s = next(s for s in rows(db) if s.contacts)
    assert got[s.tick]["about"] == {c.id: c.target_id for c in s.contacts}


def strike(s: GameState, **kw) -> StrikeMission:
    tf = s.tf("TF16")
    return StrikeMission(**{"id": "A-K1", "side": Side.ALLIED, "source_id": "TF16", "aircraft": {"SBD": 10}, "aim": destination(tf.pos, 0, 150),
                            "launched_at": s.time, "arrive_at": s.time + timedelta(hours=1), **kw})


def flight(s: GameState, m: StrikeMission, minutes: int = 0):
    s = s.model_copy(deep=True)
    left_from = s.tf("TF16").pos
    s.strikes, s.time = [m], s.time + timedelta(minutes=minutes)
    return moment(s, lambda _: left_from).sides[Side.ALLIED].flights[0]


def test_a_strike_moves_out_and_back():
    s = load_scenario("eastern_solomons")
    home, m = s.tf("TF16").pos, strike(s)
    assert distance_nm(flight(s, m).pos, home) < 0.5
    assert abs(distance_nm(flight(s, m, 30).pos, home) - 75) < 0.5
    out = flight(s, m, 60)
    assert distance_nm(out.pos, m.aim) < 0.5 and out.outbound and out.planes == 10
    back = strike(s, phase="inbound", return_at=s.time + timedelta(hours=2))
    assert abs(distance_nm(flight(s, back, 90).pos, home) - 75) < 0.5
    assert distance_nm(flight(s, back, 120).pos, home) < 0.5
    assert distance_nm(flight(s, back, 500).pos, home) < 0.5
    assert not flight(s, back, 90).outbound
    held = strike(s, phase="inbound", return_at=None)
    assert distance_nm(flight(s, held, 90).pos, m.aim) < 0.5


def test_a_strike_with_no_planes_left_is_not_drawn():
    """Games recorded before the engine dropped such a strike still hold it."""
    s = load_scenario("eastern_solomons")
    s.strikes = [strike(s, phase="inbound", return_at=s.time + timedelta(hours=1), aircraft={"SBD": 0, "TBF": 0})]
    assert moment(s, lambda m: m.aim).sides[Side.ALLIED].flights == []


def names(s: GameState, side: Side) -> dict[str, str]:
    return {g.id: g.name for g in moment(s, lambda m: m.aim).sides[side].groups}


def test_a_group_does_not_keep_the_name_of_a_ship_that_sank():
    s = load_scenario("eastern_solomons")
    sink = lambda tf, *ships: [setattr(x, "damage", x.ratings.capacity) for x in s.tf(tf).ships if x.name in ships]
    assert names(s, Side.ALLIED)["TF16"] == "TF 16 (Enterprise)"
    sink("TF16", "Enterprise")
    sink("RYU", "Tone")
    sink("KB", "Shokaku")
    assert names(s, Side.ALLIED) == {"TF11": "TF 11 (Saratoga)", "TF16": "TF 16"}
    assert names(s, Side.JAPAN)["RYU"] == "Detached group (Ryujo)"
    assert names(s, Side.JAPAN)["KB"] == "Kido Butai (Shokaku, Zuikaku)"
    sink("RYU", *(x.name for x in s.tf("RYU").ships))
    assert names(s, Side.JAPAN)["RYU"] == "Detached group (Ryujo)"  # nobody is left: the wreck keeps the name


def test_reports_do_not_use_the_name_of_a_ship_that_sank():
    s = load_scenario("eastern_solomons")

    def said(kind, minutes, **facts):
        s.log.append(Event(time=s.time + timedelta(minutes=minutes), kind=kind, visible_to=["allied"], text="", facts=facts))

    tf16, ryu = "TF 16 (Enterprise)", "Detached group (Ryujo)"
    said("surface_action", 10, group=tf16, seen="5 warships")
    said("attack", 20, role="defender", group=tf16, planes="36", hit="", sunk="Enterprise")
    said("ship_sunk", 20, ship="Enterprise")
    said("surface_action", 30, group=tf16, seen="5 warships")
    said("ship_sunk", 40, ship="Ryujo")
    said("strike_missed", 50, by=ryu)
    assert [r.text for r in info(s, s).reports] == [
        "The Enterprise group fights 5 warships.",
        "36 planes attack the Enterprise group. Sunk: Enterprise.",
        "Enterprise sinks.",
        "TF 16 fights 5 warships.",
        "Ryujo sinks.",
        "The strike from the detached group finds nothing.",
    ]


def test_a_strike_from_before_the_recording_or_from_a_sunk_carrier(api, db):
    seat = new_game(api, mode="solo", solo_side="allied")["allied"]
    s = step(load_scenario("eastern_solomons"), minutes=300, resolver=AutoResolver()).state
    tf = s.tf("TF16")
    for ship in tf.ships:
        ship.damage = ship.ratings.capacity
    s.strikes = [strike(s, launched_at=s.time - timedelta(minutes=40), arrive_at=s.time + timedelta(minutes=20)),
                 strike(s, id="A-K2", source_id="GONE")]
    s.end = s.time + timedelta(minutes=10)
    put_state(db, seat, s)
    submit(api, seat)
    info = api.get(f"/api/seats/{seat}/replay").json()
    assert info["from_start"] is False and info["start"] == s.time.isoformat()
    first = all_moments(api, seat)[0][0]
    assert first["tick"] == 30
    a, b = first["sides"]["allied"]["flights"]
    assert abs(distance_nm(type(tf.pos)(**a["pos"]), tf.pos) - 100) < 1
    assert b["pos"] == s.strikes[1].aim.model_dump()


def test_moments_come_in_parts(played):
    api, db, seats = played
    parts = all_moments(api, seats["allied"])
    assert len(parts) > 5 and all(len(p) <= 60 for p in parts)
    assert [m["tick"] for p in parts for m in p] == [s.tick for s in rows(db)]


def test_the_info_has_what_does_not_move(played):
    api, db, seats = played
    info = api.get(f"/api/seats/{seats['allied']}/replay").json()
    s = rows(db)
    assert info["from_start"] is True
    assert (info["start"], info["end"]) == (s[0].time.isoformat(), s[-1].time.isoformat())
    assert {b["name"] for b in info["bases"]} == {b.name for b in s[0].airbases}
    assert info["area"] == s[0].area.model_dump()
    assert info["reports"] and [r["time"] for r in info["reports"]] == sorted(r["time"] for r in info["reports"])
    assert not {r["kind"] for r in info["reports"]} & {"dawn", "dusk", "repaired", "search_returned", "deck_warning"}
    assert not any("Contact" in r["text"] or "°" in r["text"] for r in info["reports"])


def test_a_game_with_no_recording_says_so(api, db):
    seat = new_game(api, mode="solo", solo_side="allied")["allied"]
    s = load_scenario("eastern_solomons")
    s.time = s.end
    put_state(db, seat, s)
    r = api.get(f"/api/seats/{seat}/replay")
    assert (r.status_code, r.json()["detail"]) == (404, "This game ended before the game recorded its turns. It has no replay.")


TF11, KB = "TF 11 (Saratoga)", "Kido Butai (Shokaku, Zuikaku)"


@pytest.mark.parametrize(("kind", "text", "facts", "words"), [
    ("sighting", "Search A-S1 (Henderson Field) reports ...", {"by": "Henderson Field", "seen": "1 carrier, 4 warships"},
     "Search from Henderson Field sights 1 carrier, 4 warships."),
    ("sighting", "Search A-S1 (TF 11 (Saratoga)) reports ...", {"by": TF11, "seen": "3 warships"},
     "Search from the Saratoga group sights 3 warships."),
    ("sighting", "Ndeni reports ...", {"by": "Ndeni", "seen": "10 warships"}, "Ndeni sights 10 warships."),
    ("snooper", "", {"group": TF11}, "An enemy scout finds the Saratoga group."),
    ("strike_launched", "", {"by": TF11, "planes": "36"}, "36 planes leave the Saratoga group."),
    ("strike_launched", "", {"by": "Ndeni", "planes": "1"}, "1 plane leaves Ndeni."),
    ("strike_missed", "", {"by": KB}, "The strike from Kido Butai finds nothing."),
    ("attack", "", {"role": "defender", "group": TF11, "planes": "36", "hit": "Saratoga", "sunk": "Dale"},
     "36 planes attack the Saratoga group. Hit: Saratoga. Sunk: Dale."),
    ("attack", "", {"role": "defender", "group": TF11, "planes": "36", "hit": "", "sunk": ""},
     "36 planes attack the Saratoga group. No hits."),
    ("attack", "", {"role": "attacker", "by": KB, "hits": "2", "sinking": "yes", "lost": "5"},
     "The strike from Kido Butai hits 2 ships. One sinks. 5 planes lost."),
    ("attack", "", {"role": "attacker", "by": KB, "hits": "0", "sinking": "no", "lost": "0"},
     "The strike from Kido Butai attacks. No hits."),
    ("attack", "", {"role": "fire", "ship": "Enterprise"}, "Planes burn aboard Enterprise."),
    ("ship_sunk", "", {"ship": "Ryujo"}, "Ryujo sinks."),
    ("surface_contact", "", {"group": KB, "seen": "5 warships"}, "Kido Butai meets 5 warships."),
    ("surface_action", "", {"group": TF11, "seen": "5 warships"}, "The Saratoga group fights 5 warships."),
    ("unload_started", "", {"group": TF11}, "The Saratoga group starts to unload."),
    ("unload_stopped", "", {"group": TF11}, "The Saratoga group stops unloading."),
    ("unload_done", "", {"group": TF11}, "The Saratoga group has unloaded."),
    ("ship_sunk", "Ryujo has sunk.", {}, "Ryujo has sunk."),
    *[(k, "text", {}, None) for k in ("dawn", "repaired", "search_returned", "deck_warning", "engagement_pending")],
])
def test_sentence(kind, text, facts, words):
    e = Event(time="1942-08-24T10:00:00", kind=kind, visible_to=["allied"], text=text, facts=facts)
    assert sentence(e) == words


def test_a_shot_from_before_the_search_and_key_buttons_shows_the_searches(api, db):
    seat = new_game(api, mode="solo", solo_side="allied")["allied"]
    s = load_scenario("eastern_solomons")
    s.time = s.end
    put_state(db, seat, s)
    old = {k: v for k, v in SHOT.items() if k not in ("searches", "legend")}
    assert api.put(f"/api/seats/{seat}/shots", json={"version": 0, "shots": [old]}).status_code == 200
    shot = api.get(f"/api/seats/{seat}/shots").json()["shots"][0]
    assert (shot["searches"], shot["legend"]) == (True, False)


def test_shots_are_kept_and_shared(api, db):
    seats = new_game(api, mode="two_player")
    s = load_scenario("eastern_solomons")
    s.time = s.end
    put_state(db, seats["allied"], s)
    a, j = (f"/api/seats/{seats[r]}/shots" for r in ("allied", "japan"))
    assert api.get(a).json() == {"version": 0, "shots": []}
    kept = {"version": 1, "shots": [SHOT, {**SHOT, "name": "Second"}]}
    assert api.put(a, json={**kept, "version": 0}).json() == kept
    assert api.get(j).json() == kept
    for bad in ([SHOT] * 201, [{**SHOT, "name": "x" * 81}], [{**SHOT, "name": ""}], [{**SHOT, "layout": "side"}]):
        assert api.put(a, json={"version": 1, "shots": bad}).status_code == 422
    old = api.put(j, json={"version": 0, "shots": []})  # from a page that has not seen the newest list
    assert (old.status_code, old.json()["detail"]) == (409, "The shots changed on another page.")
    assert api.get(a).json() == kept
