import Link from "next/link";
import { api, ApiError, dateKey, longDate, type CaseSummary } from "@/lib/api";
import { CaseBrowser } from "./components/CaseBrowser";

export default async function Home() {
  let cases: CaseSummary[] | null = null;
  let error: string | null = null;
  try {
    cases = await api<CaseSummary[]>("/cases");
  } catch (e) {
    error = e instanceof ApiError ? e.message : String(e);
  }
  const sorted = [...(cases ?? [])].sort((a, b) => dateKey(a.argued) - dateKey(b.argued));
  const monthYear = (d: string) => longDate(d).replace(/ \d+,/, "");
  const range = sorted.length
    ? `${monthYear(sorted[0].argued)} and ${monthYear(sorted[sorted.length - 1].argued)}`
    : null;
  return (
    <div className="wrap">
      <section className="hero">
        <p className="eyebrow">Supreme Court oral arguments · October Term 2024</p>
        <h1>What did the justices actually say?</h1>
        <p className="lede">
          Before the Supreme Court decides a case, the lawyers for each side argue in front of the
          nine justices, who interrupt with questions. This site maps those arguments: what each
          lawyer argued, what worried each justice, and which way their questions seemed to lean.
          Every point comes with the exact words from the official transcript, so you can check it
          yourself.
        </p>
        <div className="actions">
          <a className="btn" href="#cases">
            Browse the {cases?.length ?? 50} cases
          </a>
          <Link className="btn ghost" href="/about">
            How it works
          </Link>
        </div>
      </section>

      <ol className="steps" aria-label="How every claim is checked">
        <li>
          <span className="num">1</span>
          <h3>Quoted, not paraphrased</h3>
          <p>
            An AI model reads the transcript and writes down each point along with the exact words
            that back it up.
          </p>
        </li>
        <li>
          <span className="num">2</span>
          <h3>Checked word for word</h3>
          <p>
            Code confirms the quote really appears in the transcript, said by that person. If it
            does not, the point is dropped.
          </p>
        </li>
        <li>
          <span className="num">3</span>
          <h3>Reviewed a second time</h3>
          <p>
            A separate AI check asks whether the quote actually supports the point. Points that fail
            are never shown.
          </p>
        </li>
      </ol>

      <section id="cases">
        <div className="section-head">
          <h2>Cases</h2>
          <p>
            {range ? `Argued between ${range}. ` : ""}Pick a case to see its argument map.
          </p>
        </div>
        {error ? <div className="notice error">{error}</div> : <CaseBrowser cases={cases ?? []} />}
      </section>
    </div>
  );
}
