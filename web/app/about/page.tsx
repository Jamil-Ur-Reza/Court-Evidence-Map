import Link from "next/link";
import { api, pct, type EvalSummary } from "@/lib/api";

export const metadata = { title: "How it works · SCOTUS Evidence Map" };

function Stat({ value, name, desc }: { value: string; name: string; desc: string }) {
  return (
    <div className="stat">
      <div className="value">{value}</div>
      <div className="name">{name}</div>
      <div className="desc">{desc}</div>
    </div>
  );
}

export default async function About() {
  let e: EvalSummary | null = null;
  try {
    e = await api<EvalSummary>("/eval");
  } catch {
    e = null;
  }
  return (
    <div className="wrap">
      <article className="prose">
        <h1>How it works</h1>
        <p className="lede">
          AI summaries are easy to write and hard to trust. This project takes a different approach:
          the AI may only say something about an argument if it can point to the exact words in the
          official transcript, and those words are then checked before anything is shown.
        </p>

        <h2>What you are looking at</h2>
        <p>
          The Supreme Court hears about an hour of oral argument in each case. Lawyers for each side
          make their case, and the justices question them. For each argument in the October 2024
          term, this site shows:
        </p>
        <ul>
          <li>
            <strong>The question presented</strong>: the legal question the Court agreed to decide.
          </li>
          <li>
            <strong>Each lawyer&apos;s main arguments</strong>, each with a supporting quote.
          </li>
          <li>
            <strong>Each justice&apos;s main concerns</strong>, and which side their questions seemed
            to favor, if any.
          </li>
          <li>
            <strong>The final vote</strong> from the Supreme Court Database, for comparison only.
          </li>
        </ul>

        <h2>How each point is checked</h2>
        <ol>
          <li>
            <strong>The transcript is split by speaker.</strong> Every turn keeps who said it, when in
            the audio it was said, and its page and line in the official PDF.
          </li>
          <li>
            <strong>An AI model drafts the points.</strong> For each speaker it reads only the turns
            most relevant to them and must give, for every point, a word-for-word quote and the turn
            it came from.
          </li>
          <li>
            <strong>Code checks the quote.</strong> The quote has to appear in that exact turn (small
            differences like punctuation are allowed). If it does not, the point is dropped.
          </li>
          <li>
            <strong>A second AI check reviews it.</strong> Seeing only the point and its quote, it
            decides whether the quote supports the point. Unsupported points are dropped, never
            rewritten. Points that are only partly supported are kept and marked.
          </li>
          <li>
            <strong>The justice summaries are built only from points that passed.</strong> Every
            decision, kept or dropped, is written to an audit log so any result can be traced and
            replayed.
          </li>
        </ol>
        <p>
          The chat on each case page works the same way. You can ask broad questions (“What was
          this case about?”) and follow-ups (“And what did the other side say?”), but every sentence
          of an answer must carry a quote that passes both checks, or it is not shown. If the
          transcript cannot answer the question, such as how the Court ruled, you are told so
          instead of getting a guess.
        </p>

        <h2>How accurate is it?</h2>
        {e ? (
          <>
            <p>
              Measured on all {e.cases} arguments. These are the same figures as the project&apos;s
              evaluation report, including the ones that fall short.
            </p>
            <div className="stats">
              <Stat
                value={pct(e.quote_valid_published)}
                name="Quotes found in the transcript"
                desc={`Before the check, ${pct(e.quote_valid_before_check, 1)} of drafted quotes matched. The rest (${e.refused_by_quote_check}) were dropped.`}
              />
              <Stat
                value={pct(e.verifier_supported_share)}
                name="Fully supported"
                desc={`Of the ${e.claims_published.toLocaleString()} points shown, the second check judged this share fully supported by its quote; ${e.verifier_partial} are marked partly supported.`}
              />
              <Stat
                value={pct(e.citation_recall)}
                name="Coverage of key points"
                desc={`Share of ${e.gold_claims} hand-picked key points (in ${e.gold_cases} cases) that the map also found, citing the same turn.`}
              />
              {e.chat ? (
                <>
                  <Stat
                    value={pct(e.chat.trick_refused)}
                    name="Unanswerable questions declined"
                    desc={`In ${e.chat.turns} test chat turns, the share of questions the transcript cannot answer (how the Court ruled, legal advice, topics never raised) that the chat declined.`}
                  />
                  <Stat
                    value={pct(e.chat.answered_rate)}
                    name="Chat questions answered"
                    desc={`Of the chat questions the transcript does answer, including follow-ups. ${pct(e.chat.statements_kept)} of drafted sentences passed both checks.`}
                  />
                </>
              ) : (
                <>
                  <Stat
                    value={pct(e.refusal_recall)}
                    name="Unanswerable questions declined"
                    desc={`Of ${e.trick_questions} questions the transcript cannot answer (e.g. how the Court ruled), the share declined.`}
                  />
                  <Stat
                    value={pct(e.answered_rate)}
                    name="Answerable questions answered"
                    desc={`Of ${e.answerable_questions} single questions the transcript does answer. Answers are cautious: some are declined when they should be answered.`}
                  />
                </>
              )}
              <Stat
                value={pct(e.lean_agreement)}
                name="Leans that matched the vote"
                desc={`Where a lean was given (${pct(e.lean_coverage)} of justices). Simply guessing “petitioner” every time would match ${pct(e.lean_majority_baseline)}.`}
              />
            </div>
            <p className="small muted">
              {e.hand_check === "done"
                ? "A sample of 100 points was also checked by hand."
                : "A hand check of a 100-point sample is still in progress; until then, the support figure is the AI check's own judgment."}{" "}
              {e.gold_reviewed ? "" : "The hand-picked key points were drafted with AI help and are awaiting human review."}
            </p>
          </>
        ) : (
          <p className="muted">The evaluation figures could not be loaded right now.</p>
        )}

        <h2>Limits worth knowing</h2>
        <ul>
          <li>
            <strong>A lean is not a prediction.</strong> Justices often question hardest the side
            they agree with, or play devil&apos;s advocate. The lean only describes the questions;
            {e && e.lean_agreement <= e.lean_majority_baseline
              ? " as the figures above show, it does no better than always guessing the petitioner."
              : " treat it as a hint, not a forecast."}
          </li>
          <li>
            <strong>Verified quotes can still be selective.</strong> Each point is backed by real
            words, but the choice of which points to include is made by an AI model and may miss
            things.
          </li>
          <li>
            <strong>The AI model may know these cases.</strong> These are decided cases, and the
            model may have read about them in training.
          </li>
          <li>
            <strong>Not legal advice.</strong> This covers oral arguments only, not the written
            opinions or briefs, and should not be relied on for any legal decision.
          </li>
        </ul>

        <h2>Sources</h2>
        <ul>
          <li>
            Argument transcripts: Supreme Court of the United States,{" "}
            <a href="https://www.supremecourt.gov/oral_arguments/argument_transcript/2024" target="_blank" rel="noreferrer">
              supremecourt.gov
            </a>
            .
          </li>
          <li>
            Speaker turns and audio timing:{" "}
            <a href="https://www.oyez.org" target="_blank" rel="noreferrer">
              Oyez
            </a>
            .
          </li>
          <li>
            Votes: Harold J. Spaeth et al., Supreme Court Database, 2026 Release 01,{" "}
            <a href="https://scdb.la.psu.edu" target="_blank" rel="noreferrer">
              scdb.la.psu.edu
            </a>
            .
          </li>
          {e && <li>AI model: {e.model.replace(/:free$/, "")} (Google Gemma 4), used for drafting, checking and the chat.</li>}
        </ul>
        <p>
          <Link href="/#cases">← Back to the cases</Link>
        </p>
      </article>
    </div>
  );
}
