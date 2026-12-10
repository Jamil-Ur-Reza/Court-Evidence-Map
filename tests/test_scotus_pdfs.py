from pathlib import Path

import pytest

from sem.ingest import scotus_pdfs as sp

LISTING_SNIPPET = """<table><tr>
<td style="text-align: left;"><span style='display:block;width:80px;float:left;'>
<a href='../argument_transcripts/2024/23-477_hgdj.pdf' Target='_blank'>23-477</a></span>
<span style='display:block;'>United States v. Skrmetti</span></td>
<td style="text-align: center; width: 120px;">12/04/24</td></tr>
<tr><td><a href='../../publicinfo/reportersguide.pdf'>guide</a></td></tr></table>"""


def test_parse_listing():
    base = "https://www.supremecourt.gov/oral_arguments/argument_transcript/2024"
    (link,) = sp.parse_listing(LISTING_SNIPPET, base)
    assert link.docket == "23-477"
    assert link.case_name == "United States v. Skrmetti"
    assert link.argued == "12/04/24"
    assert link.url == (
        "https://www.supremecourt.gov/oral_arguments/argument_transcripts/2024/23-477_hgdj.pdf"
    )


def test_parse_page_text_numbered_and_index_pages():
    page = "Official\n4\n1 P R O C E E D I N G S\n2 (10:05 a.m.)\n3\nHeritage Reporting Corporation"
    lines = sp.parse_page_text(page)
    assert [(x.page, x.line, x.text) for x in lines] == [
        (4, 1, "P R O C E E D I N G S"),
        (4, 2, "(10:05 a.m.)"),
        (4, 3, ""),
    ]
    assert sp.parse_page_text("156\nOfficial\n1 94:1 140:2 24:25 AL [7] 1:7") == []


SKRMETTI = sp.PDF_DIR / "2024" / "23-477_hgdj.pdf"


@pytest.mark.skipif(not Path(SKRMETTI).exists(), reason="Skrmetti PDF not downloaded")
def test_skrmetti_extraction():
    lines = sp.extract_lines(SKRMETTI)
    pages = sorted({x.page for x in lines})
    assert pages == list(range(1, len(pages) + 1))
    assert all(sum(1 for x in lines if x.page == p) == 25 for p in pages)
    by_loc = {(x.page, x.line): x.text for x in lines}
    assert by_loc[(4, 3)] == "CHIEF JUSTICE ROBERTS: We'll hear"
    assert by_loc[(4, 9)] == "GENERAL PRELOGAR: Mr. Chief Justice,"
