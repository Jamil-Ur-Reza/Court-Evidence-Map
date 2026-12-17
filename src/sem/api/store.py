"""Read-only view of the published case maps, shared by the FastAPI app and the MCP server.

Source: the Task 9 full run (data/processed/test_runs/test-v1/<docket>.json). Only claims with
status "kept" are shown: refused claims stay in the audit log and the run state, never here.
Every claim carries its quote, page:line cite and a link to that page of the official PDF.
Votes come from SCDB (data/processed/votes_2024.json) and are shown apart from the inferred lean.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache

from sem.ingest.votes import vote_sides
from sem.paths import PROCESSED, ROOT

TERM = 2024
# Same paths as sem.pipeline.full_run (not imported: it pulls in LangGraph and the index).
RUN_ID = "test-v1"
CASES_FILE = PROCESSED / f"test_cases_{TERM}.json"
STATE_DIR = PROCESSED / "test_runs" / RUN_ID


class NotFound(LookupError):
    pass


@lru_cache(maxsize=1)
def dockets() -> tuple[str, ...]:
    test = json.loads(CASES_FILE.read_text("utf-8"))["test"]
    return tuple(d for d in test if (STATE_DIR / f"{d}.json").exists())


@lru_cache(maxsize=64)
def _state(docket: str) -> dict:
    if docket not in dockets():
        raise NotFound(f"unknown docket {docket!r}; see list_cases")
    return json.loads((STATE_DIR / f"{docket}.json").read_text("utf-8"))


# Claim ids the synthesis model sometimes writes into prose, e.g. "[23-1039:elena-kagan:2]" or
# "| 23-1300:ketanji-brown-jackson:2, ..."; the ids are kept in lean_claim_ids / claim_ids.
_ID_BRACKET = re.compile(r"\s*\[[^\[\]]*:\d+\]")
_ID_BARE = re.compile(r"\s*\|?\s*(?:[0-9A-Za-z]+-[0-9A-Za-z]+:[a-z0-9-]+:\d+,?\s*)+(?=$|[.;)])")
# A repetition loop ("precedent to cite precedent to cite ...") marks degenerate model output.
_LOOP = re.compile(r"(.{3,40}?)(?:\s*\1){3,}", re.S)
WITHHELD = "Rationale withheld: the model's text was malformed (a repetition loop)."


def _prose(s: str) -> str:
    return _ID_BARE.sub("", _ID_BRACKET.sub("", s)).strip()


def _degenerate(s: str) -> bool:
    return bool(_LOOP.search(s))


def _mmss(s: float | None) -> str | None:
    if s is None:
        return None
    return f"{int(s // 60)}:{int(s % 60):02d}"


def _claim(c: dict, pdf_url: str) -> dict:
    cite = c["cite"]
    loc = f"{cite['page_start']}:{cite['line_start']}"
    if (cite["page_end"], cite["line_end"]) != (cite["page_start"], cite["line_start"]):
        loc += f"-{cite['page_end']}:{cite['line_end']}"
    return {
        "claim_id": c["claim_id"],
        "speaker": c["speaker"],
        "role": c["role"],
        "stance": c["stance"],
        "claim": c["claim"],
        "quote": c["quote_check"]["span"] or c["quote"],
        "turn_id": c["turn_id"],
        "addressed_to": (c.get("addressed_to") or {}).get("speaker"),
        "page_line": loc,
        "pdf_link": f"{pdf_url}#page={cite['page_start']}",
        "audio_at": _mmss(cite.get("start_s")),
        "quote_check": c["quote_check"]["method"],
        "verifier": c["verifier"]["label"],
    }


def _case_summary(docket: str) -> dict:
    s = _state(docket)
    info = s["info"]
    kept = [c for c in s["claims"] if c["status"] == "kept"]
    return {
        "docket": docket,
        "case_name": info["case_name"],
        "argued": info["argued"],
        "question": info["question"],
        "petitioner": info["first_party"],
        "respondent": info["second_party"],
        "claims_published": len(kept),
        "claims_refused": len(s["claims"]) - len(kept),
    }


def list_cases() -> list[dict]:
    return [_case_summary(d) for d in dockets()]


def case_map(docket: str) -> dict:
    s = _state(docket)
    info = s["info"]
    claims = [_claim(c, info["pdf_url"]) for c in s["claims"] if c["status"] == "kept"]
    by_id = {c["claim_id"]: c for c in claims}
    votes = vote_sides(docket, TERM)

    advocates: dict[str, dict] = {}
    for c in claims:
        if c["role"] == "advocate":
            a = advocates.setdefault(c["speaker"], {"speaker": c["speaker"], "claims": []})
            a["claims"].append(c)
    for a in advocates.values():
        stances = {c["stance"] for c in a["claims"]} - {"neutral"}
        a["side"] = next(iter(stances)).removeprefix("favors_") if len(stances) == 1 else None

    justices = []
    for name, p in s["positions"].items():
        pos = p["position"]
        own = [c for c in claims if c["speaker"] == name]
        vote = votes.get(name) or {}
        bad = _degenerate(pos["rationale"])  # shown text is never rewritten
        justices.append(
            {
                "speaker": name,
                "lean": pos["lean"],
                "confidence": pos["confidence"],
                "rationale": WITHHELD if bad else _prose(pos["rationale"]),
                "rationale_withheld": bad,
                "lean_claim_ids": [i for i in pos["lean_claim_ids"] if i in by_id],
                "concerns": [
                    {
                        "summary": _prose(k["summary"]),
                        "claim_ids": [i for i in k["claim_ids"] if i in by_id],
                    }
                    for k in pos["concerns"]
                ],
                "claims": own,
                "scdb_vote": vote.get("side"),
            }
        )
    return {
        **_case_summary(docket),
        "pdf_url": info["pdf_url"],
        "oyez_url": info["oyez_url"],
        "run_id": RUN_ID,
        "advocates": list(advocates.values()),
        "justices": justices,
        "note": (
            "Every claim quotes the transcript turn it rests on; the quote passed a deterministic "
            "check against that turn and an LLM verifier. Lean is inferred from questions at "
            "argument, a weak signal of the vote; scdb_vote is the recorded vote (SCDB)."
        ),
    }


def _norm(s: str) -> str:
    return re.sub(r"[^a-z ]", "", s.lower().replace(", jr.", "")).strip()


def speaker_positions(docket: str, speaker: str) -> dict:
    """One speaker's published claims (and, for a justice, concerns and lean). The name may be a
    full name, a last name, or "Chief Justice"."""
    m = case_map(docket)
    people = m["justices"] + m["advocates"]
    q = _norm(speaker).removeprefix("justice ").strip()
    if q in ("chief justice", "the chief justice", "chief", "roberts"):
        q = "roberts"
    hits = [p for p in people if _norm(p["speaker"]) == q] or [
        p for p in people if q and q in _norm(p["speaker"]).split()
    ]
    if len(hits) != 1:
        names = [p["speaker"] for p in people]
        why = "matches several speakers" if hits else "matches no speaker with published claims"
        raise NotFound(f"{speaker!r} {why} in {docket}; speakers: {names}")
    return {"docket": docket, "case_name": m["case_name"], **hits[0]}


# One audit run per ask prompt: the run config records the prompt hash.
ASK_RUN_ID = "api-ask-v2"


@lru_cache(maxsize=1)
def _audit_run() -> None:
    """Register the API's audit run once per process (audit_asks rows reference it)."""
    from sem.audit import log as audit
    from sem.pipeline import ask as A

    if ASK_RUN_ID != f"api-{A.ASK_PROMPT}":
        raise RuntimeError(f"ASK_RUN_ID {ASK_RUN_ID} does not match ask prompt {A.ASK_PROMPT}")
    audit.ensure_schema()
    audit.log_run(
        ASK_RUN_ID,
        {
            "kind": "ask_with_citations via API / MCP",
            "prompts": {A.ASK_PROMPT: A.P.PROMPTS[A.ASK_PROMPT].hash},
            "verify": {A.VERIFY_PROMPT: A.P.PROMPTS[A.VERIFY_PROMPT].hash},
            "top_k": A.TOP_K,
        },
    )


def _shown(rec: dict, info: dict) -> list[dict]:
    """The statements of an ask/chat record that may be shown: passed the quote check and the
    verifier, each with its quote and cite."""
    shown = []
    for s in rec["statements"]:
        if s["status"] != "kept":
            continue
        c = s["cite"]
        loc = f"{c['page_start']}:{c['line_start']}"
        if (c["page_end"], c["line_end"]) != (c["page_start"], c["line_start"]):
            loc += f"-{c['page_end']}:{c['line_end']}"
        shown.append(
            {
                "statement": s["statement"],
                "quote": s["quote_check"]["span"] or s["quote"],
                "speaker": s["speaker"],
                "turn_id": s["turn_id"],
                "page_line": loc,
                "pdf_link": f"{info['pdf_url']}#page={c['page_start']}",
                "audio_at": _mmss(c.get("start_s")),
                "verifier": s["verifier"]["label"],
            }
        )
    return shown


def ask(docket: str, question: str) -> dict:
    """ask_with_citations, logged to the audit log, reduced to what may be shown: only statements
    that passed the quote check and the verifier, each with its quote and cite."""
    from sem.audit import log as audit
    from sem.pipeline.ask import ask_with_citations

    info = _state(docket)["info"]
    question = question.strip()
    if not question:
        raise ValueError("empty question")
    rec = ask_with_citations(docket, question, TERM)
    _audit_run()
    audit.log_ask(ASK_RUN_ID, rec)
    shown = _shown(rec, info)
    return {
        "docket": docket,
        "question": question,
        "status": rec["status"],
        "refusal_reason": rec["refusal_reason"],
        "statements": shown,
        "statements_dropped": len(rec["statements"]) - len(shown),
        "model": rec["model"],
        "prompts": rec["prompts"],
    }


CHAT_RUN_ID = "api-chat-v3"
MAX_HISTORY = 3


@lru_cache(maxsize=1)
def _chat_audit_run() -> None:
    from sem.audit import log as audit
    from sem.pipeline import chat as C

    if CHAT_RUN_ID != f"api-{C.CHAT_PROMPT}":
        raise RuntimeError(f"CHAT_RUN_ID {CHAT_RUN_ID} does not match chat prompt {C.CHAT_PROMPT}")
    audit.ensure_schema()
    audit.log_run(
        CHAT_RUN_ID,
        {
            "kind": "case chat via API",
            "prompts": {C.CHAT_PROMPT: C.P.PROMPTS[C.CHAT_PROMPT].hash},
            "verify": {C.VERIFY_PROMPT: C.P.PROMPTS[C.VERIFY_PROMPT].hash},
            "top_k": C.TOP_K,
            "model": C.route()["model"],
        },
    )


def chat(docket: str, question: str, history: list[dict] | None = None) -> dict:
    """One turn of the case chat (sem.pipeline.chat), audited, reduced to what may be shown.
    history: earlier exchanges as returned here ({"question", "answer"}), oldest first."""
    from sem.audit import log as audit
    from sem.pipeline import chat as C

    state = _state(docket)
    question = question.strip()
    if not question:
        raise ValueError("empty question")
    hist = [
        {"question": str(h.get("question", ""))[:500], "answer": str(h.get("answer", ""))[:3000]}
        for h in (history or [])[-MAX_HISTORY:]
    ]
    rec = C.chat(docket, question, hist, state, TERM)
    _chat_audit_run()
    audit.log_ask(CHAT_RUN_ID, rec)
    shown = _shown(rec, state["info"])
    return {
        "docket": docket,
        "question": question,
        "status": rec["status"],
        "refusal_reason": rec["refusal_reason"],
        "statements": shown,
        "statements_dropped": len(rec["statements"]) - len(shown),
        "answer_text": " ".join(x["statement"] for x in shown),
        "model": rec["model"],
        "prompts": rec["prompts"],
    }


METRICS_FILE = ROOT / "reports" / "eval" / "metrics.json"


def eval_summary() -> dict:
    """Headline evaluation numbers, read from the eval report metrics (sem.eval.report), so the
    site shows the same figures as reports/eval.md and never a hand-typed copy."""
    if not METRICS_FILE.exists():
        raise NotFound("no evaluation metrics; run: uv run python -m sem.eval.run")
    m = json.loads(METRICS_FILE.read_text("utf-8"))
    c, cr, lp, r, f = (
        m["claims"],
        m["citation_recall"],
        m["lean"]["pipeline"],
        m["refusal"],
        m["faithfulness"],
    )
    return {
        "cases": m["test_cases"],
        "model": m["model"],
        "claims_extracted": c["claims"],
        "claims_published": c["kept"],
        "claims_refused": c["refused"],
        "refused_by_quote_check": c["refusal_reasons"].get("quote check", 0),
        "refused_by_verifier": c["refusal_reasons"].get("verifier", 0),
        "quote_valid_before_check": c["quote_valid_before"],
        "quote_valid_published": c["quote_valid_after"],
        "verifier_supported_share": c["verifier_supported_share_of_kept"],
        "verifier_partial": c["verifier"].get("partial", 0),
        "citation_recall": cr["recall_turn"],
        "gold_claims": cr["gold_claims"],
        "gold_cases": cr["gold_cases"],
        "gold_reviewed": set(cr["gold_status"]) == {"reviewed"},
        "lean_coverage": lp["coverage"],
        "lean_agreement": lp["agreement"],
        "lean_majority_baseline": m["lean_majority"]["agreement"],
        "faithfulness": {k: f[k]["lenient"] for k in ("pipeline", "a", "b") if k in f},
        "refusal_precision": r["precision"],
        "refusal_recall": r["recall"],
        "answered_rate": r["answered_rate"],
        "trick_questions": r["n_trick"],
        "answerable_questions": r["n_answerable"],
        "hand_check": m["calibration"].get("status"),
        "usd_per_case_paid_estimate": m["cost"]["pipeline"]["usd_per_case_paid_estimate"],
        "chat": _chat_summary(m.get("chat") or {}),
    }


def _chat_summary(ch: dict) -> dict | None:
    t = ch.get("test")
    if not t:
        return None
    keys = ("turns", "answered_rate", "trick_refused", "followup_trick_refused", "statements_kept")
    return {
        "prompt": ch["prompt"],
        **{k: t[k] for k in keys},
        "both_sides": t.get("check_both_sides"),
    }
