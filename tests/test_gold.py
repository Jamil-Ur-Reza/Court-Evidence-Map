import pytest

from sem.eval import gold


@pytest.mark.skipif(not gold.TRICK_FILE.exists(), reason="gold set not built")
def test_gold_and_trick_questions_validate():
    assert gold.validate()
