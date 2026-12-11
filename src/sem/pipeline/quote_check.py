"""Deterministic quote check: the quote must be in the cited turn, by the claimed speaker.

Order: exact (whitespace and typographic quotes normalised) -> normalised token match (lowercase,
alphanumeric tokens) -> fuzzy (rapidfuzz partial ratio over normalised tokens, >= FUZZY_MIN).
On success the verbatim span of the turn text is returned; that span, not the model's quote, is
what the map displays.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass

from rapidfuzz import fuzz

FUZZY_MIN = 92.0
MIN_TOKENS = 3

_TOKEN = re.compile(r"[A-Za-z0-9]+(?:['’][A-Za-z]+)?")
_WS = re.compile(r"\s+")
_TYPO = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "—": "--"})


@dataclass
class QuoteCheck:
    passed: bool
    method: str | None  # exact | normalized | fuzzy | None
    score: float
    span: str | None  # verbatim text from the turn
    reason: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def _clean(s: str) -> str:
    return _WS.sub(" ", s.translate(_TYPO)).strip().strip('"').strip()


def _tokens(s: str) -> list[tuple[str, int, int]]:
    return [(m.group().lower().replace("'", ""), m.start(), m.end()) for m in _TOKEN.finditer(s)]


def check_quote(quote: str, turn_text: str) -> QuoteCheck:
    q, t = _clean(quote), _clean(turn_text)
    q_tok, t_tok = _tokens(q), _tokens(t)
    if len(q_tok) < MIN_TOKENS:
        return QuoteCheck(False, None, 0.0, None, f"quote shorter than {MIN_TOKENS} words")

    i = t.find(q)
    if i >= 0:
        return QuoteCheck(True, "exact", 100.0, t[i : i + len(q)])

    qw, tw = [x[0] for x in q_tok], [x[0] for x in t_tok]
    for s in range(len(tw) - len(qw) + 1):
        if tw[s : s + len(qw)] == qw:
            return QuoteCheck(True, "normalized", 100.0, t[t_tok[s][1] : t_tok[s + len(qw) - 1][2]])

    q_str, t_str = " ".join(qw), " ".join(tw)
    starts, pos = [], 0
    for w in tw:
        starts.append(pos)
        pos += len(w) + 1
    al = fuzz.partial_ratio_alignment(q_str, t_str)
    if al is None or al.score < FUZZY_MIN:
        score = al.score if al else 0.0
        return QuoteCheck(False, None, round(score, 1), None, "quote not found in cited turn")
    first = max(i for i, st in enumerate(starts) if st <= al.dest_start)
    last = max(i for i, st in enumerate(starts) if st < al.dest_end)
    return QuoteCheck(True, "fuzzy", round(al.score, 1), t[t_tok[first][1] : t_tok[last][2]])


def check_claim(claim: dict, turns: dict[str, dict], retrieved: set[str]) -> QuoteCheck:
    """Full deterministic check for one extracted claim."""
    tid = claim["turn_id"]
    if tid not in retrieved:
        return QuoteCheck(False, None, 0.0, None, "cited turn was not in the retrieved set")
    turn = turns.get(tid)
    if turn is None:
        return QuoteCheck(False, None, 0.0, None, "cited turn does not exist")
    if turn["speaker"] != claim["speaker"]:
        return QuoteCheck(
            False, None, 0.0, None, f"cited turn is by {turn['speaker']}, not {claim['speaker']}"
        )
    return check_quote(claim["quote"], turn["text"])
