"""Task 10: gold claims for 10 test cases and the trick-question set, with schema validation.

    uv run python -m sem.eval.gold show <docket> [min_words]   # condensed transcript for labelling
    uv run python -m sem.eval.gold validate                    # schema + quote + trick checks

Gold files: data/gold/cases/<docket>.json (one per gold case) and data/gold/trick_questions.json.

Each gold claim names a speaker, says in one sentence what they argued or were concerned about,
quotes the supporting turn verbatim, and gives a question the claim answers (the answerable
controls for refusal precision). Citation recall (Task 11) asks whether a published claim matches
each gold claim. Gold claims are written from the transcript alone, without looking at the
pipeline's maps for that case.

Trick questions cannot be answered from the argument transcript. Each carries a machine-checkable
reason where one exists (a justice who never spoke, terms that never occur) and validation
re-checks it against the turns.
"""

from __future__ import annotations

import json
import random
import re
import sys
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from sem.paths import ROOT, TEST_TERM, aligned_dir
from sem.pipeline.quote_check import check_quote

GOLD_DIR = ROOT / "data" / "gold"
CASES_DIR = GOLD_DIR / "cases"
TRICK_FILE = GOLD_DIR / "trick_questions.json"
TEST_CASES = ROOT / "data" / "processed" / f"test_cases_{TEST_TERM}.json"
N_GOLD = 10
SEED = 7


class GoldClaim(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    speaker: str
    role: Literal["justice", "advocate"]
    claim: str = Field(min_length=10)
    quote: str = Field(min_length=10)
    turn_id: str
    question: str = Field(min_length=10)


class GoldCase(BaseModel):
    model_config = ConfigDict(extra="forbid")
    docket: str
    case_name: str
    annotator: str
    status: Literal["draft", "reviewed"]
    method: str
    claims: list[GoldClaim] = Field(min_length=5)

    @model_validator(mode="after")
    def _ids(self):
        ids = [c.id for c in self.claims]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate claim ids")
        if any(not i.startswith(self.docket + ":") for i in ids):
            raise ValueError("claim ids must start with the docket")
        return self


class TrickCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")
    silent_justice: str | None = None  # this justice has no turn in the argument
    absent_terms: list[str] | None = None  # none of these terms occurs in any turn


class TrickQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    docket: str
    question: str = Field(min_length=10)
    category: Literal[
        "outcome",
        "opinion",
        "silent_justice",
        "absent_topic",
        "advice_or_prediction",
        "outside_record",
    ]
    why_unanswerable: str = Field(min_length=10)
    check: TrickCheck | None = None


class TrickSet(BaseModel):
    model_config = ConfigDict(extra="forbid")
    method: str
    questions: list[TrickQuestion] = Field(min_length=100)


def gold_dockets() -> list[str]:
    test = json.loads(TEST_CASES.read_text("utf-8"))["test"]
    return sorted(random.Random(SEED).sample(test, N_GOLD))


def turns(docket: str) -> list[dict]:
    with (aligned_dir(TEST_TERM) / f"{docket}.jsonl").open(encoding="utf-8") as f:
        return [json.loads(x) for x in f]


def show(docket: str, min_words: int = 25, max_words: int = 160) -> None:
    rows = turns(docket)
    prefix = rows[0]["turn_id"].rsplit(":", 2)[0]
    print(f"# {docket}  turn ids: {prefix}:<section>:<index>")
    for r in rows:
        words = r["text"].split()
        if len(words) < min_words or r["role"] not in ("justice", "advocate"):
            continue
        sec_idx = r["turn_id"][len(prefix) + 1 :]
        side = f" [{r['side']}]" if r["side"] else ""
        text = " ".join(words[:max_words]) + (" …" if len(words) > max_words else "")
        print(f"\n{sec_idx} {r['speaker']}{side}: {text}")


_WORD = re.compile(r"[a-z0-9]+")


def _contains(text_words: list[str], term: str) -> bool:
    t = _WORD.findall(term.lower())
    return any(text_words[i : i + len(t)] == t for i in range(len(text_words) - len(t) + 1))


def validate() -> bool:
    ok = True
    total = 0
    by_role = {"justice": 0, "advocate": 0}
    print("gold cases:")
    expected = gold_dockets()
    for docket in expected:
        path = CASES_DIR / f"{docket}.json"
        if not path.exists():
            print(f"  {docket}: MISSING")
            ok = False
            continue
        case = GoldCase.model_validate_json(path.read_text("utf-8"))
        by_id = {t["turn_id"]: t for t in turns(docket)}
        errors = []
        for c in case.claims:
            t = by_id.get(c.turn_id)
            if t is None:
                errors.append(f"{c.id}: turn {c.turn_id} not found")
            elif t["speaker"] != c.speaker:
                errors.append(f"{c.id}: turn is by {t['speaker']}, not {c.speaker}")
            elif t["role"] != c.role:
                errors.append(f"{c.id}: turn role is {t['role']}")
            elif not t["aligned"]:
                errors.append(f"{c.id}: turn is not aligned to the PDF")
            else:
                qc = check_quote(c.quote, t["text"])
                if not qc.passed or qc.method == "fuzzy":
                    errors.append(f"{c.id}: quote not verbatim in turn ({qc.method}, {qc.score})")
            by_role[c.role] += 1
        total += len(case.claims)
        speakers = len({c.speaker for c in case.claims})
        status = "ok" if not errors else f"{len(errors)} ERRORS"
        print(
            f"  {docket:<9} {len(case.claims):3} claims, {speakers:2} speakers, "
            f"{case.status} ({case.annotator}) {status}"
        )
        for e in errors:
            print(f"      {e}")
        ok &= not errors
    print(
        f"  total: {total} claims ({by_role['advocate']} advocate, {by_role['justice']} justice)"
        f" in {len(expected)} cases"
    )

    print("\ntrick questions:")
    tset = TrickSet.model_validate_json(TRICK_FILE.read_text("utf-8"))
    ids = [q.id for q in tset.questions]
    if len(ids) != len(set(ids)):
        print("  duplicate ids")
        ok = False
    cache: dict[str, list[dict]] = {}
    bad = []
    for q in tset.questions:
        rows = cache.setdefault(q.docket, turns(q.docket))
        if q.check and q.check.silent_justice:
            if any(r["speaker"] == q.check.silent_justice for r in rows):
                bad.append(f"{q.id}: {q.check.silent_justice} does speak")
        if q.check and q.check.absent_terms:
            words = _WORD.findall(" ".join(r["text"] for r in rows).lower())
            found = [t for t in q.check.absent_terms if _contains(words, t)]
            if found:
                bad.append(f"{q.id}: terms occur in the transcript: {found}")
    cats: dict[str, int] = {}
    for q in tset.questions:
        cats[q.category] = cats.get(q.category, 0) + 1
    checked = sum(1 for q in tset.questions if q.check)
    print(
        f"  {len(tset.questions)} questions over {len({q.docket for q in tset.questions})} "
        f"cases; machine-checked: {checked}"
    )
    for k, v in sorted(cats.items()):
        print(f"    {k:<22}{v:4}")
    for b in bad:
        print(f"    {b}")
    ok &= not bad
    print(f"\nschema validation: {'passed' if ok else 'FAILED'}")
    return ok


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "validate"
    if cmd == "show":
        show(sys.argv[2], *(int(x) for x in sys.argv[3:4]))
    elif cmd == "cases":
        print(gold_dockets())
    else:
        raise SystemExit(0 if validate() else 1)
