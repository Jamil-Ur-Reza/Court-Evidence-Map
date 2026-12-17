# ruff: noqa: E501  (report text and table rows read better unwrapped)
"""Task 11 metrics, from saved runs only (no LLM calls): writes reports/eval.md + charts.

    uv run python -m sem.eval.report

Inputs: the test run (data/processed/test_runs/test-v1), baselines, faithfulness judgements and
ask answers under data/processed/eval/, the gold set and the hand-label sample in data/gold/.
`uv run python -m sem.eval.run` produces the inputs (replaying cached LLM calls) and then calls
this.
"""

from __future__ import annotations

import json
import statistics as st
from collections import Counter

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from sem.eval import baselines as B  # noqa: E402
from sem.eval import calibrate, chat_eval, faithfulness, gold, refusal  # noqa: E402
from sem.index import store  # noqa: E402
from sem.ingest.votes import vote_sides  # noqa: E402
from sem.llm import default_model  # noqa: E402
from sem.paths import ROOT, TEST_TERM  # noqa: E402
from sem.pipeline.ask import ASK_PROMPT as ASK_SHIPPED  # noqa: E402
from sem.pipeline.ask import last_name  # noqa: E402
from sem.pipeline.chat import CHAT_PROMPT as CHAT_SHIPPED  # noqa: E402
from sem.pipeline.full_run import STATE_DIR, test_cases  # noqa: E402
from sem.pipeline.quote_check import _clean, check_quote  # noqa: E402

REPORT = ROOT / "reports" / "eval.md"
FIG_DIR = ROOT / "reports" / "eval"
METRICS_JSON = FIG_DIR / "metrics.json"
# Paid list price used for the cost estimate (the pipeline ran on the free tier, $0): Google Vertex on
# the OpenRouter model page for google/gemma-4-26b-a4b-it, read 2026-12-12, USD per 1M tokens.
PRICE_IN, PRICE_OUT = 0.15, 0.60
SYSTEMS = {
    "pipeline": "Evidence map (ours)",
    "a": "Baseline (a) summarize",
    "b": "Baseline (b) RAG",
}

# reference palette (dataviz skill, light mode): categorical slots in fixed order + inks
BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"


def pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.1%}"


def pipeline_records() -> dict[str, dict]:
    return {p.stem: json.loads(p.read_text("utf-8")) for p in sorted(STATE_DIR.glob("*.json"))}


# ------------------------------------------------------------------------------ claim metrics


def claim_metrics(recs: dict[str, dict]) -> dict:
    claims = [c for r in recs.values() for c in r["claims"]]
    kept = [c for c in claims if c["status"] == "kept"]
    turns = store.get_turns(sorted({c["turn_id"] for c in claims}))
    # quote validity, recomputed now from the stored turn text (independent of the run's check)
    valid_kept = sum(
        c["turn_id"] in turns
        and c["turn_id"] in c["retrieval_set"]
        and check_quote(c["quote"], turns[c["turn_id"]]["text"]).passed
        for c in kept
    )
    # speaker attribution: cited turn's speaker vs the claim's speaker
    attr_kept = sum(turns.get(c["turn_id"], {}).get("speaker") == c["speaker"] for c in kept)
    attr_all = sum(
        turns.get(c["turn_id"], {}).get("speaker") == c["expected_speaker"] for c in claims
    )
    labels = Counter(c["verifier"]["label"] for c in claims if c.get("verifier"))
    return {
        "claims": len(claims),
        "kept": len(kept),
        "refused": len(claims) - len(kept),
        "quote_valid_before": sum(c["quote_check"]["passed"] for c in claims) / len(claims),
        "quote_valid_after": valid_kept / len(kept),
        "attribution_before": attr_all / len(claims),
        "attribution_after": attr_kept / len(kept),
        "verifier": dict(labels),
        "verifier_supported_share_of_kept": labels["supported"] / len(kept),
        "refusal_reasons": dict(
            Counter(
                (c.get("refusal_reason") or "").split(":")[0]
                for c in claims
                if c["status"] != "kept"
            )
        ),
    }


# ------------------------------------------------------------------------------ citation recall


def _span(text: str, quote: str) -> tuple[int, int] | None:
    t, q = _clean(text), _clean(quote)
    i = t.find(q)
    return (i, i + len(q)) if i >= 0 else None


def citation_recall(recs: dict[str, dict]) -> dict:
    rows = []
    for p in sorted(gold.CASES_DIR.glob("*.json")):
        case = json.loads(p.read_text("utf-8"))
        rec = recs.get(case["docket"])
        kept = [c for c in rec["claims"] if c["status"] == "kept"] if rec else []
        turns = store.get_turns(sorted({g["turn_id"] for g in case["claims"]}))
        for g in case["claims"]:
            same = [
                c for c in kept if c["turn_id"] == g["turn_id"] and c["speaker"] == g["speaker"]
            ]
            text = turns[g["turn_id"]]["text"]
            gs = _span(text, g["quote"])
            overlap = False
            for c in same:
                cs = _span(text, c["quote_check"]["span"])
                if gs and cs and cs[0] < gs[1] and gs[0] < cs[1]:
                    overlap = True
            rows.append(
                {
                    "docket": case["docket"],
                    "role": g["role"],
                    "status": case["status"],
                    "turn": bool(same),
                    "span": overlap,
                }
            )

    def rate(sel, key):
        return sum(r[key] for r in sel) / len(sel) if sel else None

    return {
        "gold_claims": len(rows),
        "gold_cases": len({r["docket"] for r in rows}),
        "gold_status": dict(Counter(r["status"] for r in rows)),
        "recall_turn": rate(rows, "turn"),
        "recall_span": rate(rows, "span"),
        "by_role": {
            role: {
                "n": len(sel),
                "recall_turn": rate(sel, "turn"),
                "recall_span": rate(sel, "span"),
            }
            for role in ("advocate", "justice")
            for sel in [[r for r in rows if r["role"] == role]]
        },
    }


# ------------------------------------------------------------------------------ lean vs vote


def _match_justice(name: str, votes: dict) -> str | None:
    n = name.replace("Justice", "").replace("Chief", "").strip()
    for oyez in votes:
        if oyez == n or last_name(oyez) == last_name(n or "x"):
            return oyez
    return None


def lean_rows(system: str, recs: dict[str, dict]) -> list[dict]:
    rows = []
    for d, r in recs.items():
        votes = vote_sides(d, TEST_TERM)
        if system == "pipeline":
            leans = {j: p["position"]["lean"] for j, p in r["positions"].items()}
            spoke = set(leans)
        else:
            leans = {}
            for j in r["output"]["justices"]:
                m = _match_justice(j["justice"], votes)
                if m and m not in leans:
                    leans[m] = j["lean"]
            spoke = {s for s, role, _, _ in store.speakers(d) if role == "justice"}
        for j in spoke:
            v = votes.get(j)
            if not v or v["side"] in (None, "recused"):
                continue
            rows.append(
                {"docket": d, "justice": j, "lean": leans.get(j, "missing"), "vote": v["side"]}
            )
    return rows


def lean_stats(rows: list[dict]) -> dict:
    called = [x for x in rows if x["lean"] in ("petitioner", "respondent")]
    agree = sum(x["lean"] == x["vote"] for x in called)
    return {
        "justices": len(rows),
        "leans": len(called),
        "missing": sum(x["lean"] == "missing" for x in rows),
        "coverage": len(called) / len(rows) if rows else None,
        "agree": agree,
        "agreement": agree / len(called) if called else None,
    }


def majority_baseline(rows: list[dict]) -> dict:
    votes = Counter(x["vote"] for x in rows)
    side, n = votes.most_common(1)[0]
    return {"side": side, "agreement": n / len(rows), "justices": len(rows)}


# ------------------------------------------------------------------------------ baselines extras


def rag_citations(recs: dict[str, dict]) -> dict:
    """Baseline (b): cited chunk ids that exist, and points whose cited chunks contain words by the
    named speaker (chunk-level attribution)."""
    n = valid = attributed = uncited = 0
    for d, r in recs.items():
        chunks = {c["id"]: c for c in r["retrieved"]}
        votes = vote_sides(d, TEST_TERM)
        items = [(p["speaker"], p["chunks"]) for p in r["output"]["advocate_points"]]
        for j in r["output"]["justices"]:
            name = _match_justice(j["justice"], votes) or j["justice"]
            items += [(name, c["chunks"]) for c in j["concerns"]]
        for speaker, cites in items:
            n += 1
            ids = [c.strip("[] ") for c in cites]
            if not ids:
                uncited += 1
                continue
            ok = [chunks[i] for i in ids if i in chunks]
            valid += len(ok) == len(ids)
            attributed += any(speaker in c["speakers"] for c in ok)
    return {
        "points": n,
        "uncited": uncited,
        "all_cites_exist": valid / n if n else None,
        "speaker_in_cited_chunk": attributed / n if n else None,
    }


def coverage(system: str, recs: dict[str, dict]) -> dict:
    spoke = got = 0
    for d, r in recs.items():
        js = {s for s, role, _, _ in store.speakers(d) if role == "justice"}
        if system == "pipeline":
            have = {j for j, p in r["positions"].items() if p["position"]["concerns"]}
        else:
            votes = vote_sides(d, TEST_TERM)
            have = {_match_justice(j["justice"], votes) for j in r["output"]["justices"]}
        spoke += len(js)
        got += len(js & have)
    return {"justices_spoke": spoke, "with_concerns": got, "share": got / spoke if spoke else None}


# ------------------------------------------------------------------------------ cost


def _usage_pipeline(r: dict) -> list[dict]:
    metas = [c["extractor"] for c in r["claims"]] + [
        c["verifier"] for c in r["claims"] if c.get("verifier")
    ]
    metas += [p["llm"] for p in r["positions"].values() if p["llm"]]
    seen, out = set(), []
    for m in metas:
        if m["request_hash"] not in seen:
            seen.add(m["request_hash"])
            out.append(m["usage"] or {})
    return out


def cost(system: str, recs: dict[str, dict]) -> dict:
    per_case = []
    for r in recs.values():
        us = _usage_pipeline(r) if system == "pipeline" else [r["llm"]["usage"] or {}]
        pin = sum(u.get("prompt_tokens", 0) for u in us)
        pout = sum(u.get("completion_tokens", 0) for u in us)
        per_case.append((len(us), pin, pout))
    n = len(per_case)
    calls = sum(x[0] for x in per_case) / n
    tin = sum(x[1] for x in per_case) / n
    tout = sum(x[2] for x in per_case) / n
    out = {
        "calls_per_case": calls,
        "prompt_tokens_per_case": tin,
        "completion_tokens_per_case": tout,
        "usd_per_case_paid_estimate": (tin * PRICE_IN + tout * PRICE_OUT) / 1e6,
        "usd_actual": 0.0,
    }
    if system == "pipeline":
        secs = [r["elapsed_s"] for r in recs.values()]
        out.update(
            seconds_median=st.median(secs), seconds_mean=st.mean(secs), seconds_max=max(secs)
        )
    return out


# ------------------------------------------------------------------------------ faithfulness


def faith_stats() -> dict:
    res = {k: faithfulness.load(k) for k in SYSTEMS}
    common = sorted(set.intersection(*(set(v) for v in res.values()))) if all(res.values()) else []
    out = {"paired_cases": len(common)}
    for k, v in res.items():
        sel = [v[d] for d in common if v[d]["lenient"] is not None]
        claims = sum(len(x["claims"]) for x in sel)
        verdicts = Counter(vv for x in sel for vv in x["verdicts"])
        out[k] = {
            "cases": len(v),
            "claims_judged": claims,
            "lenient": st.mean(x["lenient"] for x in sel) if sel else None,
            "strict": st.mean(x["strict"] for x in sel) if sel else None,
            "verdicts": dict(verdicts),
        }
    return out


# ------------------------------------------------------------------------------ charts


def _style(ax, title: str, xlabel: str | None = None):
    ax.set_title(title, loc="left", color=INK, fontsize=11, pad=10)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color(INK2)
    ax.tick_params(colors=INK2, labelsize=9, length=0)
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    if xlabel:
        ax.set_xlabel(xlabel, color=INK2, fontsize=9)


def _hbars(path, title, labels, values, color=BLUE, ref=None, ref_label=None, notes=None):
    fig, ax = plt.subplots(figsize=(7, 0.5 * len(labels) + 1.3), dpi=150)
    y = range(len(labels))[::-1]
    vals = [v or 0 for v in values]
    ax.barh(list(y), vals, height=0.55, color=color, edgecolor="white", linewidth=2)
    for yi, v, raw, note in zip(y, vals, values, notes or [None] * len(values), strict=True):
        txt = pct(raw) + (f"  {note}" if note else "")
        ax.text(
            v + 0.01,
            yi,
            txt,
            va="center",
            fontsize=9,
            color=INK,
            bbox={"facecolor": "white", "edgecolor": "none", "pad": 1},
        )
    ax.set_yticks(list(y), labels)
    ax.set_xlim(0, 1.18)
    ax.xaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
    if ref is not None:
        ax.axvline(ref, color=INK2, linestyle="--", linewidth=1)
        ax.set_ylim(-0.6, len(labels) - 0.05)  # headroom inside the axes for the label
        ax.text(ref, len(labels) - 0.5, f" {ref_label}", fontsize=8, color=INK2, va="bottom")
    _style(ax, title)
    fig.tight_layout()
    fig.savefig(path, facecolor="white")
    plt.close(fig)


def charts(m: dict) -> list[str]:
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    out = []
    f = m["faithfulness"]
    if f["paired_cases"]:
        fig, ax = plt.subplots(figsize=(7, 2.9), dpi=150)
        keys = list(SYSTEMS)
        y = list(range(len(keys)))[::-1]
        for off, (kind, color, label) in zip(
            (0.17, -0.17),
            (
                ("lenient", BLUE, "DeepEval score (borderline counts)"),
                ("strict", ORANGE, "Strict (only 'yes')"),
            ),
            strict=True,
        ):
            vals = [f[k][kind] or 0 for k in keys]
            ax.barh(
                [yy + off for yy in y],
                vals,
                height=0.32,
                color=color,
                label=label,
                edgecolor="white",
                linewidth=2,
            )
            for yy, v in zip(y, vals, strict=True):
                ax.text(v + 0.01, yy + off, pct(v), va="center", fontsize=8, color=INK)
        ax.set_yticks(y, [SYSTEMS[k] for k in keys])
        ax.set_xlim(0, 1.15)
        ax.xaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
        _style(ax, f"Faithfulness to the transcript (LLM judge, {f['paired_cases']} cases)")
        ax.legend(
            frameon=False,
            fontsize=8,
            labelcolor=INK2,
            loc="upper center",
            bbox_to_anchor=(0.4, -0.12),
            ncol=2,
        )
        fig.tight_layout()
        fig.savefig(FIG_DIR / "faithfulness.png", facecolor="white")
        plt.close(fig)
        out.append("faithfulness.png")

    lean = m["lean"]
    labels = [SYSTEMS[k] for k in SYSTEMS if k in lean]
    _hbars(
        FIG_DIR / "lean_vs_vote.png",
        "Lean vs SCDB vote (justices given a lean)",
        labels,
        [lean[k]["agreement"] for k in SYSTEMS if k in lean],
        ref=m["lean_majority"]["agreement"],
        ref_label=f"majority class {pct(m['lean_majority']['agreement'])}",
        notes=[f"coverage {pct(lean[k]['coverage'])}" for k in SYSTEMS if k in lean],
    )
    out.append("lean_vs_vote.png")

    r = m["refusal"]
    if r["n_trick"]:
        cats = sorted(r["by_category"])
        _hbars(
            FIG_DIR / "refusal.png",
            "Trick questions refused; answerable questions answered",
            cats + ["answerable (answered)"],
            [r["by_category"][c]["refused"] / r["by_category"][c]["n"] for c in cats]
            + [r["answered_rate"]],
            notes=[f"n={r['by_category'][c]['n']}" for c in cats] + [f"n={r['n_answerable']}"],
        )
        out.append("refusal.png")

    recs = pipeline_records()
    ds = sorted(recs, key=lambda d: -len(recs[d]["claims"]))
    kept = [sum(c["status"] == "kept" for c in recs[d]["claims"]) for d in ds]
    refused = [len(recs[d]["claims"]) - k for d, k in zip(ds, kept, strict=True)]
    fig, ax = plt.subplots(figsize=(9, 3.2), dpi=150)
    x = range(len(ds))
    ax.bar(x, kept, width=0.75, color=BLUE, label="kept", edgecolor="white", linewidth=1)
    ax.bar(
        x,
        refused,
        width=0.75,
        bottom=kept,
        color=ORANGE,
        label="refused",
        edgecolor="white",
        linewidth=1,
    )
    ax.set_xticks(list(x), ds, rotation=90, fontsize=6)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.tick_params(colors=INK2, labelsize=7, length=0)
    ax.set_axisbelow(True)
    ax.set_title("Claims per test case: kept vs refused", loc="left", color=INK, fontsize=11)
    ax.legend(frameon=False, fontsize=8, labelcolor=INK2)
    fig.tight_layout()
    fig.savefig(FIG_DIR / "claims_per_case.png", facecolor="white")
    plt.close(fig)
    out.append("claims_per_case.png")
    return out


# ------------------------------------------------------------------------------ report


def compute() -> dict:
    recs = pipeline_records()
    base = {k: B.load(k) for k in ("a", "b")}
    systems = {"pipeline": recs, **{k: v for k, v in base.items() if v}}
    lean_r = {k: lean_rows(k, v) for k, v in systems.items()}
    return {
        "test_cases": len(test_cases()),
        "model": default_model(),
        "claims": claim_metrics(recs),
        "citation_recall": citation_recall(recs),
        "lean": {k: lean_stats(v) for k, v in lean_r.items()},
        "lean_majority": majority_baseline(lean_r["pipeline"]),
        "coverage": {k: coverage(k, v) for k, v in systems.items()},
        "rag_citations": rag_citations(base["b"]) if base["b"] else None,
        "faithfulness": faith_stats(),
        "refusal": refusal.metrics(refusal.load(ASK_SHIPPED)),
        "refusal_versions": {v: refusal.metrics(refusal.load(v)) for v in refusal.VERSIONS},
        "chat": chat_stats(),
        "calibration": calibrate.metrics(),
        "cost": {k: cost(k, v) for k, v in systems.items()},
        "baseline_cases": {k: len(v) for k, v in base.items()},
    }


# Measured from the OpenRouter key's usage before and after the one test run (chat records do not
# carry token counts). None until the run is done.
CHAT_TEST_COST_USD: float | None = 0.16  # $0.766 -> $0.930 on 2026-12-16


def chat_stats() -> dict:
    """Case chat on the test conversations (shipped prompt) and the dev comparison."""
    have = any(chat_eval.out_dir("test", CHAT_SHIPPED).glob("*.json"))
    return {
        "prompt": CHAT_SHIPPED,
        "test": chat_eval.metrics("test", CHAT_SHIPPED) if have else None,
        "dev": {
            v: chat_eval.metrics("dev", v)
            for v in ("ask-v2", "chat-v1", "chat-v2", "chat-v3")
            if any(chat_eval.out_dir("dev", v).glob("*.json"))
        },
        "test_cost_usd": CHAT_TEST_COST_USD,
    }


def _target(ok: bool | None) -> str:
    return "n/a" if ok is None else ("met" if ok else "not met")


def markdown(m: dict, figs: list[str]) -> str:
    c, cr, f, r, cal = (
        m["claims"],
        m["citation_recall"],
        m["faithfulness"],
        m["refusal"],
        m["calibration"],
    )
    lp = m["lean"]["pipeline"]
    pending = cal.get("status") != "done"
    prec = (
        "pending hand labels"
        if pending
        else (
            f"{pct(cal['precision_strict'])} strict / {pct(cal['precision_lenient'])} incl. partial"
        )
    )
    kappa = (
        "pending hand labels"
        if pending
        else f"{cal['kappa_3class']:.2f} (3-class), {cal['kappa_binary']:.2f} (binary)"
    )
    rp, rr = r["precision"], r["recall"]
    rv1 = m["refusal_versions"]["ask-v1"]
    ch = m["chat"]
    ct = ch["test"]
    fp = f.get("pipeline", {})
    rows = [
        (
            "Quote validity (published claims)",
            pct(c["quote_valid_after"]),
            f"before the check: {pct(c['quote_valid_before'])}",
            "100%",
            _target(c["quote_valid_after"] == 1),
        ),
        (
            "Supported-claim precision (hand)",
            prec,
            f"verifier says supported for {pct(c['verifier_supported_share_of_kept'])} of kept, rest partial",
            ">= 95%",
            "pending" if pending else _target(cal["precision_strict"] >= 0.95),
        ),
        (
            "Citation recall (gold claims)",
            pct(cr["recall_turn"]),
            f"same turn; quote span overlaps: {pct(cr['recall_span'])}",
            ">= 70%",
            _target((cr["recall_turn"] or 0) >= 0.7),
        ),
        (
            "Speaker attribution (published)",
            pct(c["attribution_after"]),
            f"before the check: {pct(c['attribution_before'])}",
            ">= 98%",
            _target(c["attribution_after"] >= 0.98),
        ),
        (
            "Faithfulness (DeepEval, LLM judge)",
            pct(fp.get("lenient")),
            f"strict {pct(fp.get('strict'))}; baselines (a) {pct(f.get('a', {}).get('lenient'))}, (b) {pct(f.get('b', {}).get('lenient'))}",
            "report vs baselines",
            "see below",
        ),
        (
            f"Refusal precision / recall ({ASK_SHIPPED})",
            f"{pct(rp)} / {pct(rr)}",
            f"{r['n_trick']} trick + {r['n_answerable']} answerable questions; "
            f"ask-v1: {pct(rv1['precision'])} / {pct(rv1['recall'])}",
            ">= 90% both",
            _target(None if rp is None else (rp >= 0.9 and rr >= 0.9)),
        ),
        *(
            [
                (
                    f"Case chat: trick questions refused ({CHAT_SHIPPED})",
                    pct(ct["trick_refused"]),
                    f"answerable turns answered {pct(ct['answered_rate'])}; follow-up tricks "
                    f"refused {pct(ct['followup_trick_refused'])}; {ct['turns']} turns",
                    ">= 90%",
                    _target(None if ct["trick_refused"] is None else ct["trick_refused"] >= 0.9),
                )
            ]
            if ct
            else []
        ),
        (
            "Lean vs vote agreement",
            pct(lp["agreement"]),
            f"coverage {pct(lp['coverage'])}; majority class {pct(m['lean_majority']['agreement'])}",
            "vs majority class",
            "above" if (lp["agreement"] or 0) > m["lean_majority"]["agreement"] else "not above",
        ),
        (
            "Judge agreement (Cohen's kappa)",
            kappa,
            "verifier vs hand labels, 100 claims",
            ">= 0.7",
            "pending" if pending else _target(cal["kappa_3class"] >= 0.7),
        ),
        (
            "Cost per case",
            f"$0 actual (free tier); ~${m['cost']['pipeline']['usd_per_case_paid_estimate']:.4f} at paid price",
            f"{m['cost']['pipeline']['calls_per_case']:.0f} LLM calls, {m['cost']['pipeline']['prompt_tokens_per_case']:,.0f} in / {m['cost']['pipeline']['completion_tokens_per_case']:,.0f} out tokens",
            "report",
            "-",
        ),
        (
            "Latency per case",
            f"{m['cost']['pipeline']['seconds_median']:.0f} s median",
            f"mean {m['cost']['pipeline']['seconds_mean']:.0f} s, max {m['cost']['pipeline']['seconds_max']:.0f} s (free-tier rate limits and retries included)",
            "report",
            "-",
        ),
    ]
    t = ["| Metric | Result | Detail | Target | Status |", "| --- | --- | --- | --- | --- |"]
    t += [f"| {a} | {b} | {d} | {e} | {g} |" for a, b, d, e, g in rows]

    def sysrow(label, fn):
        return f"| {label} | " + " | ".join(fn(k) for k in SYSTEMS if k in m["lean"]) + " |"

    comp = [
        "| | " + " | ".join(SYSTEMS[k] for k in SYSTEMS if k in m["lean"]) + " |",
        "| --- | " + " | ".join("---" for k in SYSTEMS if k in m["lean"]) + " |",
        sysrow(
            "Cases with output",
            lambda k: str(m["test_cases"] if k == "pipeline" else m["baseline_cases"][k]),
        ),
        sysrow(
            "Faithfulness, DeepEval (borderline counts)", lambda k: pct(f.get(k, {}).get("lenient"))
        ),
        sysrow("Faithfulness, strict ('yes' only)", lambda k: pct(f.get(k, {}).get("strict"))),
        sysrow("Claims judged", lambda k: str(f.get(k, {}).get("claims_judged", "n/a"))),
        sysrow(
            "Justices who spoke, with concerns in the map", lambda k: pct(m["coverage"][k]["share"])
        ),
        sysrow(
            "Lean vs vote (excl. unclear)",
            lambda k: (
                f"{m['lean'][k]['agree']}/{m['lean'][k]['leans']} = {pct(m['lean'][k]['agreement'])}"
            ),
        ),
        sysrow("Lean coverage", lambda k: pct(m["lean"][k]["coverage"])),
        sysrow(
            "Every claim quotes its turn, checked",
            lambda k: {"pipeline": "yes", "a": "no quotes", "b": "chunk ids only"}[k],
        ),
        sysrow("LLM calls per case", lambda k: f"{m['cost'][k]['calls_per_case']:.0f}"),
        sysrow(
            "Tokens per case (in / out)",
            lambda k: (
                f"{m['cost'][k]['prompt_tokens_per_case']:,.0f} / {m['cost'][k]['completion_tokens_per_case']:,.0f}"
            ),
        ),
        sysrow(
            "Paid-price estimate per case",
            lambda k: f"${m['cost'][k]['usd_per_case_paid_estimate']:.4f}",
        ),
    ]
    rc = m["rag_citations"]
    cat_lines = [
        f"| {k} | {v['n']} | {v['refused']} | {pct(v['refused'] / v['n'])} |"
        for k, v in sorted(r["by_category"].items())
    ]
    md = [
        "# Evaluation: SCOTUS Evidence Map on the OT2024 test set",
        "",
        "Reproduce: `uv run python -m sem.eval.run` (replays cached LLM calls; writes this file).",
        "",
        f"Test set: {m['test_cases']} OT2024 cases (frozen, seed 7). Model for every LLM step "
        "(extractor, verifier, synthesis, ask, baselines, judge): Gemma 4 26B A4B via OpenRouter. "
        f"The evidence map and the ask step ran on the free tier (`{m['model']}`); the two "
        "baselines and the faithfulness judge ran on paid providers of the same model "
        "(`google/gemma-4-26b-a4b-it`), because whole-transcript prompts exceed the free "
        "tier's 16k input tokens per minute and the free tier was overloaded. "
        f"Settings frozen on the OT2023 dev set ([decisions](dev/decisions.md)).",
        "",
        "## Results",
        "",
        *t,
        "",
        "## Evidence map vs baselines",
        "",
        *comp,
        "",
        f"Baseline (b) citations: {rc['points'] if rc else 0} points; all cited chunk ids exist for "
        f"{pct(rc and rc['all_cites_exist'])}; the cited chunks contain words by the named speaker for "
        f"{pct(rc and rc['speaker_in_cited_chunk'])} (uncited points: {rc['uncited'] if rc else 0}).",
        "",
        *[f"![{x}](eval/{x})" for x in figs],
        "",
        "## Details",
        "",
        f"**Claims.** {c['claims']} extracted, {c['kept']} published, {c['refused']} refused "
        f"({', '.join(f'{k}: {v}' for k, v in c['refusal_reasons'].items())}). Verifier labels on "
        f"claims that passed the quote check: {c['verifier']}.",
        "",
        f"**Citation recall.** {cr['gold_claims']} gold claims in {cr['gold_cases']} cases "
        f"(label status: {cr['gold_status']}). A gold claim counts as recalled when a published claim "
        f"by the same speaker cites the same turn; the stricter figure also needs the quoted spans to "
        f"overlap. By role: "
        + "; ".join(
            f"{k} {pct(v['recall_turn'])} (span {pct(v['recall_span'])}, n={v['n']})"
            for k, v in cr["by_role"].items()
        )
        + ".",
        "",
        f"**Refusals ({ASK_SHIPPED}).** ask_with_citations on {r['n_trick']} trick questions and {r['n_answerable']} "
        f"answerable gold questions: {r['true_refusals']} trick questions refused, "
        f"{r['false_refusals']} answerable questions refused. Answered questions whose answer cites "
        f"the gold turn: {pct(r['answered_cites_gold_turn'])}.",
        "",
        "| Trick category | n | refused | recall |",
        "| --- | --- | --- | --- |",
        *cat_lines,
        "",
        "**ask-v1 vs ask-v2.** ask-v1 put `answerable` before `reason` in the answer schema, so "
        "the model committed to a refusal before looking for the answering turn; some refusal "
        "reasons then named the turn that answers. ask-v2 asks for the reason first. It was tuned "
        "on 59 OT2023 dev questions (`sem.eval.ask_dev`; decision in `reports/dev/decisions.md`) "
        "and run once on test. Both are reported; the service uses "
        f"{ASK_SHIPPED}.",
        "",
        "| Prompt | refusal precision | refusal recall | answerable answered | answers citing gold turn | questions |",
        "| --- | --- | --- | --- | --- | --- |",
        *[
            f"| {v} | {pct(x['precision'])} | {pct(x['recall'])} | {pct(x['answered_rate'])} | "
            f"{pct(x['answered_cites_gold_turn'])} | {x['n_trick']} + {x['n_answerable']} |"
            for v, x in m["refusal_versions"].items()
        ],
        "",
        *chat_lines(ch),
        f"**Calibration sample.** {cal.get('labelled', 0)}/{cal.get('total', 0)} claims hand-labelled "
        f"(`data/gold/precision_sample.json`; label with `uv run python -m sem.eval.calibrate label`). "
        "Supported-claim precision and kappa are filled in once all 100 are labelled.",
        "",
        "## Caveats",
        "",
        "- One model does every LLM step, including the faithfulness judge and the verifier. A judge "
        "from the same model family can share its blind spots; a second judge model is an open "
        "improvement.",
        "- Gold claims were drafted by Claude (annotator `claude-opus-5-5`, status `draft`) and are "
        "not yet hand-reviewed. Citation recall and the answerable refusal questions rest on them.",
        "- Speaker attribution and quote validity of published claims are 100% by construction: the "
        "deterministic check refuses anything else. The before-check rates show what the check removes.",
        "- Faithfulness: DeepEval FaithfulnessMetric (its claim, verdict and scoring prompts), but the "
        "verdicts are made against the transcript text itself instead of DeepEval's extracted 'truths': "
        "in a trial case the truths dropped who-said-what and 88% of claims came back 'borderline'. "
        "Claims are judged in batches of 10 (one at a time when a batch's verdict count does not match). "
        "DeepEval's score only penalises claims that contradict the transcript; the strict score "
        "also counts 'borderline' as unfaithful.",
        "- Lean vs vote: questions at argument are a weak signal of a vote, and the model may know "
        "these outcomes from training data, which would inflate agreement for every system.",
        "- Baseline (a) puts the whole transcript in one prompt; its summaries are shorter and "
        "cover fewer justices than the map (see coverage). Baselines were run once with fixed "
        "prompts, not tuned on test cases.",
        "- Missing outputs are failures, not retried until they pass: baseline (b) on 23-713 "
        "returned its own field names instead of the schema on both attempts, so (b) has 49 "
        "cases. Answerable ask questions with no tool call on both attempts are left out of "
        "refusal precision: ask-v1 23-7483:g07 and 23-971:g04 (143 of 145), ask-v2 23-713:g09 "
        "(144 of 145). Three ask-v2 questions hit free-tier 503s and passed on the retry pass.",
        "- Trick questions about absent topics were checked by exact phrase only; 15 silent-justice "
        "questions are refused by code (the named justice has no turns) without an LLM call.",
        "- Cost: the evidence map ran on the OpenRouter free tier (BYOK, $0). The baselines and "
        "the judge ran on paid providers (cheapest that supports tool calls). The estimate uses the Google "
        f"Vertex list price on OpenRouter (${PRICE_IN}/M in, ${PRICE_OUT}/M out, read 2026-12-12). "
        "Latency includes free-tier rate-limit waits and retries.",
        "",
    ]
    return "\n".join(md)


# Read from the test outputs after the one run (data/processed/eval/chat_test/chat-v3).
CHAT_TEST_NOTES = (
    'Test misses, read from the outputs: 2 trick questions were answered. "Did the Court affirm '
    "or reverse ... in Perttu v. Richards?\" got what the petitioner's lawyer asked the Court to "
    'do, and "What did the justices say about the Supremacy Clause?" (23-713) got a lawyer\'s '
    'Tenth Amendment example. 4 "each side" answers cited one side only (23-7483, 23-824, '
    "24-275, 24-316). 8 answerable turns were refused, 5 of them because no drafted statement "
    "passed the checks. The side check is the weakest: when asked which justices seemed "
    "skeptical of a side, about one cited point in six came from a justice whose point favors "
    "that side."
)

CHAT_ROWS = [
    ("turns", "Turns", "n"),
    ("answered_rate", "Answerable turns answered", "pct"),
    ("answered_about", "  what the case was about", "pct"),
    ("answered_skeptical_petitioner", "  justices skeptical of the petitioner", "pct"),
    ("answered_skeptical_respondent", "  justices skeptical of the respondent", "pct"),
    ("answered_sides", "  main arguments on each side", "pct"),
    ("answered_justice_followup", "  justice follow-ups", "pct"),
    ("answered_advocate_followup", "  advocate follow-ups", "pct"),
    ("trick_refused", "Trick questions refused", "pct"),
    ("followup_trick_refused", "Follow-up trick refused (how did the justice vote?)", "pct"),
    ("statements_kept", "Drafted statements kept (quote check + verifier)", "pct"),
    ("quote_check_failures", "Quote-check failures", "n"),
    ("verifier_failures", "Verifier failures", "n"),
    ("check_speaker", "Cited speaker is the one asked about", "pct"),
    ("check_role_justice", "Cites justices when justices were asked about", "pct"),
    ("check_role_advocate", "Cites lawyers when lawyers were asked about", "pct"),
    ("check_other_side", "Follow-up cites the other side's lawyer", "pct"),
    ("check_side", "Stance not favoring the side asked about", "pct"),
    ("check_both_sides", "Both sides present when asked", "pct"),
]


def chat_lines(ch: dict) -> list[str]:
    cols = [
        ("dev " + v + (" (one question, no history)" if v.startswith("ask") else ""), x)
        for v, x in ch["dev"].items()
    ]
    if ch["test"]:
        cols.append((f"test {ch['prompt']}", ch["test"]))
    if not cols:
        return []

    def cell(x: dict, key: str, kind: str) -> str:
        v = x.get(key)
        return "n/a" if v is None else (pct(v) if kind == "pct" else str(v))

    cost = ch.get("test_cost_usd")
    return [
        f"**Case chat ({ch['prompt']}).** Free questions about one argument, with follow-ups "
        "(`POST /cases/{docket}/chat`). The model sees the published map points and the turns "
        "retrieved for the question; every statement must quote one of them, and passes the same "
        "quote check and verifier as the map, or it is not shown. Conversations are built from "
        "templates over each case's map (`uv run python -m sem.eval.chat_eval build test`): what "
        "the case was about, which justices seemed skeptical of each side, justice and lawyer "
        "follow-ups, and trick questions (outcome, opinion, advice, a topic not raised, and the "
        'follow-up "And how did the justice end up voting?"). The checks are automatic; '
        "the side labels come from the map's own claim stances. Tuned on the OT2023 dev "
        "conversations (`reports/dev/decisions.md`), run once on test"
        + (f" (about ${cost:.2f} on paid providers). " if cost is not None else ". ")
        + "The dev ask-v2 column answers each turn alone, as the old Ask box did: no map "
        "points and no history.",
        "",
        "| | " + " | ".join(c for c, _ in cols) + " |",
        "| --- |" + " --- |" * len(cols),
        *[
            f"| {label} | " + " | ".join(cell(x, k, kind) for _, x in cols) + " |"
            for k, label, kind in CHAT_ROWS
        ],
        "",
        *([CHAT_TEST_NOTES, ""] if ch["test"] and ch["prompt"] == "chat-v3" else []),
    ]


def main() -> dict:
    m = compute()
    figs = charts(m)
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    METRICS_JSON.write_text(json.dumps(m, indent=1, default=str), encoding="utf-8")
    REPORT.write_text(markdown(m, figs), encoding="utf-8")
    print(REPORT.read_text("utf-8").split("## Evidence map")[0])
    print(f"written: {REPORT.relative_to(ROOT)}, {len(figs)} charts in {FIG_DIR.relative_to(ROOT)}")
    return m


if __name__ == "__main__":
    main()
