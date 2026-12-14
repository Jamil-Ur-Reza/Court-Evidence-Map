"""Answer a question about one argument with quoted, checked, verified statements, or refuse.

    uv run python -m sem.pipeline.ask 23-477 "What did Justice Kagan ask about rational basis?"

Steps: speaker filter (a justice or advocate named in the question; a named justice with no turns
in the argument is refused without an LLM call) -> hybrid retrieval over the case's turns ->
answer by forced tool call (ask-v1) -> deterministic quote check of every statement against its
cited turn -> verifier (verify-v1, sees only statement + quote). A statement that fails either
check is dropped; the answer is refused if the model says the turns do not answer the question
or no statement survives.
"""

from __future__ import annotations

import re
import sys
from datetime import UTC, datetime

from sem.index import store
from sem.index.retrieve import retrieve
from sem.ingest.votes import vote_sides
from sem.llm import call_tool, default_model
from sem.pipeline import prompts as P
from sem.pipeline.case_info import case_info, parties_line
from sem.pipeline.quote_check import check_quote
from sem.pipeline.schemas import Answer, AnswerV2, Verdict

# ask-v2 since 2026-12-13 (dev comparison in reports/dev/decisions.md); ask-v1 still replays.
ASK_PROMPT = "ask-v2"
# Answer schema per ask prompt: v2 puts the reason before the answerable decision.
SCHEMAS = {"ask-v1": Answer, "ask-v2": AnswerV2}
VERIFY_PROMPT = "verify-v1"
TOP_K = 10


def last_name(name: str) -> str:
    return name.replace(", Jr.", "").split()[-1]


def named_speakers(question: str, docket: str, term: int) -> tuple[list[str], list[str]]:
    """(speakers with turns named in the question, named justices with no turns)."""
    present = {s for s, r, _, _ in store.speakers(docket) if r in ("justice", "advocate")}
    justices = set(vote_sides(docket, term)) | {
        s for s, r, _, _ in store.speakers(docket) if r == "justice"
    }
    named = {
        n for n in present | justices if re.search(rf"\b{re.escape(last_name(n))}\b", question)
    }
    if re.search(r"\bChief Justice\b", question):
        named |= {n for n in present | justices if last_name(n) == "Roberts"}
    return sorted(named & present), sorted(named - present)


def _meta(r) -> dict:
    return {
        "model": r.model,
        "provider": r.provider,
        "request_hash": r.request_hash,
        "cached": r.cached,
        "usage": r.usage,
    }


def ask_with_citations(
    docket: str, question: str, term: int = 2024, prompt: str = ASK_PROMPT
) -> dict:
    info = case_info(docket, term)
    ask_p, ver_p = P.PROMPTS[prompt], P.PROMPTS[VERIFY_PROMPT]
    rec = {
        "docket": docket,
        "term": term,
        "question": question,
        "prompts": {prompt: ask_p.hash, VERIFY_PROMPT: ver_p.hash},
        "model": default_model(),
        "created_at": datetime.now(UTC).isoformat(),
        "statements": [],
    }
    speakers, absent = named_speakers(question, docket, term)
    rec["speaker_filter"] = speakers or None
    if absent and not speakers:
        names = ", ".join(absent)
        return {
            **rec,
            "status": "refused",
            "refusal_reason": f"no turns by {names} in this argument",
        }

    turns = [h.turn for h in retrieve(docket, speakers or None, question, k=TOP_K)]
    rec["retrieval_set"] = [t["turn_id"] for t in turns]
    if not turns:
        return {**rec, "status": "refused", "refusal_reason": "no turns retrieved"}
    user = ask_p.user.format(
        case_name=info["case_name"],
        docket=docket,
        parties=parties_line(info),
        question=question,
        turns="\n\n".join(
            f"Turn T{i} ({t['speaker']}, {t['role']}): {t['text']}" for i, t in enumerate(turns, 1)
        ),
    )
    r = call_tool(
        ask_p.system, user, "record_answer", "Record the answer.", SCHEMAS[prompt], max_tokens=3000
    )
    rec["answer"] = {**r.parsed.model_dump(), **_meta(r)}
    labels = {f"T{i}": t for i, t in enumerate(turns, 1)}
    for s in r.parsed.statements if r.parsed.answerable else []:
        turn = labels.get(s.turn_id.strip().strip("[]").strip().upper())
        st = {**s.model_dump(), "turn_id": turn["turn_id"] if turn else s.turn_id}
        if turn is None:
            st.update(status="refused", refusal_reason="cited turn was not in the retrieved set")
            rec["statements"].append(st)
            continue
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


if __name__ == "__main__":
    import json

    print(json.dumps(ask_with_citations(sys.argv[1], sys.argv[2]), indent=1, ensure_ascii=False))
