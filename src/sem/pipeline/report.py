"""Markdown position map for one case. Only kept claims are shown; every quote links to its page
in the official PDF transcript. Refused claims appear only as counts."""

from __future__ import annotations

from collections import Counter

from sem.ingest.votes import vote_sides


def _cite(c: dict, pdf_url: str) -> str:
    s = c["cite"]
    loc = f"{s['page_start']}:{s['line_start']}"
    if (s["page_end"], s["line_end"]) != (s["page_start"], s["line_start"]):
        loc += f"-{s['page_end']}:{s['line_end']}"
    quote = c["quote_check"]["span"].replace("|", "\\|")
    flag = " *(partial support)*" if c["verifier"]["label"] == "partial" else ""
    if s.get("precision") == "turn":
        flag += " *(turn range; quote words differ slightly from the PDF)*"
    return f"[“{quote}”]({pdf_url}#page={s['page_start']}) (p. {loc}){flag}"


def _scdb_votes(docket: str, term: int) -> dict[str, str]:
    out = {}
    for name, v in vote_sides(docket, term).items():
        if v["side"] in (None, "recused"):
            out[name] = v["majority_label"]
        else:
            out[name] = f"{v['majority_label']} ({v['side']})"
    return out


def render(state: dict) -> str:
    info, claims, positions = state["info"], state["claims"], state["positions"]
    kept = [c for c in claims if c.get("status") == "kept"]
    by_id = {c["claim_id"]: c for c in kept}
    pdf = info["pdf_url"]
    out = [
        f"# {info['case_name']} ({info['docket']})",
        "",
        f"Argued {info['argued']}. Official transcript: [PDF]({pdf}). Oyez: [{info['oyez_url']}]"
        f"({info['oyez_url']}). Run `{state['run_id']}`.",
        "",
        f"- {info['first_party_label']}: {info['first_party']}",
        f"- {info['second_party_label']}: {info['second_party']}",
        "",
        "## Question presented (from Oyez)",
        "",
        info["question"] or "_Oyez gives no question for this case._",
        "",
        "## Advocates' main arguments",
        "",
    ]
    for sp in [s for s in state["speakers"] if s["role"] == "advocate"]:
        out.append(f"### {sp['speaker']} — {sp['side_text']} (side: {sp['side']})")
        out.append("")
        mine = [c for c in kept if c["speaker"] == sp["speaker"]]
        if not mine:
            out.append("_No verified claims._")
        for c in mine:
            out.append(f"- {c['claim']}  \n  {_cite(c, pdf)}")
        out.append("")

    votes = _scdb_votes(info["docket"], state.get("term", 2024))
    out += [
        "## Justices",
        "",
        "Apparent lean is inferred from questions at argument only, a weak signal of a vote. "
        "The SCDB vote column is ground truth for review; the pipeline does not see it. "
        "The model may know the real outcome from its training data; the prompts forbid using "
        "outside knowledge, but that cannot be verified, so agreement here is not proof.",
        "",
        "| Justice | Apparent lean | Confidence | Verified claims | SCDB vote (review only) |",
        "| --- | --- | --- | --- | --- |",
    ]
    justices = [s["speaker"] for s in state["speakers"] if s["role"] == "justice"]
    for j in justices:
        p = positions[j]["position"]
        n = sum(1 for c in kept if c["speaker"] == j)
        out.append(f"| {j} | {p['lean']} | {p['confidence']} | {n} | {votes.get(j, '?')} |")
    silent = sorted(set(votes) - set(justices))
    if silent:
        out += ["", f"Did not speak at argument: {', '.join(silent)}."]
    out.append("")
    for j in justices:
        p = positions[j]["position"]
        out += [
            f"### {j}",
            "",
            f"**Apparent lean:** {p['lean']} ({p['confidence']} confidence). {p['rationale']}",
        ]
        if p["lean_claim_ids"]:
            out.append(
                f"Rests on: {', '.join('`' + i.split(':')[-1] + '`' for i in p['lean_claim_ids'])}"
            )
        out.append("")
        for con in p["concerns"]:
            out.append(f"- **{con['summary']}**")
            for cid in con["claim_ids"]:
                c = by_id[cid]
                out.append(f"  - `{cid.split(':')[-1]}` {c['claim']}  \n    {_cite(c, pdf)}")
        if not p["concerns"]:
            out.append("_No verified concerns._")
        out.append("")

    status = Counter(c.get("status") for c in claims)
    reasons = Counter(
        c.get("refusal_reason", "").split(":")[0] for c in claims if c.get("status") == "refused"
    )
    labels = Counter(c["verifier"]["label"] for c in claims if c.get("verifier"))
    methods = Counter(c["quote_check"]["method"] for c in claims if c["quote_check"]["passed"])
    out += [
        "## Run summary",
        "",
        f"- Claims extracted: {len(claims)}; kept: {status['kept']}; refused: {status['refused']} "
        f"(quote check: {reasons['quote check']}, verifier unsupported: {reasons['verifier']})",
        f"- Quote check matches: {dict(methods)}",
        f"- Citations narrowed to the quote's lines: "
        f"{sum(1 for c in kept if c['cite'].get('precision') == 'quote')}/{len(kept)} "
        "(the rest cite the whole turn)",
        f"- Verifier labels: {dict(labels)}",
        "- Refused claims are in the audit log only (`audit_claims`, status = 'refused').",
    ]
    return "\n".join(out) + "\n"
