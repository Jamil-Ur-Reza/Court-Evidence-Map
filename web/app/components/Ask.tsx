"use client";

import { useState } from "react";
import type { AskResult } from "@/lib/api";

const EXAMPLE = "What did the Chief Justice ask?";

export function Ask({ docket }: { docket: string }) {
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<AskResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (question.trim().length < 3) return;
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const res = await fetch(`/api/ask/${encodeURIComponent(docket)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question }),
      });
      const body = await res.json();
      if (!res.ok) throw new Error(body.detail ?? body.error ?? res.statusText);
      setResult(body as AskResult);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="ask">
      <form onSubmit={submit}>
        <input
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder={`e.g. ${EXAMPLE}`}
          aria-label="Question about this argument"
          maxLength={500}
        />
        <button disabled={busy}>{busy ? "Checking…" : "Ask"}</button>
      </form>
      <p className="muted">
        Answers come only from this transcript, each with a quote checked by code and a verifier.
        Questions the transcript cannot answer are refused. Can take up to a minute.
      </p>
      {error && <p className="error">{error}</p>}
      {result?.status === "refused" && (
        <div className="refused">
          <strong>Refused.</strong> {result.refusal_reason}
        </div>
      )}
      {result?.status === "answered" &&
        result.statements.map((s) => (
          <div className="claim" key={s.turn_id + s.quote}>
            <p className="text">{s.statement}</p>
            <blockquote>
              <a href={s.pdf_link} target="_blank" rel="noreferrer">
                “{s.quote}”
              </a>
              <span className="cite">
                {s.speaker}, p. {s.page_line}
                {s.audio_at ? ` · audio: turn at ${s.audio_at}` : ""}
              </span>
            </blockquote>
          </div>
        ))}
      {result && result.statements_dropped > 0 && (
        <p className="muted">
          {result.statements_dropped} statement{result.statements_dropped > 1 ? "s" : ""} failed the
          checks and {result.statements_dropped > 1 ? "were" : "was"} not shown.
        </p>
      )}
    </div>
  );
}
