"""Hybrid retrieval within one speaker's turns: BM25 + pgvector cosine, fused with reciprocal
rank fusion (RRF), then reranked with a cross-encoder. Extraction sees only the turns returned.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from fastembed.rerank.cross_encoder import TextCrossEncoder
from pgvector.psycopg import register_vector
from rank_bm25 import BM25Okapi

from sem.db import connect
from sem.index.store import COLUMNS, _row, embedder

RERANK_MODEL = "Xenova/ms-marco-MiniLM-L-6-v2"
RRF_K = 60
CANDIDATES = 40
MIN_WORDS = 4  # turns shorter than this ("Thank you.", "Yes.") carry no position

_TOKEN = re.compile(r"[a-z0-9]+")


@lru_cache(maxsize=1)
def reranker() -> TextCrossEncoder:
    return TextCrossEncoder(RERANK_MODEL)


@dataclass
class Hit:
    turn: dict
    bm25_rank: int | None
    vector_rank: int | None
    rrf: float
    rerank: float


def _tokens(text: str) -> list[str]:
    return _TOKEN.findall(text.lower())


def retrieve(docket: str, speaker: str | list[str] | None, query: str, k: int = 20) -> list[Hit]:
    """Top-k turns for `query` within one speaker, a list of speakers, or (None) the whole case."""
    speakers = [speaker] if isinstance(speaker, str) else speaker
    where, args = ("AND speaker = ANY(%s)", [speakers]) if speakers is not None else ("", [])
    with connect() as conn:
        register_vector(conn)
        rows = conn.execute(
            f"SELECT {COLUMNS} FROM turns WHERE docket=%s {where} ORDER BY seq",
            (docket, *args),
        ).fetchall()
        turns = [t for t in map(_row, rows) if len(t["text"].split()) >= MIN_WORDS]
        if not turns:
            return []
        qvec = np.asarray(next(iter(embedder().query_embed([query]))), dtype=np.float32)
        vec_ids = [
            r[0]
            for r in conn.execute(
                f"""SELECT turn_id FROM turns WHERE docket=%s {where}
                   ORDER BY embedding <=> %s LIMIT %s""",
                (docket, *args, qvec, len(rows)),
            ).fetchall()
        ]
    ids = {t["turn_id"] for t in turns}
    vec_rank = {tid: i for i, tid in enumerate(t for t in vec_ids if t in ids)}

    bm25 = BM25Okapi([_tokens(t["text"]) for t in turns])
    scores = bm25.get_scores(_tokens(query))
    order = sorted(range(len(turns)), key=lambda i: -scores[i])
    bm_rank = {turns[i]["turn_id"]: r for r, i in enumerate(order)}

    def rrf(tid: str) -> float:
        return 1 / (RRF_K + bm_rank[tid] + 1) + 1 / (RRF_K + vec_rank.get(tid, len(turns)) + 1)

    candidates = sorted(turns, key=lambda t: -rrf(t["turn_id"]))[:CANDIDATES]
    scores_rr = list(reranker().rerank(query, [t["text"] for t in candidates]))
    hits = [
        Hit(t, bm_rank[t["turn_id"]], vec_rank.get(t["turn_id"]), rrf(t["turn_id"]), float(s))
        for t, s in zip(candidates, scores_rr, strict=True)
    ]
    hits.sort(key=lambda h: -h.rerank)
    top = hits[:k]
    top.sort(key=lambda h: h.turn["seq"])  # transcript order for the extractor
    return top
