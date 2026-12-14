import Link from "next/link";
import { notFound } from "next/navigation";
import { api, ApiError, sideName, type CaseMap, type Claim, type Justice } from "@/lib/api";
import { Ask } from "../../components/Ask";
import { QuotedClaim } from "../../components/QuotedClaim";

export async function generateMetadata({ params }: { params: Promise<{ docket: string }> }) {
  const { docket } = await params;
  try {
    const m = await api<CaseMap>(`/cases/${encodeURIComponent(docket)}`);
    return { title: `${m.case_name} · SCOTUS Evidence Map` };
  } catch {
    return { title: "SCOTUS Evidence Map" };
  }
}

const SHOWN = 4; // advocate claims shown before the rest fold away

function JusticeCard({ j, m }: { j: Justice; m: CaseMap }) {
  const byId = new Map(j.claims.map((c) => [c.claim_id, c]));
  const inConcern = new Set(j.concerns.flatMap((k) => k.claim_ids));
  const rest = j.claims.filter((c) => !inConcern.has(c.claim_id));
  const leanLabel =
    j.lean === "unclear" ? "Lean unclear" : `Leans ${sideName(j.lean, m)} · ${j.confidence}`;
  return (
    <section className="card">
      <div className="card-head">
        <h3>{j.speaker}</h3>
        <div className="badges">
          <span className={`badge ${j.lean}`} title="Inferred from questions at argument">
            {leanLabel}
          </span>
          <span className="badge vote" title="Recorded vote, Supreme Court Database">
            Voted: {sideName(j.scdb_vote, m)}
          </span>
        </div>
      </div>
      <p className={j.rationale_withheld ? "rationale withheld" : "rationale"}>{j.rationale}</p>
      {j.concerns.map((k) => (
        <div className="concern" key={k.summary}>
          <p>{k.summary}</p>
          {k.claim_ids.map((id) => {
            const c = byId.get(id);
            return c ? <QuotedClaim key={id} c={c} /> : null;
          })}
        </div>
      ))}
      {rest.length > 0 && (
        <details>
          <summary>
            {rest.length} more quoted claim{rest.length > 1 ? "s" : ""}
          </summary>
          {rest.map((c: Claim) => (
            <QuotedClaim key={c.claim_id} c={c} />
          ))}
        </details>
      )}
    </section>
  );
}

export default async function CasePage({ params }: { params: Promise<{ docket: string }> }) {
  const { docket } = await params;
  let m: CaseMap;
  try {
    m = await api<CaseMap>(`/cases/${encodeURIComponent(docket)}`);
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) notFound();
    return <p className="error">{e instanceof ApiError ? e.message : String(e)}</p>;
  }
  return (
    <>
      <p className="meta">
        <Link href="/">All cases</Link> · No. {m.docket} · argued {m.argued} ·{" "}
        <a href={m.pdf_url} target="_blank" rel="noreferrer">
          Official transcript (PDF)
        </a>{" "}
        ·{" "}
        <a href={m.oyez_url} target="_blank" rel="noreferrer">
          Oyez
        </a>
      </p>
      <h1>{m.case_name}</h1>
      <p className="meta">
        Petitioner: {m.petitioner} · Respondent: {m.respondent}
      </p>
      <div className="qp">
        <strong>Question presented</strong>
        {m.question}
      </div>
      <p className="howto">
        {m.claims_published} claims published, {m.claims_refused} refused (quote not found in the
        cited turn, or not supported by it). Click a quote to open that page of the official
        transcript. Lean is inferred from questions at argument, a weak signal of the vote; the
        recorded vote is shown beside it for comparison.
      </p>

      <h2>Ask about this argument</h2>
      <Ask docket={m.docket} />

      <h2>Advocates</h2>
      <div className="grid">
        {m.advocates.map((a) => (
          <section className="card" key={a.speaker}>
            <div className="card-head">
              <h3>{a.speaker}</h3>
              <span className={`badge ${a.side ?? "none"}`}>
                {a.side ? `For ${sideName(a.side, m)}` : "Side not stated"}
              </span>
            </div>
            {a.claims.slice(0, SHOWN).map((c) => (
              <QuotedClaim key={c.claim_id} c={c} />
            ))}
            {a.claims.length > SHOWN && (
              <details>
                <summary>{a.claims.length - SHOWN} more quoted claims</summary>
                {a.claims.slice(SHOWN).map((c) => (
                  <QuotedClaim key={c.claim_id} c={c} />
                ))}
              </details>
            )}
          </section>
        ))}
      </div>

      <h2>Justices</h2>
      <div className="grid">
        {m.justices.map((j) => (
          <JusticeCard key={j.speaker} j={j} m={m} />
        ))}
      </div>
    </>
  );
}
