"""Game sessions in SQLite: seats, phase submissions, and an append-only action log.

Each seat is a secret token bound to one game and one role. The engine stays pure; this module decides
who must submit, when the clock runs, and records every state-changing action for replay.
"""

from __future__ import annotations

import json
import secrets
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from flattop import feedback, recording
from flattop.bot import WAKE_ON as BOT_WAKE_ON
from flattop.bot import bot_orders
from flattop.engine import (
    DEFAULT_INTERRUPTS,
    EngineError,
    Interrupts,
    StepResult,
    apply_orders,
    plot,
    resolve_pending,
    step,
    two_player_interrupts,
)
from flattop.forecast import DeckForecast, forecast
from flattop.geo import Pos, distance_nm
from flattop.model import Deck, EngagementResult, GameState, Side, StrikeMission, SurfaceResult
from flattop.openplay import SEEDS, Choice, Offer, build, check_attacker, check_choice, draw_choice, load_phase, offer
from flattop.orders import OrderError, Orders
from flattop.replay import Moment, ReplayInfo, ShotList, info, moment
from flattop.report import BattleReport, battle_report
from flattop.resolve import (
    AutoResolver,
    AutoSurfaceResolver,
    Resolver,
    SurfaceResolver,
    TabletopResolver,
    TabletopSurfaceResolver,
)
from flattop.scenario import load_scenario
from flattop.sea import length_nm
from flattop.strikeplan import CardAnswer, CardQuery, answer
from flattop.view import view
from flattop.weather import generate_weather
from flattop.wind import generate_wind

RUN_MAX_MINUTES = 24 * 60
MIN_KN = 0.1  # below this speed there is no useful time of arrival

SCHEMA = """
CREATE TABLE IF NOT EXISTS games (
    id TEXT PRIMARY KEY,
    config_json TEXT NOT NULL,
    phase INTEGER NOT NULL,
    state_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS seats (
    token TEXT PRIMARY KEY,
    game_id TEXT NOT NULL REFERENCES games(id),
    role TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS submissions (
    game_id TEXT NOT NULL REFERENCES games(id),
    phase INTEGER NOT NULL,
    role TEXT NOT NULL,
    orders_json TEXT NOT NULL,
    advance TEXT NOT NULL,
    PRIMARY KEY (game_id, phase, role)
);
CREATE TABLE IF NOT EXISTS setups (
    game_id TEXT NOT NULL REFERENCES games(id),
    role TEXT NOT NULL,
    choice_json TEXT NOT NULL,
    PRIMARY KEY (game_id, role)
);
CREATE TABLE IF NOT EXISTS actions (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    game_id TEXT NOT NULL REFERENCES games(id),
    at TEXT NOT NULL,
    role TEXT NOT NULL,
    kind TEXT NOT NULL,
    payload_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS shots (
    game_id TEXT PRIMARY KEY REFERENCES games(id),
    version INTEGER NOT NULL,
    shots_json TEXT NOT NULL
);
"""


class Mode(StrEnum):
    SOLO = "solo"  # one player; `flattop.bot` commands the other side from its own view
    UMPIRE = "umpire"  # two players plus an umpire who sees everything and resolves tabletop battles
    TWO_PLAYER = "two_player"  # two players, no umpire; auto-resolve only


Role = Literal["allied", "japan", "umpire"]
Advance = Literal["phase", "run"]


class OpenPlay(BaseModel):
    """A generated battle in place of a scenario. It sets the score, the head start and the weather itself."""

    phase: str = "august_1942"
    attacker: Side
    choice: Choice | None = None  # solo only: other players choose on their own links


class GameConfig(BaseModel):
    scenario: str = "eastern_solomons"
    mode: Mode = Mode.SOLO
    resolver: Literal["auto", "tabletop"] = "auto"
    surface_resolver: Literal["auto", "tabletop"] | None = None  # None: same as `resolver`

    @property
    def surface(self) -> Literal["auto", "tabletop"]:
        return self.surface_resolver or self.resolver

    @property
    def any_tabletop(self) -> bool:
        return "tabletop" in (self.resolver, self.surface)
    solo_side: Side = Side.ALLIED
    phase_minutes: int = Field(default=60, ge=10, le=24 * 60, multiple_of=10)
    keep_score: bool = False  # points and a winner in the report
    head_start: dict[Side, Annotated[int, Field(ge=0, le=1000)]] | None = None  # points; None: as the scenario says
    weather: Literal["scenario", "random"] = "scenario"  # random: fronts generated from a seed at create
    open: OpenPlay | None = None


class SeatStatus(BaseModel):
    game_id: str
    role: Role
    mode: Mode
    resolver: str
    surface_resolver: str
    phase: int
    phase_minutes: int
    must_submit: list[Role]
    submitted: list[Role]
    awaiting_umpire: bool
    can_resolve: bool
    finished: bool


class SetupView(BaseModel):
    """An open play game that waits for the players' choices, as one seat sees it."""

    role: Role
    mode: Mode
    phase: str  # key
    attacker: Side
    must_ready: list[Role]
    ready: list[Role]
    offer: Offer | None = None  # players
    choice: Choice | None = None  # players: their own, after Ready
    choices: dict[Side, Choice] | None = None  # umpire only


WAITS = 0  # `phase` of a game that waits for setup; it has no state yet


class StoreError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class RoutePreview(BaseModel):
    """The way by sea for one move of the draft."""

    points: list[Pos]  # the turns, then the destination
    distance_nm: float
    hours: float | None  # None for a force that is stopped
    arrives: datetime | None
    moved_nm: float  # from the point of the order, if that is on land, to the water where the force stops


class Preview(BaseModel):
    forecast: dict[str, DeckForecast]
    decks: dict[str, Deck]  # as the draft orders leave them, before any time passes
    routes: dict[str, RoutePreview] = {}  # by force, for each move with a waypoint
    card: CardAnswer | None = None  # for the strike card


def _routes(state: GameState, orders: Orders) -> dict[str, RoutePreview]:
    """For a `state` that has the orders."""
    out = {}
    for o in orders.moves:
        tf = state.tf(o.tf_id)
        if o.waypoint is None or not tf.route:
            continue
        nm = length_nm(tf.pos, tf.route)
        hours = nm / o.speed_kn if o.speed_kn >= MIN_KN else None
        out[tf.id] = RoutePreview(
            points=tf.route, distance_nm=round(nm, 1), hours=None if hours is None else round(hours, 2),
            arrives=None if hours is None else state.time + timedelta(hours=hours),
            moved_nm=round(distance_nm(o.waypoint, tf.route[-1]), 1),
        )
    return out


class Store:
    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        with self._conn() as c:
            c.execute("PRAGMA journal_mode=WAL")  # stays set in the file; Litestream backup needs WAL
            c.executescript(SCHEMA + recording.SCHEMA + feedback.SCHEMA)

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        c = sqlite3.connect(self.path, isolation_level=None, timeout=10)
        c.row_factory = sqlite3.Row
        try:
            yield c
        finally:
            c.close()

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        """Write transaction. BEGIN IMMEDIATE serialises writers, so a phase resolves exactly once."""
        with self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            try:
                yield c
                c.execute("COMMIT")
            except BaseException:
                c.execute("ROLLBACK")
                raise

    # --- rules ------------------------------------------------------------------------------------

    @staticmethod
    def roles(cfg: GameConfig) -> list[Role]:
        if cfg.mode is Mode.SOLO:
            return [cfg.solo_side.value]  # type: ignore[list-item]
        if cfg.mode is Mode.TWO_PLAYER:
            return ["allied", "japan"]
        return ["allied", "japan", "umpire"]

    @staticmethod
    def must_submit(cfg: GameConfig) -> list[Role]:
        return [r for r in Store.roles(cfg) if r != "umpire"]

    @staticmethod
    def can_resolve(cfg: GameConfig, role: Role) -> bool:
        """Who may see engagement sheets and enter tabletop results. Sheets reveal the target's ships."""
        return cfg.any_tabletop and (role == "umpire" or cfg.mode is Mode.SOLO)

    @staticmethod
    def interrupts(cfg: GameConfig) -> Interrupts:
        # Only events a player can see may stop their clock: anything else would leak through timing.
        # Two hidden players share a clock, so only public events stop it. In solo the bot's private
        # events also stop the engine, but `_run` re-plans and carries on without returning to the player.
        if cfg.mode is Mode.SOLO:
            return {cfg.solo_side: DEFAULT_INTERRUPTS, cfg.solo_side.enemy: BOT_WAKE_ON}
        return two_player_interrupts()

    @staticmethod
    def resolver(cfg: GameConfig) -> Resolver:
        return TabletopResolver() if cfg.resolver == "tabletop" else AutoResolver()

    @staticmethod
    def surface_resolver(cfg: GameConfig) -> SurfaceResolver:
        return TabletopSurfaceResolver() if cfg.surface == "tabletop" else AutoSurfaceResolver()

    # --- reads ------------------------------------------------------------------------------------

    @staticmethod
    def _seat_row(c: sqlite3.Connection, token: str) -> tuple[str, Role, GameConfig, int]:
        row = c.execute("SELECT s.game_id, s.role, g.config_json, g.phase FROM seats s JOIN games g ON g.id = s.game_id "
                        "WHERE s.token = ?", (token,)).fetchone()
        if row is None:
            raise StoreError(404, "unknown seat")
        return row["game_id"], row["role"], GameConfig.model_validate_json(row["config_json"]), row["phase"]

    def _load(self, c: sqlite3.Connection, token: str) -> tuple[str, Role, GameConfig, int, GameState]:
        row = c.execute(
            "SELECT s.game_id, s.role, g.config_json, g.phase, g.state_json "
            "FROM seats s JOIN games g ON g.id = s.game_id WHERE s.token = ?",
            (token,),
        ).fetchone()
        if row is None:
            raise StoreError(404, "unknown seat")
        if row["phase"] == WAITS:
            raise StoreError(409, "The game waits for setup. Each player must press Ready.")
        cfg = GameConfig.model_validate_json(row["config_json"])
        state = GameState.model_validate_json(row["state_json"])
        plot(state)
        return row["game_id"], row["role"], cfg, row["phase"], state

    @staticmethod
    def _choices(c: sqlite3.Connection, game_id: str, play: OpenPlay) -> dict[Side, Choice]:
        """What the players chose. An attacker whose target the phase file no longer has must choose again."""
        rows = c.execute("SELECT role, choice_json FROM setups WHERE game_id = ? ORDER BY role", (game_id,))
        choices = {Side(r["role"]): Choice.model_validate_json(r["choice_json"]) for r in rows}
        targets = {t.key for t in load_phase(play.phase).targets[play.attacker]}
        return {side: x for side, x in choices.items() if side is not play.attacker or x.objective in targets}

    def setup(self, token: str) -> SetupView | None:
        """None for a game that has started."""
        with self._conn() as c:
            game_id, role, cfg, phase = self._seat_row(c, token)
            if phase != WAITS or cfg.open is None:
                return None
            choices = self._choices(c, game_id, cfg.open)
        attacker = cfg.open.attacker
        out = SetupView(role=role, mode=cfg.mode, phase=cfg.open.phase, attacker=attacker, must_ready=self.must_submit(cfg),
                        ready=[s.value for s in choices])
        if role == "umpire":
            out.choices = choices
        else:
            out.offer, out.choice = offer(load_phase(cfg.open.phase), attacker, Side(role)), choices.get(Side(role))
        return out

    def seat(self, token: str) -> tuple[Role, GameConfig, GameState, SeatStatus]:
        with self._conn() as c:
            game_id, role, cfg, phase, state = self._load(c, token)
            submitted = [
                r["role"] for r in c.execute(
                    "SELECT role FROM submissions WHERE game_id = ? AND phase = ? ORDER BY role", (game_id, phase)
                )
            ]
        status = SeatStatus(
            game_id=game_id, role=role, mode=cfg.mode, resolver=cfg.resolver, surface_resolver=cfg.surface, phase=phase, phase_minutes=cfg.phase_minutes,
            must_submit=self.must_submit(cfg), submitted=submitted, awaiting_umpire=bool(state.pending),
            can_resolve=self.can_resolve(cfg, role), finished=state.time >= state.end,
        )
        return role, cfg, state, status

    def actions(self, token: str) -> list[dict]:
        with self._conn() as c:
            game_id, role, *_ = self._load(c, token)
            if role != "umpire":
                raise StoreError(403, "umpire only")
            rows = c.execute(
                "SELECT seq, at, role, kind, payload_json FROM actions WHERE game_id = ? ORDER BY seq", (game_id,)
            ).fetchall()
        return [{**dict(r), "payload_json": json.loads(r["payload_json"])} for r in rows]

    def report(self, token: str) -> BattleReport:
        """Both sides in full. Safe only when no more orders are possible."""
        with self._conn() as c:
            _, _, cfg, _, state = self._load(c, token)
        self._check_over(state, "report")
        return battle_report(state, state.start_air or load_scenario(cfg.scenario).start_air)

    def replay(self, token: str) -> ReplayInfo:
        with self._conn() as c:
            game_id, state = self._over(c, token)
            first = recording.read(c, game_id, limit=1)
        if not first:
            raise StoreError(404, "This game ended before the game recorded its turns. It has no replay.")
        return info(first[0], state)

    def moments(self, token: str, after: int) -> list[Moment]:
        """The next part of the replay. Empty at the end."""
        with self._conn() as c:
            game_id, _ = self._over(c, token)
            left_from: dict[str, Pos] = {}

            def launched_from(m: StrikeMission) -> Pos:
                if m.id not in left_from:
                    then = recording.at(c, game_id, m.launched_at)
                    src = then.unit(m.source_id) if then else None
                    left_from[m.id] = src.pos if src else m.aim
                return left_from[m.id]

            return [moment(s, launched_from) for s in recording.read(c, game_id, after)]

    def shots(self, token: str) -> ShotList:
        with self._conn() as c:
            return self._shots(c, self._over(c, token)[0])

    @staticmethod
    def _shots(c: sqlite3.Connection, game_id: str) -> ShotList:
        r = c.execute("SELECT version, shots_json FROM shots WHERE game_id = ?", (game_id,)).fetchone()
        return ShotList(version=r["version"], shots=json.loads(r["shots_json"])) if r else ShotList()

    # --- writes -----------------------------------------------------------------------------------

    def keep_shots(self, token: str, new: ShotList) -> ShotList:
        """Replace the list, if it is based on the newest one. All seats of a game share it."""
        with self._tx() as c:
            game_id, _ = self._over(c, token)
            if new.version != self._shots(c, game_id).version:
                raise StoreError(409, "The shots changed on another page.")
            kept = ShotList(version=new.version + 1, shots=new.shots)
            c.execute("INSERT OR REPLACE INTO shots (game_id, version, shots_json) VALUES (?, ?, ?)",
                      (game_id, kept.version, json.dumps(kept.model_dump(mode="json")["shots"])))
        return kept

    def feedback(self, token: str, message: feedback.Feedback) -> None:
        with self._tx() as c:
            game_id, role, _, phase = self._seat_row(c, token)
            now = _now()
            if feedback.sent_today(c, game_id, role, now) >= feedback.DAY_LIMIT:
                raise StoreError(429, f"You sent {feedback.DAY_LIMIT} messages in the last 24 hours. Try again tomorrow.")
            feedback.keep(c, game_id, role, phase, now, message)

    def create(self, cfg: GameConfig) -> tuple[str, dict[Role, str]]:
        if cfg.mode is Mode.TWO_PLAYER and cfg.any_tabletop:
            raise StoreError(422, "two-player games auto-resolve: tabletop sheets reveal the target's ships")
        if cfg.open is not None:
            return self._create_open(cfg, cfg.open)
        try:
            state = load_scenario(cfg.scenario)
        except FileNotFoundError:
            raise StoreError(404, f"no scenario {cfg.scenario!r}") from None
        state.keep_score = cfg.keep_score
        if cfg.head_start is not None:
            state.head_start = cfg.head_start
        log = cfg.model_dump(mode="json")
        if cfg.weather == "random":
            log["weather_seed"] = seed = secrets.randbelow(2**31)
            state.weather = generate_weather(state, seed)
        if state.usual_wind is not None:
            log["wind_seed"] = seed = secrets.randbelow(2**31)
            state.wind = generate_wind(state.time, state.end, state.usual_wind, seed)
        with self._tx() as c:
            return self._insert(c, cfg, state, log)

    def _insert(self, c: sqlite3.Connection, cfg: GameConfig, state: GameState | None, log: dict) -> tuple[str, dict[Role, str]]:
        """A new game and its seats. With no state, the game waits for setup."""
        game_id = secrets.token_urlsafe(6)
        seats: dict[Role, str] = {r: secrets.token_urlsafe(16) for r in self.roles(cfg)}
        c.execute("INSERT INTO games (id, config_json, phase, state_json) VALUES (?, ?, ?, ?)",
                  (game_id, cfg.model_dump_json(), 1 if state else WAITS, state.model_dump_json() if state else ""))
        c.executemany("INSERT INTO seats (token, game_id, role) VALUES (?, ?, ?)", [(t, game_id, r) for r, t in seats.items()])
        self._log(c, game_id, "umpire", "create", log)
        return game_id, seats

    def _create_open(self, cfg: GameConfig, play: OpenPlay) -> tuple[str, dict[Role, str]]:
        try:
            phase = load_phase(play.phase)
        except ValueError as e:
            raise StoreError(404, str(e)) from None
        try:
            check_attacker(phase, play.attacker)
        except ValueError as e:
            raise StoreError(422, str(e)) from None
        log = cfg.model_dump(mode="json")
        state = None
        if cfg.mode is not Mode.SOLO:
            if play.choice is not None:
                raise StoreError(422, "Each player must choose on their own link.")
        elif play.choice is None:
            raise StoreError(422, "A solo game needs the player's choice.")
        else:
            side = cfg.solo_side
            try:
                check_choice(phase, play.attacker, side, play.choice)
            except ValueError as e:
                raise StoreError(422, str(e)) from None
            log["seed"] = seed = secrets.randbelow(SEEDS)
            state = build(phase, play.attacker, {side: play.choice, side.enemy: draw_choice(phase, play.attacker, side.enemy, seed)}, seed)
        with self._tx() as c:
            return self._insert(c, cfg, state, log)

    def ready(self, token: str, choice: Choice) -> None:
        """Record a player's setup, which is final. The last one builds the start."""
        with self._tx() as c:
            game_id, role, cfg, phase_no = self._seat_row(c, token)
            if role == "umpire":
                raise StoreError(403, "The umpire does not choose forces.")
            if phase_no != WAITS or cfg.open is None:
                raise StoreError(409, "The game has started. The setup is final.")
            side, attacker, phase = Side(role), cfg.open.attacker, load_phase(cfg.open.phase)
            choices = self._choices(c, game_id, cfg.open)
            if side in choices:
                raise StoreError(409, "You pressed Ready before. Your choice is final.")
            try:
                check_choice(phase, attacker, side, choice)
            except ValueError as e:
                raise StoreError(422, str(e)) from None
            c.execute("INSERT OR REPLACE INTO setups (game_id, role, choice_json) VALUES (?, ?, ?)", (game_id, role, choice.model_dump_json()))
            self._log(c, game_id, role, "ready", choice.model_dump(mode="json"))
            choices[side] = choice
            if len(choices) == len(self.must_submit(cfg)):
                seed = secrets.randbelow(SEEDS)
                state = build(phase, attacker, choices, seed)
                c.execute("UPDATE games SET phase = 1, state_json = ? WHERE id = ?", (state.model_dump_json(), game_id))
                self._log(c, game_id, "umpire", "build", {"seed": seed})

    def submit(self, token: str, orders: Orders, advance: Advance) -> SeatStatus:
        """Record a side's orders for this phase. The last required submission runs the clock."""
        with self._tx() as c:
            game_id, role, cfg, phase, state = self._load(c, token)
            if role == "umpire":
                raise StoreError(403, "the umpire does not submit orders; use advance")
            self._check_open(state)
            try:
                apply_orders(state.model_copy(deep=True), Side(role), orders, [])
            except ValueError as e:  # OrderError
                raise StoreError(422, str(e)) from None
            c.execute(
                "INSERT OR REPLACE INTO submissions (game_id, phase, role, orders_json, advance) VALUES (?, ?, ?, ?, ?)",
                (game_id, phase, role, orders.model_dump_json(), advance),
            )
            self._log(c, game_id, role, "submit", {"phase": phase, "advance": advance,
                                                   "orders": orders.model_dump(mode="json")})
            done = {r["role"] for r in c.execute(
                "SELECT role FROM submissions WHERE game_id = ? AND phase = ?", (game_id, phase))}
            if set(self.must_submit(cfg)) <= done:
                self._run(c, game_id, cfg, phase, state, role)
        return self.seat(token)[3]

    def preview(self, token: str, orders: Orders, card: CardQuery | None = None) -> Preview:
        """What a draft would do on this player's own decks. Records nothing and changes nothing."""
        with self._conn() as c:
            _, role, _, _, state = self._load(c, token)
        if role == "umpire":
            raise StoreError(403, "the umpire does not submit orders")
        try:
            apply_orders(state, Side(role), orders, [])  # `state` is this call's own copy
        except ValueError as e:  # OrderError
            raise StoreError(422, str(e)) from None
        return Preview(card=answer(state, Side(role), card) if card else None, forecast=forecast(state, Side(role)), routes=_routes(state, orders),
                       decks={s.name: s.deck for t in state.task_forces if t.side == role for s in t.carriers if s.deck})

    def force_advance(self, token: str, advance: Advance) -> SeatStatus:
        """Umpire runs the clock now; sides that have not submitted give no new orders."""
        with self._tx() as c:
            game_id, role, cfg, phase, state = self._load(c, token)
            if role != "umpire":
                raise StoreError(403, "umpire only")
            self._check_open(state)
            self._run(c, game_id, cfg, phase, state, role, forced=advance)
        return self.seat(token)[3]

    def resolve(self, token: str, engagement_id: str, result: EngagementResult | SurfaceResult) -> SeatStatus:
        with self._tx() as c:
            game_id, role, cfg, phase, state = self._load(c, token)
            if not self.can_resolve(cfg, role):
                raise StoreError(403, "only the umpire (or a solo player) enters tabletop results")
            try:
                res = resolve_pending(state, engagement_id, result, tell=cfg.solo_side if cfg.mode is Mode.SOLO else None)
            except EngineError as e:
                raise StoreError(422, str(e)) from None
            self._save(c, game_id, phase, res)
            recording.save(c, game_id, res.state)
            self._log(c, game_id, role, "resolve", {"engagement": engagement_id,
                                                    "result": result.model_dump(mode="json")})
        return self.seat(token)[3]

    @staticmethod
    def _check_over(state: GameState, what: str) -> None:
        if state.time < state.end or state.pending:
            raise StoreError(409, f"The {what} is available when the scenario ends and no battle awaits a result.")

    def _over(self, c: sqlite3.Connection, token: str) -> tuple[str, GameState]:
        """The game of this seat, only when it is over: a replay shows both sides."""
        game_id, _, _, _, state = self._load(c, token)
        self._check_over(state, "replay")
        return game_id, state

    @staticmethod
    def _check_open(state: GameState) -> None:
        if state.pending:
            raise StoreError(409, "a tabletop engagement is awaiting the umpire's result")
        if state.time >= state.end:
            raise StoreError(409, "the scenario has ended")

    def _run(
        self, c: sqlite3.Connection, game_id: str, cfg: GameConfig, phase: int, state: GameState, role: Role,
        forced: Advance | None = None,
    ) -> None:
        rows = c.execute(
            "SELECT role, orders_json, advance FROM submissions WHERE game_id = ? AND phase = ?", (game_id, phase)
        ).fetchall()
        # Orders stored before an upgrade can have an old shape. Those the engine would refuse are dropped.
        orders = {(s := Side(r["role"])): _keep_valid(state, s, Orders.model_validate_json(r["orders_json"])) for r in rows}
        wanted = [forced] if forced else [r["advance"] for r in rows]
        minutes = cfg.phase_minutes if "phase" in wanted else RUN_MAX_MINUTES  # the more cautious side wins
        solo = cfg.mode is Mode.SOLO
        remaining, start = minutes, state.time
        recording.save(c, game_id, state, replace=False)  # where the game, or an older game's recording, starts
        while True:
            if solo:
                enemy = cfg.solo_side.enemy
                orders[enemy] = _keep_valid(state, enemy, bot_orders(view(state, enemy, with_forecast=False)))
                self._log(c, game_id, enemy.value, "bot", {"phase": phase, "at": state.time.isoformat(),
                                                           "orders": orders[enemy].model_dump(mode="json")})
            res = step(state, orders, minutes=remaining, resolver=self.resolver(cfg), stop_on=self.interrupts(cfg),
                       surface_resolver=self.surface_resolver(cfg), on_tick=lambda s: recording.save(c, game_id, s))
            remaining -= int((res.state.time - state.time).total_seconds() // 60)
            state, orders = res.state, {}  # the player's orders are consumed by the first step
            if not (solo and res.interrupted and not state.pending and remaining > 0
                    and not _player_should_stop(state, cfg.solo_side)):
                break
        res = StepResult(state=state, events=[e for e in state.log if e.time > start], interrupted=res.interrupted)
        self._save(c, game_id, phase + 1, res)
        self._log(c, game_id, role, "advance", {"phase": phase, "minutes": minutes, "to": res.state.time.isoformat(),
                                                "interrupted": res.interrupted})

    @staticmethod
    def _save(c: sqlite3.Connection, game_id: str, phase: int, res: StepResult) -> None:
        c.execute("UPDATE games SET phase = ?, state_json = ? WHERE id = ?",
                  (phase, res.state.model_dump_json(), game_id))

    @staticmethod
    def _log(c: sqlite3.Connection, game_id: str, role: str, kind: str, payload: dict) -> None:
        c.execute("INSERT INTO actions (game_id, at, role, kind, payload_json) VALUES (?, ?, ?, ?, ?)",
                  (game_id, _now(), role, kind, json.dumps(payload)))



def _keep_valid(state: GameState, side: Side, orders: Orders) -> Orders:
    """Drop any order the engine would reject, rather than stall the game on it."""
    scratch = state.model_copy(deep=True)
    kept = Orders()
    for field in ("moves", "cap", "decks", "searches", "strikes"):
        for o in getattr(orders, field):
            try:
                apply_orders(scratch, side, Orders(**{field: [o]}), [])
            except OrderError:
                continue
            getattr(kept, field).append(o)
    return kept


def _player_should_stop(state: GameState, side: Side) -> bool:
    """Did the tick that just ended produce something this player sees and asked to stop for?"""
    for e in reversed(state.log):
        if e.time != state.time:
            return False
        if side in e.visible_to and e.kind in DEFAULT_INTERRUPTS:
            return True
    return False
