import pytest

from sem.ingest import scdb

try:
    scdb.find_csv()
    HAVE_DATA = True
except FileNotFoundError:
    HAVE_DATA = False

pytestmark = pytest.mark.skipif(not HAVE_DATA, reason="SCDB CSV not downloaded")


def test_term_2024_and_skrmetti():
    votes = scdb.load_votes(term=2024)
    assert votes
    skrmetti = scdb.votes_for_docket("23-477", votes)
    assert len(skrmetti) == 9
    assert {v.case_name for v in skrmetti} == {"UNITED STATES v. SKRMETTI"}
    assert all(v.majority in (1, 2) for v in skrmetti)
