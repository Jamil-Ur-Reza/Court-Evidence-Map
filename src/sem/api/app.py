"""FastAPI service over the published case maps.

    uv run uvicorn sem.api.app:app --port 8000

GET  /cases                              the 50 OT2024 test cases
GET  /cases/{docket}                     position map: advocates, justices, quoted claims
GET  /cases/{docket}/speakers/{speaker}  one speaker's claims (and concerns + lean for a justice)
POST /cases/{docket}/ask  {"question"}   answer with checked quotes, or a refusal (audited)
POST /cases/{docket}/chat {"question", "history"}  one chat turn, every sentence quoted
GET  /eval                               headline evaluation numbers (reports/eval/metrics.json)
"""

from __future__ import annotations

import os

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from sem.api import store
from sem.llm import LLMError

app = FastAPI(
    title="SCOTUS Evidence Map",
    description="Every claim quotes the transcript turn it rests on, or it is not shown.",
    version="0.1.0",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.environ.get("CORS_ORIGINS", "http://localhost:3000").split(","),
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


class AskBody(BaseModel):
    question: str = Field(min_length=3, max_length=500)


class Exchange(BaseModel):
    question: str = Field(max_length=500)
    answer: str = Field(default="", max_length=3000)


class ChatBody(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    history: list[Exchange] = Field(default_factory=list, max_length=20)


def _get(fn, *args):
    try:
        return fn(*args)
    except store.NotFound as e:
        raise HTTPException(404, str(e)) from e


@app.get("/health")
def health() -> dict:
    return {"ok": True, "cases": len(store.dockets())}


@app.get("/cases")
def cases() -> list[dict]:
    return store.list_cases()


@app.get("/cases/{docket}")
def case(docket: str) -> dict:
    return _get(store.case_map, docket)


@app.get("/cases/{docket}/speakers/{speaker}")
def speaker(docket: str, speaker: str) -> dict:
    return _get(store.speaker_positions, docket, speaker)


@app.post("/cases/{docket}/ask")
def ask(docket: str, body: AskBody) -> dict:
    try:
        return _get(store.ask, docket, body.question)
    except LLMError as e:
        raise HTTPException(502, f"LLM call failed: {e}") from e


@app.post("/cases/{docket}/chat")
def chat(docket: str, body: ChatBody) -> dict:
    try:
        return _get(store.chat, docket, body.question, [h.model_dump() for h in body.history])
    except LLMError as e:
        raise HTTPException(502, f"LLM call failed: {e}") from e


@app.get("/eval")
def eval_summary() -> dict:
    return _get(store.eval_summary)
