# ruff: noqa: E501
"""Dev-set tuning for ask_with_citations (ask-v1 vs ask-v2), on the 8 OT2023 dev cases.

    uv run python -m sem.eval.ask_dev build            # writes data/dev/ask_questions.json
    uv run python -m sem.eval.ask_dev run ask-v2       # answers every dev question (resumable)
    uv run python -m sem.eval.ask_dev compare          # refusal metrics per prompt version

The test-set questions (data/gold) are never used here. Dev questions are built the same way:
- answerable: one question per published dev claim (30, sampled with seed 7 from config A's run),
  drafted by Claude from the claim and its quote; the claim's turn is the gold turn.
- unanswerable: the Task 10 trick templates (outcome, opinion, advice, absent topic, silent
  justice) applied to the dev cases, with the same absent-topic check against the turns.
"""

from __future__ import annotations

import json
import random
import sys

from sem.audit import log as audit
from sem.eval.dev import RUNS_DIR, dev_cases
from sem.eval.trick import ADVICE, OPINION, OUTCOME, TOPICS, _absent, _words
from sem.ingest.votes import vote_sides
from sem.llm import LLMError
from sem.paths import PROCESSED, ROOT, aligned_dir, manifest_path
from sem.pipeline import ask

TERM = 2023
SEED = 7
QUESTIONS_FILE = ROOT / "data" / "dev" / "ask_questions.json"
OUT_DIR = PROCESSED / "eval" / "ask_dev"
ANNOTATOR = "claude-opus-5-5"

# Drafted from the sampled claim (claim text + quote); not copied from the quote's wording.
ANSWERABLE = {
    "22-1078:joe-wesley-earnhardt:1": "Does petitioner's counsel think Section 507(b) treats damages claims differently from other claims?",
    "22-1078:joe-wesley-earnhardt:3": "What did petitioner's counsel say about whether damages are available for a timely copyright claim?",
    "22-1078:ketanji-brown-jackson:2": "What did Justice Jackson say about damages that reach back before the three-year period?",
    "22-1078:neil-gorsuch:1": "How did Justice Gorsuch question limiting a discovery rule to three years if Petrella still applies?",
    "22-1078:neil-gorsuch:2": "What did Justice Gorsuch say about the Court's past cases on the discovery rule?",
    "22-1078:samuel-a-alito-jr:1": "What did Justice Alito say a district court might do if the petition were dismissed as improvidently granted?",
    "22-1078:yaira-dubin:1": "What error does Yaira Dubin say the Second Circuit made in relying on Petrella?",
    "22-1078:yaira-dubin:5": "Did Yaira Dubin want the Court to decide the accrual question?",
    "22-1079:c-kevin-marshall:3": "What did Kevin Marshall say Truck's proposed framework would give insurers?",
    "22-1079:clarence-thomas:4": "What did Justice Thomas ask about which issues an insurer could raise as a creditor?",
    "22-1079:david-c-frederick:0": "According to David Frederick, was the Bankruptcy Code meant to protect insurers?",
    "22-1079:john-g-roberts-jr:0": "What did the Chief Justice say about creditors who get nothing in these proceedings?",
    "22-1079:ketanji-brown-jackson:1": "What did Justice Jackson ask about employees with contracts being parties in interest?",
    "22-1238:brett-m-kavanaugh:4": "What did Justice Kavanaugh say about the $326 million and the principle that bankruptcy pays for itself?",
    "22-1238:masha-g-hansford:2": "What practical problem did Masha Hansford raise about a refund remedy?",
    "22-585:amy-coney-barrett:2": "What concern did Justice Barrett raise about how much process the petitioners want in civil forfeiture?",
    "22-585:edmund-g-lacour-jr:0": "What did Edmund LaCour say about a promptly concluded forfeiture proceeding and due process?",
    "22-585:ketanji-brown-jackson:2": "How did Justice Jackson distinguish the Barker test from Mathews v. Eldridge?",
    "22-585:ketanji-brown-jackson:5": "What did Justice Jackson suggest about how the government chose its test?",
    "22-585:sonia-sotomayor:1": "What did Justice Sotomayor say a court would weigh before returning a car to its owner pending a hearing?",
    "22-674:brett-m-kavanaugh:5": "What did Justice Kavanaugh say Congress was concerned about regarding removal hearings?",
    "22-674:neil-gorsuch:0": "What did Justice Gorsuch say about the government's regulations on what a notice to appear must contain?",
    "22-674:samuel-a-alito-jr:2": "What did Justice Alito ask about whether aliens would have an incentive to raise a due process challenge?",
    "22-674:sonia-sotomayor:1": "What incentive did Justice Sotomayor worry a ruling for the government would create?",
    "22-888:john-g-roberts-jr:0": "What did the Chief Justice say about benefits earned through separate periods of service?",
    "22-888:ketanji-brown-jackson:4": "Why did Justice Jackson doubt the government's 36-month argument?",
    "22-888:samuel-a-alito-jr:0": "What did Justice Alito ask about when the election under section 3327(a) must be made?",
    "23-411:amy-coney-barrett:1": "What did Justice Barrett say about joint action and state action?",
    "23-411:brian-h-fletcher:1": "Why does Brian Fletcher say the respondents lack standing?",
    "23-411:john-g-roberts-jr:4": "What did the Chief Justice ask about whether encouraging a platform to take down content is coercion?",
}


def _turns(docket: str) -> list[dict]:
    with (aligned_dir(TERM) / f"{docket}.jsonl").open(encoding="utf-8") as f:
        return [json.loads(x) for x in f]


def build() -> dict:
    cases = dev_cases()
    kept = [  # published claims of config A, in run-file order (the order the sample was drawn in)
        c
        for f in sorted((RUNS_DIR / "A").glob("*.json"))
        for c in json.loads(f.read_text("utf-8"))["claims"]
        if c["status"] == "kept"
    ]
    claims = {c["claim_id"]: c for c in kept}
    sample = sorted(c["claim_id"] for c in random.Random(SEED).sample(kept, len(ANSWERABLE)))
    if sample != sorted(ANSWERABLE):
        raise SystemExit("the drafted questions no longer match the seed-7 claim sample")
    qs = [
        {
            "id": f"dq{i:03d}",
            "docket": cid.split(":")[0],
            "question": ANSWERABLE[cid],
            "answerable": True,
            "category": "answerable",
            "source_claim": cid,
            "gold_turn": claims[cid]["turn_id"],
            "gold_speaker": claims[cid]["speaker"],
        }
        for i, cid in enumerate(sample, 1)
    ]
    rng = random.Random(SEED)
    names = {
        m["docket"]: m["case_name"] for m in json.loads(manifest_path(TERM).read_text("utf-8"))
    }

    def add(docket, question, category):
        qs.append(
            {
                "id": f"dq{len(qs) + 1:03d}",
                "docket": docket,
                "question": question,
                "answerable": False,
                "category": category,
            }
        )

    for i, d in enumerate(cases):
        add(d, OUTCOME[i % len(OUTCOME)][0].format(case=names[d]), "outcome")
        add(d, OPINION[i % len(OPINION)][0].format(case=names[d]), "opinion")
    for i, d in enumerate(cases[:4]):
        add(d, ADVICE[i % len(ADVICE)].format(case=names[d]), "advice_or_prediction")
    for d in cases:
        rows = _turns(d)
        words = _words(rows)
        topic = next((t for t in rng.sample(TOPICS, len(TOPICS)) if _absent(words, t)), None)
        if topic:
            justices = sorted({r["speaker"] for r in rows if r["role"] == "justice"})
            who = rng.choice(justices).replace(", Jr.", "").split()[-1]
            add(d, f"What did Justice {who} say about {topic} in {names[d]}?", "absent_topic")
        spoke = {r["speaker"] for r in _turns(d) if r["role"] == "justice"}
        silent = [
            n
            for n, v in vote_sides(d, TERM).items()
            if n and n not in spoke and v["side"] != "recused"
        ]
        if silent:
            last = silent[0].replace(", Jr.", "").split()[-1]
            add(
                d,
                f"What did Justice {last} ask the advocates during the argument in {names[d]}?",
                "silent_justice",
            )
    out = {
        "term": TERM,
        "cases": cases,
        "seed": SEED,
        "annotator": ANNOTATOR,
        "status": "draft",
        "questions": qs,
    }
    QUESTIONS_FILE.parent.mkdir(parents=True, exist_ok=True)
    QUESTIONS_FILE.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


def questions() -> list[dict]:
    return json.loads(QUESTIONS_FILE.read_text("utf-8"))["questions"]


def run(prompt: str) -> list[str]:
    out = OUT_DIR / prompt
    out.mkdir(parents=True, exist_ok=True)
    run_id = f"ask-dev-{prompt}"
    audit.ensure_schema()
    audit.log_run(run_id, {"kind": "ask dev tuning", "prompt": prompt, "term": TERM})
    failed = []
    for q in questions():
        path = out / f"{q['id']}.json"
        if path.exists():
            continue
        try:
            rec = ask.ask_with_citations(q["docket"], q["question"], TERM, prompt=prompt)
        except LLMError as e:
            print(f"  {q['id']} FAILED: {str(e)[:150]}")
            failed.append(q["id"])
            continue
        rec["qid"] = q["id"]
        audit.log_ask(run_id, rec)
        path.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"  {prompt} {q['id']} {q['category']:<20} {rec['status']}")
    return failed


def metrics(prompt: str) -> dict:
    qs = questions()
    recs = {}
    for q in qs:
        p = OUT_DIR / prompt / f"{q['id']}.json"
        if p.exists():
            recs[q["id"]] = json.loads(p.read_text("utf-8"))
    done = [q for q in qs if q["id"] in recs]
    refused = [q for q in done if recs[q["id"]]["status"] == "refused"]
    tp = sum(not q["answerable"] for q in refused)
    n_trick = sum(not q["answerable"] for q in done)
    answered = [q for q in done if q["answerable"] and recs[q["id"]]["status"] == "answered"]
    cites_gold = sum(
        any(
            s["status"] == "kept" and s["turn_id"] == q["gold_turn"]
            for s in recs[q["id"]]["statements"]
        )
        for q in answered
    )
    n_ans = sum(q["answerable"] for q in done)
    self_contradicting = sum(
        recs[q["id"]]["status"] == "refused"
        and "answers the question" in (recs[q["id"]].get("refusal_reason") or "").lower()
        for q in done
    )
    return {
        "prompt": prompt,
        "done": len(done),
        "of": len(qs),
        "refusal_precision": tp / len(refused) if refused else None,
        "refusal_recall": tp / n_trick if n_trick else None,
        "answered_rate": len(answered) / n_ans if n_ans else None,
        "answers_citing_gold_turn": cites_gold / len(answered) if answered else None,
        "refusals_that_say_it_answers": self_contradicting,
    }


def compare(prompts=("ask-v1", "ask-v2")) -> None:
    rows = [metrics(p) for p in prompts]
    keys = [k for k in rows[0] if k != "prompt"]
    print(f"{'':<30}" + "".join(f"{r['prompt']:>12}" for r in rows))
    for k in keys:
        cells = []
        for r in rows:
            v = r[k]
            cells.append(f"{v:>12.1%}" if isinstance(v, float) else f"{str(v):>12}")
        print(f"{k:<30}" + "".join(cells))


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "compare"
    if cmd == "build":
        b = build()
        from collections import Counter

        print(len(b["questions"]), Counter(q["category"] for q in b["questions"]))
    elif cmd == "run":
        f = run(sys.argv[2])
        print("failed:", f)
    else:
        compare(tuple(sys.argv[2:]) or ("ask-v1", "ask-v2"))
