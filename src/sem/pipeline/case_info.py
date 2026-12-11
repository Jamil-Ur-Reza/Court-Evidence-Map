"""Case metadata for the pipeline: parties, question presented (Oyez), advocate sides, PDF URL."""

from __future__ import annotations

import html
import json
import re

from sem.http import fetch_json
from sem.paths import manifest_path

_TAG = re.compile(r"<[^>]+>")

PETITIONER_WORDS = ("petitioner", "appellant", "applicant")
RESPONDENT_WORDS = ("respondent", "appellee")


def advocate_side(description: str | None) -> str:
    """Map an Oyez advocate_description to petitioner / respondent / unclear.

    "supporting the X" wins over "for the Y" (e.g. "for the Respondents L.W., et al., supporting
    the Petitioner" -> petitioner)."""
    if not description:
        return "unclear"
    d = description.lower()
    part = d.split("supporting", 1)[1] if "supporting" in d else d
    if "neither" in part:
        return "unclear"
    p = any(w in part for w in PETITIONER_WORDS)
    r = any(w in part for w in RESPONDENT_WORDS)
    return "petitioner" if p and not r else "respondent" if r and not p else "unclear"


def case_info(docket: str, term: int = 2024) -> dict:
    case = fetch_json(f"https://api.oyez.org/cases/{term}/{docket}")
    manifest = json.loads(manifest_path(term).read_text("utf-8"))
    m = next(x for x in manifest if x["docket"] == docket)
    q = html.unescape(_TAG.sub(" ", case.get("question") or "")).split()
    return {
        "docket": docket,
        "term": term,
        "case_name": case.get("name") or m["case_name"],
        "argued": m["argued"],
        "pdf_url": m["url"],
        "oyez_url": f"https://www.oyez.org/cases/{term}/{docket}",
        "first_party": case.get("first_party"),
        "first_party_label": case.get("first_party_label"),
        "second_party": case.get("second_party"),
        "second_party_label": case.get("second_party_label"),
        "question": " ".join(q),
    }


def parties_line(info: dict) -> str:
    return (
        f"{info['first_party_label']}: {info['first_party']}\n"
        f"{info['second_party_label']}: {info['second_party']}"
    )
