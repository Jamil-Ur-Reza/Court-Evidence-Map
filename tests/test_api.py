from fastapi.testclient import TestClient

from sem.api import app as api
from sem.api import store

client = TestClient(api.app)
DOCKET = "22-7466"  # Glossip v. Oklahoma, in the frozen test set


def test_cases():
    r = client.get("/cases")
    assert r.status_code == 200
    cases = r.json()
    assert len(cases) == 50
    assert {"docket", "case_name", "question", "claims_published"} <= set(cases[0])


def test_case_map_only_published_claims_with_cites():
    m = client.get(f"/cases/{DOCKET}").json()
    assert m["case_name"] == "Glossip v. Oklahoma"
    state = store._state(DOCKET)
    kept = {c["claim_id"] for c in state["claims"] if c["status"] == "kept"}
    shown = [c for p in m["justices"] + m["advocates"] for c in p["claims"]]
    assert shown and {c["claim_id"] for c in shown} <= kept
    for c in shown:
        assert c["quote"] and c["page_line"] and c["pdf_link"].startswith(m["pdf_url"] + "#page=")
        assert c["verifier"] in ("supported", "partial")
    for j in m["justices"]:  # concerns only point at published claims of that justice
        own = {c["claim_id"] for c in j["claims"]}
        for k in j["concerns"]:
            assert set(k["claim_ids"]) <= own


def test_speaker_lookup():
    r = client.get(f"/cases/{DOCKET}/speakers/Chief Justice")
    assert r.status_code == 200 and r.json()["speaker"] == "John G. Roberts, Jr."
    assert client.get(f"/cases/{DOCKET}/speakers/kagan").json()["speaker"] == "Elena Kagan"
    assert client.get(f"/cases/{DOCKET}/speakers/Nobody").status_code == 404


def test_unknown_docket():
    assert client.get("/cases/99-999").status_code == 404


def test_ask_wiring(monkeypatch):
    monkeypatch.setattr(
        store, "ask", lambda d, q: {"docket": d, "question": q, "status": "refused"}
    )
    r = client.post(f"/cases/{DOCKET}/ask", json={"question": "Who won?"})
    assert r.status_code == 200 and r.json()["status"] == "refused"
    assert client.post(f"/cases/{DOCKET}/ask", json={"question": ""}).status_code == 422


def test_prose_has_no_claim_ids_and_loops_are_withheld():
    import re

    withheld = []
    for d in store.dockets():
        for j in store.case_map(d)["justices"]:
            texts = [j["rationale"]] + [k["summary"] for k in j["concerns"]]
            assert not any(re.search(r":\d+\]|[a-z]-[a-z]+:\d", t) for t in texts), d
            if j["rationale_withheld"]:
                withheld.append((d, j["speaker"]))
                assert j["rationale"] == store.WITHHELD
    # the two synthesis outputs with a repetition loop (see the run state files)
    assert sorted(withheld) == [("23-1141", "Elena Kagan"), ("23-621", "Sonia Sotomayor")]
