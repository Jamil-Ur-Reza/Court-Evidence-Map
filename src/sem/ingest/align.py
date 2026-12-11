"""Align Oyez speaker turns to page:line positions in the official PDF transcript.

Both sources are reduced to normalised word streams (lowercase, alphanumeric tokens, apostrophes
dropped). PDF words start at the "PROCEEDINGS" line and each carries its (page, line). The two
streams are aligned in order with difflib.SequenceMatcher (no autojunk). A turn's page:line range
runs from its first matched word to its last matched word. A turn counts as aligned when at least
MIN_MATCH_RATIO of its words are matched.

Speaker labels and all-caps headings in the PDF are not spoken, so they are left out of the PDF word
stream (otherwise e.g. Oyez's "Justice Sotomayor?" would match the label "JUSTICE SOTOMAYOR:").
"""

from __future__ import annotations

import json
import random
import re
import sys
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path

from sem.paths import aligned_dir, transcripts_dir, turns_dir

MIN_MATCH_RATIO = 0.5
_TOKEN = re.compile(r"[a-z0-9]+")
# Speaker label at the start of a PDF line, e.g. "CHIEF JUSTICE ROBERTS:", "MR. CLEMENT:".
SPEAKER_LABEL = re.compile(r"^[A-Z][A-Z.'\- ]*[A-Z.]:\s*")


def spoken_text(pdf_line: str) -> str:
    """Drop what is not spoken: a leading speaker label, and all-caps heading lines of 3+ words
    (e.g. "ORAL ARGUMENT OF PAUL D. CLEMENT ON BEHALF OF THE")."""
    if (
        len(pdf_line.split()) >= 3
        and pdf_line == pdf_line.upper()
        and any(c.isalpha() for c in pdf_line)
    ):
        return ""
    return SPEAKER_LABEL.sub("", pdf_line, count=1)


def normalise(text: str) -> list[str]:
    return _TOKEN.findall(text.lower().replace("'", "").replace("’", ""))


@dataclass
class PdfWords:
    words: list[str]
    locs: list[tuple[int, int]]  # (page, line) per word


def pdf_words(lines: list[dict]) -> PdfWords:
    start = next(
        (i for i, ln in enumerate(lines) if ln["text"].replace(" ", "").upper() == "PROCEEDINGS"),
        0,
    )
    words, locs = [], []
    for ln in lines[start:]:
        for w in normalise(spoken_text(ln["text"])):
            words.append(w)
            locs.append((ln["page"], ln["line"]))
    return PdfWords(words, locs)


def align_turns(turns: list[dict], lines: list[dict]) -> list[dict]:
    pdf = pdf_words(lines)
    o_words, o_turn = [], []
    for i, t in enumerate(turns):
        for w in normalise(t["text"]):
            o_words.append(w)
            o_turn.append(i)

    matched: list[list[int]] = [[] for _ in turns]  # per turn: matched pdf word indices
    sm = SequenceMatcher(None, o_words, pdf.words, autojunk=False)
    for a, b, size in sm.get_matching_blocks():
        for k in range(size):
            matched[o_turn[a + k]].append(b + k)

    out = []
    for i, t in enumerate(turns):
        n_words = len(normalise(t["text"]))
        hits = matched[i]
        ratio = len(hits) / n_words if n_words else 0.0
        row = dict(t)
        row["match_ratio"] = round(ratio, 4)
        row["aligned"] = bool(hits) and ratio >= MIN_MATCH_RATIO
        if row["aligned"]:
            (ps, ls), (pe, le) = pdf.locs[hits[0]], pdf.locs[hits[-1]]
            row.update(page_start=ps, line_start=ls, page_end=pe, line_end=le)
        else:
            row.update(page_start=None, line_start=None, page_end=None, line_end=None)
        out.append(row)
    return out


def _read_jsonl(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(x) for x in f]


def align_docket(docket: str, term: int = 2024) -> list[dict]:
    rows = align_turns(
        _read_jsonl(turns_dir(term) / f"{docket}.jsonl"),
        _read_jsonl(transcripts_dir(term) / f"{docket}.jsonl"),
    )
    aligned_dir(term).mkdir(parents=True, exist_ok=True)
    with (aligned_dir(term) / f"{docket}.jsonl").open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return rows


def pdf_text(lines: list[dict], r: dict) -> str:
    """Original PDF lines covered by an aligned turn, as 'page:line text' rows."""
    lo, hi = (r["page_start"], r["line_start"]), (r["page_end"], r["line_end"])
    return "\n".join(
        f"    {ln['page']}:{ln['line']:<3} {ln['text']}"
        for ln in lines
        if lo <= (ln["page"], ln["line"]) <= hi
    )


def _last_name(name: str) -> str:
    return name.replace(", Jr.", "").replace(" Jr.", "").split()[-1].upper()


def label_agreement(term: int = 2024) -> tuple[int, int, list[tuple[str, str, str]]]:
    """Of aligned turns whose first PDF line starts with a speaker label, how many labels name the
    Oyez speaker (by last name). Independent sanity check on the alignment."""
    agree = checked = 0
    mismatches = []
    for f in sorted(aligned_dir(term).glob("*.jsonl")):
        text = {
            (x["page"], x["line"]): x["text"] for x in _read_jsonl(transcripts_dir(term) / f.name)
        }
        for r in _read_jsonl(f):
            if not r["aligned"] or not r["speaker"]:
                continue
            m = SPEAKER_LABEL.match(text[(r["page_start"], r["line_start"])])
            if not m:
                continue
            checked += 1
            if _last_name(r["speaker"]) in m.group(0).upper():
                agree += 1
            else:
                mismatches.append((r["turn_id"], r["speaker"], m.group(0).strip()))
    return agree, checked, mismatches


def main(seed: int = 7, term: int = 2024) -> None:
    dockets = sorted(p.stem for p in turns_dir(term).glob("*.jsonl"))
    total = aligned = 0
    all_rows: list[dict] = []
    low = []
    for d in dockets:
        rows = align_docket(d, term)
        n, k = len(rows), sum(r["aligned"] for r in rows)
        total, aligned = total + n, aligned + k
        all_rows.extend(r for r in rows if r["aligned"])
        if k / n < 0.95:
            low.append((d, k, n))
        print(f"{d:<10} {k:4}/{n:<4} aligned ({k / n:.1%})")
    print(f"\ndockets: {len(dockets)} | turns aligned: {aligned}/{total} = {aligned / total:.2%}")
    print(f"dockets below 95%: {low or 'none'}")
    agree, checked, mismatches = label_agreement(term)
    print(
        f"speaker cross-check: first PDF line label matches Oyez speaker in "
        f"{agree}/{checked} = {agree / checked:.2%} of aligned turns that start at a label"
    )

    print(f"\n5 random aligned turns (seed={seed}):")
    lines_cache: dict[str, list[dict]] = {}
    for r in random.Random(seed).sample(all_rows, 5):
        lines = lines_cache.setdefault(
            r["docket"], _read_jsonl(transcripts_dir(term) / f"{r['docket']}.jsonl")
        )
        print(
            f"\n  {r['turn_id']} | {r['speaker']} ({r['role']}) | "
            f"{r['start']}-{r['stop']} s | pages {r['page_start']}:{r['line_start']}"
            f"-{r['page_end']}:{r['line_end']} | match {r['match_ratio']:.0%}"
        )
        print(f"  oyez: {r['text'][:200]}")
        print("  pdf:")
        print(pdf_text(lines, r)[:900])


if __name__ == "__main__":
    main(term=int(sys.argv[1]) if len(sys.argv) > 1 else 2024)
