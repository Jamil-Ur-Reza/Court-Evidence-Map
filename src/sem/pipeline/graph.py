"""LangGraph pipeline for one case:

load -> retrieve -> extract -> quote_check -> verify -> synthesize -> audit

Claims that fail the quote check or get an "unsupported" verdict are refused: logged in the audit
table, never shown, never rewritten. Positions are synthesised from kept claims only, and any
cited claim id that is not a kept claim of that justice is dropped deterministically.
"""

from __future__ import annotations

import re
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from sem.audit import log as audit
from sem.index import store
from sem.index.retrieve import retrieve
from sem.llm import call_tool, default_model
from sem.pipeline import prompts as P
from sem.pipeline.case_info import advocate_side, case_info, parties_line
from sem.pipeline.cite import quote_location
from sem.pipeline.quote_check import FUZZY_MIN, check_claim
from sem.pipeline.schemas import Extraction, Position, Verdict

TOP_K = 20
MAX_CLAIMS = {"justice": 6, "advocate": 8}


class CaseState(TypedDict, total=False):
    run_id: str
    docket: str
    term: int
    prompts: dict[str, str]  # {"extract": version, "verify": version, "synth": version}
    info: dict
    addressees: dict[str, dict]
    speakers: list[dict]
    retrieval: dict[str, list[dict]]
    claims: list[dict]
    positions: dict[str, dict]


def _prompt(state: CaseState, kind: str) -> P.Prompt:
    return P.PROMPTS[(state.get("prompts") or P.DEFAULT)[kind]]


def run_config(prompts: dict[str, str] | None = None) -> dict:
    model = default_model()
    chosen = prompts or P.DEFAULT
    return {
        "extractor_model": model,
        "verifier_model": model,
        "synth_model": model,
        "prompts": {v: P.PROMPTS[v].hash for v in chosen.values()},
        "top_k": TOP_K,
        "max_claims": MAX_CLAIMS,
        "fuzzy_min": FUZZY_MIN,
        "embed_model": store.EMBED_MODEL,
        "rerank_model": "Xenova/ms-marco-MiniLM-L-6-v2",
        "retrieval_query": "Oyez question presented",
    }


def _llm_meta(r) -> dict:
    return {
        "model": r.model,
        "provider": r.provider,
        "request_hash": r.request_hash,
        "cached": r.cached,
        "attempts": r.attempts,
        "usage": r.usage,
    }


def addressees(turns: list[dict]) -> dict[str, dict]:
    """For each justice turn: the advocate being questioned, i.e. the next advocate turn in the
    same argument section (the answer), else the previous one. Deterministic, from turn order."""
    out = {}
    for i, t in enumerate(turns):
        if t["role"] != "justice":
            continue
        section = t["turn_id"].rsplit(":", 1)[0]
        same = [
            u
            for u in turns[i + 1 :] + turns[:i][::-1]
            if u["role"] == "advocate" and u["turn_id"].rsplit(":", 1)[0] == section
        ]
        if same:
            u = same[0]
            out[t["turn_id"]] = {"speaker": u["speaker"], "side": advocate_side(u["side"])}
    return out


def _addressee_text(a: dict | None) -> str:
    if not a:
        return ""
    side = f", counsel for the {a['side']}" if a["side"] in ("petitioner", "respondent") else ""
    return f" (questioning {a['speaker']}{side})"


def node_load(state: CaseState) -> CaseState:
    docket = state["docket"]
    info = case_info(docket, state.get("term", 2024))
    speakers = [
        {"speaker": s, "role": r, "side_text": side, "side": advocate_side(side), "n_turns": n}
        for s, r, side, n in store.speakers(docket)
        if r in ("justice", "advocate")
    ]
    adr = addressees(store.docket_turns(docket))
    return {"info": info, "speakers": speakers, "addressees": adr}


def node_retrieve(state: CaseState) -> CaseState:
    q = state["info"]["question"] or state["info"]["case_name"]
    out = {}
    for sp in state["speakers"]:
        hits = retrieve(state["docket"], sp["speaker"], q, k=TOP_K)
        out[sp["speaker"]] = [
            {
                **h.turn,
                "bm25_rank": h.bm25_rank,
                "vector_rank": h.vector_rank,
                "rerank": round(h.rerank, 3),
            }
            for h in hits
        ]
    return {"retrieval": out}


def node_extract(state: CaseState) -> CaseState:
    info, claims = state["info"], []
    prompt = _prompt(state, "extract")
    adr = state.get("addressees", {})
    for sp in state["speakers"]:
        turns = state["retrieval"][sp["speaker"]]
        if not turns:
            continue
        side = f", {sp['side_text']}" if sp["side_text"] else ""
        user = prompt.user.format(
            case_name=info["case_name"],
            docket=state["docket"],
            parties=parties_line(info),
            question=info["question"],
            speaker=sp["speaker"],
            role=sp["role"],
            side=side,
            max_claims=MAX_CLAIMS[sp["role"]],
            turns="\n\n".join(
                f"Turn T{i}"
                f"{_addressee_text(adr.get(t['turn_id'])) if prompt.show_addressee else ''}: "
                f"{t['text']}"
                for i, t in enumerate(turns, 1)
            ),
        )
        r = call_tool(
            prompt.system, user, "record_claims", "Record the extracted claims.", Extraction
        )
        slug = re.sub(r"[^a-z]+", "-", sp["speaker"].lower()).strip("-")
        labels = {f"T{i}": t["turn_id"] for i, t in enumerate(turns, 1)}
        for i, c in enumerate(r.parsed.claims[: MAX_CLAIMS[sp["role"]]]):
            ref = c.turn_id.strip().strip("[]").strip().upper()
            tid = labels.get(ref, c.turn_id)
            claims.append(
                {
                    **c.model_dump(),
                    "turn_ref_as_extracted": c.turn_id,
                    # an unknown label stays as written and fails the retrieval-set check
                    "turn_id": tid,
                    "addressed_to": adr.get(tid) if sp["role"] == "justice" else None,
                    "claim_id": f"{state['docket']}:{slug}:{i}",
                    "role": sp["role"],
                    "expected_speaker": sp["speaker"],
                    "retrieval_set": [t["turn_id"] for t in turns],
                    "extractor": {
                        **_llm_meta(r),
                        "prompt": prompt.version,
                        "prompt_hash": prompt.hash,
                    },
                }
            )
    return {"claims": claims}


def node_quote_check(state: CaseState) -> CaseState:
    ids = sorted({c["turn_id"] for c in state["claims"]})
    turns = store.get_turns(ids)
    out = []
    for c in state["claims"]:
        # the claim's speaker must be the speaker whose turns were retrieved
        if c["speaker"] != c["expected_speaker"]:
            c = {**c, "speaker": c["expected_speaker"], "speaker_as_extracted": c["speaker"]}
        qc = check_claim(c, turns, set(c["retrieval_set"]))
        c = {**c, "quote_check": qc.to_dict()}
        if qc.passed:
            t = turns[c["turn_id"]]
            c["cite"] = {
                **quote_location(state["docket"], qc.span, t, state.get("term", 2024)),
                "turn_page_start": t["page_start"],
                "turn_line_start": t["line_start"],
                "turn_page_end": t["page_end"],
                "turn_line_end": t["line_end"],
                "start_s": t["start_s"],
                "stop_s": t["stop_s"],
            }
        else:
            c.update(status="refused", refusal_reason=f"quote check: {qc.reason}")
        out.append(c)
    return {"claims": out}


def node_verify(state: CaseState) -> CaseState:
    out = []
    prompt = _prompt(state, "verify")
    for c in state["claims"]:
        if c.get("status") == "refused":
            out.append(c)
            continue
        r = call_tool(
            prompt.system,
            prompt.user.format(claim=c["claim"], quote=c["quote_check"]["span"]),
            "record_verdict",
            "Record the verdict.",
            Verdict,
            max_tokens=2000,
        )
        v = {
            **r.parsed.model_dump(),
            **_llm_meta(r),
            "prompt": prompt.version,
            "prompt_hash": prompt.hash,
        }
        c = {**c, "verifier": v}
        if v["label"] == "unsupported":
            c.update(status="refused", refusal_reason="verifier: unsupported")
        else:
            c["status"] = "kept"
        out.append(c)
    return {"claims": out}


def node_synthesize(state: CaseState) -> CaseState:
    info, positions = state["info"], {}
    prompt = _prompt(state, "synth")
    for sp in [s for s in state["speakers"] if s["role"] == "justice"]:
        kept = [
            c
            for c in state["claims"]
            if c["speaker"] == sp["speaker"] and c.get("status") == "kept"
        ]
        if not kept:
            positions[sp["speaker"]] = {
                "position": {
                    "concerns": [],
                    "lean": "unclear",
                    "confidence": "low",
                    "rationale": "No verified claims.",
                    "lean_claim_ids": [],
                },
                "dropped": [],
                "llm": None,
            }
            continue
        lines = "\n".join(
            f"- [{c['claim_id']}] ({c['stance']}; verifier: {c['verifier']['label']})"
            f"{_addressee_text(c.get('addressed_to')) if prompt.show_addressee else ''} "
            f'{c["claim"]} Quote: "{c["quote_check"]["span"]}"'
            for c in kept
        )
        r = call_tool(
            prompt.system,
            prompt.user.format(
                case_name=info["case_name"],
                docket=state["docket"],
                parties=parties_line(info),
                question=info["question"],
                justice=sp["speaker"],
                claims=lines,
            ),
            "record_position",
            "Record the justice's position.",
            Position,
            max_tokens=4000,
        )
        pos = r.parsed.model_dump()
        valid = {c["claim_id"] for c in kept}
        dropped = []
        concerns = []
        for con in pos["concerns"]:
            ids = [i for i in con["claim_ids"] if i in valid]
            bad = [i for i in con["claim_ids"] if i not in valid]
            if bad:
                dropped.append({"concern": con["summary"], "invalid_ids": bad})
            if ids:
                concerns.append({**con, "claim_ids": ids})
            else:
                dropped.append({"concern": con["summary"], "reason": "no valid claim ids"})
        pos["concerns"] = concerns
        lean_ids = [i for i in pos["lean_claim_ids"] if i in valid]
        if pos["lean"] != "unclear" and not lean_ids:
            dropped.append({"lean": pos["lean"], "reason": "lean cites no valid claim ids"})
            pos.update(lean="unclear", confidence="low")
        pos["lean_claim_ids"] = lean_ids
        positions[sp["speaker"]] = {
            "position": pos,
            "dropped": dropped,
            "llm": {**_llm_meta(r), "prompt": prompt.version, "prompt_hash": prompt.hash},
        }
    return {"positions": positions}


def node_audit(state: CaseState) -> CaseState:
    for c in state["claims"]:
        audit.log_claim(state["run_id"], state["docket"], c)
    for justice, p in state["positions"].items():
        audit.log_position(
            state["run_id"], state["docket"], justice, p["position"], p["dropped"], p["llm"]
        )
    return {}


def build_graph():
    g = StateGraph(CaseState)
    for name, fn in [
        ("load", node_load),
        ("retrieve", node_retrieve),
        ("extract", node_extract),
        ("quote_check", node_quote_check),
        ("verify", node_verify),
        ("synthesize", node_synthesize),
        ("audit", node_audit),
    ]:
        g.add_node(name, fn)
    g.add_edge(START, "load")
    for a, b in [
        ("load", "retrieve"),
        ("retrieve", "extract"),
        ("extract", "quote_check"),
        ("quote_check", "verify"),
        ("verify", "synthesize"),
        ("synthesize", "audit"),
    ]:
        g.add_edge(a, b)
    g.add_edge("audit", END)
    return g.compile()
