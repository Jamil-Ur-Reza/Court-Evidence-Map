"""Task 11: the whole evaluation from one command.

    uv run python -m sem.eval.run

Steps (each resumable; LLM calls are cached, so a rerun replays them without network calls):
1. baselines (a) summarize and (b) RAG on the 50 test cases
2. ask_with_citations on the trick + answerable questions (refusal accuracy), ask-v1 and ask-v2
3. case chat on the test conversations (shipped chat prompt, paid providers)
4. DeepEval faithfulness for the evidence map and both baselines
5. the 100-claim hand-label sample (drawn once; labelled by a person)
6. metrics, charts and reports/eval.md (sem.eval.report)

The evidence-map run itself is Task 9 (sem.pipeline.full_run); this reads its saved output.
"""

from __future__ import annotations

import json
import sys

from sem.eval import baselines, calibrate, chat_eval, faithfulness, refusal, report
from sem.pipeline.chat import CHAT_PROMPT
from sem.pipeline.full_run import STATE_DIR, test_cases


def main(steps: list[str]) -> None:
    steps = steps or ["baselines", "ask", "chat", "faithfulness", "sample", "report"]
    cases = test_cases()
    failed: list[str] = []
    if "baselines" in steps:
        print("== baselines", flush=True)
        failed += baselines.run(cases)
    if "ask" in steps:
        print("== ask (refusal eval)", flush=True)
        for prompt in refusal.VERSIONS:
            failed += refusal.run(prompt)
    if "chat" in steps:
        print("== chat", flush=True)
        failed += chat_eval.run("test", CHAT_PROMPT)
    if "faithfulness" in steps:
        print("== faithfulness", flush=True)
        failed += faithfulness.run(cases, STATE_DIR)
    if "sample" in steps and not calibrate.SAMPLE_FILE.exists():
        recs = {p.stem: json.loads(p.read_text("utf-8")) for p in STATE_DIR.glob("*.json")}
        calibrate.sample(recs)
    if "report" in steps:
        report.main()
    print(f"\nfailed items this pass: {failed or 'none'} (rerun to retry)")


if __name__ == "__main__":
    main(sys.argv[1:])
