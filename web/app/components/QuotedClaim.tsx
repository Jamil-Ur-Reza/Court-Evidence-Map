import { pageLines, type Claim } from "@/lib/api";

export function Chevron() {
  return (
    <svg className="chev" viewBox="0 0 16 16" aria-hidden>
      <path d="M6 3.5 10.5 8 6 12.5" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function CheckMark({ partial = false }: { partial?: boolean }) {
  return (
    <span
      className={partial ? "check partial" : "check"}
      title={
        partial
          ? "The quote is in the transcript; the second check found it only partly supports the point."
          : "The quote is in the transcript, and the second check found it supports the point."
      }
    >
      <svg viewBox="0 0 16 16" width="13" height="13" aria-hidden>
        {partial ? (
          <path d="M3.5 8h9" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
        ) : (
          <path d="m3.5 8.5 3 3 6-7" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
        )}
      </svg>
      {partial ? "Partly supported" : "Quote verified"}
    </span>
  );
}

export interface QuoteView {
  text: string;
  quote: string;
  speaker?: string;
  side?: string;
  page_line: string;
  pdf_link: string;
  audio_at: string | null;
  addressed_to?: string | null;
  partial: boolean;
}

export function fromClaim(c: Claim): QuoteView {
  return {
    text: c.claim,
    quote: c.quote,
    side: c.stance === "neutral" ? "" : c.stance.replace("favors_", ""),
    page_line: c.page_line,
    pdf_link: c.pdf_link,
    audio_at: c.audio_at,
    addressed_to: c.addressed_to,
    partial: c.verifier === "partial",
  };
}

/** One point with the verbatim quote it rests on and where to find it in the official transcript. */
export function QuotedClaim({ v }: { v: QuoteView }) {
  return (
    <div className={`claim ${v.side ?? ""}`}>
      <p className="text">{v.text}</p>
      <blockquote className="quote">“{v.quote}”</blockquote>
      <div className="cite">
        {v.speaker && <span>{v.speaker}</span>}
        {v.addressed_to && <span>to {v.addressed_to}</span>}
        <a href={v.pdf_link} target="_blank" rel="noreferrer" title="Opens the official transcript PDF at this page">
          Transcript, {pageLines(v.page_line)} ↗
        </a>
        {v.audio_at && <span>{v.audio_at} into the audio</span>}
        <CheckMark partial={v.partial} />
      </div>
    </div>
  );
}
