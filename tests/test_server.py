import json
import sqlite3

import pytest
from fastapi.testclient import TestClient
from test_engine import staged
from test_ships import as_old_save
from test_surface import place

from flattop.engine import advance
from flattop.geo import distance_nm
from flattop.model import EngagementResult, GameState, SurfaceResult
from flattop.orders import Orders, SearchOrder, StrikeOrder
from flattop.resolve import AutoResolver
from flattop.scenario import load_scenario
from flattop.server import create_app

SEARCH = Orders(searches=[SearchOrder(source_id="TF16", ship="Enterprise", aircraft="SBD", count=8, bearing_from=320, bearing_to=40)])


@pytest.fixture
def db(tmp_path) -> str:
    return str(tmp_path / "t.db")


@pytest.fixture
def api(db) -> TestClient:
    return TestClient(create_app(db))


def new_game(api: TestClient, **cfg) -> dict[str, str]:
    r = api.post("/api/games", json=cfg)
    assert r.status_code == 201, r.text
    return r.json()["seats"]


def put_state(db: str, seat: str, state: GameState) -> None:
    """Test-only: stage a position by overwriting the stored state."""
    with sqlite3.connect(db) as c:
        c.execute("UPDATE games SET state_json = ? WHERE id = (SELECT game_id FROM seats WHERE token = ?)",
                  (state.model_dump_json(), seat))


def submit(api: TestClient, seat: str, orders: Orders | None = None, advance: str = "phase", ok: int = 200) -> dict:
    r = api.post(f"/api/seats/{seat}/orders", json={"orders": (orders or Orders()).model_dump(mode="json"), "advance": advance})
    assert r.status_code == ok, r.text
    return r.json()


def kb_contact_id(body: dict, truth: GameState) -> str:
    """Pick the allied contact nearest Kido Butai's true position."""
    kb = truth.tf("KB").pos

    def miss(c: dict) -> float:
        return distance_nm(kb, type(kb)(**c["estimated_pos"]))

    return min(body["view"]["contacts"], key=miss)["id"]


def pending_air_battle(api: TestClient, db: str) -> tuple[str, GameState]:
    """An umpire game stopped at a tabletop strike on Kido Butai. Returns the umpire's token and the true state."""
    seats = new_game(api, mode="umpire", resolver="tabletop", phase_minutes=150)
    s = staged(load_scenario("eastern_solomons"))
    put_state(db, seats["umpire"], s)
    submit(api, seats["japan"])
    cid = kb_contact_id(submit(api, seats["allied"], SEARCH), s)
    submit(api, seats["allied"], Orders(strikes=[StrikeOrder(source_id="TF16", contact_id=cid, parts={"Enterprise": {"SBD": 20, "TBF": 10}})]), advance="run")
    body = submit(api, seats["japan"], advance="run")
    assert body["status"]["awaiting_umpire"]
    return seats["umpire"], GameState.model_validate(api.get(f"/api/seats/{seats['umpire']}").json()["state"])


def test_create_rules(api):
    assert api.get("/api/scenarios").json() == ["eastern_solomons"]
    assert set(new_game(api, mode="umpire", resolver="tabletop")) == {"allied", "japan", "umpire"}
    assert set(new_game(api, mode="solo", solo_side="japan")) == {"japan"}
    assert api.post("/api/games", json={"mode": "two_player", "resolver": "tabletop"}).status_code == 422
    assert api.post("/api/games", json={"scenario": "nope"}).status_code == 404
    assert api.get("/api/seats/not-a-token").status_code == 404


def test_players_get_views_umpire_gets_truth(api):
    seats = new_game(api, mode="umpire")
    us = api.get(f"/api/seats/{seats['allied']}").json()
    assert us["state"] is None and {t["id"] for t in us["view"]["task_forces"]} == {"TF11", "TF16"}
    ump = api.get(f"/api/seats/{seats['umpire']}").json()
    assert ump["view"] is None and len(ump["state"]["task_forces"]) == 5
    assert api.get(f"/api/seats/{seats['allied']}/actions").status_code == 403


def test_two_player_phase_flow(api):
    seats = new_game(api, mode="two_player", phase_minutes=60)
    t0 = api.get(f"/api/seats/{seats['allied']}").json()["view"]["time"]
    bad = Orders(strikes=[StrikeOrder(source_id="TF16", contact_id="A-C1", parts={"Enterprise": {"SBD": 1}})])
    submit(api, seats["allied"], bad, ok=422)
    body = submit(api, seats["allied"], advance="run")
    assert body["status"]["submitted"] == ["allied"] and body["view"]["time"] == t0  # waits for Japan
    body = submit(api, seats["japan"], advance="phase")  # the cautious request wins: one phase, not a run
    assert body["status"]["phase"] == 2 and body["status"]["submitted"] == []
    assert body["view"]["time"].endswith("05:00:00")


def test_umpire_tabletop_flow(api, db):
    seats = new_game(api, mode="umpire", resolver="tabletop", phase_minutes=150)
    s = staged(load_scenario("eastern_solomons"))
    put_state(db, seats["umpire"], s)
    submit(api, seats["japan"])
    body = submit(api, seats["allied"], SEARCH)
    cid = kb_contact_id(body, s)
    strike = Orders(strikes=[StrikeOrder(source_id="TF16", contact_id=cid, parts={"Enterprise": {"SBD": 20, "TBF": 10, "F4F": 6}})])
    submit(api, seats["allied"], strike, advance="run")
    body = submit(api, seats["japan"], advance="run")
    assert body["status"]["awaiting_umpire"]
    submit(api, seats["allied"], ok=409)
    assert api.get(f"/api/seats/{seats['allied']}/engagements").status_code == 403

    sheets = api.get(f"/api/seats/{seats['umpire']}/engagements").json()
    assert len(sheets) == 1 and "Shokaku" in sheets[0]["sheet_md"]
    eid = sheets[0]["engagement"]["id"]
    bad = EngagementResult(ship_damage={"Enterprise": 1}).model_dump()
    assert api.post(f"/api/seats/{seats['umpire']}/engagements/{eid}", json=bad).status_code == 422
    good = EngagementResult(ship_damage={"Shokaku": 3}, attacker_losses={"SBD": 4}).model_dump()
    assert api.post(f"/api/seats/{seats['allied']}/engagements/{eid}", json=good).status_code == 403
    body = api.post(f"/api/seats/{seats['umpire']}/engagements/{eid}", json=good).json()
    assert not body["status"]["awaiting_umpire"]
    shokaku = next(sh for t in body["state"]["task_forces"] for sh in t["ships"] if sh["name"] == "Shokaku")
    assert shokaku["damage"] == 3

    kinds = [a["kind"] for a in api.get(f"/api/seats/{seats['umpire']}/actions").json()]
    assert kinds[0] == "create" and "resolve" in kinds and kinds.count("advance") == 2
    body = api.post(f"/api/seats/{seats['umpire']}/advance", json={"advance": "phase"}).json()
    assert body["status"]["phase"] == 4


def test_umpire_tabletop_surface_action(api, db):
    seats = new_game(api, mode="umpire", resolver="auto", surface_resolver="tabletop", phase_minutes=60)
    s = advance(load_scenario("eastern_solomons"), resolver=AutoResolver(), stop_on=frozenset({"dusk"})).state
    s = s.model_copy(deep=True)
    s.weather = []
    for tf in s.task_forces:
        tf.waypoint, tf.speed_kn = None, 0
    put_state(db, seats["umpire"], place(s, 3))
    submit(api, seats["japan"])
    body = submit(api, seats["allied"])
    assert body["status"]["awaiting_umpire"] and body["status"]["surface_resolver"] == "tabletop"
    sheets = api.get(f"/api/seats/{seats['umpire']}/engagements").json()
    assert len(sheets) == 1 and sheets[0]["engagement"]["kind"] == "surface" and "Jintsu" in sheets[0]["sheet_md"]
    assert {k: d["torpedo_factor"] for k, d in sheets[0]["doctrine"].items()} == {"allied": 0.5, "japan": 1.0}
    assert sheets[0]["points_per_hit"] == {"gunfire": 1, "torpedo": 2}
    aid = sheets[0]["engagement"]["id"]
    url = f"/api/seats/{{}}/surface-actions/{aid}"
    good = SurfaceResult(ship_damage={"japan": {"Jintsu": 1}}).model_dump(mode="json")
    assert api.post(url.format(seats["allied"]), json=good).status_code == 403
    bad = SurfaceResult(ship_damage={"allied": {"Jintsu": 1}}).model_dump(mode="json")
    assert api.post(url.format(seats["umpire"]), json=bad).status_code == 422
    assert api.post(f"/api/seats/{seats['umpire']}/engagements/{aid}", json={}).status_code == 422
    body = api.post(url.format(seats["umpire"]), json=good).json()
    assert not body["status"]["awaiting_umpire"]
    jintsu = next(sh for t in body["state"]["task_forces"] for sh in t["ships"] if sh["name"] == "Jintsu")
    assert jintsu["damage"] == 1


def test_two_player_rejects_tabletop_surface(api):
    r = api.post("/api/games", json={"mode": "two_player", "surface_resolver": "tabletop"})
    assert r.status_code == 422


def _strings(x) -> list[str]:
    if isinstance(x, dict):
        return [s for k, v in x.items() for s in [k, *_strings(v)]]
    if isinstance(x, list):
        return [s for v in x for s in _strings(v)]
    return [x] if isinstance(x, str) else []


def test_player_responses_never_leak_enemy_truth(api, db):
    """Every byte the allied seat receives over a full strike cycle, checked for Japanese truth (and vice versa)."""
    seats = new_game(api, mode="two_player", phase_minutes=150)
    s = staged(load_scenario("eastern_solomons"))
    put_state(db, seats["allied"], s)
    seen: dict[str, list[dict]] = {"allied": [], "japan": []}

    def both(us: Orders, adv: str) -> dict:
        seen["allied"].append(submit(api, seats["allied"], us, adv))
        seen["japan"].append(submit(api, seats["japan"], advance=adv))
        seen["allied"].append(api.get(f"/api/seats/{seats['allied']}").json())
        return seen["allied"][-1]

    body = both(SEARCH, "phase")
    cid = kb_contact_id(body, s)
    both(Orders(strikes=[StrikeOrder(source_id="TF16", contact_id=cid, parts={"Enterprise": {"SBD": 20, "TBF": 10, "F4F": 6}})]),
         "run")
    body = both(Orders(), "run")
    assert any(e["kind"] == "attack" for e in body["view"]["log"]), "strike should have attacked"
    assert any(e["kind"] == "strike_recovered" for e in body["view"]["log"])

    for side, enemy in (("allied", "japan"), ("japan", "allied")):
        tfs = [t for t in s.task_forces if t.side.value == enemy]
        ids = {t.id for t in tfs} | {b.id for b in s.airbases if b.side.value == enemy}
        names = {sh.name for t in tfs for sh in t.ships} | {t.name for t in tfs}
        strings = _strings(seen[side])
        assert not ids & set(strings), f"{side} saw enemy ids"
        leaked = {n for n in names for x in strings if n in x}
        assert not leaked, f"{side} saw enemy names {leaked}"
        assert "target_id" not in json.dumps(seen[side])
        secret = {v for t in tfs for sh in t.ships for v in (sh.cls, sh.hull_no) if v}
        assert secret and not secret & set(strings), f"{side} saw enemy ship classes or hull numbers"


def test_simultaneous_final_submissions_resolve_once(db):
    from concurrent.futures import ThreadPoolExecutor

    from flattop.store import GameConfig, Mode, Store

    store = Store(db)
    games = [store.create(GameConfig(mode=Mode.UMPIRE))[1] for _ in range(8)]
    jobs = [(seats[r], r) for seats in games for r in ("allied", "japan")]
    with ThreadPoolExecutor(16) as pool:
        list(pool.map(lambda j: Store(db).submit(j[0], Orders(), "phase"), jobs))
    for seats in games:
        assert store.seat(seats["umpire"])[3].phase == 2
        assert [a["kind"] for a in store.actions(seats["umpire"])].count("advance") == 1


def test_serves_map_page(api):
    r = api.get("/")
    assert r.status_code == 200 and "maplibre-gl" in r.text
    js = api.get("/app.js")
    assert js.status_code == 200 and js.headers["cache-control"] == "no-cache", "browsers must not run a stale app.js"
    assert api.get("/", headers={"if-none-match": r.headers["etag"]}).status_code == 304


def test_ship_classes_endpoint(api):
    r = api.get("/api/ship-classes")
    assert r.status_code == 200
    body = r.json()
    assert {"yorktown", "CV", "DD"} <= set(body)
    assert all(set(c) == {"name", "type", "length_m", "outline"} for c in body.values())


def test_old_save_with_pending_battle_can_be_resolved(api, db):
    umpire, state = pending_air_battle(api, db)
    with sqlite3.connect(db) as c:
        c.execute("UPDATE games SET state_json = ?", (json.dumps(as_old_save(state)),))
    assert api.get(f"/api/seats/{umpire}").status_code == 200
    sheets = api.get(f"/api/seats/{umpire}/engagements")
    assert sheets.status_code == 200
    eid = sheets.json()[0]["engagement"]["id"]
    assert sheets.json()[0]["points_per_hit"] == {"bomb": 1, "torpedo": 2}
    assert api.post(f"/api/seats/{umpire}/engagements/{eid}", json={"ship_damage": {}}).status_code == 200


def test_tabletop_hits_reach_the_ship_and_stay_hidden_from_the_attacker(api, db):
    umpire, _ = pending_air_battle(api, db)
    battle = api.get(f"/api/seats/{umpire}/engagements").json()[0]["engagement"]
    url = f"/api/seats/{umpire}/engagements/{battle['id']}"
    hit = {"ship": "Shokaku", "cause": "torpedo", "points": 2}
    assert api.post(url, json={"hits": [hit], "ship_damage": {"Shokaku": 1}}).status_code == 422
    body = api.post(url, json={"hits": [hit]}).json()
    shokaku = next(sh for t in body["state"]["task_forces"] for sh in t["ships"] if sh["name"] == "Shokaku")
    assert [(h["cause"], h["points"], h["time"]) for h in shokaku["hits"]] == [("torpedo", 2, battle["time"])]
    with sqlite3.connect(db) as c:
        us = c.execute("SELECT token FROM seats WHERE role = 'allied'").fetchone()[0]
    view = api.get(f"/api/seats/{us}").json()["view"]
    assert not [sh for t in view["task_forces"] for sh in t["ships"] if sh["hits"]]


def test_report_waits_for_the_end(api, db):
    seats = new_game(api, mode="umpire", resolver="tabletop")
    s = load_scenario("eastern_solomons")

    def codes() -> set[int]:
        return {api.get(f"/api/seats/{t}/report").status_code for t in seats.values()}

    assert codes() == {409}
    s.time = s.end
    pending = s.model_copy(deep=True)
    pending.pending = pending_air_battle(api, db)[1].pending
    put_state(db, seats["umpire"], pending)
    assert codes() == {409}
    put_state(db, seats["umpire"], s)
    assert codes() == {200}
    r = api.get(f"/api/seats/{seats['allied']}/report").json()
    assert set(r["sides"]) == {"allied", "japan"} and r["sides"]["japan"]["carriers"] == 3
    assert api.get("/api/seats/nope/report").status_code == 404


def test_report_for_an_old_game(api, db):
    seats = new_game(api, mode="solo")
    s = load_scenario("eastern_solomons")
    s.time = s.end
    s.tf("TF16").carriers[0].deck.below["F4F"] -= 4
    with sqlite3.connect(db) as c:
        c.execute("UPDATE games SET state_json = ?", (json.dumps(as_old_save(s)),))
    r = api.get(f"/api/seats/{seats['allied']}/report")
    assert r.status_code == 200 and r.json()["sides"]["allied"]["aircraft_lost"] == {"F4F": 4}


def test_serves_forces_page(api):
    for path in ("/forces.html", "/forces.js", "/ships.js", "/common.js", "/forces.css"):
        r = api.get(path)
        assert r.status_code == 200 and r.headers["cache-control"] == "no-cache", path
    page = api.get("/").text
    assert 'id="forces-link"' in page and 0 < page.index("common.js") < page.index("app.js")
