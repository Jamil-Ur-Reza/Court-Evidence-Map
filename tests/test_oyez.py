from sem.ingest import oyez

CASE = {
    "advocates": [
        {"advocate": {"ID": 2, "name": "A. Advocate"}, "advocate_description": "for the Petitioner"}
    ]
}
ARGUMENT = {
    "id": 99,
    "transcript": {
        "sections": [
            {
                "turns": [
                    {
                        "start": 0.1,
                        "stop": 7.3,
                        "speaker": {
                            "ID": 1,
                            "name": "J. Justice",
                            "roles": [{"type": "scotus_justice"}],
                        },
                        "text_blocks": [{"text": " We'll hear  argument."}, {"text": "Counsel."}],
                    },
                    {
                        "start": 7.3,
                        "stop": 9.0,
                        "speaker": {"ID": 2, "name": "A. Advocate", "roles": []},
                        "text_blocks": [{"text": "May it please the Court."}],
                    },
                    {"start": 9.0, "stop": 9.5, "speaker": None, "text_blocks": [{"text": "x"}]},
                ]
            }
        ]
    },
}


def test_parse_turns():
    turns = oyez.parse_turns(ARGUMENT, oyez.advocate_sides(CASE), "00-1")
    assert [t["role"] for t in turns] == ["justice", "advocate", "unknown"]
    assert turns[0]["text"] == "We'll hear argument. Counsel."
    assert turns[0]["turn_id"] == "00-1:99:0:0"
    assert turns[1]["side"] == "for the Petitioner"
    assert (turns[1]["start"], turns[1]["stop"]) == (7.3, 9.0)


def test_non_case_response_is_not_found(monkeypatch):
    monkeypatch.setattr(oyez, "fetch_json", lambda url: [{"ID": 1, "name": "Unrelated"}])
    import pytest

    with pytest.raises(oyez.CaseNotFound):
        oyez.fetch_case_turns("24-109")
