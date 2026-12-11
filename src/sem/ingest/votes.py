"""Join one term's transcript dockets to SCDB justice votes (OT2024 = test, OT2023 = dev).

For each docket in data/processed/transcripts_<term>.json, take the SCDB rows with that term and
the same docket. A row with no vote value is recorded as non-participation (recusal); SCDB does not
give a reason. Dockets with no rows for the term are reported as mismatches, with the terms they do
appear in, and are not filled from another term.

SCDB justice names (e.g. "SSotomayor") are mapped to Oyez speaker names (e.g. "Sonia Sotomayor")
by last name, using the justice speakers across all Oyez turn files (a justice who did not speak in
one argument still gets a name).
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict

from sem.ingest import scdb
from sem.paths import PROCESSED, ROOT, manifest_path, votes_path

TURNS_ROOT = PROCESSED / "turns"

# SCDB justiceName -> last name, for the justices who sat in OT2023 and OT2024 (same nine).
SCDB_LAST_NAME = {
    "JGRoberts": "Roberts",
    "CThomas": "Thomas",
    "SAAlito": "Alito",
    "SSotomayor": "Sotomayor",
    "EKagan": "Kagan",
    "NMGorsuch": "Gorsuch",
    "BMKavanaugh": "Kavanaugh",
    "ACBarrett": "Barrett",
    "KBJackson": "Jackson",
}


def oyez_justice_names() -> dict[str, str]:
    """Last name -> Oyez full name for every justice who speaks in any Oyez turn file."""
    out: dict[str, set[str]] = defaultdict(set)
    for path in sorted(TURNS_ROOT.rglob("*.jsonl")):
        with path.open(encoding="utf-8") as f:
            for line in f:
                t = json.loads(line)
                if t["role"] == "justice" and t["speaker"]:
                    out[t["speaker"].replace(", Jr.", "").split()[-1]].add(t["speaker"])
    clashes = {k: v for k, v in out.items() if len(v) > 1}
    if clashes:
        raise ValueError(f"several Oyez names share a last name: {clashes}")
    return {k: next(iter(v)) for k, v in out.items()}


def join(term: int = 2024) -> tuple[list[dict], list[dict]]:
    manifest = json.loads(manifest_path(term).read_text("utf-8"))
    by_docket: dict[str, list[scdb.JusticeVote]] = defaultdict(list)
    for v in scdb.iter_votes():
        by_docket[v.docket].append(v)

    names = oyez_justice_names()
    cases, mismatches = [], []
    for m in manifest:
        docket = m["docket"]
        rows = [v for v in by_docket.get(docket, []) if v.term == term]
        if not rows:
            other_terms = sorted({v.term for v in by_docket.get(docket, [])})
            mismatches.append(
                {
                    "docket": docket,
                    "case_name": m["case_name"],
                    "problem": f"no SCDB rows for term {term}",
                    "scdb_terms_for_docket": other_terms,
                }
            )
            continue
        votes, recused, problems = [], [], []
        for v in rows:
            last = SCDB_LAST_NAME.get(v.justice_name)
            if last is None:
                problems.append(f"unknown SCDB justice {v.justice_name}")
            entry = {
                "scdb_justice": v.justice_name,
                "oyez_name": names.get(last) if last else None,
                "vote": v.vote,
                "vote_label": v.vote_label,
                "majority": v.majority,
                "majority_label": v.majority_label,
                "direction": v.direction,
            }
            (recused if v.vote is None else votes).append(entry)
        if len(rows) != 9:
            problems.append(f"{len(rows)} SCDB rows, expected 9")
        if len({v.docket_id for v in rows}) != 1:
            problems.append("more than one SCDB docketId")
        case = {
            "docket": docket,
            "transcript_case_name": m["case_name"],
            "scdb_case_name": rows[0].case_name,
            "scdb_case_id": rows[0].case_id,
            "scdb_docket_id": rows[0].docket_id,
            "term": term,
            "date_argument": rows[0].date_argument,
            "date_decision": rows[0].date_decision,
            "party_winning": rows[0].party_winning,
            "n_votes": len(votes),
            "votes": votes,
            "recused": recused,
        }
        cases.append(case)
        if problems or len(votes) + len(recused) != 9:
            mismatches.append({"docket": docket, "case_name": m["case_name"], "problem": problems})
    return cases, mismatches


def vote_sides(docket: str, term: int = 2024) -> dict[str, dict]:
    """Oyez justice name -> {"majority_label", "side"} from the saved join, where side is the party
    the justice voted for (petitioner / respondent), "recused", or None if SCDB partyWinning is
    unclear. Empty if the docket was not joined."""
    path = votes_path(term)
    if not path.exists():
        return {}
    data = json.loads(path.read_text("utf-8"))
    case = next((c for c in data["cases"] if c["docket"] == docket), None)
    if not case:
        return {}
    # SCDB partyWinning: 1 petitioning party received a favorable disposition, 0 none apparent,
    # 2 unclear (codebook appendix varPartyWinning).
    winner = {1: "petitioner", 0: "respondent"}.get(case["party_winning"])
    loser = {"petitioner": "respondent", "respondent": "petitioner"}.get(winner)
    out = {
        v["oyez_name"]: {
            "majority_label": v["majority_label"],
            "side": (winner if v["majority_label"] == "majority" else loser) if winner else None,
        }
        for v in case["votes"]
    }
    out.update(
        {v["oyez_name"]: {"majority_label": "recused", "side": "recused"} for v in case["recused"]}
    )
    return out


def main(term: int = 2024) -> None:
    cases, mismatches = join(term)
    OUT = votes_path(term)
    OUT.write_text(
        json.dumps({"cases": cases, "mismatches": mismatches}, indent=2), encoding="utf-8"
    )
    not_found = sum(1 for x in mismatches if "scdb_terms_for_docket" in x)
    print(f"transcript dockets: {len(cases) + not_found}")
    print(f"joined to SCDB term {term}: {len(cases)}")
    full = [c for c in cases if c["n_votes"] == 9]
    with_recusal = [c for c in cases if c["recused"]]
    print(f"  9 votes: {len(full)}")
    print(f"  8 votes + noted recusal: {len(with_recusal)}")
    for c in with_recusal:
        who = ", ".join(r["scdb_justice"] for r in c["recused"])
        print(f"    {c['docket']:<9} {c['scdb_case_name']}: recused {who}; {c['n_votes']} votes")
    unmapped = [
        (c["docket"], v["scdb_justice"]) for c in cases for v in c["votes"] if not v["oyez_name"]
    ]
    print(f"  votes with no matching Oyez speaker name: {unmapped or 'none'}")
    print(f"\nmismatches: {len(mismatches)}")
    for x in mismatches:
        print(f"  {x}")
    print(f"\nwritten: {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 2024)
