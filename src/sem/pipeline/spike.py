"""Task 7 spike: run the full pipeline on 3 cases and write reports/spike/<docket>.md."""

from __future__ import annotations

import sys
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from sem.audit import log as audit
from sem.index import store
from sem.pipeline.graph import build_graph, run_config
from sem.pipeline.report import render

ROOT = Path(__file__).resolve().parents[3]
OUT_DIR = ROOT / "reports" / "spike"
CASES = ["23-477", "24-656", "23-1007"]


def main(cases: list[str]) -> None:
    run_id = "spike-" + datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    audit.ensure_schema()
    config = {**run_config(), "cases": cases}
    audit.log_run(run_id, config)
    print(f"run {run_id}\nconfig: {config}\n", flush=True)
    graph = build_graph()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for docket in cases:
        t = time.time()
        store.index_docket(docket, 2024)
        state = graph.invoke({"run_id": run_id, "docket": docket, "term": 2024})
        path = OUT_DIR / f"{docket}.md"
        path.write_text(render({**state, "run_id": run_id, "term": 2024}), encoding="utf-8")
        st = Counter(c.get("status") for c in state["claims"])
        leans = Counter(p["position"]["lean"] for p in state["positions"].values())
        print(
            f"{docket}: claims {len(state['claims'])} kept {st['kept']} refused "
            f"{st['refused']} | leans {dict(leans)} | {time.time() - t:.0f}s -> "
            f"{path.relative_to(ROOT)}",
            flush=True,
        )


if __name__ == "__main__":
    main(sys.argv[1:] or CASES)
