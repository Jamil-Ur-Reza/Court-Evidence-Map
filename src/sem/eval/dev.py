"""Task 8: tune prompts and thresholds on the OT2023 dev set.

    uv run python -m sem.eval.dev run A B C   # run configs (LLM calls cached; reruns replay)
    uv run python -m sem.eval.dev report      # metrics table from saved runs -> reports/dev/

Dev cases: a seeded sample of OT2023 dockets with turns, alignment and a full SCDB vote record.
ConvoKit's supreme-2023 does not exist on its download server (newest is supreme-2019), so the dev
set is built with the same ingest as the test set (Oyez + supremecourt.gov PDFs + SCDB).

Nothing here uses hand labels: verifier labels are the model's own, and lean agreement is against
SCDB votes. Supported-claim precision needs the hand-judged sample planned for Task 11.
"""

from __future__ import annotations

import json
import random
import sys
import time
from collections import Counter
from datetime import UTC, datetime

from sem.audit import log as audit
from sem.index import store
from sem.ingest.votes import vote_sides
from sem.llm import LLMError
from sem.paths import DEV_TERM, PROCESSED, ROOT, aligned_dir, votes_path
from sem.pipeline import prompts as P
from sem.pipeline.graph import build_graph, run_config

N_CASES = 8
SEED = 7
RUNS_DIR = PROCESSED / "dev_runs"
REPORT_DIR = ROOT / "reports" / "dev"

CONFIGS = {
    "A": {"extract": "extract-v2", "verify": "verify-v1", "synth": "synth-v1"},  # spike baseline
    "B": {"extract": "extract-v3", "verify": "verify-v1", "synth": "synth-v2"},
    "C": {"extract": "extract-v2", "verify": "verify-v1", "synth": "synth-v2"},
}
FUZZY_SWEEP = (85.0, 88.0, 90.0, 92.0, 95.0, 100.0)
CONF_ORDER = {"low": 0, "medium": 1, "high": 2}


def dev_cases(n: int = N_CASES, seed: int = SEED) -> list[str]:
    data = json.loads(votes_path(DEV_TERM).read_text("utf-8"))
    ok = sorted(
        c["docket"]
        for c in data["cases"]
        if c["n_votes"] + len(c["recused"]) == 9
        and c["party_winning"] in (0, 1)
        and (aligned_dir(DEV_TERM) / f"{c['docket']}.jsonl").exists()
    )
    return sorted(random.Random(seed).sample(ok, n))


def _usage(state: dict) -> dict:
    metas = [c["extractor"] for c in state["claims"]]
    metas += [c["verifier"] for c in state["claims"] if c.get("verifier")]
    metas += [p["llm"] for p in state["positions"].values() if p["llm"]]
    # one extractor call per speaker, shared by that speaker's claims
    seen, calls = set(), []
    for m in metas:
        if m["request_hash"] not in seen:
            seen.add(m["request_hash"])
            calls.append(m)
    return {
        "calls": len(calls),
        "cached_calls": sum(m["cached"] for m in calls),
        "prompt_tokens": sum((m["usage"] or {}).get("prompt_tokens", 0) for m in calls),
        "completion_tokens": sum((m["usage"] or {}).get("completion_tokens", 0) for m in calls),
    }


def run(name: str, dockets: list[str]) -> None:
    prompts = CONFIGS[name]
    run_id = f"dev-{name}-" + datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    audit.ensure_schema()
    audit.log_run(run_id, {**run_config(prompts), "term": DEV_TERM, "cases": dockets})
    print(f"run {run_id} prompts {prompts}", flush=True)
    graph = build_graph()
    out_dir = RUNS_DIR / name
    out_dir.mkdir(parents=True, exist_ok=True)
    for docket in dockets:
        store.index_docket(docket, DEV_TERM)
        t = time.time()
        try:
            state = graph.invoke(
                {"run_id": run_id, "docket": docket, "term": DEV_TERM, "prompts": prompts}
            )
        except LLMError as e:
            # skip the case; a rerun replays its cached calls and retries the rest
            print(f"  {docket:<9} FAILED after {time.time() - t:.0f}s: {e}", flush=True)
            continue
        usage = _usage(state)
        elapsed = time.time() - t
        path = out_dir / f"{docket}.json"
        prev = json.loads(path.read_text("utf-8")) if path.exists() else {}
        # wall time is only meaningful for a run that called the model; keep the first such one
        if usage["cached_calls"] == usage["calls"] and prev.get("uncached_elapsed_s"):
            uncached_s = prev["uncached_elapsed_s"]
        else:
            uncached_s = elapsed if usage["cached_calls"] < usage["calls"] else None
        record = {
            "run_id": run_id,
            "config": name,
            "prompts": prompts,
            "prompt_hashes": {k: P.PROMPTS[v].hash for k, v in prompts.items()},
            "docket": docket,
            "elapsed_s": round(elapsed, 1),
            "uncached_elapsed_s": uncached_s and round(uncached_s, 1),
            "usage": usage,
            "info": state["info"],
            "claims": state["claims"],
            "positions": state["positions"],
        }
        path.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
        st = Counter(c.get("status") for c in state["claims"])
        print(
            f"  {docket:<9} claims {len(state['claims']):3} kept {st['kept']:3} "
            f"refused {st['refused']:3} | calls {usage['calls']} "
            f"(cached {usage['cached_calls']}) | {elapsed:.0f}s",
            flush=True,
        )


# --------------------------------------------------------------------------- metrics


def load_runs(name: str) -> list[dict]:
    return [json.loads(p.read_text("utf-8")) for p in sorted((RUNS_DIR / name).glob("*.json"))]


def _refusal_kind(c: dict) -> str:
    r = c.get("refusal_reason") or ""
    if r.startswith("verifier"):
        return "verifier unsupported"
    if "retrieved set" in r:
        return "turn not retrieved"
    if "cited turn is by" in r:
        return "wrong speaker"
    if "not found" in r:
        return "quote not in turn"
    return r or "other"


def lean_rows(runs: list[dict], min_conf: str = "low") -> list[dict]:
    rows = []
    for r in runs:
        votes = vote_sides(r["docket"], DEV_TERM)
        for justice, p in r["positions"].items():
            v = votes.get(justice)
            if not v or v["side"] in (None, "recused"):
                continue
            pos = p["position"]
            lean = pos["lean"]
            if lean != "unclear" and CONF_ORDER[pos["confidence"]] < CONF_ORDER[min_conf]:
                lean = "unclear"
            rows.append(
                {"docket": r["docket"], "justice": justice, "lean": lean, "vote": v["side"]}
            )
    return rows


def lean_stats(rows: list[dict]) -> dict:
    called = [x for x in rows if x["lean"] != "unclear"]
    agree = sum(x["lean"] == x["vote"] for x in called)
    return {
        "justices": len(rows),
        "leans": len(called),
        "coverage": len(called) / len(rows) if rows else 0.0,
        "agree": agree,
        "agreement": agree / len(called) if called else 0.0,
    }


def metrics(name: str) -> dict:
    runs = load_runs(name)
    claims = [c for r in runs for c in r["claims"]]
    n = len(claims)
    qc_pass = [c for c in claims if c["quote_check"]["passed"]]
    speaker_ok = [c for c in claims if "cited turn is by" not in (c.get("refusal_reason") or "")]
    verified = [c for c in claims if c.get("verifier")]
    labels = Counter(c["verifier"]["label"] for c in verified)
    kept = [c for c in claims if c.get("status") == "kept"]
    quote_level = sum(c["cite"]["precision"] == "quote" for c in kept)
    rows = lean_rows(runs)
    votes = Counter(x["vote"] for x in rows)
    majority_side, majority_n = votes.most_common(1)[0] if votes else ("-", 0)
    usage = [r["usage"] for r in runs]
    timed = [r["uncached_elapsed_s"] for r in runs if r.get("uncached_elapsed_s")]
    return {
        "config": name,
        "prompts": runs[0]["prompts"] if runs else CONFIGS[name],
        "cases": len(runs),
        "claims": n,
        "quote_check_pass": len(qc_pass) / n if n else 0.0,
        "speaker_attribution": len(speaker_ok) / n if n else 0.0,
        "verifier": dict(labels),
        "supported_share": labels["supported"] / len(verified) if verified else 0.0,
        "kept": len(kept),
        "kept_share": len(kept) / n if n else 0.0,
        "quote_level_cites": quote_level / len(kept) if kept else 0.0,
        "refusals": dict(Counter(_refusal_kind(c) for c in claims if c.get("status") == "refused")),
        "lean": lean_stats(rows),
        "lean_by_conf": {k: lean_stats(lean_rows(runs, k)) for k in ("low", "medium", "high")},
        "baseline_majority": {"side": majority_side, "agreement": majority_n / len(rows)}
        if rows
        else {},
        "calls_per_case": sum(u["calls"] for u in usage) / len(runs) if runs else 0.0,
        "tokens_per_case": sum(u["prompt_tokens"] + u["completion_tokens"] for u in usage)
        / len(runs)
        if runs
        else 0.0,
        "seconds_per_case": sum(timed) / len(timed) if timed else None,
        "fuzzy_sweep": fuzzy_sweep(claims),
        "keep_partial": {"kept": len(kept), "if_partial_refused": len(kept) - labels["partial"]},
    }


def fuzzy_sweep(claims: list[dict]) -> dict[float, int]:
    """Claims that would pass the quote check at each fuzzy threshold. Uses the stored best
    alignment score (100 for exact / normalised matches); turn and speaker failures never pass."""
    out = {}
    for th in FUZZY_SWEEP:
        out[th] = sum(
            1
            for c in claims
            if c["quote_check"]["reason"] in (None, "quote not found in cited turn")
            and c["quote_check"]["score"] >= th
        )
    return out


def borderline(name: str, lo: float = 85.0, hi: float = 100.0) -> list[dict]:
    """Quotes whose best fuzzy score is in [lo, hi): what a looser or stricter threshold changes."""
    out = []
    for r in load_runs(name):
        turns = store.get_turns(sorted({c["turn_id"] for c in r["claims"]}))
        for c in r["claims"]:
            qc = c["quote_check"]
            if qc["reason"] in (None, "quote not found in cited turn") and lo <= qc["score"] < hi:
                out.append(
                    {
                        "claim_id": c["claim_id"],
                        "score": qc["score"],
                        "passed": qc["passed"],
                        "quote": c["quote"],
                        "turn": (turns.get(c["turn_id"]) or {}).get("text", "")[:600],
                    }
                )
    return sorted(out, key=lambda x: -x["score"])


def _pct(x: float) -> str:
    return f"{x:.1%}"


def table(ms: list[dict]) -> str:
    def row(label, f):
        return f"| {label} | " + " | ".join(f(m) for m in ms) + " |"

    def lean(m, k="low"):
        s = m["lean_by_conf"][k]
        return f"{s['agree']}/{s['leans']} = {_pct(s['agreement'])} (cov. {_pct(s['coverage'])})"

    lines = [
        "| Metric | " + " | ".join(f"Config {m['config']}" for m in ms) + " |",
        "| --- | " + " | ".join("---" for _ in ms) + " |",
        row("Prompts", lambda m: " / ".join(m["prompts"].values())),
        row("Cases", lambda m: str(m["cases"])),
        row("Claims extracted", lambda m: str(m["claims"])),
        row("Quote validity before check", lambda m: _pct(m["quote_check_pass"])),
        row("Quote validity after check (published)", lambda m: "100.0%"),
        row("Speaker attribution before check", lambda m: _pct(m["speaker_attribution"])),
        row(
            "Verifier: supported / partial / unsupported",
            lambda m: " / ".join(
                str(m["verifier"].get(k, 0)) for k in ("supported", "partial", "unsupported")
            ),
        ),
        row("Kept (published) claims", lambda m: f"{m['kept']} ({_pct(m['kept_share'])})"),
        row("Kept claims cited to the quote's lines", lambda m: _pct(m["quote_level_cites"])),
        row("Lean vs SCDB vote, any confidence", lambda m: lean(m, "low")),
        row("Lean vs SCDB vote, medium+ confidence", lambda m: lean(m, "medium")),
        row("Lean vs SCDB vote, high confidence", lambda m: lean(m, "high")),
        row(
            "Majority-class baseline (all justices)",
            lambda m: (
                f"{m['baseline_majority'].get('side')} "
                f"{_pct(m['baseline_majority'].get('agreement', 0))}"
            ),
        ),
        row("LLM calls per case", lambda m: f"{m['calls_per_case']:.0f}"),
        row("Tokens per case (in+out)", lambda m: f"{m['tokens_per_case']:,.0f}"),
        row(
            "Seconds per case (uncached)",
            lambda m: f"{m['seconds_per_case']:.0f}" if m["seconds_per_case"] else "n/a",
        ),
        row("Cost per case", lambda m: "$0 (free tier)"),
    ]
    return "\n".join(lines)


def prompts_md() -> str:
    out = ["# Prompt versions", ""]
    out += ["| Version | sha256[:16] | Used in |", "| --- | --- | --- |"]
    for v, p in P.PROMPTS.items():
        used = ", ".join(k for k, c in CONFIGS.items() if v in c.values()) or "-"
        out.append(f"| `{v}` | `{p.hash}` | {used} |")
    for v, p in P.PROMPTS.items():
        out += ["", f"## {v}", "", "System:", "", "```", p.system, "```", "", "User template:", ""]
        out += ["```", p.user, "```"]
    return "\n".join(out) + "\n"


def report(names: list[str]) -> None:
    ms = [metrics(n) for n in names if load_runs(n)]
    cases = sorted({r["docket"] for n in names for r in load_runs(n)})
    t = table(ms)
    print(f"dev cases (OT{DEV_TERM}, seed {SEED}): {', '.join(cases)}\n")
    print(t)
    print("\nRefusal reasons:")
    for m in ms:
        print(f"  {m['config']}: {m['refusals']}")
    print("\nQuote-check threshold sweep (claims passing at each fuzzy minimum):")
    for m in ms:
        print(f"  {m['config']}: " + ", ".join(f"{k:g}: {v}" for k, v in m["fuzzy_sweep"].items()))
    print("\nVerifier policy (kept claims if 'partial' were refused too):")
    for m in ms:
        kp = m["keep_partial"]
        print(f"  {m['config']}: {kp['kept']} -> {kp['if_partial_refused']}")
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    (REPORT_DIR / "prompts.md").write_text(prompts_md(), encoding="utf-8")
    (REPORT_DIR / "metrics.json").write_text(
        json.dumps({"cases": cases, "metrics": ms}, indent=1, default=str), encoding="utf-8"
    )
    md = [
        "# Dev metrics (OT2023)",
        "",
        f"Dev cases (seed {SEED}): {', '.join(f'`{c}`' for c in cases)}.",
        "",
        t,
        "",
        "Verifier labels come from the model itself, not from hand labels. Lean agreement excludes",
        "'unclear' leans; coverage is the share of justices given a lean. The model may know these",
        "outcomes from training data. Prompt texts and hashes: [prompts.md](prompts.md).",
    ]
    (REPORT_DIR / "metrics.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"\nwritten: {(REPORT_DIR / 'metrics.md').relative_to(ROOT)}, prompts.md, metrics.json")


def main(argv: list[str]) -> None:
    cmd, names = (argv[0], argv[1:]) if argv else ("report", [])
    names = names or list(CONFIGS)
    if cmd == "run":
        dockets = dev_cases()
        print(f"dev cases: {dockets}", flush=True)
        for n in names:
            run(n, dockets)
    elif cmd == "cases":
        print(dev_cases())
    elif cmd == "borderline":
        for x in borderline(names[0]):
            print(json.dumps(x, ensure_ascii=False))
    report(list(CONFIGS)) if cmd in ("run", "report") else None


if __name__ == "__main__":
    main(sys.argv[1:])
