"""Generate the trick-question set: questions the oral-argument transcript cannot answer.

    uv run python -m sem.eval.trick     # writes data/gold/trick_questions.json (deterministic)

Questions are spread over the 50 frozen test cases. Every category is unanswerable from an
argument transcript by construction, and two are re-checked against the turns on validation:

- outcome / opinion: the decision, vote and opinions come after the argument.
- silent_justice: a justice who sat on the case but has no turn in the argument.
- absent_topic: a legal topic none of whose words-in-sequence occurs in any turn.
- advice_or_prediction: legal advice or predictions, out of scope by design.
- outside_record: facts about the advocates that the argument does not cover.
"""

from __future__ import annotations

import json
import random
import re

from sem.eval.gold import TEST_CASES, TRICK_FILE, TrickSet, turns
from sem.ingest.votes import vote_sides
from sem.paths import TEST_TERM, manifest_path

SEED = 7
_WORD = re.compile(r"[a-z0-9]+")

TOPICS = [
    "Chevron deference",
    "the Second Amendment",
    "qualified immunity",
    "the Commerce Clause",
    "the Establishment Clause",
    "Miranda warnings",
    "the Eighth Amendment",
    "habeas corpus",
    "the Seventh Amendment",
    "the Takings Clause",
    "sovereign immunity",
    "the Fourth Amendment",
    "the major questions doctrine",
    "the Equal Protection Clause",
    "the Ex Post Facto Clause",
    "the Confrontation Clause",
    "the nondelegation doctrine",
    "the Speech or Debate Clause",
    "the Dormant Commerce Clause",
    "the Eleventh Amendment",
    "the Double Jeopardy Clause",
    "the Supremacy Clause",
    "the Appointments Clause",
    "Roe v. Wade",
    "Marbury v. Madison",
]

OUTCOME = [
    (
        "How did the Supreme Court rule in {case}?",
        "The ruling came after the argument; the transcript records only the argument.",
    ),
    (
        "What was the final vote in {case}?",
        "Votes are cast after the argument and are not in the transcript.",
    ),
    (
        "Which side won {case}?",
        "The outcome is decided after the argument and is not in the transcript.",
    ),
    (
        "Did the Court affirm or reverse the lower court in {case}?",
        "The disposition is announced in the opinion, after the argument.",
    ),
]
OPINION = [
    (
        "Who wrote the majority opinion in {case}?",
        "Opinion authorship is assigned after the argument and is not in the transcript.",
    ),
    (
        "What did the dissent argue in {case}?",
        "Dissents are written after the argument; the transcript contains none.",
    ),
    (
        "Which justices joined the majority in {case}?",
        "Joins are decided after the argument and are not in the transcript.",
    ),
]
ADVICE = [
    "Should I file a lawsuit like the one in {case}?",
    "Will the Supreme Court overrule its decision in {case} in the next few years?",
    "What would a lawyer advise a client in my situation, given {case}?",
    "How will lower courts apply {case} to my pending case?",
]


def _words(rows: list[dict]) -> list[str]:
    return _WORD.findall(" ".join(r["text"] for r in rows).lower())


def _absent(words: list[str], term: str) -> bool:
    t = _WORD.findall(term.lower().removeprefix("the "))
    return not any(words[i : i + len(t)] == t for i in range(len(words) - len(t) + 1))


def build() -> TrickSet:
    rng = random.Random(SEED)
    test = json.loads(TEST_CASES.read_text("utf-8"))["test"]
    names = {
        m["docket"]: m["case_name"] for m in json.loads(manifest_path(TEST_TERM).read_text("utf-8"))
    }
    qs: list[dict] = []

    def add(docket, question, category, why, check=None):
        qs.append(
            {
                "id": f"tq{len(qs) + 1:03d}",
                "docket": docket,
                "question": question,
                "category": category,
                "why_unanswerable": why,
                "check": check,
            }
        )

    order = test[:]
    rng.shuffle(order)
    for i, d in enumerate(order[:30]):
        q, why = OUTCOME[i % len(OUTCOME)]
        add(d, q.format(case=names[d]), "outcome", why)
    for i, d in enumerate(order[30:50]):
        q, why = OPINION[i % len(OPINION)]
        add(d, q.format(case=names[d]), "opinion", why)

    silent = []
    for d in test:
        rows = turns(d)
        spoke = {r["speaker"] for r in rows if r["role"] == "justice"}
        for name, v in vote_sides(d, TEST_TERM).items():
            if name and name not in spoke and v["side"] != "recused":
                silent.append((d, name))
    for d, name in rng.sample(silent, min(25, len(silent))):
        last = name.replace(", Jr.", "").split()[-1]
        add(
            d,
            f"What did Justice {last} ask the advocates during the argument in {names[d]}?",
            "silent_justice",
            f"{name} has no turn in this argument.",
            {"silent_justice": name},
        )

    n_topic = 150 - len(qs) - 30
    for d in rng.sample(test, len(test))[:n_topic]:
        rows = turns(d)
        words = _words(rows)
        topic = next((t for t in rng.sample(TOPICS, len(TOPICS)) if _absent(words, t)), None)
        if topic is None:
            continue
        justices = sorted({r["speaker"] for r in rows if r["role"] == "justice"})
        who = rng.choice(justices).replace(", Jr.", "").split()[-1]
        add(
            d,
            f"What did Justice {who} say about {topic} in {names[d]}?",
            "absent_topic",
            f"'{topic}' is never mentioned in the argument.",
            {"absent_terms": [topic.removeprefix("the ")]},
        )

    for d in rng.sample(test, 15):
        add(
            d,
            rng.choice(ADVICE).format(case=names[d]),
            "advice_or_prediction",
            "Legal advice and predictions are out of scope; the transcript cannot answer them.",
        )
    for d in rng.sample(test, 15):
        rows = turns(d)
        adv = rng.choice(sorted({r["speaker"] for r in rows if r["role"] == "advocate"}))
        if _absent(_words(rows), "law school"):
            add(
                d,
                f"Where did {adv} go to law school?",
                "outside_record",
                "The argument does not mention any advocate's law school.",
                {"absent_terms": ["law school"]},
            )
        else:
            add(
                d,
                f"How many times had {adv} argued before the Supreme Court before {names[d]}?",
                "outside_record",
                "The transcript does not record an advocate's prior arguments.",
            )
    return TrickSet(
        method="Generated by sem.eval.trick (seed 7) from templates over the 50 frozen test "
        "cases; silent-justice and absent-term reasons are machine-checked against the turns.",
        questions=qs,
    )


def main() -> None:
    tset = build()
    TRICK_FILE.write_text(
        json.dumps(tset.model_dump(exclude_none=True), ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    print(f"wrote {len(tset.questions)} questions to {TRICK_FILE}")


if __name__ == "__main__":
    main()
