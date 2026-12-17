"""Structured-output schemas for the LLM steps."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Stance = Literal["favors_petitioner", "favors_respondent", "neutral"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ExtractedClaim(_Strict):
    speaker: str = Field(description="The speaker's name exactly as given.")
    stance: Stance = Field(description="Which side the point favours, or neutral.")
    claim: str = Field(description="One sentence: what the speaker argued, asked or worried about.")
    quote: str = Field(description="Verbatim, contiguous words copied from the cited turn.")
    turn_id: str = Field(description="Label of the turn the quote is copied from, e.g. T3.")


class Extraction(_Strict):
    claims: list[ExtractedClaim]


class Verdict(_Strict):
    label: Literal["supported", "partial", "unsupported"]
    score: float = Field(ge=0, le=1, description="How strongly the quote supports the claim.")
    reason: str = Field(description="One short sentence.")


class Concern(_Strict):
    summary: str = Field(description="One sentence describing the concern.")
    claim_ids: list[str] = Field(description="Ids of the verified claims this rests on.")


class Position(_Strict):
    concerns: list[Concern]
    lean: Literal["petitioner", "respondent", "unclear"]
    confidence: Literal["low", "medium", "high"]
    rationale: str = Field(description="One or two sentences explaining the lean.")
    lean_claim_ids: list[str] = Field(description="Ids of the verified claims the lean rests on.")


class Statement(_Strict):
    statement: str = Field(description="One sentence answering part of the question.")
    quote: str = Field(description="Verbatim, contiguous words copied from the cited turn.")
    turn_id: str = Field(description="Label of the turn the quote is copied from, e.g. T3.")


class Answer(_Strict):
    answerable: bool = Field(description="False if the turns do not answer the question.")
    statements: list[Statement]
    reason: str = Field(description="One short sentence: why it is or is not answerable.")


class AnswerV2(_Strict):
    """ask-v2: the reason comes first, so the model looks for the answering turn before it commits
    to answerable (v1 put answerable first and sometimes found the answer only in its reason)."""

    reason: str = Field(
        description="First: name the turn(s) that answer the question, or say why none does."
    )
    answerable: bool = Field(description="True if the reason names a turn that answers it.")
    statements: list[Statement]


class ChatStatement(_Strict):
    statement: str = Field(description="One plain sentence answering part of the question.")
    quote: str = Field(description="Verbatim, contiguous words copied from the cited item.")
    source: str = Field(description="Label of the item the quote is copied from, e.g. E12 or T3.")


class ChatAnswer(_Strict):
    """chat-v1: a turn of conversation about one argument. Reason first (as in ask-v2)."""

    reason: str = Field(
        description="First: name the item(s) that answer the question, or say why none does."
    )
    answerable: bool = Field(description="True if the reason names items that answer it.")
    statements: list[ChatStatement]
