"""HTTP API. A seat token is the only credential; players only ever receive `view(state, side)`."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from flattop.feedback import Feedback
from flattop.model import Cause, Doctrine, EngagementResult, GameState, Pending, Side, SurfaceAction, SurfaceResult
from flattop.openplay import Choice, Offer, PhaseInfo, list_phases, load_phase, offer
from flattop.orders import Orders
from flattop.places import Place, SourcedPlace, near, places
from flattop.replay import Moment, ReplayInfo, ShotList
from flattop.report import BattleReport
from flattop.scenario import list_scenarios, load_scenario
from flattop.score import Score, score
from flattop.sheet import Caught, engagement_sheet, planes_caught, points_per_hit, surface_sheet
from flattop.ships import Outline, outlines
from flattop.store import Advance, GameConfig, Mode, Preview, Role, SeatStatus, SetupView, Store, StoreError
from flattop.strikeplan import CardQuery
from flattop.view import SideView, WeatherView, WindView, view, weather_now, wind_now


class ScenarioInfo(BaseModel):
    name: str
    head_start: dict[Side, int]  # points


class FreshStaticFiles(StaticFiles):
    """Static files the browser must revalidate on every load (a cheap 304 when unchanged).

    Without Cache-Control, browsers cache heuristically and keep running an old app.js after an update."""

    def file_response(self, *args: Any, **kwargs: Any) -> Response:
        r = super().file_response(*args, **kwargs)
        r.headers["Cache-Control"] = "no-cache"
        return r


class Created(BaseModel):
    game_id: str
    seats: dict[Role, str]


class Submit(BaseModel):
    orders: Orders = Orders()
    advance: Advance = "phase"


class PreviewRequest(Orders):
    """Draft orders, and what the strike card shows."""

    card: CardQuery | None = None


class AdvanceRequest(BaseModel):
    advance: Advance = "phase"


class SeatView(BaseModel):
    status: SeatStatus | None = None  # None while the game waits for setup
    setup: SetupView | None = None  # only while the game waits for setup
    view: SideView | None = None  # players
    state: GameState | None = None  # umpire only
    weather: list[WeatherView] | None = None  # umpire only: fronts where they are now (players have it in `view`)
    wind: WindView | None = None  # umpire only, as above
    score: Score | None = None  # umpire only, in a game that keeps score
    near: dict[str, str] | None = None  # umpire only: words for where each contact was reported


class PendingSheet(BaseModel):
    engagement: Pending  # `kind` is "air" or "surface"
    sheet_md: str
    points_per_hit: dict[Cause, int]
    caught: list[Caught] = []  # air battles: planes aboard the carriers under attack
    doctrine: dict[Side, Doctrine] | None = None  # surface actions: torpedo factors for the table


def _without_enemy_secrets(e: Pending, viewer: Side) -> Pending:
    """A solo player fights both sides of a battle, but may not see what is below on the enemy's carriers,
    or what the enemy's transports have landed."""
    e = e.model_copy(deep=True)
    for s in e.ships[viewer.enemy] if isinstance(e, SurfaceAction) else e.ships if e.attacker_side is viewer else []:
        s.deck, s.loads = None, 0
    return e


def create_app(db_path: str | None = None) -> FastAPI:
    store = Store(db_path or os.environ.get("FLATTOP_DB", "flattop.db"))
    app = FastAPI(title="flattop")

    @app.exception_handler(StoreError)
    async def _store_error(_: Request, e: StoreError) -> JSONResponse:
        return JSONResponse({"detail": e.detail}, status_code=e.status)

    def seat_view(token: str) -> SeatView:
        if (setup := store.setup(token)) is not None:
            return SeatView(setup=setup)
        role, _, state, status = store.seat(token)
        if role == "umpire":
            return SeatView(status=status, state=state, weather=weather_now(state), wind=wind_now(state),
                            score=score(state, state.start_air) if state.keep_score else None,
                            near={c.id: words for c in state.contacts if (words := near(c.reported_pos))})
        return SeatView(status=status, view=view(state, Side(role)))

    @app.get("/api/scenarios")
    def scenarios() -> list[str]:
        return list_scenarios()

    @app.get("/api/scenarios/{name}")
    def scenario(name: str) -> ScenarioInfo:
        """What the setup page offers to change."""
        if name not in list_scenarios():
            raise HTTPException(404, f"no scenario {name!r}")
        return ScenarioInfo(name=name, head_start=load_scenario(name).head_start)

    @app.get("/api/open-play")
    def open_play() -> dict[str, PhaseInfo]:
        """Phases of the war that open play has, with the sides that can attack."""
        return list_phases()

    @app.get("/api/open-play/{phase}/{attacker}/{side}")
    def open_play_offer(phase: str, attacker: Side, side: Side) -> Offer:
        """What a side can choose. Reference data: it says nothing about any game."""
        if phase not in list_phases():
            raise HTTPException(404, f"There is no open play phase {phase!r}.")
        try:
            return offer(load_phase(phase), attacker, side)
        except ValueError as e:
            raise HTTPException(404, str(e)) from None

    @app.get("/api/ship-classes")
    def ship_outlines() -> dict[str, Outline]:
        """Names and drawings for every class. Reference data: it says nothing about any game."""
        return outlines()

    @app.get("/api/places", response_model=list[Place])
    def place_list() -> tuple[SourcedPlace, ...]:
        """Names on the map. Reference data: it says nothing about any game."""
        return places()

    @app.post("/api/games", status_code=201)
    def create(cfg: GameConfig) -> Created:
        game_id, seats = store.create(cfg)
        return Created(game_id=game_id, seats=seats)

    @app.get("/api/seats/{token}")
    def get_seat(token: str) -> SeatView:
        return seat_view(token)

    @app.post("/api/seats/{token}/setup")
    def ready(token: str, choice: Choice) -> SeatView:
        store.ready(token, choice)
        return seat_view(token)

    @app.post("/api/seats/{token}/orders")
    def submit(token: str, body: Submit) -> SeatView:
        store.submit(token, body.orders, body.advance)
        return seat_view(token)

    @app.post("/api/seats/{token}/preview")
    def preview(token: str, body: PreviewRequest) -> Preview:
        return store.preview(token, body, body.card)

    @app.post("/api/seats/{token}/advance")
    def force_advance(token: str, body: AdvanceRequest) -> SeatView:
        store.force_advance(token, body.advance)
        return seat_view(token)

    @app.get("/api/seats/{token}/engagements")
    def engagements(token: str) -> list[PendingSheet]:
        role, cfg, state, _ = store.seat(token)
        if not store.can_resolve(cfg, role):
            raise HTTPException(403, "only the umpire (or a solo player) sees engagement sheets")
        viewer = cfg.solo_side if cfg.mode is Mode.SOLO else None
        return [
            PendingSheet(engagement=e if viewer is None else _without_enemy_secrets(e, viewer), sheet_md=surface_sheet(e, state.doctrine),
                         points_per_hit=points_per_hit(e, state.aircraft_types), doctrine=state.doctrine)
            if isinstance(e, SurfaceAction)
            else PendingSheet(engagement=e if viewer is None else _without_enemy_secrets(e, viewer), caught=planes_caught(e, viewer),
                              sheet_md=engagement_sheet(e, state.aircraft_types, viewer=viewer),
                              points_per_hit=points_per_hit(e, state.aircraft_types))
            for e in state.pending
        ]

    @app.post("/api/seats/{token}/engagements/{engagement_id}")
    def resolve(token: str, engagement_id: str, result: EngagementResult) -> SeatView:
        store.resolve(token, engagement_id, result)
        return seat_view(token)

    @app.post("/api/seats/{token}/surface-actions/{action_id}")
    def resolve_surface(token: str, action_id: str, result: SurfaceResult) -> SeatView:
        store.resolve(token, action_id, result)
        return seat_view(token)

    @app.get("/api/seats/{token}/report")
    def report(token: str) -> BattleReport:
        return store.report(token)

    @app.get("/api/seats/{token}/replay")
    def replay(token: str) -> ReplayInfo:
        return store.replay(token)

    @app.get("/api/seats/{token}/replay/moments")
    def replay_moments(token: str, after: int = -1) -> list[Moment]:
        return store.moments(token, after)

    @app.get("/api/seats/{token}/shots")
    def shots(token: str) -> ShotList:
        return store.shots(token)

    @app.put("/api/seats/{token}/shots")
    def keep_shots(token: str, body: ShotList) -> ShotList:
        return store.keep_shots(token, body)

    @app.post("/api/seats/{token}/feedback", status_code=204)
    def send_feedback(token: str, body: Feedback) -> None:
        store.feedback(token, body)

    @app.get("/api/seats/{token}/actions")
    def actions(token: str) -> list[dict]:
        return store.actions(token)

    app.mount("/", FreshStaticFiles(directory=Path(__file__).parent / "web", html=True), name="web")
    return app


def main() -> None:
    import uvicorn

    uvicorn.run(create_app(), host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "8000")))
