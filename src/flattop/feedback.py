"""What players say about the page. To read it: `python -m flattop.feedback` with FLATTOP_DB set."""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

DAY_LIMIT = 20  # messages from one seat in 24 hours

SCHEMA = """
CREATE TABLE IF NOT EXISTS feedback (
    id INTEGER PRIMARY KEY,
    game_id TEXT NOT NULL REFERENCES games(id),
    at TEXT NOT NULL,
    role TEXT NOT NULL,
    phase INTEGER NOT NULL,
    layout TEXT NOT NULL,
    width INTEGER NOT NULL,
    height INTEGER NOT NULL,
    text TEXT NOT NULL
);
"""


class Feedback(BaseModel):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
    layout: Literal["situation", "sections", "tabs", "umpire"]
    width: int = Field(ge=1, le=20_000)  # of the window
    height: int = Field(ge=1, le=20_000)


def sent_today(c: sqlite3.Connection, game_id: str, role: str, now: str) -> int:
    since = (datetime.fromisoformat(now) - timedelta(hours=24)).isoformat(timespec="seconds")
    return c.execute("SELECT count(*) FROM feedback WHERE game_id = ? AND role = ? AND at > ?", (game_id, role, since)).fetchone()[0]


def keep(c: sqlite3.Connection, game_id: str, role: str, phase: int, at: str, f: Feedback) -> None:
    c.execute("INSERT INTO feedback (game_id, at, role, phase, layout, width, height, text) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
              (game_id, at, role, phase, f.layout, f.width, f.height, f.text))


def recent(c: sqlite3.Connection, limit: int = 100) -> list[sqlite3.Row]:
    return c.execute("SELECT * FROM feedback ORDER BY id DESC LIMIT ?", (limit,)).fetchall()


def main() -> None:
    path = Path(os.environ.get("FLATTOP_DB", "flattop.db")).resolve()
    c = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    rows = recent(c)
    c.close()
    for r in rows:
        text = "".join(x for x in r["text"] if x.isprintable() or x == "\n").replace("\n", "\n  ")
        print(f"{r['at'][:16].replace('T', ' ')}  {r['role']}, phase {r['phase']}, {r['layout']}, {r['width']} × {r['height']}\n  {text}\n")
    if not rows:
        print("No feedback.")


if __name__ == "__main__":
    main()
