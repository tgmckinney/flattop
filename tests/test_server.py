import json
import sqlite3
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from test_deck import report, strike_on
from test_engine import staged
from test_ships import as_old_save
from test_surface import place

from flattop.deck import start_strike
from flattop.engine import advance
from flattop.geo import distance_nm
from flattop.model import EngagementResult, GameState, SurfaceResult
from flattop.orders import MoveOrder, Orders, SearchOrder, StrikeOrder
from flattop.places import near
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


def test_places_endpoint(api):
    ps = api.get("/api/places").json()
    rabaul = next(p for p in ps if p["name"] == "Rabaul")
    assert rabaul["rank"] == 1 and "airfield" in rabaul["kinds"] and rabaul["modern"] is None
    assert not {"side", "source"} & set(rabaul)  # nothing about any game


def test_umpire_gets_places_for_contacts(api, db):
    seats = new_game(api, mode="umpire")
    state = GameState.model_validate(api.get(f"/api/seats/{seats['umpire']}").json()["state"])
    state.tf("KB").pos = state.airbases[0].pos
    report(state, "KB")
    put_state(db, seats["umpire"], state)
    ump = api.get(f"/api/seats/{seats['umpire']}").json()
    assert ump["near"] == {c.id: near(c.reported_pos) for c in state.contacts} != {}
    assert api.get(f"/api/seats/{seats['allied']}").json()["near"] is None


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


def test_solo_player_does_not_see_armed_planes_on_enemy_carriers(api, db):
    seat = new_game(api, mode="solo", solo_side="allied", resolver="tabletop")["allied"]
    s = staged(load_scenario("eastern_solomons"))
    kb = s.tf("KB")
    shokaku = kb.carriers[0]
    start_strike(s, shokaku, "J-K1", {"B5N": 18}, when="below")
    start_strike(s, kb.carriers[1], "J-K2", {"D3A": 18}, when="below").up = {"D3A": 18}
    s = strike_on(s, "KB", {"TBF": 10})
    put_state(db, seat, s)
    r = api.get(f"/api/seats/{seat}/engagements")
    sheet = r.json()[0]
    assert sheet["caught"] == [
        {"ship": "Shokaku", "on_deck": 0, "bomb_factor": 1.0, "armed_below": None, "torpedo_factor": None},
        {"ship": "Zuikaku", "on_deck": 18, "bomb_factor": 1.5, "armed_below": None, "torpedo_factor": None}]
    assert "J-K1" not in r.text and "B5N" not in r.text and all(sh["deck"] is None for sh in sheet["engagement"]["ships"])
    assert "Armed below" not in sheet["sheet_md"]
    url = f"/api/seats/{seat}/engagements/{sheet['engagement']['id']}"
    body = api.post(url, json={"hits": [{"ship": "Shokaku", "cause": "torpedo", "points": 4}]})
    assert body.status_code == 200, body.text
    assert "armed aircraft burned below. 2 more points" in body.text, "you rolled the hits, so you learn what they did"


def test_solo_player_does_not_see_what_enemy_transports_landed(api, db):
    seat = new_game(api, mode="solo", solo_side="allied", resolver="tabletop", surface_resolver="tabletop", keep_score=True)["allied"]
    s = place(staged(load_scenario("eastern_solomons")), 3)
    s.keep_score = True
    for x in s.tf("TAN").ships:
        x.loads = 5 if x.type == "AP" else 0
    put_state(db, seat, s)
    submit(api, seat)
    sheets = api.get(f"/api/seats/{seat}/engagements").json()
    enemy = sheets[0]["engagement"]["ships"]["japan"]
    assert any(x["type"] == "AP" for x in enemy) and all(x["loads"] == 0 for x in enemy)
    body = api.get(f"/api/seats/{seat}").json()
    assert body["score"] is None and body["view"]["keep_score"] and '"loads": 5' not in json.dumps(body)


def test_the_head_start_is_the_scenarios_unless_the_game_sets_it(api):
    assert api.get("/api/scenarios/eastern_solomons").json()["head_start"] == {"allied": 60}
    assert api.get("/api/scenarios/nowhere").status_code == 404

    def start(**cfg):
        seat = new_game(api, mode="solo", solo_side="japan", keep_score=True, **cfg)["japan"]
        return api.get(f"/api/seats/{seat}").json()["view"]["head_start"]

    assert start() == {"allied": 60}
    assert start(head_start={"allied": 0, "japan": 25}) == {"allied": 0, "japan": 25}
    for bad in (-1, 1001, 2.5):
        assert api.post("/api/games", json={"head_start": {"allied": bad}}).status_code == 422


def test_only_the_umpire_gets_the_running_score(api, db):
    seats = new_game(api, mode="umpire", keep_score=True)
    assert api.get(f"/api/seats/{seats['umpire']}").json()["score"]["sides"]["japan"]["total"] == 0
    assert api.get(f"/api/seats/{seats['umpire']}").json()["score"]["sides"]["allied"]["total"] == 60
    assert api.get(f"/api/seats/{seats['japan']}").json()["score"] is None
    assert api.get(f"/api/seats/{new_game(api, mode='umpire')['umpire']}").json()["score"] is None


def test_umpire_sees_all_planes_caught(api, db):
    umpire = new_game(api, mode="umpire", resolver="tabletop")["umpire"]
    s = staged(load_scenario("eastern_solomons"))
    start_strike(s, s.tf("KB").carriers[0], "J-K1", {"B5N": 18}, when="below")
    put_state(db, umpire, strike_on(s, "KB", {"TBF": 10}))
    first = api.get(f"/api/seats/{umpire}/engagements").json()[0]["caught"][0]
    assert first["armed_below"] == 18 and first["torpedo_factor"] == 1.5


def test_player_cannot_enter_fire(api, db):
    umpire, _ = pending_air_battle(api, db)
    eid = api.get(f"/api/seats/{umpire}/engagements").json()[0]["engagement"]["id"]
    r = api.post(f"/api/seats/{umpire}/engagements/{eid}", json={"hits": [{"ship": "Shokaku", "cause": "fire", "points": 1}]})
    assert r.status_code == 422


def deck_strike(cid: str, n: int = 12) -> Orders:
    return Orders(strikes=[StrikeOrder(source_id="TF16", contact_id=cid, parts={"Enterprise": {"SBD": n}})])


def test_preview_shows_the_draft_and_changes_nothing(api, db):
    seats = new_game(api)
    s = staged(load_scenario("eastern_solomons"))
    cid = report(s, "KB")
    put_state(db, seats["allied"], s)
    url = f"/api/seats/{seats['allied']}"
    before = api.get(url).json()
    r = api.post(f"{url}/preview", json=deck_strike(cid).model_dump(mode="json"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["forecast"]["Enterprise"]["away_at"] == (s.time + timedelta(minutes=50)).isoformat()
    assert body["decks"]["Enterprise"]["strike"]["aircraft"] == {"SBD": 12} and set(body["decks"]) == {"Enterprise", "Saratoga"}
    after = api.get(url).json()
    assert after == before and before["view"]["forecast"]["Enterprise"]["away_at"] is None


def test_preview_refuses_with_a_reason(api, db):
    seats = new_game(api, mode="umpire")
    s = staged(load_scenario("eastern_solomons"))
    cid = report(s, "KB")
    put_state(db, seats["umpire"], s)
    r = api.post(f"/api/seats/{seats['allied']}/preview", json=deck_strike(cid, 37).model_dump(mode="json"))
    assert r.status_code == 422 and r.json()["detail"] == "Enterprise: 37 aircraft requested, 36 fit on deck"
    assert api.post(f"/api/seats/{seats['umpire']}/preview", json={}).status_code == 403
    assert api.post("/api/seats/nope/preview", json={}).status_code == 404


def test_no_enemy_deck_in_any_player_response(api, db):
    seats = new_game(api, mode="two_player", phase_minutes=60)
    s = staged(load_scenario("eastern_solomons"))
    put_state(db, seats["allied"], s)
    names = {side: {c.name for tf in s.task_forces if tf.side == side for c in tf.carriers} for side in ("allied", "japan")}

    def walk(x, enemy: set[str]) -> None:
        if isinstance(x, dict):
            assert not (x.get("name") in enemy or x.get("ship") in enemy), x
            assert not enemy & set(x), "keyed by an enemy carrier"
            for v in x.values():
                walk(v, enemy)
        elif isinstance(x, list):
            for v in x:
                walk(v, enemy)

    report_us, report_jp = report(s, "KB"), report(s, "TF16", side="japan", id_="J-C9")
    put_state(db, seats["allied"], s)
    first = {"allied": deck_strike(report_us, 24),
             "japan": Orders(strikes=[StrikeOrder(source_id="KB", contact_id=report_jp, parts={"Shokaku": {"D3A": 18}})])}
    kinds = set()
    for i in range(6):
        for side, enemy in (("allied", "japan"), ("japan", "allied")):
            walk(submit(api, seats[side], first[side] if i == 0 else None), names[enemy])
            walk(api.post(f"/api/seats/{seats[side]}/preview", json={}).json(), names[enemy])
            body = api.get(f"/api/seats/{seats[side]}").json()
            walk(body, names[enemy])
            kinds |= {e["kind"] for e in body["view"]["log"]}
    assert {"strike_launched", "attack", "strike_recovered"} <= kinds, "the game went through a full strike"


@pytest.mark.parametrize("old", [
    {"strikes": [{"source_id": "TF16", "contact_id": "A-C1", "aircraft": {"SBD": 12}}]},
    {"cap": [{"unit_id": "TF16", "fighters": 8}]},
])
def test_orders_stored_before_the_flight_decks_do_not_stop_the_game(api, db, old):
    seats = new_game(api, mode="two_player", phase_minutes=60)
    submit(api, seats["allied"], Orders(moves=[MoveOrder(tf_id="TF16", waypoint=None, speed_kn=0)]))
    with sqlite3.connect(db) as c:
        stored = json.loads(c.execute("SELECT orders_json FROM submissions").fetchone()[0])
        c.execute("UPDATE submissions SET orders_json = ?", (json.dumps(stored | old),))
    body = submit(api, seats["japan"])
    assert body["status"]["phase"] == 2
    tf = next(t for t in api.get(f"/api/seats/{seats['allied']}").json()["view"]["task_forces"] if t["id"] == "TF16")
    assert tf["speed_kn"] == 0, "the orders that are still valid stay"


def test_the_preview_answers_for_the_strike_card(api, db):
    seats = new_game(api)
    s = staged(load_scenario("eastern_solomons"))
    cid = report(s, "KB")
    put_state(db, seats["allied"], s)
    url = f"/api/seats/{seats['allied']}"
    good = deck_strike(cid).model_dump(mode="json")["strikes"][0]
    bad = {**good, "parts": {"Enterprise": {"SBD": 37}}}
    before = api.get(url).json()
    r = api.post(f"{url}/preview", json={"card": {"order": good, "contact_id": cid}})
    assert r.status_code == 200 and r.json()["card"]["plan"]["error"] is None and r.json()["card"]["launchers"]
    assert not any(d["strike"] for d in r.json()["decks"].values()), "the strike on the card is not an order yet"
    r = api.post(f"{url}/preview", json={"strikes": [], "card": {"order": bad}})
    assert r.status_code == 200 and "fit on deck" in r.json()["card"]["plan"]["error"], "a bad card does not refuse the draft"
    assert api.post(f"{url}/preview", json={"strikes": [bad], "card": {"order": good}}).status_code == 422
    assert api.post(f"{url}/preview", json={}).json()["card"] is None
    assert api.get(url).json() == before
