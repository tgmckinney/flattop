"""Wind: where it comes from, and what it does to a force that launches a strike."""

from collections import Counter
from datetime import datetime, timedelta
from itertools import pairwise

import pytest

from flattop import wind
from flattop.forecast import _one_side
from flattop.model import GameState, Side, WindShift
from flattop.openplay import list_phases, load_phase
from flattop.scenario import load_scenario
from flattop.store import GameConfig, Mode, Store
from flattop.view import view
from flattop.weather import generate_weather

US, JP = Side.ALLIED, Side.JAPAN
START, END = datetime(1942, 8, 23, 4), datetime(1942, 8, 26, 23, 50)


@pytest.fixture
def s0() -> GameState:
    return load_scenario("eastern_solomons")


def off(a: float, b: float) -> float:
    return abs((a - b + 180) % 360 - 180)


# --- where it comes from -----------------------------------------------------------------------


def test_the_same_seed_gives_the_same_wind():
    assert wind.generate_wind(START, END, 135, 7) == wind.generate_wind(START, END, 135, 7)


def test_the_wind_starts_as_usual_and_shifts_by_45_every_six_hours_at_most():
    checks = shifts = 0
    for seed in range(200):
        w = wind.generate_wind(START, END, 0, seed)
        assert (w[0].at, w[0].from_deg) == (START, 0)
        assert {off(x.from_deg, 0) for x in w} <= {0, 45}
        assert all(0 <= x.from_deg < 360 for x in w)
        assert all(x.at.hour % 6 == 0 and x.at.minute == 0 for x in w[1:])
        assert all(off(a.from_deg, b.from_deg) == 45 and a.at < b.at for a, b in pairwise(w))
        checks += 15  # 06:00 on the 23rd to 18:00 on the 26th
        shifts += len(w) - 1
    assert 0.4 < shifts / checks < 0.6


def test_the_wind_shifts_to_both_sides():
    sides = Counter(w[1].from_deg for seed in range(200) if len(w := wind.generate_wind(START, END, 135, seed)) > 1)
    assert set(sides) == {90, 180} and min(sides.values()) > 60


def test_wind_now(s0):
    assert wind.wind_from(s0) is None
    noon = s0.time.replace(hour=12, minute=0)
    s0.wind = [WindShift(at=s0.time, from_deg=135), WindShift(at=noon, from_deg=90)]
    for t, want in ((s0.time, 135), (noon - timedelta(minutes=10), 135), (noon, 90), (noon + timedelta(days=2), 90)):
        s0.time = t
        assert wind.wind_from(s0) == want


@pytest.mark.parametrize("hour,minute,want", [(4, 0, 6), (6, 0, 12), (11, 50, 12), (18, 10, 24)])
def test_when_the_wind_can_shift_next(hour, minute, want):
    day = datetime(1942, 8, 23)
    assert wind.next_check(day.replace(hour=hour, minute=minute)) == day + timedelta(hours=want)


# --- what each side is told --------------------------------------------------------------------


def shifting(s: GameState) -> GameState:
    s.usual_wind = 135
    s.wind = [WindShift(at=s.time, from_deg=135), WindShift(at=s.time + timedelta(hours=1), from_deg=90)]
    return s


def test_players_see_only_the_wind_of_now(s0):
    v = view(shifting(s0), US).model_dump(mode="json")
    assert v["wind"] == {"from_deg": 135, "next_change": wind.next_check(s0.time).isoformat()}
    assert "usual_wind" not in v


def test_a_game_with_no_wind_says_so(s0):
    assert view(s0, US).wind is None


def test_the_forecast_keeps_the_wind_of_now(s0):
    s = _one_side(shifting(s0), US)
    s.time += timedelta(hours=2)
    assert wind.wind_from(s) == 135
    assert len(s0.wind) == 2


# --- new games ---------------------------------------------------------------------------------


@pytest.fixture
def store(tmp_path) -> Store:
    return Store(tmp_path / "games.db")


def game(store: Store, game_id: str) -> GameState:
    with store._tx() as c:
        return GameState.model_validate_json(c.execute("SELECT state_json FROM games WHERE id = ?", (game_id,)).fetchone()[0])


def test_each_new_game_has_its_own_wind_and_the_log_keeps_the_seed(store):
    seen = set()
    for _ in range(6):
        game_id, _seats = store.create(GameConfig(mode=Mode.SOLO))
        s = game(store, game_id)
        with store._tx() as c:
            log = c.execute("SELECT payload_json FROM actions WHERE game_id = ? AND kind = 'create'", (game_id,)).fetchone()[0]
        assert '"wind_seed"' in log
        seen.add(tuple((x.at, x.from_deg) for x in s.wind))
    assert len(seen) > 1


@pytest.mark.parametrize("phase", [p for p in list_phases()])
def test_open_play_has_a_wind(phase):
    from flattop.balance import open_start

    data = load_phase(phase)
    attacker = data.attackers[0]
    s = open_start(attacker, data.targets[attacker][0].key, 3, phase)
    assert s.wind[0].from_deg == data.usual_wind == s.usual_wind == 135


def test_generated_clouds_drift_with_the_usual_wind(s0):
    s0.usual_wind = 135
    fronts = [f for seed in range(20) for f in generate_weather(s0, seed)]
    assert all(off(f.drift_deg, 315) <= 40.5 for f in fronts)
