"""Task 9: full run on the frozen OT2024 test set.

    uv run python -m sem.pipeline.full_run freeze   # pick and save the 50 test cases (once)
    uv run python -m sem.pipeline.full_run run      # run them (resumable; finished cases skipped)
    uv run python -m sem.pipeline.full_run counts   # audit-log rows per case vs pipeline claims

The test set is 50 cases drawn (seed 7) from the OT2024 cases with aligned turns and a full SCDB
vote record, leaving out the 3 spike cases, which were looked at while fixing prompts. Settings
are the ones frozen on the dev set (reports/dev/decisions.md). All cases share one run id, so the
audit log holds the whole run; a case is logged only once its pipeline finishes.
"""

from __future__ import annotations

import json
import random
import sys
import time
from collections import Counter

from sem.audit import log as audit
from sem.db import connect
from sem.index import store
from sem.llm import LLMError
from sem.paths import PROCESSED, ROOT, TEST_TERM, aligned_dir, votes_path
from sem.pipeline import prompts as P
from sem.pipeline.graph import build_graph, run_config
from sem.pipeline.report import render
from sem.pipeline.spike import CASES as SPIKE_CASES

RUN_ID = "test-v1"
N_TEST = 50
SEED = 7
CASES_FILE = PROCESSED / f"test_cases_{TEST_TERM}.json"
STATE_DIR = PROCESSED / "test_runs" / RUN_ID
MAP_DIR = ROOT / "reports" / "test"
PROMPTS = dict(P.DEFAULT)


def freeze() -> list[str]:
    if CASES_FILE.exists():
        raise SystemExit(f"{CASES_FILE.relative_to(ROOT)} exists; the test set is frozen")
    data = json.loads(votes_path(TEST_TERM).read_text("utf-8"))
    eligible = sorted(
        c["docket"]
        for c in data["cases"]
        if c["n_votes"] + len(c["recused"]) == 9
        and c["party_winning"] in (0, 1)
        and (aligned_dir(TEST_TERM) / f"{c['docket']}.jsonl").exists()
    )
    pool = [d for d in eligible if d not in SPIKE_CASES]
    test = sorted(random.Random(SEED).sample(pool, N_TEST))
    record = {
        "term": TEST_TERM,
        "seed": SEED,
        "eligible": eligible,
        "excluded_spike": [d for d in eligible if d in SPIKE_CASES],
        "not_drawn": sorted(set(pool) - set(test)),
        "test": test,
    }
    CASES_FILE.write_text(json.dumps(record, indent=1), encoding="utf-8")
    print(
        f"eligible {len(eligible)}, spike excluded {len(record['excluded_spike'])}, "
        f"test {len(test)}, not drawn: {record['not_drawn']}"
    )
    return test


def test_cases() -> list[str]:
    return json.loads(CASES_FILE.read_text("utf-8"))["test"]


def _run_logged() -> bool:
    with connect() as conn:
        return bool(conn.execute("SELECT 1 FROM audit_runs WHERE run_id=%s", (RUN_ID,)).fetchone())


def run() -> None:
    cases = test_cases()
    audit.ensure_schema()
    if not _run_logged():
        audit.log_run(RUN_ID, {**run_config(PROMPTS), "term": TEST_TERM, "cases": cases})
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    MAP_DIR.mkdir(parents=True, exist_ok=True)
    graph = build_graph()
    failed = []
    for i, docket in enumerate(cases, 1):
        path = STATE_DIR / f"{docket}.json"
        if path.exists():
            continue
        store.index_docket(docket, TEST_TERM)
        t = time.time()
        try:
            state = graph.invoke(
                {"run_id": RUN_ID, "docket": docket, "term": TEST_TERM, "prompts": PROMPTS}
            )
        except LLMError as e:
            failed.append(docket)
            print(
                f"[{i:2}/{len(cases)}] {docket:<9} FAILED after {time.time() - t:.0f}s: {e}",
                flush=True,
            )
            continue
        elapsed = time.time() - t
        path.write_text(
            json.dumps(
                {
                    "run_id": RUN_ID,
                    "docket": docket,
                    "elapsed_s": round(elapsed, 1),
                    **{k: state[k] for k in ("info", "claims", "positions")},
                },
                ensure_ascii=False,
                indent=1,
            ),
            encoding="utf-8",
        )
        (MAP_DIR / f"{docket}.md").write_text(
            render({**state, "run_id": RUN_ID, "term": TEST_TERM}), encoding="utf-8"
        )
        st = Counter(c.get("status") for c in state["claims"])
        print(
            f"[{i:2}/{len(cases)}] {docket:<9} claims {len(state['claims']):3} kept {st['kept']:3}"
            f" refused {st['refused']:3} | {elapsed:.0f}s",
            flush=True,
        )
    print(f"\nfailed this pass: {failed or 'none'} (rerun to retry)")


def counts() -> bool:
    """Audit rows per case vs the claims and positions the pipeline produced. True if complete."""
    with connect() as conn:
        rows = conn.execute(
            """SELECT docket, status, count(*) FROM audit_claims WHERE run_id=%s
               GROUP BY docket, status""",
            (RUN_ID,),
        ).fetchall()
        pos = dict(
            conn.execute(
                "SELECT docket, count(*) FROM audit_positions WHERE run_id=%s GROUP BY docket",
                (RUN_ID,),
            ).fetchall()
        )
        dup = conn.execute(
            """SELECT count(*) FROM (SELECT claim_id FROM audit_claims WHERE run_id=%s
               GROUP BY claim_id HAVING count(*) > 1) x""",
            (RUN_ID,),
        ).fetchone()[0]
    audit_n: dict[str, Counter] = {}
    for d, s, n in rows:
        audit_n.setdefault(d, Counter())[s] = n
    print(f"run {RUN_ID}\n")
    print(
        f"{'docket':<10}{'claims':>7}{'kept':>6}{'refused':>8}{'audit rows':>11}"
        f"{'justices':>9}{'match':>7}"
    )
    tot = Counter()
    complete = True
    missing = []
    for d in test_cases():
        path = STATE_DIR / f"{d}.json"
        if not path.exists():
            missing.append(d)
            complete = False
            continue
        s = json.loads(path.read_text("utf-8"))
        st = Counter(c["status"] for c in s["claims"])
        a = audit_n.get(d, Counter())
        ok = (a["kept"], a["refused"]) == (st["kept"], st["refused"]) and pos.get(d, 0) == len(
            s["positions"]
        )
        complete &= ok
        tot.update(
            claims=len(s["claims"]),
            kept=st["kept"],
            refused=st["refused"],
            audit=a.total(),
            justices=pos.get(d, 0),
            cases=1,
        )
        print(
            f"{d:<10}{len(s['claims']):>7}{st['kept']:>6}{st['refused']:>8}{a.total():>11}"
            f"{pos.get(d, 0):>9}{'yes' if ok else 'NO':>7}"
        )
    print(
        f"\n{'total':<10}{tot['claims']:>7}{tot['kept']:>6}{tot['refused']:>8}{tot['audit']:>11}"
        f"{tot['justices']:>9}"
    )
    print(f"cases done: {tot['cases']}/{len(test_cases())}; not done: {missing or 'none'}")
    print(f"duplicate claim ids in audit: {dup}")
    verdict = "yes" if complete and not dup else "NO"
    print(f"every claim (kept and refused) has an audit row: {verdict}")
    return complete and not dup


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "counts"
    {"freeze": freeze, "run": run, "counts": counts}[cmd]()
