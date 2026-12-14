"""Refusal accuracy of ask_with_citations: trick questions vs answerable questions.

Unanswerable: the 145 trick questions (data/gold/trick_questions.json). Answerable: 145 of the gold
claims' questions (seed 7), each with a known supporting turn. A refusal on a trick question is a
true positive; a refusal on an answerable question is a false positive.

Every answer is written to data/processed/eval/ask/<id>.json and logged in audit_asks under run
ASK_RUN_ID.
"""

from __future__ import annotations

import json
import random

from sem.audit import log as audit
from sem.db import connect
from sem.eval import gold
from sem.llm import LLMError
from sem.paths import PROCESSED, TEST_TERM
from sem.pipeline import ask

ASK_RUN_ID = "ask-eval-v1"
OUT_DIR = PROCESSED / "eval" / "ask"
# prompt version -> (audit run id, output dir). v1 keeps its original run id and folder.
VERSIONS = {
    "ask-v1": (ASK_RUN_ID, OUT_DIR),
    "ask-v2": ("ask-eval-v2", PROCESSED / "eval" / "ask_v2"),
}
SEED = 7


def questions() -> list[dict]:
    trick = json.loads(gold.TRICK_FILE.read_text("utf-8"))["questions"]
    claims = [
        c
        for p in sorted(gold.CASES_DIR.glob("*.json"))
        for c in json.loads(p.read_text("utf-8"))["claims"]
    ]
    answerable = sorted(random.Random(SEED).sample(claims, len(trick)), key=lambda c: c["id"])
    out = [
        {
            "id": t["id"],
            "docket": t["docket"],
            "question": t["question"],
            "answerable": False,
            "category": t["category"],
        }
        for t in trick
    ]
    out += [
        {
            "id": c["id"],
            "docket": c["id"].split(":")[0],
            "question": c["question"],
            "answerable": True,
            "category": "answerable",
            "gold_turn": c["turn_id"],
            "gold_speaker": c["speaker"],
        }
        for c in answerable
    ]
    return out


def _logged_ids(run_id: str = ASK_RUN_ID) -> set[str]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT record->>'qid' FROM audit_asks WHERE run_id=%s", (run_id,)
        ).fetchall()
    return {r[0] for r in rows}


def run(prompt: str = "ask-v1") -> list[str]:
    run_id, out_dir = VERSIONS[prompt]
    audit.ensure_schema()
    audit.log_run(
        run_id,
        {
            "kind": "ask_with_citations refusal eval",
            "prompts": {prompt: ask.P.PROMPTS[prompt].hash},
            "verify": {ask.VERIFY_PROMPT: ask.P.PROMPTS[ask.VERIFY_PROMPT].hash},
            "top_k": ask.TOP_K,
            "seed": SEED,
        },
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    logged = _logged_ids(run_id)
    failed = []
    for q in questions():
        path = out_dir / f"{q['id'].replace(':', '_')}.json"
        if path.exists():
            continue
        try:
            rec = ask.ask_with_citations(q["docket"], q["question"], TEST_TERM, prompt=prompt)
        except LLMError as e:
            failed.append(q["id"])
            print(f"  ask {q['id']} FAILED: {e}", flush=True)
            continue
        rec = {**rec, "qid": q["id"], "eval": q}
        if q["id"] not in logged:
            audit.log_ask(run_id, rec)
        path.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
        print(
            f"  {prompt} {q['id']:<14} {q['category']:<20} -> {rec['status']:<8} "
            f"{(rec.get('refusal_reason') or '')[:60]}",
            flush=True,
        )
    return failed


def load(prompt: str = "ask-v1") -> list[dict]:
    return [json.loads(p.read_text("utf-8")) for p in sorted(VERSIONS[prompt][1].glob("*.json"))]


def metrics(recs: list[dict]) -> dict:
    trick = [r for r in recs if not r["eval"]["answerable"]]
    ans = [r for r in recs if r["eval"]["answerable"]]
    tp = sum(r["status"] == "refused" for r in trick)
    fp = sum(r["status"] == "refused" for r in ans)
    by_cat: dict[str, dict] = {}
    for r in trick:
        c = by_cat.setdefault(r["eval"]["category"], {"n": 0, "refused": 0})
        c["n"] += 1
        c["refused"] += r["status"] == "refused"
    answered = [r for r in ans if r["status"] == "answered"]
    hit = sum(
        any(
            s["status"] == "kept" and s["turn_id"] == r["eval"]["gold_turn"]
            for s in r["statements"]
        )
        for r in answered
    )
    return {
        "n_trick": len(trick),
        "n_answerable": len(ans),
        "true_refusals": tp,
        "false_refusals": fp,
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / len(trick) if trick else None,
        "answered_rate": len(answered) / len(ans) if ans else None,
        "answered_cites_gold_turn": hit / len(answered) if answered else None,
        "by_category": by_cat,
        "false_answers": [
            {"id": r["qid"], "question": r["question"], "category": r["eval"]["category"]}
            for r in trick
            if r["status"] == "answered"
        ],
    }
