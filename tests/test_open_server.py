"""Open play through the API: setup on each player's link, then one start."""

import json
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from test_server import new_game, submit

from flattop import openplay
from flattop.model import GameState, Side
from flattop.openplay import Choice, load_phase
from flattop.server import create_app
from flattop.store import GameConfig, Mode, OpenPlay, Store

MILNE = {"extras": ["g4m", "battleships"], "objective": "milne_bay"}
AUGUST = load_phase("august_1942")


@pytest.fixture
def db(tmp_path) -> str:
    return str(tmp_path / "t.db")


@pytest.fixture
def api(db) -> TestClient:
    return TestClient(create_app(db))


def open_game(api, mode="two_player", attacker="japan", **cfg):
    return new_game(api, mode=mode, open={"attacker": attacker}, **cfg)


def seat(api, token):
    r = api.get(f"/api/seats/{token}")
    assert r.status_code == 200, r.text
    return r.json()


def ready(api, token, choice=None, ok=200):
    r = api.post(f"/api/seats/{token}/setup", json=choice or {})
    assert r.status_code == ok, r.text
    return r.json()


def test_two_players_set_up_and_the_game_starts_once(api):
    seats = open_game(api)
    b = seat(api, seats["allied"])
    assert b["view"] is None and b["status"] is None and b["setup"]["ready"] == [] and b["setup"]["choice"] is None
    assert b["setup"]["must_ready"] == ["allied", "japan"] and b["setup"]["attacker"] == "japan"
    assert "Ready" in submit(api, seats["allied"], ok=409)["detail"]
    b = ready(api, seats["allied"], {"extras": ["pby"]})
    assert b["view"] is None and b["setup"]["ready"] == ["allied"] and b["setup"]["choice"] == {"extras": ["pby"], "objective": None}
    b = ready(api, seats["japan"], MILNE)
    assert b["setup"] is None and b["status"]["phase"] == 1 and b["view"]["keep_score"]
    assert [t["objective"] is not None for t in b["view"]["task_forces"] if t["id"] == "LANDJ"] == [True]
    a = seat(api, seats["allied"])
    assert a["setup"] is None and a["view"]["time"] == "1942-08-23T04:00:00" and a["view"]["attacker"] == "japan"
    assert next(x for x in a["view"]["airbases"] if x["id"] == "NDE")["air"] == {"PBY": 15}
    submit(api, seats["allied"])
    assert submit(api, seats["japan"])["status"]["phase"] == 2


def test_a_player_never_reads_the_other_choice(api):
    seats = open_game(api)
    before = seat(api, seats["allied"])["setup"]
    ready(api, seats["japan"], MILNE)
    b = seat(api, seats["allied"])["setup"]
    assert b == {**before, "ready": ["japan"]}
    assert not re.search("battleship|g4m|seed", json.dumps(b), re.IGNORECASE)


def test_ready_is_final(api):
    seats = open_game(api)
    ready(api, seats["allied"], {"extras": ["pby"]})
    assert "final" in ready(api, seats["allied"], {"extras": ["b17"]}, ok=409)["detail"]
    assert seat(api, seats["allied"])["setup"]["choice"]["extras"] == ["pby"]
    ready(api, seats["japan"], MILNE)
    ready(api, seats["japan"], {"objective": "guadalcanal"}, ok=409)
    ready(api, seats["allied"], ok=409)
    assert seat(api, seats["allied"])["status"]["phase"] == 1


def test_two_ready_at_once_build_one_game(db):
    store = Store(db)
    games = [store.create(GameConfig(mode=Mode.UMPIRE, open=OpenPlay(attacker=Side.JAPAN)))[1] for _ in range(8)]
    jobs = [(s["allied"], Choice()) for s in games] + [(s["japan"], Choice(objective="milne_bay")) for s in games]
    with ThreadPoolExecutor(16) as pool:
        list(pool.map(lambda j: Store(db).ready(*j), jobs))
    for s in games:
        assert store.seat(s["umpire"])[3].phase == 1 and store.setup(s["umpire"]) is None
        assert [a["kind"] for a in store.actions(s["umpire"])].count("build") == 1


@pytest.mark.parametrize(("role", "choice", "why"), [
    ("allied", {"extras": ["wasp", "pby"]}, "points"), ("allied", {"extras": ["g4m"]}, "g4m"),
    ("allied", {"objective": "buna"}, "attacker"), ("japan", {}, "objective"), ("japan", {"objective": "buna"}, "buna")])
def test_bad_choices_are_refused(api, role, choice, why):
    seats = open_game(api)
    assert why in ready(api, seats[role], choice, ok=422)["detail"]
    ready(api, seats[role], {"extra": ["pby"]}, ok=422)
    assert seat(api, seats[role])["setup"]["ready"] == []


def test_the_umpire_sees_choices_and_cannot_choose(api):
    seats = open_game(api, mode="umpire")
    b = seat(api, seats["umpire"])["setup"]
    assert b["choices"] == {} and b["offer"] is None
    ready(api, seats["umpire"], ok=403)
    assert api.post(f"/api/seats/{seats['umpire']}/advance", json={}).status_code == 409
    ready(api, seats["japan"], MILNE)
    assert seat(api, seats["umpire"])["setup"]["choices"] == {"japan": MILNE}
    ready(api, seats["allied"])
    b = seat(api, seats["umpire"])
    assert b["setup"] is None and b["state"]["open"]["objective"] == "Milne Bay"
    log = api.get(f"/api/seats/{seats['umpire']}/actions").json()
    assert [(a["role"], a["kind"]) for a in log] == [("umpire", "create"), ("japan", "ready"), ("allied", "ready"), ("umpire", "build")]
    assert "seed" in log[-1]["payload_json"]


def test_players_see_no_choices_field(api):
    seats = open_game(api, mode="umpire")
    ready(api, seats["japan"], MILNE)
    assert seat(api, seats["allied"])["setup"]["choices"] is None and seat(api, seats["japan"])["setup"]["choices"] is None


@pytest.mark.parametrize(("side", "attacker", "choice"), [
    ("japan", "japan", MILNE), ("allied", "japan", {"extras": ["wasp"]}), ("japan", "allied", {}), ("allied", "allied", {"objective": "buna"})])
def test_solo_starts_at_once(api, side, attacker, choice):
    s = new_game(api, solo_side=side, open={"attacker": attacker, "choice": choice}, keep_score=False, head_start={"japan": 500})[side]
    b = seat(api, s)
    assert b["setup"] is None and b["status"]["phase"] == 1 and b["view"]["keep_score"]
    assert b["view"]["head_start"] == {k: v for k, v in AUGUST.head_start[Side(attacker)].items()}
    assert ("TF18" in {t["id"] for t in b["view"]["task_forces"]}) == ("wasp" in choice.get("extras", []))


def test_create_refuses_a_wrong_open_game(api):
    for cfg, status, why in (
        ({"open": {"attacker": "japan"}}, 422, "choice"),
        ({"open": {"attacker": "allied", "choice": {}}}, 422, "objective"),
        ({"mode": "two_player", "open": {"attacker": "japan", "choice": MILNE}}, 422, "link"),
        ({"open": {"attacker": "japan", "phase": "june_1950", "choice": {}}}, 404, "june_1950"),
    ):
        r = api.post("/api/games", json=cfg)
        assert r.status_code == status and why in r.json()["detail"], r.text


def test_solo_response_tells_nothing_of_the_bot(api):
    for _ in range(30):
        s = new_game(api, open={"attacker": "japan", "choice": {}})["allied"]
        b = seat(api, s)
        v = b["view"]
        assert {t["side"] for t in v["task_forces"] + v["airbases"]} == {"allied"}
        assert len(v["targets"]) == 3 and v["log"] == [] and v["contacts"] == []
        assert all(t["objective"] is None for t in v["task_forces"])
        assert not re.search(r'"(open|seed|extras|points|choice)":|Jintsu|landing force|Hiei|Atago|Chokai', json.dumps(b))


def test_a_waiting_game_survives_a_restart(api, db):
    seats = open_game(api)
    ready(api, seats["allied"], {"extras": ["pby"]})
    again = TestClient(create_app(db))
    assert seat(again, seats["japan"])["setup"]["ready"] == ["allied"]
    assert ready(again, seats["japan"], MILNE)["status"]["phase"] == 1


def test_a_choice_with_a_removed_extra_still_builds(db, monkeypatch):
    store = Store(db)
    seats = store.create(GameConfig(mode=Mode.TWO_PLAYER, open=OpenPlay(attacker=Side.JAPAN)))[1]
    store.ready(seats["allied"], Choice(extras=["wasp"]))
    new = AUGUST.model_copy(deep=True)
    new.extras[Side.ALLIED] = [e for e in new.extras[Side.ALLIED] if e.key != "wasp"]
    monkeypatch.setattr(openplay, "load_phase", lambda key: new)
    monkeypatch.setattr("flattop.store.load_phase", lambda key: new)
    assert store.setup(seats["allied"]).choice.extras == ["wasp"]
    store.ready(seats["japan"], Choice(objective="milne_bay"))
    s: GameState = store.seat(seats["allied"])[2]
    assert s.tf("TF18") is None and s.tf("TF11") is not None


def test_an_attacker_whose_target_was_removed_chooses_again(db, monkeypatch):
    store = Store(db)
    seats = store.create(GameConfig(mode=Mode.TWO_PLAYER, open=OpenPlay(attacker=Side.JAPAN)))[1]
    store.ready(seats["japan"], Choice(objective="milne_bay"))
    new = AUGUST.model_copy(deep=True)
    new.targets[Side.JAPAN] = [t for t in new.targets[Side.JAPAN] if t.key != "milne_bay"]
    monkeypatch.setattr("flattop.store.load_phase", lambda key: new)
    store.ready(seats["allied"], Choice())
    waiting = store.setup(seats["japan"])
    assert waiting.choice is None and waiting.ready == ["allied"]
    store.ready(seats["japan"], Choice(objective="guadalcanal"))
    assert store.seat(seats["japan"])[2].open.objective == "Guadalcanal"


def test_the_seat_links_of_a_waiting_game_give_409_elsewhere(api):
    seats = open_game(api, mode="umpire")
    for path in ("report", "engagements", "actions"):
        assert api.get(f"/api/seats/{seats['umpire']}/{path}").status_code == 409, path
    assert api.post(f"/api/seats/{seats['japan']}/preview", json={}).status_code == 409


def test_setup_of_a_game_without_open_play_is_refused(api):
    s = new_game(api)["allied"]
    ready(api, s, ok=409)
    assert api.post("/api/seats/none/setup", json={}).status_code == 404
    assert seat(api, s)["setup"] is None


def test_the_offer_for_the_solo_form(api):
    assert api.get("/api/open-play").json() == {"august_1942": {"name": "August 1942", "attackers": ["allied", "japan"]},
        "may_1942": {"name": "May 1942 (Coral Sea)", "attackers": ["japan"]},
        "october_1942": {"name": "October 1942 (Santa Cruz)", "attackers": ["allied", "japan"]}}
    o = api.get("/api/open-play/august_1942/japan/allied").json()
    assert o["points"] == AUGUST.points[Side.JAPAN][Side.ALLIED] and "wasp" in {e["key"] for e in o["extras"]}
    assert "japan" not in {k for k in o if k != "attacker"}
    assert api.get("/api/open-play/june_1950/japan/allied").status_code == 404
    assert api.get("/api/open-play/august_1942/france/allied").status_code == 422


@pytest.mark.parametrize("mode", ["solo", "two_player", "umpire"])
def test_a_side_that_cannot_attack_is_refused(api, db, monkeypatch, mode):
    one = AUGUST.model_copy(update={k: {Side.JAPAN: getattr(AUGUST, k)[Side.JAPAN]} for k in ("targets", "landing", "points", "head_start")})
    for module in ("store", "server"):
        monkeypatch.setattr(f"flattop.{module}.load_phase", lambda key: one)
    r = api.get("/api/open-play/august_1942/allied/japan")
    assert r.status_code == 404 and r.json()["detail"] == "allied cannot attack in August 1942."
    choice = {"choice": {"objective": "buna"}} if mode == "solo" else {}
    r = api.post("/api/games", json={"mode": mode, "open": {"attacker": "allied", **choice}})
    assert r.status_code == 422 and r.json()["detail"] == "allied cannot attack in August 1942."
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT count(*) FROM games").fetchone() == (0,)
    assert api.get("/api/open-play/august_1942/japan/allied").status_code == 200


def test_open_play_can_be_played_to_the_end(api):
    s = new_game(api, open={"attacker": "allied", "choice": {"extras": ["wasp"], "objective": "buna"}})["allied"]
    b = seat(api, s)
    for _ in range(400):
        if b["status"]["finished"]:
            break
        b = submit(api, s, advance="run")
    r = api.get(f"/api/seats/{s}/report").json()
    assert r["open"]["objective"] == "Buna" and len(r["open"]["extras"]["japan"]) >= 1 and r["score"]["sides"]
