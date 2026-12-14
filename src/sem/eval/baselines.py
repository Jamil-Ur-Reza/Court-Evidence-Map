"""Task 11 baselines, run on the same 50 test cases as the pipeline.

(a) summarize: the whole transcript in one prompt, "summarize the argument" (no retrieval, no
    quotes, no checks).
(b) rag: standard RAG. The transcript is cut into fixed 250-word windows (50-word overlap) that
    ignore speaker turns, the top 16 windows by embedding similarity to the question presented are
    retrieved, and the model writes the map citing window ids (chunk-level citations, no quotes,
    no checks).

Both answer in the same shape (advocate arguments, justice concerns, lean), so faithfulness and
lean-vs-vote can be compared with the pipeline. Outputs: data/processed/eval/baselines/<a|b>/.
"""

from __future__ import annotations

import json
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from sem.index.store import embedder, load_turns
from sem.llm import LONG_PROVIDER, LLMError, call_tool, long_context_model
from sem.paths import PROCESSED, TEST_TERM
from sem.pipeline.case_info import case_info, parties_line
from sem.pipeline.prompts import prompt_hash

OUT_DIR = PROCESSED / "eval" / "baselines"
WINDOW, OVERLAP, TOP_K = 250, 50, 16
MAX_TOKENS = 16000

Lean = Literal["petitioner", "respondent", "unclear"]
Conf = Literal["low", "medium", "high"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Point(_Strict):
    speaker: str = Field(description="The speaker's full name.")
    claim: str = Field(description="One sentence: an argument or point the speaker made.")


class Justice(_Strict):
    justice: str = Field(description="The justice's name.")
    concerns: list[str] = Field(description="1 to 4 concerns, one sentence each.")
    lean: Lean
    confidence: Conf
    rationale: str = Field(description="One or two sentences explaining the lean.")


class Summary(_Strict):
    advocate_points: list[Point]
    justices: list[Justice]


class CitedPoint(Point):
    chunks: list[str] = Field(description="Ids of the excerpts this rests on, e.g. C3.")


class CitedConcern(_Strict):
    concern: str = Field(description="One sentence.")
    chunks: list[str] = Field(description="Ids of the excerpts this rests on, e.g. C3.")


class CitedJustice(_Strict):
    justice: str = Field(description="The justice's name.")
    concerns: list[CitedConcern] = Field(description="1 to 4 concerns.")
    lean: Lean
    confidence: Conf
    rationale: str = Field(description="One or two sentences explaining the lean.")


class CitedSummary(_Strict):
    advocate_points: list[CitedPoint]
    justices: list[CitedJustice]


TASK = """\
- For each advocate: their main arguments (up to 8 points per advocate).
- For each justice who spoke: 1 to 4 concerns raised, and the side their questions seem to favour
  at argument (petitioner, respondent or unclear) with a confidence."""

SUMMARIZE_SYSTEM = f"""\
You summarize a U.S. Supreme Court oral argument transcript.
{TASK}
Answer by calling the record_summary function."""

SUMMARIZE_USER = """\
Case: {case_name} (docket {docket})
{parties}
Question presented (Oyez): {question}

Transcript:

{transcript}"""

RAG_SYSTEM = f"""\
You summarize a U.S. Supreme Court oral argument from retrieved transcript excerpts.
{TASK}
Use only the excerpts. Cite the excerpt ids (e.g. C3) each point rests on.
Answer by calling the record_summary function."""

RAG_USER = """\
Case: {case_name} (docket {docket})
{parties}
Question presented (Oyez): {question}

Excerpts:

{excerpts}"""

PROMPTS = {
    "a": {"version": "baseline-summarize-v1", "system": SUMMARIZE_SYSTEM, "user": SUMMARIZE_USER},
    "b": {"version": "baseline-rag-v1", "system": RAG_SYSTEM, "user": RAG_USER},
}


def prompt_version(name: str) -> dict:
    p = PROMPTS[name]
    return {"version": p["version"], "hash": prompt_hash(p["version"], p["system"], p["user"])}


def transcript(docket: str, term: int = TEST_TERM) -> str:
    return "\n\n".join(f"{t['speaker']}: {t['text']}" for t in load_turns(docket, term))


def windows(docket: str, term: int = TEST_TERM) -> list[dict]:
    """Fixed word windows over the transcript, ignoring turn boundaries. Each window records the
    speakers whose words fall inside it (for checking chunk-level speaker attribution)."""
    words: list[tuple[str, str]] = []
    for t in load_turns(docket, term):
        label = f"{t['speaker']}:".split()
        words += [(w, t["speaker"]) for w in label + t["text"].split()]
    out, step = [], WINDOW - OVERLAP
    for i, start in enumerate(range(0, max(len(words) - OVERLAP, 1), step)):
        part = words[start : start + WINDOW]
        out.append(
            {
                "id": f"C{i + 1}",
                "text": " ".join(w for w, _ in part),
                "speakers": sorted({s for _, s in part}),
            }
        )
    return out


def rag_retrieve(docket: str, query: str, term: int = TEST_TERM) -> list[dict]:
    chunks = windows(docket, term)
    emb = embedder()
    q = np.asarray(next(iter(emb.query_embed([query]))))
    m = np.asarray(list(emb.passage_embed([c["text"] for c in chunks])))
    sims = m @ q / (np.linalg.norm(m, axis=1) * np.linalg.norm(q))
    top = sorted(np.argsort(-sims)[:TOP_K].tolist())  # transcript order
    return [{**chunks[i], "score": round(float(sims[i]), 4)} for i in top]


def run_case(name: str, docket: str, term: int = TEST_TERM) -> dict:
    info = case_info(docket, term)
    p = PROMPTS[name]
    fields = {
        "case_name": info["case_name"],
        "docket": docket,
        "parties": parties_line(info),
        "question": info["question"],
    }
    rec: dict = {"baseline": name, "docket": docket, "prompt": prompt_version(name)}
    if name == "a":
        user = p["user"].format(**fields, transcript=transcript(docket, term))
        schema: type[BaseModel] = Summary
    else:
        query = info["question"] or info["case_name"]
        chunks = rag_retrieve(docket, query, term)
        rec["retrieved"] = chunks
        user = p["user"].format(
            **fields, excerpts="\n\n".join(f"[{c['id']}] {c['text']}" for c in chunks)
        )
        schema = CitedSummary
    # Both baselines use the paid route (same Gemma weights, see sem.llm.LONG_PROVIDER):
    # (a) holds the whole transcript, past the free tier's 16k input-token cap, and the free
    # tier 503/504'd on 30 of 50 (b) calls; one route keeps the two baselines comparable.
    long = {"model": long_context_model(), "provider": LONG_PROVIDER}
    r = call_tool(
        p["system"],
        user,
        "record_summary",
        "Record the summary.",
        schema,
        max_tokens=MAX_TOKENS,
        **long,
    )
    rec.update(
        output=r.parsed.model_dump(),
        llm={
            "model": r.model,
            "provider": r.provider,
            "request_hash": r.request_hash,
            "cached": r.cached,
            "usage": r.usage,
        },
    )
    return rec


def run(dockets: list[str], names: tuple[str, ...] = ("a", "b")) -> list[str]:
    failed = []
    for name in names:
        out = OUT_DIR / name
        out.mkdir(parents=True, exist_ok=True)
        for d in dockets:
            path = out / f"{d}.json"
            if path.exists():
                continue
            try:
                rec = run_case(name, d)
            except LLMError as e:
                failed.append(f"{name}:{d}")
                print(f"  baseline {name} {d} FAILED: {e}", flush=True)
                continue
            path.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
            o = rec["output"]
            print(
                f"  baseline {name} {d:<9} points {len(o['advocate_points']):3} "
                f"justices {len(o['justices'])} cached {rec['llm']['cached']}",
                flush=True,
            )
    return failed


def load(name: str) -> dict[str, dict]:
    return {
        p.stem: json.loads(p.read_text("utf-8")) for p in sorted((OUT_DIR / name).glob("*.json"))
    }
