import Link from "next/link";
import { notFound } from "next/navigation";
import {
  api,
  ApiError,
  CHAT_ENABLED,
  bySeniority,
  justiceTitle,
  lastName,
  longDate,
  shortParty,
  sideName,
  slug,
  type Advocate,
  type CaseMap,
  type Justice,
} from "@/lib/api";
import { Chat } from "../../components/Chat";
import { Chevron, fromClaim, QuotedClaim } from "../../components/QuotedClaim";

export async function generateMetadata({ params }: { params: Promise<{ docket: string }> }) {
  const { docket } = await params;
  try {
    const m = await api<CaseMap>(`/cases/${encodeURIComponent(docket)}`);
    return { title: `${m.case_name} · SCOTUS Evidence Map`, description: m.question };
  } catch {
    return { title: "Case not found · SCOTUS Evidence Map" };
  }
}

const SHOWN = 3; // advocate points shown before the rest fold away

function plural(n: number, one: string, many = `${one}s`) {
  return `${n} ${n === 1 ? one : many}`;
}

function SideChip({ side, m, prefix }: { side: Justice["lean"] | Justice["scdb_vote"]; m: CaseMap; prefix: string }) {
  const known = side === "petitioner" || side === "respondent";
  return (
    <span className={`chip ${known ? side : ""}`}>
      {known && <span className={`dot ${side}`} aria-hidden />}
      {prefix}
      {known ? sideName(side, m) : side === "recused" ? "recused" : side === "unclear" ? "no clear lean" : "not recorded"}
    </span>
  );
}

function Outcome({ m }: { m: CaseMap }) {
  const pet = m.justices.filter((j) => j.scdb_vote === "petitioner").length;
  const res = m.justices.filter((j) => j.scdb_vote === "respondent").length;
  if (pet === res) return null;
  const winner = pet > res ? "petitioner" : "respondent";
  return (
    <div className="outcome">
      <span className="result">
        <span className={`dot ${winner}`} aria-hidden /> The Court ruled for {sideName(winner, m)},{" "}
        {Math.max(pet, res)}–{Math.min(pet, res)}
      </span>
      <span className="small muted">Final vote from the Supreme Court Database.</span>
    </div>
  );
}

function Bench({ m, justices }: { m: CaseMap; justices: Justice[] }) {
  const leaned = justices.filter((j) => j.lean !== "unclear");
  const matched = leaned.filter((j) => j.lean === j.scdb_vote);
  return (
    <div className="panel">
      <Outcome m={m} />
      <table className="bench">
        <thead>
          <tr>
            <th scope="col">Justice</th>
            <th scope="col">Questions leaned toward</th>
            <th scope="col">Final vote</th>
            <th scope="col">
              <span className="sr-only">Match</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {justices.map((j) => {
            const comparable = j.lean !== "unclear" && (j.scdb_vote === "petitioner" || j.scdb_vote === "respondent");
            return (
              <tr key={j.speaker}>
                <td>
                  <a href={`#${slug(j.speaker)}`}>{justiceTitle(j.speaker)}</a>
                </td>
                <td data-label="Questions leaned toward">
                  <SideChip side={j.lean} m={m} prefix="" />{" "}
                  {j.lean !== "unclear" && <span className="conf">{j.confidence} confidence</span>}
                </td>
                <td data-label="Final vote">
                  <SideChip side={j.scdb_vote} m={m} prefix="" />
                </td>
                <td>
                  {comparable && (
                    <span className={j.lean === j.scdb_vote ? "match yes" : "match"}>
                      {j.lean === j.scdb_vote ? "matched" : "differed"}
                    </span>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="bench-note">
        {leaned.length === 0
          ? "No justice's questions pointed clearly to one side in this argument."
          : `The questions pointed to a side for ${plural(leaned.length, "justice")}; ${matched.length} of those matched the final vote.`}{" "}
        Questions at argument are a weak signal: justices often press hardest on the side they end
        up agreeing with. The final vote was not used to build this map; it is shown only for
        comparison.
      </p>
    </div>
  );
}

function JusticeCard({ j, m }: { j: Justice; m: CaseMap }) {
  const byId = new Map(j.claims.map((c) => [c.claim_id, c]));
  const inConcern = new Set(j.concerns.flatMap((k) => k.claim_ids));
  const rest = j.claims.filter((c) => !inConcern.has(c.claim_id));
  return (
    <article className="person" id={slug(j.speaker)}>
      <div className="person-head">
        <div>
          <h3>{justiceTitle(j.speaker)}</h3>
          <p className="sub">{j.speaker}</p>
        </div>
        <div className="chips">
          <SideChip side={j.lean} m={m} prefix={j.lean === "unclear" ? "" : "Leaned toward "} />
          <SideChip side={j.scdb_vote} m={m} prefix={j.scdb_vote === "recused" ? "" : "Voted for "} />
        </div>
      </div>
      <div className="person-body">
        {j.rationale && (
          <p className={j.rationale_withheld ? "rationale withheld" : "rationale"}>{j.rationale}</p>
        )}
        {j.concerns.length > 0 && (
          <>
            <p className="label">Main concerns</p>
            <ul className="concerns">
              {j.concerns.map((k, i) => {
                const cs = k.claim_ids.map((id) => byId.get(id)).filter((c) => c !== undefined);
                return (
                  <li key={k.summary}>
                    <details className="concern" open={i === 0}>
                      <summary>
                        <Chevron />
                        <span className="text">{k.summary}</span>
                        <span className="count">{plural(cs.length, "quote")}</span>
                      </summary>
                      <div className="quotes">
                        {cs.map((c) => (
                          <QuotedClaim key={c.claim_id} v={fromClaim(c)} />
                        ))}
                      </div>
                    </details>
                  </li>
                );
              })}
            </ul>
          </>
        )}
        {rest.length > 0 && (
          <details className="more">
            <summary>
              <Chevron />
              {j.concerns.length > 0 ? `${plural(rest.length, "other quoted point")}` : `Show ${plural(rest.length, "quoted point")}`}
            </summary>
            <div className="quotes">
              {rest.map((c) => (
                <QuotedClaim key={c.claim_id} v={fromClaim(c)} />
              ))}
            </div>
          </details>
        )}
        {j.claims.length === 0 && <p className="muted small">No checked points for this justice.</p>}
      </div>
    </article>
  );
}

function AdvocateCard({ a, m }: { a: Advocate; m: CaseMap }) {
  return (
    <article className="person" id={slug(a.speaker)}>
      <div className="person-head">
        <div>
          <h3>{a.speaker}</h3>
          <p className="sub">
            {a.side ? `Lawyer arguing for the ${a.side} (${sideName(a.side, m)})` : "Lawyer at the argument (side not determined)"}
          </p>
        </div>
        <div className="chips">
          <span className={`chip ${a.side ?? ""}`}>
            {a.side && <span className={`dot ${a.side}`} aria-hidden />}
            {a.side ? `For ${sideName(a.side, m)}` : "Side not determined"}
          </span>
        </div>
      </div>
      <div className="person-body">
        <p className="label">Main arguments</p>
        <div className="quotes">
          {a.claims.slice(0, SHOWN).map((c) => (
            <QuotedClaim key={c.claim_id} v={fromClaim(c)} />
          ))}
        </div>
        {a.claims.length > SHOWN && (
          <details className="more">
            <summary>
              <Chevron />
              {plural(a.claims.length - SHOWN, "more argument")}
            </summary>
            <div className="quotes">
              {a.claims.slice(SHOWN).map((c) => (
                <QuotedClaim key={c.claim_id} v={fromClaim(c)} />
              ))}
            </div>
          </details>
        )}
      </div>
    </article>
  );
}

function examples(m: CaseMap, justices: Justice[]): string[] {
  const out = ["What was this case about?", "What were the main arguments on each side?"];
  out.push(`Which justices seemed skeptical of ${shortParty(m.respondent)}'s position?`);
  const talker = [...justices].sort((a, b) => b.claims.length - a.claims.length)[0];
  if (talker) out.push(`What concerns did ${justiceTitle(talker.speaker)} raise?`);
  const pet = m.advocates.find((a) => a.side === "petitioner");
  if (pet) out.push(`What was ${lastName(pet.speaker)}'s main argument?`);
  return out;
}

export default async function CasePage({ params }: { params: Promise<{ docket: string }> }) {
  const { docket } = await params;
  let m: CaseMap;
  try {
    m = await api<CaseMap>(`/cases/${encodeURIComponent(docket)}`);
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) notFound();
    return (
      <div className="wrap" style={{ paddingTop: 40 }}>
        <div className="notice error">{e instanceof ApiError ? e.message : String(e)}</div>
      </div>
    );
  }
  const justices = bySeniority(m.justices);
  const sections = [
    ["overview", "The case"],
    ["bench", "The bench at a glance"],
    ...(CHAT_ENABLED ? [["chat", "Ask about this case"]] : []),
    ["justices", "Justices"],
    ["advocates", "Lawyers"],
  ];

  return (
    <div className="wrap">
      <nav className="crumbs" aria-label="Breadcrumb">
        <Link href="/#cases">← All cases</Link>
      </nav>
      <header className="case-head">
        <h1>{m.case_name}</h1>
        <div className="meta">
          <span>Argued {longDate(m.argued)}</span>
          <span>Docket No. {m.docket}</span>
          <span>
            {m.claims_published} quoted points · {m.claims_refused} dropped by the checks
          </span>
        </div>
      </header>

      <div className="case-layout">
        <aside className="toc" aria-label="On this page">
          <strong>On this page</strong>
          <ol>
            {sections.map(([id, label]) => (
              <li key={id}>
                <a href={`#${id}`}>{label}</a>
              </li>
            ))}
          </ol>
          <div className="sources">
            <strong>Sources</strong>
            <a href={m.pdf_url} target="_blank" rel="noreferrer">
              Official transcript (PDF) ↗
            </a>
            <a href={m.oyez_url} target="_blank" rel="noreferrer">
              Audio on Oyez ↗
            </a>
          </div>
        </aside>

        <div>
          <section className="block" id="overview">
            <h2>The case</h2>
            <p className="intro">The legal question the Court agreed to decide:</p>
            <div className="panel">
              <p className="qp">{m.question}</p>
            </div>
            <div className="parties">
              <div className="party petitioner">
                <div className="role">Petitioner</div>
                <div className="name">{m.petitioner}</div>
                <div className="what">
                  Asked the Supreme Court to review the lower court&apos;s decision. Shown as “
                  {shortParty(m.petitioner)}”.
                </div>
              </div>
              <div className="party respondent">
                <div className="role">Respondent</div>
                <div className="name">{m.respondent}</div>
                <div className="what">
                  The other side, usually defending the lower court&apos;s decision. Shown as “
                  {shortParty(m.respondent)}”.
                </div>
              </div>
            </div>
          </section>

          <section className="block" id="bench">
            <h2>The bench at a glance</h2>
            <p className="intro">
              Which side each justice&apos;s questions seemed to favor, next to how they finally
              voted. Click a name for that justice&apos;s concerns and quotes.
            </p>
            <Bench m={m} justices={justices} />
          </section>

          {CHAT_ENABLED && (
            <section className="block" id="chat">
              <h2>Ask about this case</h2>
              <p className="intro">
                Chat with the argument: ask what it was about, who seemed skeptical of whom, or
                what a lawyer said in reply, and follow up. You get an answer only where the
                transcript backs it with a quote.
              </p>
              <Chat docket={m.docket} examples={examples(m, justices)} />
            </section>
          )}

          <section className="block" id="justices">
            <h2>Justices</h2>
            <p className="intro">
              What each justice was concerned about, in their own words. Open a concern to see the
              quotes behind it; each links to its page in the official transcript.
            </p>
            <div className="people">
              {justices.map((j) => (
                <JusticeCard key={j.speaker} j={j} m={m} />
              ))}
            </div>
          </section>

          <section className="block" id="advocates">
            <h2>Lawyers</h2>
            <p className="intro">
              The lawyers who argued, and their main points. Other parties such as the United
              States sometimes argue too; their side is shown only when the transcript makes it
              clear.
            </p>
            <div className="people">
              {m.advocates.map((a) => (
                <AdvocateCard key={a.speaker} a={a} m={m} />
              ))}
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
