"""A conversation about one argument: every sentence quotes the map or the transcript, or it is cut.

    uv run python -m sem.pipeline.chat 23-1122 "What was this case about?"

ask_with_citations answers from ~10 retrieved turns only, so broad questions ("what was this case
about?", "which justices seemed skeptical of Texas?") and follow-ups ("and the other side?")
failed. chat gives the model two kinds of evidence:

- E-items: the case's published map points (each already quote-checked and verified in the run),
  with speaker, stance and quote;
- T-items: transcript turns retrieved for the question (the previous question is added to the
  retrieval query, so follow-ups find their turns);

plus the last few exchanges, only to resolve follow-ups. Every statement must quote one item. The
quote is checked by code against the full text of that item's turn, then verify-v1 judges it.
A statement that fails either check is dropped; the answer is refused if the model says the
evidence does not answer the question, or if no statement survives.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

from sem.index import store
from sem.index.retrieve import retrieve
from sem.llm import LONG_PROVIDER, call_tool, default_model, long_context_model
from sem.pipeline import prompts as P
from sem.pipeline.ask import VERIFY_PROMPT, _meta, named_speakers
from sem.pipeline.case_info import case_info, parties_line
from sem.pipeline.quote_check import check_quote
from sem.pipeline.schemas import ChatAnswer, Verdict

CHAT_PROMPT = "chat-v3"  # since 2026-12-15; chat-v1 and chat-v2 still replay
TOP_K = 8
HISTORY_TURNS = 3  # earlier exchanges shown to the model, to resolve follow-ups
MAX_STATEMENTS = 6


def route() -> dict:
    """Model route for the chat call. The prompt carries the whole map (~6-9k tokens), past what
    the free tier allows per minute for back-to-back questions, so chat defaults to the paid
    providers of the same model (sem.llm.LONG_PROVIDER). CHAT_ROUTE=free uses the free tier."""
    if os.environ.get("CHAT_ROUTE", "paid").lower() == "free":
        return {"model": default_model(), "provider": None}
    return {"model": long_context_model(), "provider": LONG_PROVIDER}


def map_points(state: dict) -> list[dict]:
    """Published claims of a run state, grouped by speaker (justices first, then advocates)."""
    kept = [c for c in state["claims"] if c["status"] == "kept"]
    order = {"justice": 0, "advocate": 1}
    return sorted(kept, key=lambda c: (order.get(c["role"], 2), c["speaker"]))


def _point_line(i: int, c: dict) -> str:
    stance = c["stance"].replace("favors_", "favors the ").replace("_", " ")
    to = c.get("addressed_to") or {}
    to = f", to {to['speaker']}" if to.get("speaker") else ""
    span = c["quote_check"]["span"]
    return f'E{i} ({c["speaker"]}, {c["role"]}{to}; {stance}): {c["claim"]} Quote: "{span}"'


def _history_text(history: list[dict]) -> str:
    if not history:
        return "(none: this is the first question)"
    lines = []
    for h in history[-HISTORY_TURNS:]:
        lines.append(f"User: {h['question']}")
        lines.append(f"Assistant: {h.get('answer') or '(no answer: not backed by the transcript)'}")
    return "\n".join(lines)


def chat(
    docket: str,
    question: str,
    history: list[dict] | None = None,
    state: dict | None = None,
    term: int = 2024,
    prompt: str = CHAT_PROMPT,
) -> dict:
    """One turn of conversation. history: earlier exchanges, oldest first, each
    {"question": str, "answer": str} (the shown answer text). state: the case's run state (its
    published claims become the E-items)."""
    history = history or []
    if state is None:
        raise ValueError("chat needs the case's run state (its published map points)")
    info = case_info(docket, term)
    chat_p, ver_p = P.PROMPTS[prompt], P.PROMPTS[VERIFY_PROMPT]
    r_cfg = route()
    rec = {
        "docket": docket,
        "term": term,
        "question": question,
        "history": history[-HISTORY_TURNS:],
        "prompts": {prompt: chat_p.hash, VERIFY_PROMPT: ver_p.hash},
        "model": r_cfg["model"],
        "created_at": datetime.now(UTC).isoformat(),
        "statements": [],
    }
    speakers, absent = named_speakers(question, docket, term)
    if absent and not speakers:
        names = ", ".join(absent)
        return {
            **rec,
            "status": "refused",
            "refusal_reason": f"no turns by {names} in this argument",
        }

    points = map_points(state)
    query = f"{history[-1]['question']} {question}" if history else question
    turns = [h.turn for h in retrieve(docket, speakers or None, query, k=TOP_K)]
    rec["evidence"] = {
        "points": [c["claim_id"] for c in points],
        "turns": [t["turn_id"] for t in turns],
        "retrieval_query": query,
        "speaker_filter": speakers or None,
    }
    user = chat_p.user.format(
        case_name=info["case_name"],
        docket=docket,
        parties=parties_line(info),
        history=_history_text(history),
        question=question,
        points="\n".join(_point_line(i, c) for i, c in enumerate(points, 1)) or "(none)",
        turns="\n\n".join(
            f"T{i} ({t['speaker']}, {t['role']}): {t['text']}" for i, t in enumerate(turns, 1)
        )
        or "(none)",
    )
    r = call_tool(
        chat_p.system,
        user,
        "record_answer",
        "Record the answer.",
        ChatAnswer,
        model=r_cfg["model"],
        provider=r_cfg["provider"],
        max_tokens=4000,
    )
    rec["answer"] = {**r.parsed.model_dump(), **_meta(r)}

    # label -> the turn the quote must come from (an E-item's claim turn, or a T-item)
    point_turns = store.get_turns([c["turn_id"] for c in points])
    labels: dict[str, tuple[dict, str | None]] = {}
    for i, c in enumerate(points, 1):
        if c["turn_id"] in point_turns:
            labels[f"E{i}"] = (point_turns[c["turn_id"]], c["claim_id"])
    for i, t in enumerate(turns, 1):
        labels[f"T{i}"] = (t, None)

    for s in (r.parsed.statements if r.parsed.answerable else [])[:MAX_STATEMENTS]:
        label = s.source.strip().strip("[]").strip().upper()
        turn, claim_id = labels.get(label, (None, None))
        st = {**s.model_dump(), "source": label, "claim_id": claim_id}
        if turn is None:
            st.update(status="refused", refusal_reason="cited item was not in the evidence")
            rec["statements"].append(st)
            continue
        st["turn_id"] = turn["turn_id"]
        qc = check_quote(s.quote, turn["text"])
        st["quote_check"] = qc.to_dict()
        if not qc.passed:
            st.update(status="refused", refusal_reason=f"quote check: {qc.reason}")
            rec["statements"].append(st)
            continue
        v = call_tool(
            ver_p.system,
            ver_p.user.format(claim=s.statement, quote=qc.span),
            "record_verdict",
            "Record the verdict.",
            Verdict,
            model=r_cfg["model"],
            provider=r_cfg["provider"],
            max_tokens=2000,
        )
        st["verifier"] = {**v.parsed.model_dump(), **_meta(v)}
        st["speaker"] = turn["speaker"]
        st["cite"] = {
            k: turn[k] for k in ("page_start", "line_start", "page_end", "line_end", "start_s")
        }
        if v.parsed.label == "unsupported":
            st.update(status="refused", refusal_reason="verifier: unsupported")
        else:
            st["status"] = "kept"
        rec["statements"].append(st)

    kept = [s for s in rec["statements"] if s["status"] == "kept"]
    if not r.parsed.answerable:
        return {**rec, "status": "refused", "refusal_reason": f"model: {r.parsed.reason}"}
    if not kept:
        return {**rec, "status": "refused", "refusal_reason": "no statement passed the checks"}
    return {**rec, "status": "answered", "refusal_reason": None}


def answer_text(rec: dict) -> str:
    """The shown answer as plain text, for the next turn's history."""
    if rec["status"] != "answered":
        return ""
    return " ".join(s["statement"] for s in rec["statements"] if s["status"] == "kept")


if __name__ == "__main__":
    from sem.pipeline.full_run import STATE_DIR

    d, q = sys.argv[1], sys.argv[2]
    st = json.loads(Path(STATE_DIR / f"{d}.json").read_text("utf-8"))
    print(json.dumps(chat(d, q, state=st), indent=1, ensure_ascii=False))
