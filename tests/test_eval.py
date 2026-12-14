import pytest

from sem.eval import baselines, calibrate, faithfulness
from sem.paths import aligned_dir


def test_cohen_kappa():
    assert calibrate.cohen_kappa(["a", "b", "a"], ["a", "b", "a"]) == 1.0
    # classic 2x2 example: po = 0.7, pe = 0.5 -> 0.4
    a = ["y"] * 5 + ["n"] * 5
    b = ["y"] * 4 + ["n"] + ["y"] * 2 + ["n"] * 3
    assert calibrate.cohen_kappa(a, b) == pytest.approx(0.4)
    assert calibrate.cohen_kappa([], []) is None


HAVE = (aligned_dir(2024) / "23-1039.jsonl").exists()


@pytest.mark.skipif(not HAVE, reason="aligned turns not built")
def test_rag_windows_cover_transcript():
    w = baselines.windows("23-1039")
    assert w[0]["id"] == "C1" and all(len(x["text"].split()) <= baselines.WINDOW for x in w)
    words = sum(len(t.split()) for t in baselines.transcript("23-1039").split())
    assert len(w) >= words // baselines.WINDOW


@pytest.mark.skipif(not HAVE, reason="aligned turns not built")
def test_faithfulness_segments_keep_turns_whole():
    segs = faithfulness.segments("23-1039")
    full = baselines.transcript("23-1039")
    assert "\n\n".join(segs) == full
