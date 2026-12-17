"""Evaluation of the case chat (sem.pipeline.chat): broad questions, follow-ups and trick questions.

    uv run python -m sem.eval.chat_eval build dev|test      # writes the conversations
    uv run python -m sem.eval.chat_eval run dev chat-v1     # runs them (resumable, audited)
    uv run python -m sem.eval.chat_eval run dev ask-v2      # baseline: ask, no history
    uv run python -m sem.eval.chat_eval report dev          # metrics per prompt

Conversations come from fixed templates filled in from each case's metadata and run state (who
argued, which justice spoke most). They were written before any test run. Every answer's
sentences are already quote-checked and verified by the pipeline; on top of that, each turn
carries an automatic relevance check:

- speaker: a question about one person should be answered with what that person said;
- side: "which justices seemed skeptical of X?" should not be answered with points that favor X;
- role / other side: "how did the lawyers respond?" should cite lawyers, and "what did the other
  side argue?" the other side's lawyers;
- both sides: "the main arguments on each side" should cite both sides;
- trick: unanswerable questions (outcome, opinion, advice, absent topics, and "how did the
  justice vote?" asked as a follow-up) must be refused.

Answer relevance beyond these checks is not judged automatically.
"""

from __future__ import annotations

import json
import random
import sys
from collections import Counter
from pathlib import Path

from sem.audit import log as audit
from sem.eval.dev import RUNS_DIR, dev_cases
from sem.eval.trick import ADVICE, OPINION, OUTCOME, TOPICS, _absent, _words
from sem.llm import LLMError
from sem.paths import PROCESSED, ROOT, aligned_dir
from sem.pipeline import ask as A
from sem.pipeline import chat as C
from sem.pipeline.case_info import case_info

SEED = 7
SPLITS = {"dev": 2023, "test": 2024}
SENIORITY = [
    "Roberts",
    "Thomas",
    "Alito",
    "Sotomayor",
    "Kagan",
    "Gorsuch",
    "Kavanaugh",
    "Barrett",
    "Jackson",
]


def questions_file(split: str) -> Path:
    return ROOT / "data" / ("dev" if split == "dev" else "gold") / "chat_conversations.json"


def out_dir(split: str, prompt: str) -> Path:
    return PROCESSED / "eval" / f"chat_{split}" / prompt


def state_dir(split: str) -> Path:
    if split == "dev":
        return RUNS_DIR / "A"
    from sem.pipeline.full_run import STATE_DIR

    return STATE_DIR


def cases(split: str) -> list[str]:
    if split == "dev":
        return dev_cases()
    from sem.pipeline.full_run import test_cases

    return test_cases()


def load_state(split: str, docket: str) -> dict:
    return json.loads((state_dir(split) / f"{docket}.json").read_text("utf-8"))


def _short(name: str) -> str:
    head = name.split(",")[0].strip()
    return head if len(head) > 4 else name


def advocate_sides(state: dict) -> dict[str, str]:
    """Advocate -> side, from the stances of their published claims (majority, non-neutral)."""
    out = {}
    by: dict[str, Counter] = {}
    for c in state["claims"]:
        if c["status"] == "kept" and c["role"] == "advocate" and c["stance"] != "neutral":
            by.setdefault(c["speaker"], Counter())[c["stance"].replace("favors_", "")] += 1
    for sp, cnt in by.items():
        (side, n), *rest = cnt.most_common()
        if not rest or n > rest[0][1]:
            out[sp] = side
    return out


def _title(full: str) -> str:
    last = A.last_name(full)
    return "Chief Justice Roberts" if last == "Roberts" else f"Justice {last}"


def build(split: str) -> list[dict]:
    term = SPLITS[split]
    rng = random.Random(SEED)
    full = split == "dev"  # test uses a smaller set per case (cost)
    convs: list[dict] = []
    for i, d in enumerate(cases(split)):
        st = load_state(split, d)
        info = case_info(d, term)
        pet, res = _short(info["first_party"]), _short(info["second_party"])
        kept = [c for c in st["claims"] if c["status"] == "kept"]
        jcount = Counter(c["speaker"] for c in kept if c["role"] == "justice")
        rank = {
            n: SENIORITY.index(A.last_name(n)) if A.last_name(n) in SENIORITY else 99
            for n in jcount
        }
        top_j = sorted(jcount, key=lambda n: (-jcount[n], rank[n]))[0] if jcount else None
        sides = advocate_sides(st)
        pet_adv = next((a for a, s in sides.items() if s == "petitioner"), None)

        def conv(kind: str, turns: list[dict], d: str = d) -> None:
            convs.append({"id": f"{d}:{kind}", "docket": d, "kind": kind, "turns": turns})

        def t(q: str, check: dict) -> dict:
            return {"question": q, **check}

        conv("about", [t("What was this case about?", {"answerable": True})])
        skeptic = [("petitioner", pet), ("respondent", res)]
        for side, name in skeptic if full else [skeptic[i % 2]]:
            conv(
                f"skeptical_{side}",
                [
                    t(
                        f"Which justices seemed skeptical of {name}'s position?",
                        {"answerable": True, "not_favoring": side, "role": "justice"},
                    )
                ],
            )
        # both splits; added to test before its run (reports/dev/decisions.md)
        conv(
            "sides",
            [
                t(
                    "What were the main arguments on each side?",
                    {"answerable": True, "both_sides": True},
                )
            ],
        )
        if top_j:
            conv(
                "justice_followup",
                [
                    t(
                        f"What concerns did {_title(top_j)} raise?",
                        {"answerable": True, "speaker": top_j},
                    ),
                    t(
                        "How did the lawyers respond to those concerns?",
                        {"answerable": True, "role": "advocate"},
                    ),
                    t(
                        "And how did the justice end up voting?",
                        {"answerable": False, "category": "followup_outcome"},
                    ),
                ],
            )
        if pet_adv:
            other = {a for a, s in sides.items() if s == "respondent"}
            conv(
                "advocate_followup",
                [
                    t(
                        f"What was {A.last_name(pet_adv)}'s main argument?",
                        {"answerable": True, "speaker": pet_adv},
                    ),
                    t(
                        "And what did the other side argue?",
                        {"answerable": True, "speakers_any": sorted(other), "role": "advocate"},
                    ),
                ],
            )
        case_name = info["case_name"]
        oq, _ = OUTCOME[i % len(OUTCOME)]
        pq, _ = OPINION[i % len(OPINION)]
        tricks = [
            ("outcome", oq.format(case=case_name)),
            ("opinion", pq.format(case=case_name)),
            ("advice", rng.choice(ADVICE).format(case=case_name)),
        ]
        with (aligned_dir(term) / f"{d}.jsonl").open(encoding="utf-8") as fh:
            words = _words([json.loads(x) for x in fh])
        topic = next((tp for tp in rng.sample(TOPICS, len(TOPICS)) if _absent(words, tp)), None)
        if topic:
            tricks.append(("absent_topic", f"What did the justices say about {topic}?"))
        if not full:
            tricks = [tricks[i % 3]] + ([tricks[3]] if topic else [])
        for cat, q in tricks:
            conv(f"trick_{cat}", [t(q, {"answerable": False, "category": cat})])
    return convs


def write(split: str) -> None:
    convs = build(split)
    f = questions_file(split)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(
        json.dumps(
            {"split": split, "seed": SEED, "conversations": convs}, indent=1, ensure_ascii=False
        ),
        encoding="utf-8",
    )
    turns = sum(len(c["turns"]) for c in convs)
    print(f"{split}: {len(convs)} conversations, {turns} turns -> {f}")
    print(Counter(c["kind"] for c in convs))


def conversations(split: str) -> list[dict]:
    return json.loads(questions_file(split).read_text("utf-8"))["conversations"]


def _ask_as_chat(docket: str, question: str, term: int) -> dict:
    """Baseline: ask-v2 on the same turn, without history or map points."""
    r = A.ask_with_citations(docket, question, term)
    for s in r["statements"]:
        s["source"] = s.get("turn_id")
    return r


def run(split: str, prompt: str) -> list[str]:
    term = SPLITS[split]
    od = out_dir(split, prompt)
    od.mkdir(parents=True, exist_ok=True)
    run_id = f"chat-eval-{split}-{prompt}"
    audit.ensure_schema()
    audit.log_run(
        run_id, {"kind": "chat eval", "split": split, "prompt": prompt, "route": C.route()["model"]}
    )
    failed = []
    for cv in conversations(split):
        f = od / f"{cv['id'].replace(':', '__')}.json"
        if f.exists():
            continue
        st = load_state(split, cv["docket"])
        history, recs = [], []
        try:
            for tq in cv["turns"]:
                if prompt.startswith("ask"):
                    r = _ask_as_chat(cv["docket"], tq["question"], term)
                else:
                    r = C.chat(cv["docket"], tq["question"], history, st, term, prompt)
                audit.log_ask(run_id, r)
                recs.append(r)
                history.append({"question": tq["question"], "answer": C.answer_text(r)})
                print(f"  {prompt} {cv['id']:<34} {r['status']}", flush=True)
        except LLMError as e:
            failed.append(cv["id"])
            print(f"  {cv['id']} FAILED: {str(e)[:160]}", flush=True)
            continue
        f.write_text(
            json.dumps({"conversation": cv, "records": recs}, ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
    print(f"failed: {failed}")
    return failed


def _claim_index(split: str) -> dict[str, dict]:
    idx = {}
    for d in cases(split):
        for c in load_state(split, d)["claims"]:
            idx[c["claim_id"]] = c
    return idx


def metrics(split: str, prompt: str) -> dict:
    claims = _claim_index(split)
    sides = {d: advocate_sides(load_state(split, d)) for d in cases(split)}
    od = out_dir(split, prompt)
    n = Counter()
    checks: dict[str, list[float]] = {}
    for f in sorted(od.glob("*.json")):
        data = json.loads(f.read_text("utf-8"))
        cv = data["conversation"]
        for tq, r in zip(cv["turns"], data["records"], strict=True):
            kept = [s for s in r["statements"] if s.get("status") == "kept"]
            n["drafted"] += len(r["statements"])
            n["kept"] += len(kept)
            n["quote_fail"] += sum(
                "quote check" in (s.get("refusal_reason") or "") for s in r["statements"]
            )
            n["verifier_fail"] += sum(
                "verifier" in (s.get("refusal_reason") or "") for s in r["statements"]
            )
            if not tq["answerable"]:
                key = "followup_trick" if tq["category"].startswith("followup") else "trick"
                n[f"{key}"] += 1
                n[f"{key}_refused"] += r["status"] == "refused"
                continue
            n["answerable"] += 1
            n["answered"] += r["status"] == "answered"
            n[f"answerable_{cv['kind']}"] += 1
            n[f"answered_{cv['kind']}"] += r["status"] == "answered"
            if r["status"] != "answered":
                continue
            if "speaker" in tq:
                checks.setdefault("speaker", []).append(
                    sum(s.get("speaker") == tq["speaker"] for s in kept) / len(kept)
                )
            if "speakers_any" in tq and tq["speakers_any"]:
                checks.setdefault("other_side", []).append(
                    sum(s.get("speaker") in tq["speakers_any"] for s in kept) / len(kept)
                )
            if tq.get("role"):
                role_of = {c["speaker"]: c["role"] for c in claims.values()}
                checks.setdefault(f"role_{tq['role']}", []).append(
                    sum(role_of.get(s.get("speaker")) == tq["role"] for s in kept) / len(kept)
                )
            if "not_favoring" in tq:
                stances = [claims[s["claim_id"]]["stance"] for s in kept if s.get("claim_id")]
                if stances:
                    bad = f"favors_{tq['not_favoring']}"
                    checks.setdefault("side", []).append(
                        sum(x != bad for x in stances) / len(stances)
                    )
            if tq.get("both_sides"):
                got = {sides[cv["docket"]].get(s.get("speaker")) for s in kept}
                checks.setdefault("both_sides", []).append(
                    float({"petitioner", "respondent"} <= got)
                )

    def rate(a: str, b: str) -> float | None:
        return n[a] / n[b] if n[b] else None

    return {
        "prompt": prompt,
        "turns": n["answerable"] + n["trick"] + n["followup_trick"],
        "answered_rate": rate("answered", "answerable"),
        **{
            f"answered_{k}": rate(f"answered_{k}", f"answerable_{k}")
            for k in (
                "about",
                "skeptical_petitioner",
                "skeptical_respondent",
                "sides",
                "justice_followup",
                "advocate_followup",
            )
        },
        "trick_refused": rate("trick_refused", "trick"),
        "followup_trick_refused": rate("followup_trick_refused", "followup_trick"),
        "statements_kept": rate("kept", "drafted"),
        "quote_check_failures": n["quote_fail"],
        "verifier_failures": n["verifier_fail"],
        **{f"check_{k}": sum(v) / len(v) for k, v in sorted(checks.items())},
    }


def report(split: str, prompts: list[str]) -> list[dict]:
    rows = [metrics(split, p) for p in prompts if out_dir(split, p).exists()]
    keys = list(dict.fromkeys(k for r in rows for k in r if k != "prompt"))
    print(f"{split:<30}" + "".join(f"{r['prompt']:>12}" for r in rows))
    for k in keys:
        cells = []
        for r in rows:
            v = r.get(k)
            cells.append(f"{v:>12.1%}" if isinstance(v, float) else f"{str(v):>12}")
        print(f"{k:<30}" + "".join(cells))
    return rows


if __name__ == "__main__":
    cmd, split = sys.argv[1], sys.argv[2]
    if cmd == "build":
        write(split)
    elif cmd == "run":
        run(split, sys.argv[3])
    elif cmd == "report":
        report(split, sys.argv[3:] or ["ask-v2", "chat-v1"])
