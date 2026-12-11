"""Narrow a verified quote to the PDF page:line range it sits on.

The quote's normalised words are searched (contiguously) in the PDF words of the cited turn's
page:line range, speaker labels excluded. If not found (Oyez and the official transcript differ
slightly), the turn's whole range is used and marked precision = "turn".
"""

from __future__ import annotations

import json
from functools import lru_cache

from sem.ingest.align import normalise, spoken_text
from sem.paths import transcripts_dir


@lru_cache(maxsize=8)
def _lines(docket: str, term: int) -> tuple[dict, ...]:
    with (transcripts_dir(term) / f"{docket}.jsonl").open(encoding="utf-8") as f:
        return tuple(json.loads(x) for x in f)


def quote_location(docket: str, span: str, turn: dict, term: int = 2024) -> dict:
    lo = (turn["page_start"], turn["line_start"])
    hi = (turn["page_end"], turn["line_end"])
    words, locs = [], []
    for ln in _lines(docket, term):
        if lo <= (ln["page"], ln["line"]) <= hi:
            for w in normalise(spoken_text(ln["text"])):
                words.append(w)
                locs.append((ln["page"], ln["line"]))
    q = normalise(span)
    for s in range(len(words) - len(q) + 1):
        if q and words[s : s + len(q)] == q:
            (ps, ls), (pe, le) = locs[s], locs[s + len(q) - 1]
            return {
                "page_start": ps,
                "line_start": ls,
                "page_end": pe,
                "line_end": le,
                "precision": "quote",
            }
    return {
        "page_start": lo[0],
        "line_start": lo[1],
        "page_end": hi[0],
        "line_end": hi[1],
        "precision": "turn",
    }
