"""Hand-judged calibration sample for supported-claim precision and judge agreement.

    uv run python -m sem.eval.calibrate sample   # draw the 100 claims (once) -> data/gold/
    uv run python -m sem.eval.calibrate label    # label them in the terminal (resumable)
    uv run python -m sem.eval.calibrate status   # how many are labelled

The sample is 100 claims from the test run whose quote passed the check, so the verifier judged
them: 80 drawn from the kept claims and 20 from the verifier-refused ones (seed 7), shuffled. The
labeller shows the claim, the verified quote and the whole turn, and hides the verifier's label.
Labels: supported / partial / unsupported, with the same meaning as the verifier prompt.

Supported-claim precision = hand "supported" among the kept claims in the sample (and, leniently,
"supported" or "partial"). Judge agreement = Cohen's kappa between verifier and hand labels over
all 100.
"""

from __future__ import annotations

import json
import random
import sys
from collections import Counter

from sem.index import store
from sem.paths import ROOT

SAMPLE_FILE = ROOT / "data" / "gold" / "precision_sample.json"
N_KEPT, N_REFUSED, SEED = 80, 20, 7
LABELS = ("supported", "partial", "unsupported")


def sample(records: dict[str, dict]) -> dict:
    if SAMPLE_FILE.exists():
        raise SystemExit(f"{SAMPLE_FILE.relative_to(ROOT)} exists; the sample is fixed")
    judged = [c for d in sorted(records) for c in records[d]["claims"] if c.get("verifier")]
    kept = [c for c in judged if c["status"] == "kept"]
    refused = [c for c in judged if c["status"] == "refused"]
    rng = random.Random(SEED)
    picked = rng.sample(kept, N_KEPT) + rng.sample(refused, N_REFUSED)
    rng.shuffle(picked)
    items = [
        {
            "id": f"p{i:03d}",
            "claim_id": c["claim_id"],
            "docket": c["claim_id"].split(":")[0],
            "speaker": c["speaker"],
            "claim": c["claim"],
            "quote": c["quote_check"]["span"],
            "turn_id": c["turn_id"],
            "status": c["status"],
            "verifier_label": c["verifier"]["label"],
            "hand_label": None,
            "note": "",
        }
        for i, c in enumerate(picked, 1)
    ]
    data = {
        "method": (
            f"{N_KEPT} kept + {N_REFUSED} verifier-refused claims from test run test-v1, seed "
            f"{SEED}. hand_label is filled in by a person with the labeller, blind to "
            "verifier_label."
        ),
        "labeller": None,
        "items": items,
    }
    SAMPLE_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"written {SAMPLE_FILE.relative_to(ROOT)}: {len(items)} claims")
    return data


def load() -> dict | None:
    return json.loads(SAMPLE_FILE.read_text("utf-8")) if SAMPLE_FILE.exists() else None


def label() -> None:
    data = load()
    if data is None:
        raise SystemExit("no sample yet: run `sample` first")
    if not data.get("labeller"):
        data["labeller"] = input("Your name (recorded as labeller): ").strip() or "unknown"
    todo = [x for x in data["items"] if x["hand_label"] is None]
    turns = store.get_turns(sorted({x["turn_id"] for x in todo}))
    keys = {"s": "supported", "p": "partial", "u": "unsupported"}
    for n, x in enumerate(todo, 1):
        print("\n" + "=" * 78)
        print(f"[{n}/{len(todo)}] {x['id']}  {x['docket']}  {x['speaker']}")
        print(f'\nCLAIM: {x["claim"]}\n\nQUOTE: "{x["quote"]}"')
        print(f"\nTURN: {turns.get(x['turn_id'], {}).get('text', '(missing)')}")
        while True:
            a = input("\n[s]upported / [p]artial / [u]nsupported, n=note, q=quit: ").strip()
            if a == "q":
                break
            if a == "n":
                x["note"] = input("note: ").strip()
                continue
            if a in keys:
                x["hand_label"] = keys[a]
                break
        if a == "q":
            break
        SAMPLE_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    SAMPLE_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    status()


def cohen_kappa(a: list[str], b: list[str]) -> float | None:
    n = len(a)
    if n == 0:
        return None
    cats = sorted(set(a) | set(b))
    po = sum(x == y for x, y in zip(a, b, strict=True)) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum(ca[c] * cb[c] for c in cats) / (n * n)
    return 1.0 if pe == 1 else (po - pe) / (1 - pe)


def metrics() -> dict:
    data = load()
    if data is None:
        return {"status": "no sample"}
    items = data["items"]
    done = [x for x in items if x["hand_label"]]
    out = {"labelled": len(done), "total": len(items), "labeller": data.get("labeller")}
    if len(done) < len(items):
        out["status"] = "pending"
        return out
    kept = [x for x in done if x["status"] == "kept"]
    hv = [(x["hand_label"], x["verifier_label"]) for x in done]
    out.update(
        status="done",
        precision_strict=sum(x["hand_label"] == "supported" for x in kept) / len(kept),
        precision_lenient=sum(x["hand_label"] != "unsupported" for x in kept) / len(kept),
        kappa_3class=cohen_kappa([h for h, _ in hv], [v for _, v in hv]),
        kappa_binary=cohen_kappa(
            [h == "unsupported" for h, _ in hv], [v == "unsupported" for _, v in hv]
        ),
        confusion={f"{h}->{v}": n for (h, v), n in Counter(hv).items()},
    )
    return out


def status() -> None:
    m = metrics()
    print(json.dumps(m, indent=1))


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "sample":
        from sem.pipeline.full_run import STATE_DIR

        recs = {p.stem: json.loads(p.read_text("utf-8")) for p in STATE_DIR.glob("*.json")}
        sample(recs)
    elif cmd == "label":
        label()
    else:
        status()
