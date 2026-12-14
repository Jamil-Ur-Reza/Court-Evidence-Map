"""LLM-as-judge faithfulness (DeepEval FaithfulnessMetric) of each system's map vs the transcript.

The judge model is the pipeline model through our OpenRouter client (cached, forced tool call per
DeepEval schema), wrapped as a DeepEvalBaseLLM. Two adaptations of DeepEval's metric:
- no truths extraction: the verdict prompt gets the transcript itself (all turns, "speaker: text",
  in ~2,500-word segments joined in order). In a trial on 23-1039, DeepEval's truths step reduced
  the 13k-word transcript to 70 general facts without who-said-what, and 59 of 67 claims about what
  a justice asked came back "borderline" (cannot tell), which measures nothing;
- claims are judged in batches of 10; if a batch returns a different number of verdicts than
  claims (seen in trials), each of its claims is judged on its own, so verdicts always line up.
Score as DeepEval computes it: share of claims whose verdict is not "no" (lenient: "borderline"
counts as faithful), plus a strict score that counts only "yes".

The judged text is each system's map as plain sentences: advocate points, justice concerns, and
the lean with its rationale. Quotes are left out, so the judge rates the claims themselves.
"""

from __future__ import annotations

import json
import os

os.environ.setdefault("DEEPEVAL_TELEMETRY_OPT_OUT", "1")

import deepeval  # noqa: E402
from deepeval.metrics import FaithfulnessMetric  # noqa: E402
from deepeval.models import DeepEvalBaseLLM  # noqa: E402
from deepeval.test_case import LLMTestCase  # noqa: E402
from pydantic import BaseModel  # noqa: E402

from sem.eval import baselines as B  # noqa: E402
from sem.index.store import load_turns  # noqa: E402
from sem.llm import LONG_PROVIDER, LLMError, call_tool, long_context_model  # noqa: E402
from sem.paths import PROCESSED, TEST_TERM  # noqa: E402

OUT_DIR = PROCESSED / "eval" / "faithfulness"
SEGMENT_WORDS = 2500
VERDICT_BATCH = 10
JUDGE_SYSTEM = (
    "You are a careful evaluation assistant. Follow the instructions in the user message "
    "exactly and answer by calling the answer function."
)


class _Text(BaseModel):
    text: str


class OpenRouterJudge(DeepEvalBaseLLM):
    def __init__(self):
        super().__init__(long_context_model())
        self.calls: list[dict] = []

    def load_model(self):
        return self.name

    def get_model_name(self) -> str:
        return f"{self.name} (OpenRouter)"

    def generate(self, prompt: str, schema: type[BaseModel] | None = None):
        r = call_tool(
            JUDGE_SYSTEM,
            prompt,
            "answer",
            "Return the answer.",
            schema or _Text,
            max_tokens=8000,
            model=self.name,
            provider=LONG_PROVIDER,
        )
        self.calls.append(
            {
                "request_hash": r.request_hash,
                "provider": r.provider,
                "cached": r.cached,
                "usage": r.usage,
            }
        )
        return r.parsed if schema else r.parsed.text

    async def a_generate(self, prompt: str, schema: type[BaseModel] | None = None):
        return self.generate(prompt, schema)


class SegmentedFaithfulness(FaithfulnessMetric):
    def _get_prompt(self, method, *args, template_class=None, **kwargs):
        # DeepEval finds templates by class name; use FaithfulnessMetric's unchanged
        return super()._get_prompt(
            method, *args, template_class=template_class or "FaithfulnessMetric", **kwargs
        )

    def _generate_truths(self, retrieval_context, multimodal):
        # the transcript text itself stands in for extracted truths (see module docstring)
        return list(retrieval_context)

    def _judge(self, claims, multimodal):
        self.claims = claims
        return list(super()._generate_verdicts(multimodal))

    def _generate_verdicts(self, multimodal):
        claims, verdicts = self.claims, []
        self.fallbacks = 0
        try:
            for i in range(0, len(claims), VERDICT_BATCH):
                batch = claims[i : i + VERDICT_BATCH]
                got = self._judge(batch, multimodal)
                if len(got) != len(batch):
                    # verdicts cannot be lined up with claims: judge each claim on its own
                    self.fallbacks += 1
                    got = []
                    for c in batch:
                        one = self._judge([c], multimodal)
                        got.append(one[0] if len(one) == 1 else None)
                verdicts += got
        finally:
            self.claims = claims
        return verdicts


def segments(docket: str, term: int = TEST_TERM) -> list[str]:
    segs, cur, n = [], [], 0
    for t in load_turns(docket, term):
        line = f"{t['speaker']}: {t['text']}"
        cur.append(line)
        n += len(line.split())
        if n >= SEGMENT_WORDS:
            segs.append("\n\n".join(cur))
            cur, n = [], 0
    if cur:
        segs.append("\n\n".join(cur))
    return segs


def _lean_line(justice: str, lean: str, conf: str, rationale: str) -> str:
    if lean == "unclear":
        return f"{justice}'s questions did not clearly favour either side. {rationale}"
    return f"{justice}'s questions seemed to favour the {lean} ({conf} confidence). {rationale}"


def render_pipeline(rec: dict) -> str:
    lines = [f"{c['speaker']}: {c['claim']}" for c in rec["claims"] if c["status"] == "kept"]
    for j, p in rec["positions"].items():
        pos = p["position"]
        lines += [f"{j} was concerned: {c['summary']}" for c in pos["concerns"]]
        lines.append(_lean_line(j, pos["lean"], pos["confidence"], pos["rationale"]))
    return "\n".join(lines)


def render_baseline(rec: dict) -> str:
    o = rec["output"]
    lines = [f"{p['speaker']}: {p['claim']}" for p in o["advocate_points"]]
    for j in o["justices"]:
        for c in j["concerns"]:
            text = c if isinstance(c, str) else c["concern"]
            lines.append(f"{j['justice']} was concerned: {text}")
        lines.append(_lean_line(j["justice"], j["lean"], j["confidence"], j["rationale"]))
    return "\n".join(lines)


def judge(docket: str, output: str) -> dict:
    llm = OpenRouterJudge()
    metric = SegmentedFaithfulness(
        threshold=0.5,
        model=llm,
        include_reason=False,
        async_mode=False,
    )
    tc = LLMTestCase(
        input="Summarize the oral argument: advocates' arguments, justices' concerns and leans.",
        actual_output=output,
        retrieval_context=segments(docket),
    )
    metric.measure(tc, _show_indicator=False)
    verdicts = [v.verdict.value if v else None for v in metric.verdicts]
    reasons = [v.reason if v else "no verdict returned" for v in metric.verdicts]
    n = len(verdicts)
    return {
        "docket": docket,
        "deepeval_version": deepeval.__version__,
        "judge_model": long_context_model(),
        "n_truths": len(metric.truths),
        "claims": metric.claims,
        "verdicts": verdicts,
        "reasons": reasons,
        "score_deepeval": metric.score,
        "lenient": sum(v in ("yes", "borderline") for v in verdicts) / n if n else None,
        "strict": sum(v == "yes" for v in verdicts) / n if n else None,
        "batch_fallbacks": metric.fallbacks,
        "llm_calls": llm.calls,
    }


def pipeline_records(run_dir) -> dict[str, dict]:
    return {p.stem: json.loads(p.read_text("utf-8")) for p in sorted(run_dir.glob("*.json"))}


def run(dockets: list[str], pipeline_dir) -> list[str]:
    failed = []
    systems = {
        "pipeline": (pipeline_records(pipeline_dir), render_pipeline),
        "a": (B.load("a"), render_baseline),
        "b": (B.load("b"), render_baseline),
    }
    for d in dockets:
        for name, (recs, render) in systems.items():
            path = OUT_DIR / name / f"{d}.json"
            if path.exists() or d not in recs:
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            try:
                res = judge(d, render(recs[d]))
            except (LLMError, ValueError, TypeError, AttributeError) as e:
                failed.append(f"{name}:{d}")
                print(f"  faithfulness {name} {d} FAILED: {type(e).__name__}: {e}", flush=True)
                continue
            path.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
            print(
                f"  faithfulness {name:<8} {d:<9} claims {len(res['claims']):3} "
                f"lenient {res['lenient']:.3f} strict {res['strict']:.3f}",
                flush=True,
            )
    return failed


def load(name: str) -> dict[str, dict]:
    return {
        p.stem: json.loads(p.read_text("utf-8")) for p in sorted((OUT_DIR / name).glob("*.json"))
    }
