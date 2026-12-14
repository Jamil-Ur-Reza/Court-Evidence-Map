import { api, ApiError, type CaseSummary } from "@/lib/api";
import { CaseList } from "./components/CaseList";

export default async function Home() {
  let cases: CaseSummary[];
  try {
    cases = await api<CaseSummary[]>("/cases");
  } catch (e) {
    return <p className="error">{e instanceof ApiError ? e.message : String(e)}</p>;
  }
  return (
    <>
      <h1>Supreme Court oral arguments, October Term 2024</h1>
      <p className="muted">
        For each argument: the question presented, each advocate&apos;s main arguments, and each
        justice&apos;s concerns and apparent lean. Every claim quotes the transcript turn it rests on;
        the quote is checked against the official transcript by code and judged by a second LLM
        prompt. Claims that fail are refused and never shown.
      </p>
      <CaseList cases={cases} />
    </>
  );
}
