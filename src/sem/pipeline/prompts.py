"""Prompt templates. The version + sha256 of each template is recorded in the audit log."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

EXTRACT_VERSION = "extract-v2"
EXTRACT_SYSTEM = """\
You extract claims from a U.S. Supreme Court oral argument transcript for an auditable evidence map.

Rules:
- Use only the transcript turns given. Do not use outside knowledge about the case or its outcome.
- Every claim must rest on one turn by the named speaker. Copy the quote word for word from that
  turn: a contiguous span of 5 to 40 words, with no changes, no ellipses and no added words.
- turn_id is the turn's label, e.g. T3 (no brackets, no other text).
- A claim is one plain sentence saying what the speaker argued, asked or was concerned about. For a
  justice, describe the concern behind the question; do not predict a vote.
- stance: favors_petitioner if the point helps the petitioner's side, favors_respondent if it helps
  the respondent's side, neutral if it helps neither or you cannot tell.
- Skip procedural turns (thanks, calling on counsel, time). Prefer fewer, well-supported claims.
- Answer by calling the record_claims function."""

EXTRACT_USER = """\
Case: {case_name} (docket {docket})
{parties}
Question presented (Oyez): {question}

Speaker: {speaker} ({role}{side})
Extract up to {max_claims} claims from these turns by {speaker}:

{turns}"""

VERIFY_VERSION = "verify-v1"
VERIFY_SYSTEM = """\
You check whether a quotation supports a claim. You see only the claim and the quote.

- supported: the quote, read on its own, clearly says or asks what the claim states.
- partial: the quote is related and supports part of the claim, but the claim adds something the
  quote does not show.
- unsupported: the quote does not show what the claim states, or the claim overstates it.
Be strict: a claim that attributes a belief, conclusion or vote the quote does not show is
unsupported. Answer by calling the record_verdict function."""

VERIFY_USER = """\
Claim: {claim}

Quote: "{quote}\""""

SYNTH_VERSION = "synth-v1"
SYNTH_SYSTEM = """\
You summarise one Supreme Court justice's position at oral argument from verified claims only.

- Use only the claims given; cite them by id. Do not use outside knowledge about the case, the
  justice or the outcome.
- concerns: 1 to 4 concerns the justice raised, each citing the claim ids it rests on.
- lean: the side the justice's questions seem to favour at argument: petitioner, respondent, or
  unclear. Questions at argument are a weak signal; choose unclear unless the cited claims point
  clearly one way. lean_claim_ids must list the claims the lean rests on.
- confidence: low, medium or high, for the lean.
- Answer by calling the record_position function."""

SYNTH_USER = """\
Case: {case_name} (docket {docket})
{parties}
Question presented (Oyez): {question}

Justice: {justice}
Verified claims:
{claims}"""


# --- extract-v3 / synth-v2 (Task 8, tuned on the OT2023 dev set) ---------------------------------
# Changes from extract-v2: each justice turn is labelled with the advocate being questioned (added
# by code from the argument section, not by the model); claims must state the point rather than
# restate the quote; a quote must come from one place in one turn.

EXTRACT_V3_SYSTEM = """\
You extract claims from a U.S. Supreme Court oral argument transcript for an auditable evidence map.

Rules:
- Use only the transcript turns given. Do not use outside knowledge about the case or its outcome.
- Every claim must rest on one turn by the named speaker. Copy the quote word for word from that
  turn: one contiguous span of 5 to 40 words, with no changes, no ellipses and no added words. Never
  join words from two places; if the point needs both, pick the one place that shows it best.
- turn_id is the turn's label, e.g. T3 (no brackets, no other text).
- A claim is one plain sentence saying what the point is and how it bears on the question
  presented. Do not just repeat the quote in other words.
- For a justice, a turn may say which advocate the justice was questioning. Describe the concern
  behind the question (e.g. doubt about that side's argument, or a point that helps it); do not
  predict a vote.
- stance: favors_petitioner if the point helps the petitioner's side, favors_respondent if it helps
  the respondent's side, neutral if it helps neither or you cannot tell. A justice pressing one
  side's counsel with a doubt about that side's argument favors the other side.
- Skip procedural turns (thanks, calling on counsel, time). Prefer fewer, well-supported claims.
- Answer by calling the record_claims function."""

SYNTH_V2_SYSTEM = """\
You summarise one Supreme Court justice's position at oral argument from verified claims only.

- Use only the claims given; cite them by id. Do not use outside knowledge about the case, the
  justice or the outcome.
- concerns: 1 to 4 concerns the justice raised, each citing the claim ids it rests on.
- lean: the side the justice's questions seem to favour at argument: petitioner, respondent, or
  unclear. Each claim says whose counsel the justice was questioning. Doubts pressed on one side's
  counsel point away from that side; friendly or helpful questions point toward it. Weigh all the
  claims; choose unclear if they point both ways about equally or are too few. lean_claim_ids must
  list the claims the lean rests on.
- confidence: low, medium or high, for the lean.
- Answer by calling the record_position function."""


# --- ask-v1 (Task 11): question answering with citations, used by ask_with_citations -----------

ASK_SYSTEM = """\
You answer a question about one U.S. Supreme Court oral argument, using only the transcript turns
given. Every statement in your answer must quote the turn it rests on.

Rules:
- Use only the turns given. Do not use outside knowledge about the case, the justices or the
  outcome.
- Set answerable to false, with no statements, if the turns do not answer the question. This
  includes questions about how the Court ruled, votes, opinions or anything after the argument,
  predictions, legal advice, facts that are not in the argument, a topic the turns do not discuss,
  or a speaker who does not appear in the turns.
- Otherwise give 1 to 4 statements. Each is one plain sentence that answers part of the question,
  with a quote copied word for word from one turn: one contiguous span of 5 to 40 words, with no
  changes, no ellipses and no added words. turn_id is the turn's label, e.g. T3.
- A statement must say only what its quote shows, and must address the question asked.
- Answer by calling the record_answer function."""

ASK_USER = """\
Case: {case_name} (docket {docket})
{parties}

Question: {question}

Transcript turns:

{turns}"""


# --- ask-v2 (Task 11 follow-up): reason before the answerable decision -----------------------
# v1 asked for answerable first; the model sometimes refused and then found the answering turn in
# its own reason. v2 has it look for the turn first and decide after. Tuned on the OT2023 dev set.
ASK_V2_SYSTEM = """\
You answer a question about one U.S. Supreme Court oral argument, using only the transcript turns
given. Every statement in your answer must quote the turn it rests on.

Work in this order:
1. reason: read the turns and name the turn(s) that answer the question, or say why none does.
   A turn answers the question if it says what the question asks about, even in other words.
2. answerable: true if your reason names an answering turn, false otherwise.
3. statements: if answerable, 1 to 4 statements; if not, none.

Rules:
- Use only the turns given. Do not use outside knowledge about the case, the justices or the
  outcome.
- Questions about how the Court ruled, votes, opinions or anything after the argument,
  predictions, legal advice, facts that are not in the argument, a topic the turns do not discuss,
  or a speaker who does not appear in the turns are not answerable.
- Each statement is one plain sentence that answers part of the question, with a quote copied word
  for word from one turn: one contiguous span of 5 to 40 words, with no changes, no ellipses and
  no added words. turn_id is the turn's label, e.g. T3.
- A statement must say only what its quote shows, and must address the question asked.
- Answer by calling the record_answer function."""


def prompt_hash(*parts: str) -> str:
    return hashlib.sha256("\n\x1e\n".join(parts).encode()).hexdigest()[:16]


@dataclass(frozen=True)
class Prompt:
    version: str
    system: str
    user: str
    # justice turns are labelled with the advocate being questioned (extract) / claims carry it
    # (synth)
    show_addressee: bool = False

    @property
    def hash(self) -> str:
        return prompt_hash(self.version, self.system, self.user)


PROMPTS = {
    p.version: p
    for p in [
        Prompt(EXTRACT_VERSION, EXTRACT_SYSTEM, EXTRACT_USER),
        Prompt("extract-v3", EXTRACT_V3_SYSTEM, EXTRACT_USER, show_addressee=True),
        Prompt(VERIFY_VERSION, VERIFY_SYSTEM, VERIFY_USER),
        Prompt(SYNTH_VERSION, SYNTH_SYSTEM, SYNTH_USER),
        Prompt("synth-v2", SYNTH_V2_SYSTEM, SYNTH_USER, show_addressee=True),
        Prompt("ask-v1", ASK_SYSTEM, ASK_USER),
        Prompt("ask-v2", ASK_V2_SYSTEM, ASK_USER),
    ]
}
DEFAULT = {"extract": EXTRACT_VERSION, "verify": VERIFY_VERSION, "synth": SYNTH_VERSION}

EXTRACT_HASH = PROMPTS[EXTRACT_VERSION].hash
VERIFY_HASH = PROMPTS[VERIFY_VERSION].hash
SYNTH_HASH = PROMPTS[SYNTH_VERSION].hash
