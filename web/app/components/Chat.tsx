"use client";

import { useEffect, useRef, useState } from "react";
import type { ChatResult } from "@/lib/api";
import { QuotedClaim } from "./QuotedClaim";

const STAGES = [
  "Reading the argument map and the transcript…",
  "Drafting an answer with quotes…",
  "Checking each quote word for word…",
  "Checking that each quote supports its sentence…",
];

const HISTORY = 3; // earlier exchanges sent with a question, so follow-ups make sense

interface Exchange {
  question: string;
  result?: ChatResult;
  error?: string;
}

function cleanReason(r: string | null): string {
  return (r ?? "").replace(/^[a-z ]{2,20}:\s*/i, "").trim();
}

function Reply({ r }: { r: ChatResult }) {
  if (r.status === "refused" || r.statements.length === 0) {
    const why = cleanReason(r.refusal_reason);
    return (
      <div className="notice">
        <strong>The transcript does not answer this.</strong> Rather than guess, the chat only
        answers with sentences it can back with a quote from the argument. Try asking about a
        specific justice, lawyer or issue.
        {why && (
          <details>
            <summary>Why no answer?</summary>
            <p>{why}</p>
          </details>
        )}
      </div>
    );
  }
  return (
    <div className="reply">
      <div className="quotes">
        {r.statements.map((s) => (
          <QuotedClaim
            key={s.turn_id + s.quote}
            v={{
              text: s.statement,
              quote: s.quote,
              speaker: s.speaker,
              page_line: s.page_line,
              pdf_link: s.pdf_link,
              audio_at: s.audio_at,
              partial: s.verifier === "partial",
            }}
          />
        ))}
      </div>
      {r.statements_dropped > 0 && (
        <p className="small muted dropped">
          {r.statements_dropped} more sentence{r.statements_dropped > 1 ? "s" : ""} failed the quote
          checks and {r.statements_dropped > 1 ? "were" : "was"} left out.
        </p>
      )}
    </div>
  );
}

export function Chat({ docket, examples }: { docket: string; examples: string[] }) {
  const [thread, setThread] = useState<Exchange[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [stage, setStage] = useState(0);
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);
  const end = useRef<HTMLDivElement | null>(null);

  useEffect(
    () => () => {
      if (timer.current) clearInterval(timer.current);
    },
    [],
  );
  useEffect(() => {
    if (thread.length) end.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [thread, busy]);

  async function send(q: string) {
    const question = q.trim();
    if (question.length < 3 || busy) return;
    const history = thread
      .filter((x) => x.result)
      .slice(-HISTORY)
      .map((x) => ({ question: x.question, answer: x.result!.answer_text ?? "" }));
    setThread((t) => [...t, { question }]);
    setInput("");
    setBusy(true);
    setStage(0);
    timer.current = setInterval(() => setStage((s) => Math.min(s + 1, STAGES.length - 1)), 8000);
    let next: Exchange;
    try {
      const res = await fetch(`/api/chat/${encodeURIComponent(docket)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question, history }),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.error ?? "Something went wrong. Please try again.");
      next = { question, result: body as ChatResult };
    } catch (err) {
      next = { question, error: err instanceof Error ? err.message : String(err) };
    } finally {
      if (timer.current) clearInterval(timer.current);
      setBusy(false);
    }
    setThread((t) => [...t.slice(0, -1), next]);
  }

  return (
    <div className="panel chat">
      {thread.length === 0 ? (
        <div className="chat-empty">
          <p>
            Ask anything about this argument, from the big picture to a single exchange, and ask
            follow-up questions. Every sentence in an answer quotes the transcript and is checked
            before you see it.
          </p>
          <div className="examples">
            {examples.map((x) => (
              <button key={x} type="button" className="example" onClick={() => send(x)}>
                {x}
              </button>
            ))}
          </div>
        </div>
      ) : (
        <ol className="thread">
          {thread.map((x, i) => (
            <li key={i}>
              <p className="you">
                <span className="sr-only">You asked: </span>
                {x.question}
              </p>
              {x.result && <Reply r={x.result} />}
              {x.error && (
                <div className="notice error">
                  {x.error}{" "}
                  <button type="button" className="linklike" onClick={() => send(x.question)} disabled={busy}>
                    Try again
                  </button>
                </div>
              )}
              {!x.result && !x.error && busy && i === thread.length - 1 && (
                <div className="progress" aria-live="polite">
                  <span className="spinner" aria-hidden />
                  {STAGES[stage]}
                </div>
              )}
            </li>
          ))}
        </ol>
      )}
      <div ref={end} />
      <form
        className="ask-form"
        onSubmit={(e) => {
          e.preventDefault();
          send(input);
        }}
      >
        <input
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder={thread.length ? "Ask a follow-up question" : "Ask about this argument"}
          aria-label="Your question about this argument"
          maxLength={500}
          disabled={busy}
        />
        <button className="btn" disabled={busy || input.trim().length < 3}>
          {busy ? "Working…" : "Send"}
        </button>
        {thread.length > 0 && (
          <button type="button" className="btn ghost" onClick={() => setThread([])} disabled={busy}>
            New conversation
          </button>
        )}
      </form>
      <p className="ask-help">
        Answers come only from this argument&apos;s transcript and take about 20–40 seconds. The chat
        will not say how the Court ruled, predict anything, or give legal advice.
      </p>
    </div>
  );
}
