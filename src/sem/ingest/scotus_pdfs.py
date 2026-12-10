"""OT2024 oral argument transcripts from supremecourt.gov.

1. Scrape the listing page for transcript PDF links (docket, case name, argument date, URL).
2. Download each PDF to data/raw/pdfs/2024/ (via the cached, polite fetcher).
3. Extract the numbered transcript lines as (page, line, text).

Transcript pages start with an "Official" header followed by the page number, then lines numbered
1-25, then a court reporter footer. The word index at the end of each PDF does not follow that
layout and is skipped.
"""

from __future__ import annotations

import io
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import urljoin

import pdfplumber
from bs4 import BeautifulSoup

from sem.http import fetch

ROOT = Path(__file__).resolve().parents[3]
LISTING_URL = "https://www.supremecourt.gov/oral_arguments/argument_transcript/{term}"
PDF_DIR = ROOT / "data" / "raw" / "pdfs"
PROCESSED_DIR = ROOT / "data" / "processed"

_PDF_HREF = re.compile(r"argument_transcripts/(\d{4})/([^/]+\.pdf)$", re.I)
_NUMBERED_LINE = re.compile(r"^(\d{1,2})(?:\s+(.*))?$")
LINES_PER_PAGE = 25


@dataclass(frozen=True)
class TranscriptLink:
    docket: str
    case_name: str
    argued: str
    url: str
    filename: str


@dataclass(frozen=True)
class TranscriptLine:
    page: int
    line: int
    text: str


def parse_listing(html: str, base_url: str) -> list[TranscriptLink]:
    """Return the transcript links on a listing page, in page order."""
    soup = BeautifulSoup(html, "html.parser")
    links = []
    for a in soup.find_all("a", href=True):
        url = urljoin(base_url, a["href"])
        m = _PDF_HREF.search(url)
        if not m:
            continue
        cells = a.find_parent("tr").find_all("td")
        name_span = cells[0].find_all("span")
        case_name = name_span[-1].get_text(strip=True) if len(name_span) > 1 else ""
        argued = cells[1].get_text(strip=True) if len(cells) > 1 else ""
        links.append(
            TranscriptLink(
                docket=a.get_text(strip=True),
                case_name=case_name,
                argued=argued,
                url=url,
                filename=m.group(2),
            )
        )
    return links


def list_transcripts(term: int = 2024) -> list[TranscriptLink]:
    url = LISTING_URL.format(term=term)
    return parse_listing(fetch(url).decode("utf-8"), url)


def download(link: TranscriptLink, term: int = 2024) -> Path:
    dest = PDF_DIR / str(term) / link.filename
    dest.parent.mkdir(parents=True, exist_ok=True)
    fetch(link.url, dest=dest)
    return dest


def parse_page_text(text: str) -> list[TranscriptLine]:
    """Parse one PDF page's text. Returns [] for pages that are not numbered transcript pages."""
    rows = [r.strip() for r in text.splitlines()]
    if len(rows) < 2 or rows[0] != "Official" or not rows[1].isdigit():
        return []
    page = int(rows[1])
    out, expected = [], 1
    for row in rows[2:]:
        m = _NUMBERED_LINE.match(row)
        if m and int(m.group(1)) == expected:
            out.append(TranscriptLine(page, expected, (m.group(2) or "").strip()))
            expected += 1
            if expected > LINES_PER_PAGE:
                break
    return out


def extract_lines(pdf_path: Path) -> list[TranscriptLine]:
    lines: list[TranscriptLine] = []
    with pdfplumber.open(io.BytesIO(pdf_path.read_bytes())) as pdf:
        for p in pdf.pages:
            lines.extend(parse_page_text(p.extract_text() or ""))
    return lines


def write_lines(docket: str, lines: list[TranscriptLine], term: int = 2024) -> Path:
    out = PROCESSED_DIR / "transcripts" / str(term) / f"{docket}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as f:
        for ln in lines:
            f.write(json.dumps(asdict(ln), ensure_ascii=False) + "\n")
    return out


def main(term: int = 2024) -> None:
    links = list_transcripts(term)
    print(f"listing: {LISTING_URL.format(term=term)}")
    print(f"transcript links found: {len(links)}")
    manifest = PROCESSED_DIR / f"transcripts_{term}.json"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps([asdict(x) for x in links], indent=2), encoding="utf-8")
    print(f"manifest: {manifest.relative_to(ROOT)}")

    problems = []
    for i, link in enumerate(links, 1):
        try:
            pdf = download(link, term)
            lines = extract_lines(pdf)
            write_lines(link.docket, lines, term)
            pages = len({ln.page for ln in lines})
            print(f"[{i:2}/{len(links)}] {link.docket:<10} {pages:3} pages {len(lines):5} lines")
            if not lines:
                problems.append((link.docket, "no numbered lines extracted"))
        except Exception as e:  # report, do not hide
            problems.append((link.docket, repr(e)))
            print(f"[{i:2}/{len(links)}] {link.docket:<10} ERROR {e!r}")
    print(f"\nproblems: {len(problems)}")
    for d, msg in problems:
        print(f"  {d}: {msg}")


if __name__ == "__main__":
    main()
