"""Turn chunks in Postgres: one row per aligned speaker turn, with a pgvector embedding.

Chunking is structure-aware: a chunk is exactly one Oyez speaker turn (never split, never merged
across speakers), carrying speaker, role, side, turn id, timestamps and its PDF page:line range.
Only aligned turns (with a page:line range) are indexed, so every chunk can be cited.
"""

from __future__ import annotations

import json
from functools import lru_cache

import numpy as np
from fastembed import TextEmbedding
from pgvector.psycopg import register_vector

from sem.db import connect
from sem.paths import aligned_dir

EMBED_MODEL = "BAAI/bge-small-en-v1.5"
EMBED_DIM = 384

SCHEMA = f"""
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS turns (
    turn_id     text PRIMARY KEY,
    docket      text NOT NULL,
    seq         integer NOT NULL,
    speaker     text NOT NULL,
    role        text NOT NULL,
    side        text,
    start_s     double precision,
    stop_s      double precision,
    page_start  integer NOT NULL,
    line_start  integer NOT NULL,
    page_end    integer NOT NULL,
    line_end    integer NOT NULL,
    text        text NOT NULL,
    embedding   vector({EMBED_DIM}) NOT NULL
);
CREATE INDEX IF NOT EXISTS turns_docket_speaker ON turns (docket, speaker);
"""


@lru_cache(maxsize=1)
def embedder() -> TextEmbedding:
    return TextEmbedding(EMBED_MODEL)


def ensure_schema() -> None:
    with connect() as conn:
        conn.execute(SCHEMA)


def load_turns(docket: str, term: int = 2024) -> list[dict]:
    with (aligned_dir(term) / f"{docket}.jsonl").open(encoding="utf-8") as f:
        rows = [json.loads(x) for x in f]
    return [dict(r, seq=i) for i, r in enumerate(rows) if r["aligned"] and r["speaker"]]


def index_docket(docket: str, term: int = 2024) -> int:
    """(Re)index one docket's aligned turns. Returns the number of chunks."""
    ensure_schema()
    turns = load_turns(docket, term)
    vectors = list(embedder().passage_embed([t["text"] for t in turns]))
    with connect() as conn:
        register_vector(conn)
        with conn.transaction():
            conn.execute("DELETE FROM turns WHERE docket = %s", (docket,))
            with conn.cursor() as cur:
                cur.executemany(
                    """INSERT INTO turns (turn_id, docket, seq, speaker, role, side, start_s,
                       stop_s, page_start, line_start, page_end, line_end, text, embedding)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    [
                        (
                            t["turn_id"],
                            docket,
                            t["seq"],
                            t["speaker"],
                            t["role"],
                            t["side"],
                            t["start"],
                            t["stop"],
                            t["page_start"],
                            t["line_start"],
                            t["page_end"],
                            t["line_end"],
                            t["text"],
                            np.asarray(v, dtype=np.float32),
                        )
                        for t, v in zip(turns, vectors, strict=True)
                    ],
                )
    return len(turns)


COLUMNS = (
    "turn_id, docket, seq, speaker, role, side, start_s, stop_s, page_start, line_start, "
    "page_end, line_end, text"
)


def _row(r: tuple) -> dict:
    return dict(zip([c.strip() for c in COLUMNS.split(",")], r, strict=True))


def speaker_turns(docket: str, speaker: str) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            f"SELECT {COLUMNS} FROM turns WHERE docket=%s AND speaker=%s ORDER BY seq",
            (docket, speaker),
        ).fetchall()
    return [_row(r) for r in rows]


def docket_turns(docket: str) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            f"SELECT {COLUMNS} FROM turns WHERE docket=%s ORDER BY seq", (docket,)
        ).fetchall()
    return [_row(r) for r in rows]


def get_turns(turn_ids: list[str]) -> dict[str, dict]:
    with connect() as conn:
        rows = conn.execute(
            f"SELECT {COLUMNS} FROM turns WHERE turn_id = ANY(%s)", (turn_ids,)
        ).fetchall()
    return {r[0]: _row(r) for r in rows}


def speakers(docket: str) -> list[tuple[str, str, str | None, int]]:
    """(speaker, role, side, n_turns) in order of first appearance."""
    with connect() as conn:
        rows = conn.execute(
            """SELECT speaker, role, max(side), count(*), min(seq) FROM turns
               WHERE docket=%s GROUP BY speaker, role ORDER BY min(seq)""",
            (docket,),
        ).fetchall()
    return [(s, r, side, n) for s, r, side, n, _ in rows]
