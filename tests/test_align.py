from sem.ingest import align

LINES = [
    {"page": 3, "line": 1, "text": "C O N T E N T S"},
    {"page": 4, "line": 1, "text": "P R O C E E D I N G S"},
    {"page": 4, "line": 2, "text": "CHIEF JUSTICE ROBERTS: We'll hear"},
    {"page": 4, "line": 3, "text": "argument this morning."},
    {"page": 4, "line": 4, "text": "GENERAL PRELOGAR: Mr. Chief Justice,"},
    {"page": 5, "line": 1, "text": "and may it please the Court:"},
]
TURNS = [
    {"text": "We'll hear argument this morning."},
    {"text": "Mr. Chief Justice, and may it please the Court:"},
    {"text": "Completely unrelated words nowhere present."},
]


def test_normalise():
    assert align.normalise("We'll hear -- SB1, Court's") == ["well", "hear", "sb1", "courts"]


def test_align_turns():
    rows = align.align_turns(TURNS, LINES)
    assert [r["aligned"] for r in rows] == [True, True, False]
    assert (rows[0]["page_start"], rows[0]["line_start"]) == (4, 2)
    assert (rows[0]["page_end"], rows[0]["line_end"]) == (4, 3)
    assert (rows[1]["page_start"], rows[1]["line_start"]) == (4, 4)
    assert (rows[1]["page_end"], rows[1]["line_end"]) == (5, 1)
    assert rows[2]["page_start"] is None


def test_spoken_text():
    assert align.spoken_text("CHIEF JUSTICE ROBERTS: We'll hear") == "We'll hear"
    assert align.spoken_text("MR. CLEMENT: Mr. Chief Justice, and") == "Mr. Chief Justice, and"
    assert align.spoken_text("ORAL ARGUMENT OF PAUL D. CLEMENT ON BEHALF OF THE") == ""
    assert align.spoken_text("AEDPA.") == "AEDPA."
    assert align.spoken_text("the statute says: no") == "the statute says: no"


def test_label_words_do_not_attract_turns():
    lines = [
        {"page": 4, "line": 1, "text": "P R O C E E D I N G S"},
        {"page": 4, "line": 2, "text": "MR. WAXMAN: Okay."},
        {"page": 4, "line": 3, "text": "JUSTICE SOTOMAYOR: Counselor, no"},
    ]
    turns = [{"text": "Okay."}, {"text": "Justice Sotomayor?"}, {"text": "Counselor, no"}]
    rows = align.align_turns(turns, lines)
    assert [r["aligned"] for r in rows] == [True, False, True]
