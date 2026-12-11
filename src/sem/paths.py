"""Data paths, one folder per argument term (OT2024 = test, OT2023 = dev)."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw"
PROCESSED = ROOT / "data" / "processed"
TEST_TERM = 2024
DEV_TERM = 2023


def manifest_path(term: int) -> Path:
    return PROCESSED / f"transcripts_{term}.json"


def transcripts_dir(term: int) -> Path:
    return PROCESSED / "transcripts" / str(term)


def turns_dir(term: int) -> Path:
    return PROCESSED / "turns" / str(term)


def aligned_dir(term: int) -> Path:
    return PROCESSED / "aligned" / str(term)


def votes_path(term: int) -> Path:
    return PROCESSED / f"votes_{term}.json"
