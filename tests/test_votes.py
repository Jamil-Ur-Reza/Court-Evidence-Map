import pytest

from sem.ingest import scdb, votes

try:
    scdb.find_csv()
    HAVE_DATA = votes.TURNS_DIR.exists()
except FileNotFoundError:
    HAVE_DATA = False


@pytest.mark.skipif(not HAVE_DATA, reason="SCDB CSV or Oyez turns not present")
def test_join():
    cases, mismatches = votes.join()
    by = {c["docket"]: c for c in cases}
    sk = by["23-477"]
    assert sk["n_votes"] == 9 and not sk["recused"]
    assert {v["oyez_name"] for v in sk["votes"] if v["majority_label"] == "dissent"} == {
        "Sonia Sotomayor",
        "Elena Kagan",
        "Ketanji Brown Jackson",
    }
    for c in cases:
        assert c["n_votes"] + len(c["recused"]) == 9
        assert all(v["oyez_name"] for v in c["votes"] + c["recused"])
