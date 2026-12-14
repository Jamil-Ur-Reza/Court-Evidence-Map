import type { Claim } from "@/lib/api";

// One claim with the verbatim quote it rests on. The quote links to that page of the official
// transcript PDF; the cite gives page:line and the time in the argument audio.
export function QuotedClaim({ c, showSpeaker = false }: { c: Claim; showSpeaker?: boolean }) {
  const side = c.stance === "neutral" ? "" : c.stance.replace("favors_", "");
  return (
    <div className={`claim ${side}`}>
      <p className="text">{c.claim}</p>
      <blockquote>
        <a href={c.pdf_link} target="_blank" rel="noreferrer" title="Open this page of the official transcript">
          “{c.quote}”
        </a>
        <span className="cite">
          {showSpeaker ? `${c.speaker}, ` : ""}p. {c.page_line}
          {c.audio_at ? ` · audio: turn at ${c.audio_at}` : ""}
          {c.addressed_to ? ` · to ${c.addressed_to}` : ""}
          {c.verifier === "partial" ? " · verifier: partly supported" : ""}
        </span>
      </blockquote>
    </div>
  );
}
