"""Load the Supreme Court Database (SCDB) Justice Centered, Docket CSV.

Source: https://scdb.la.psu.edu/data/2026-release-01/ (Release SCDB_2026_01), downloaded by hand
into data/raw/scdb/ (zipped or unzipped).

Value labels below are copied from the SCDB codebook (2023 Release 01, the latest codebook posted at
https://scdb.la.psu.edu/documentation/), appendix entries varVote, varJusticeMajority and
varJusticeDirection.

Citation (format from the codebook's "Citing to the SCDB"): Harold J. Spaeth, Lee Epstein, et al.
2026 Supreme Court Database, Version 2026 Release 01. URL: http://supremecourtdatabase.org
"""

from __future__ import annotations

import csv
import io
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

RAW_DIR = Path(__file__).resolve().parents[3] / "data" / "raw" / "scdb"
CSV_NAME = "SCDB_2026_01_justiceCentered_Docket.csv"

VOTE_LABELS = {
    1: "voted with majority or plurality",
    2: "dissent",
    3: "regular concurrence",
    4: "special concurrence",
    5: "judgment of the Court",
    6: "dissent from a denial or dismissal of certiorari, or dissent from summary affirmation "
    "of an appeal",
    7: "jurisdictional dissent",
    8: "justice participated in an equally divided vote",
}
MAJORITY_LABELS = {1: "dissent", 2: "majority"}
DIRECTION_LABELS = {1: "conservative", 2: "liberal"}


@dataclass(frozen=True)
class JusticeVote:
    case_id: str
    docket_id: str
    term: int
    docket: str
    case_name: str
    date_argument: str
    date_decision: str
    justice: int
    justice_name: str
    vote: int | None
    majority: int | None
    direction: int | None
    party_winning: int | None
    case_disposition: int | None

    @property
    def vote_label(self) -> str | None:
        return VOTE_LABELS.get(self.vote) if self.vote is not None else None

    @property
    def majority_label(self) -> str | None:
        return MAJORITY_LABELS.get(self.majority) if self.majority is not None else None


def _int(value: str) -> int | None:
    value = value.strip()
    return int(value) if value else None


def find_csv(raw_dir: Path = RAW_DIR) -> Path:
    """Return the SCDB CSV or the zip that contains it."""
    for candidate in (raw_dir / CSV_NAME, *sorted(raw_dir.glob(f"{CSV_NAME}*.zip"))):
        if candidate.exists():
            return candidate
    raise FileNotFoundError(
        f"{CSV_NAME} (or a zip of it) not found in {raw_dir}. Download Justice Centered, Docket, "
        "CSV from https://scdb.la.psu.edu/data/2026-release-01/"
    )


def _open_text(path: Path) -> io.TextIOBase:
    if path.suffix == ".zip":
        zf = zipfile.ZipFile(path)
        (name,) = [n for n in zf.namelist() if n.endswith(".csv")]
        return io.TextIOWrapper(zf.open(name), encoding="utf-8", newline="")
    return path.open(encoding="utf-8", newline="")


def iter_votes(path: Path | None = None) -> Iterator[JusticeVote]:
    """Yield one JusticeVote per CSV row."""
    with _open_text(path or find_csv()) as f:
        for row in csv.DictReader(f):
            yield JusticeVote(
                case_id=row["caseId"],
                docket_id=row["docketId"],
                term=int(row["term"]),
                docket=row["docket"].strip(),
                case_name=row["caseName"],
                date_argument=row["dateArgument"],
                date_decision=row["dateDecision"],
                justice=int(row["justice"]),
                justice_name=row["justiceName"],
                vote=_int(row["vote"]),
                majority=_int(row["majority"]),
                direction=_int(row["direction"]),
                party_winning=_int(row["partyWinning"]),
                case_disposition=_int(row["caseDisposition"]),
            )


def load_votes(term: int | None = None, path: Path | None = None) -> list[JusticeVote]:
    return [v for v in iter_votes(path) if term is None or v.term == term]


def votes_for_docket(docket: str, votes: list[JusticeVote]) -> list[JusticeVote]:
    return [v for v in votes if v.docket == docket]


def main() -> None:
    all_votes = load_votes()
    term_2024 = [v for v in all_votes if v.term == 2024]
    print(f"source: {find_csv().name}")
    print(f"total rows: {len(all_votes)}")
    print(f"term 2024 rows: {len(term_2024)}")
    print(f"term 2024 dockets: {len({v.docket for v in term_2024})}")
    skrmetti = votes_for_docket("23-477", term_2024)
    print(f"\n23-477 {skrmetti[0].case_name if skrmetti else '(not found)'}: {len(skrmetti)} rows")
    for v in skrmetti:
        print(
            f"  {v.justice_name:<14} vote={v.vote} ({v.vote_label}); "
            f"majority={v.majority} ({v.majority_label})"
        )


if __name__ == "__main__":
    main()
