"""Append-only audit log in Postgres.

audit_runs: one row per run (config, models, prompt versions and hashes).
audit_claims: one row per extracted claim, kept or refused: retrieval set, quote, quote-check
  result, verifier verdict and score, model ids, LLM request hashes, prompt hashes, timestamp.
audit_positions: one row per justice position (synthesis output and the claim ids it cites).
audit_asks: one row per question to ask_with_citations, answered or refused, with every statement's
  quote check and verdict.

UPDATE and DELETE are blocked by trigger. LLM request/response bodies are stored under
data/raw/llm_cache/<request_hash>.json, so a run can be replayed from these rows.
"""

from __future__ import annotations

import json

from sem.db import connect

SCHEMA = """
CREATE TABLE IF NOT EXISTS audit_runs (
    run_id      text PRIMARY KEY,
    created_at  timestamptz NOT NULL DEFAULT now(),
    config      jsonb NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_claims (
    id              bigserial PRIMARY KEY,
    created_at      timestamptz NOT NULL DEFAULT now(),
    run_id          text NOT NULL REFERENCES audit_runs(run_id),
    docket          text NOT NULL,
    claim_id        text NOT NULL,
    speaker         text NOT NULL,
    role            text NOT NULL,
    stance          text,
    claim           text NOT NULL,
    quote           text NOT NULL,
    turn_id         text NOT NULL,
    retrieval_set   jsonb NOT NULL,
    quote_check     jsonb NOT NULL,
    verifier        jsonb,
    status          text NOT NULL CHECK (status IN ('kept', 'refused')),
    refusal_reason  text,
    extractor       jsonb NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_positions (
    id          bigserial PRIMARY KEY,
    created_at  timestamptz NOT NULL DEFAULT now(),
    run_id      text NOT NULL REFERENCES audit_runs(run_id),
    docket      text NOT NULL,
    justice     text NOT NULL,
    position    jsonb NOT NULL,
    dropped     jsonb NOT NULL,
    llm         jsonb
);
CREATE TABLE IF NOT EXISTS audit_asks (
    id              bigserial PRIMARY KEY,
    created_at      timestamptz NOT NULL DEFAULT now(),
    run_id          text NOT NULL REFERENCES audit_runs(run_id),
    docket          text NOT NULL,
    question        text NOT NULL,
    status          text NOT NULL CHECK (status IN ('answered', 'refused')),
    refusal_reason  text,
    record          jsonb NOT NULL
);
CREATE OR REPLACE FUNCTION audit_append_only() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'audit tables are append-only (% on %)', TG_OP, TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;
DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['audit_runs', 'audit_claims', 'audit_positions', 'audit_asks'] LOOP
        IF NOT EXISTS (
            SELECT 1 FROM pg_trigger WHERE tgname = t || '_append_only'
        ) THEN
            EXECUTE format(
                'CREATE TRIGGER %I BEFORE UPDATE OR DELETE ON %I '
                'FOR EACH ROW EXECUTE FUNCTION audit_append_only()',
                t || '_append_only', t);
        END IF;
    END LOOP;
END $$;
"""


def ensure_schema() -> None:
    with connect() as conn:
        conn.execute(SCHEMA)


def _j(x) -> str:
    return json.dumps(x, ensure_ascii=False, sort_keys=True)


def log_run(run_id: str, config: dict) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO audit_runs (run_id, config) VALUES (%s, %s) ON CONFLICT DO NOTHING",
            (run_id, _j(config)),
        )


def log_claim(run_id: str, docket: str, c: dict) -> None:
    with connect() as conn:
        conn.execute(
            """INSERT INTO audit_claims (run_id, docket, claim_id, speaker, role, stance, claim,
               quote, turn_id, retrieval_set, quote_check, verifier, status, refusal_reason,
               extractor) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (
                run_id,
                docket,
                c["claim_id"],
                c["speaker"],
                c["role"],
                c["stance"],
                c["claim"],
                c["quote"],
                c["turn_id"],
                _j(c["retrieval_set"]),
                _j(c["quote_check"]),
                _j(c["verifier"]) if c.get("verifier") else None,
                c["status"],
                c.get("refusal_reason"),
                _j(c["extractor"]),
            ),
        )


def log_position(
    run_id: str, docket: str, justice: str, position: dict, dropped: list, llm: dict | None
) -> None:
    with connect() as conn:
        conn.execute(
            """INSERT INTO audit_positions (run_id, docket, justice, position, dropped, llm)
               VALUES (%s,%s,%s,%s,%s,%s)""",
            (run_id, docket, justice, _j(position), _j(dropped), _j(llm) if llm else None),
        )


def log_ask(run_id: str, record: dict) -> None:
    with connect() as conn:
        conn.execute(
            """INSERT INTO audit_asks (run_id, docket, question, status, refusal_reason, record)
               VALUES (%s,%s,%s,%s,%s,%s)""",
            (
                run_id,
                record["docket"],
                record["question"],
                record["status"],
                record.get("refusal_reason"),
                _j(record),
            ),
        )
