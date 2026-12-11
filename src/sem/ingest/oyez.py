"""Speaker turns from the Oyez API.

For each docket: GET https://api.oyez.org/cases/<term>/<docket>, follow every
oral_argument_audio[].href, and write one JSON line per speaker turn to
data/processed/turns/<term>/<docket>.jsonl.

Role: "justice" if the speaker has a scotus_justice role, "advocate" if the speaker is listed in the
case's advocates (side text kept verbatim from advocate_description), otherwise "unknown".
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from sem.http import FetchError, fetch_json
from sem.paths import manifest_path, turns_dir

CASE_URL = "https://api.oyez.org/cases/{term}/{docket}"

_WS = re.compile(r"\s+")


def _clean(text: str) -> str:
    return _WS.sub(" ", text).strip()


def advocate_sides(case: dict) -> dict[int, str]:
    """Map advocate speaker ID -> advocate_description (e.g. 'for the Petitioner')."""
    out = {}
    for a in case.get("advocates") or []:
        person = a.get("advocate") or {}
        if person.get("ID") is not None:
            out[person["ID"]] = a.get("advocate_description") or ""
    return out


def speaker_role(speaker: dict | None, sides: dict[int, str]) -> tuple[str, str | None]:
    if not speaker:
        return "unknown", None
    if any(r.get("type") == "scotus_justice" for r in speaker.get("roles") or []):
        return "justice", None
    if speaker.get("ID") in sides:
        return "advocate", sides[speaker["ID"]]
    return "unknown", None


def parse_turns(argument: dict, sides: dict[int, str], docket: str) -> list[dict]:
    audio_id = argument["id"]
    turns = []
    sections = (argument.get("transcript") or {}).get("sections") or []
    for s_idx, section in enumerate(sections):
        for t_idx, turn in enumerate(section.get("turns") or []):
            speaker = turn.get("speaker")
            role, side = speaker_role(speaker, sides)
            turns.append(
                {
                    "turn_id": f"{docket}:{audio_id}:{s_idx}:{t_idx}",
                    "docket": docket,
                    "audio_id": audio_id,
                    "section": s_idx,
                    "index": t_idx,
                    "speaker": speaker.get("name") if speaker else None,
                    "speaker_id": speaker.get("ID") if speaker else None,
                    "role": role,
                    "side": side,
                    "start": turn.get("start"),
                    "stop": turn.get("stop"),
                    "text": _clean(" ".join(b.get("text", "") for b in turn["text_blocks"])),
                }
            )
    return turns


class CaseNotFound(LookupError):
    pass


def fetch_case_turns(docket: str, term: int = 2024) -> tuple[dict, list[dict]]:
    url = CASE_URL.format(term=term, docket=docket)
    case = fetch_json(url)
    if not isinstance(case, dict):
        # Oyez answers unknown dockets with HTTP 200 and a generic list of unrelated cases.
        raise CaseNotFound(f"{url} returned a {type(case).__name__}, not a case object")
    sides = advocate_sides(case)
    turns = []
    for audio in case.get("oral_argument_audio") or []:
        turns.extend(parse_turns(fetch_json(audio["href"]), sides, docket))
    return case, turns


def write_turns(docket: str, turns: list[dict], term: int = 2024) -> Path:
    out = turns_dir(term) / f"{docket}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as f:
        for t in turns:
            f.write(json.dumps(t, ensure_ascii=False) + "\n")
    return out


def main(term: int = 2024) -> None:
    manifest = json.loads(manifest_path(term).read_text("utf-8"))
    dockets = [m["docket"] for m in manifest]
    with_turns, problems = [], []
    for i, docket in enumerate(dockets, 1):
        try:
            case, turns = fetch_case_turns(docket, term)
        except (FetchError, CaseNotFound) as e:
            problems.append((docket, str(e)))
            print(f"[{i:2}/{len(dockets)}] {docket:<10} FETCH ERROR {e}")
            continue
        n_audio = len(case.get("oral_argument_audio") or [])
        if turns:
            write_turns(docket, turns, term)
            with_turns.append(docket)
            unknown = sum(t["role"] == "unknown" for t in turns)
            print(
                f"[{i:2}/{len(dockets)}] {docket:<10} audio={n_audio} turns={len(turns):4}"
                f" unknown_role={unknown}"
            )
        else:
            problems.append((docket, f"no turns (oral_argument_audio entries: {n_audio})"))
            print(f"[{i:2}/{len(dockets)}] {docket:<10} audio={n_audio} NO TURNS")

    print(f"\ndockets with turns: {len(with_turns)} of {len(dockets)}")
    for d, msg in problems:
        print(f"  {d}: {msg}")

    if term != 2024:
        return
    print("\n23-477 first turns:")
    rows = [json.loads(x) for x in (turns_dir(term) / "23-477.jsonl").open(encoding="utf-8")]
    for t in rows[:3]:
        print(
            f"  [{t['start']:>7}-{t['stop']:>7}] {t['speaker']} ({t['role']}"
            f"{', ' + t['side'] if t['side'] else ''}): {t['text'][:70]}"
        )


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 2024)
