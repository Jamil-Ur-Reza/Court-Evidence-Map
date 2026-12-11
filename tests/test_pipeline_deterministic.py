import psycopg
import pytest

from sem.audit import log as audit
from sem.db import connect
from sem.pipeline.case_info import advocate_side
from sem.pipeline.quote_check import check_claim, check_quote

TURN = (
    "Much of your -- the latter part of your opening statement suggests that the  "
    "--well, it's for minors."
)


def test_exact_and_normalized_and_fuzzy():
    assert check_quote("the latter part of your opening statement", TURN).method == "exact"
    r = check_quote("The latter part of your opening statement, suggests", TURN)
    assert (
        r.method == "normalized" and r.span == "the latter part of your opening statement suggests"
    )
    r = check_quote("the latter part of the opening statement suggests that", TURN)
    assert r.passed and r.method == "fuzzy"
    assert r.span.startswith("the latter part") and r.span in " ".join(TURN.split())


def test_rejects_invented_or_short_quotes():
    assert not check_quote("this law is plainly unconstitutional and must fall", TURN).passed
    assert check_quote("it's for", TURN).reason.startswith("quote shorter")


def test_check_claim_attribution_and_retrieval():
    turns = {"t1": {"speaker": "Clarence Thomas", "text": TURN}}
    c = {"turn_id": "t1", "speaker": "Clarence Thomas", "quote": "your opening statement suggests"}
    assert check_claim(c, turns, {"t1"}).passed
    assert "not in the retrieved set" in check_claim(c, turns, set()).reason
    other = {**c, "speaker": "Elena Kagan"}
    assert "not Elena Kagan" in check_claim(other, turns, {"t1"}).reason


@pytest.mark.parametrize(
    "desc,side",
    [
        ("for the Petitioner", "petitioner"),
        ("for the Respondents L.W., et al., supporting the Petitioner", "petitioner"),
        ("for the Respondents Jonathan Skrmetti, et al.", "respondent"),
        ("for the United States, as amicus curiae, supporting neither party", "unclear"),
        ("for the Applicants", "petitioner"),
        (None, "unclear"),
    ],
)
def test_advocate_side(desc, side):
    assert advocate_side(desc) == side


def test_audit_tables_are_append_only():
    audit.ensure_schema()
    audit.log_run("test-append-only", {"test": True})
    with connect() as conn, pytest.raises(psycopg.errors.RaiseException):
        conn.execute("UPDATE audit_runs SET config = '{}' WHERE run_id = 'test-append-only'")
    with connect() as conn, pytest.raises(psycopg.errors.RaiseException):
        conn.execute("DELETE FROM audit_runs WHERE run_id = 'test-append-only'")


def test_quote_location_skrmetti():
    from sem.paths import transcripts_dir
    from sem.pipeline.cite import quote_location

    if not (transcripts_dir(2024) / "23-477.jsonl").exists():
        pytest.skip("transcript not extracted")
    turn = {"page_start": 6, "line_start": 13, "page_end": 6, "line_end": 21}
    loc = quote_location("23-477", "why isn't this simply a case of age classification", turn)
    assert loc["precision"] == "quote"
    assert loc["page_start"] == loc["page_end"] == 6
    assert 13 <= loc["line_start"] <= loc["line_end"] <= 21
    miss = quote_location("23-477", "words that are not in this turn at all", turn)
    assert miss["precision"] == "turn"


def test_addressees_next_advocate_in_section():
    from sem.pipeline.graph import addressees

    def t(i, sec, speaker, role, side=None):
        return {"turn_id": f"d:1:{sec}:{i}", "speaker": speaker, "role": role, "side": side}

    turns = [
        t(0, 0, "Roberts", "justice"),
        t(1, 0, "Ms. P", "advocate", "for the Petitioner"),
        t(2, 0, "Kagan", "justice"),
        t(3, 0, "Ms. P", "advocate", "for the Petitioner"),
        t(4, 0, "Alito", "justice"),  # last in section: falls back to the previous advocate
        t(0, 1, "Thomas", "justice"),
        t(1, 1, "Mr. R", "advocate", "for the Respondent"),
    ]
    a = addressees(turns)
    assert a["d:1:0:2"] == {"speaker": "Ms. P", "side": "petitioner"}
    assert a["d:1:0:4"]["speaker"] == "Ms. P"
    assert a["d:1:1:0"] == {"speaker": "Mr. R", "side": "respondent"}
