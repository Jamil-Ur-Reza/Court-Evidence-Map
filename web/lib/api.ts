// Types and server-side fetch for the FastAPI service (src/sem/api/app.py).

export const API_URL = process.env.API_URL ?? "http://localhost:8000";

export type Side = "petitioner" | "respondent";

export interface CaseSummary {
  docket: string;
  case_name: string;
  argued: string;
  question: string;
  petitioner: string;
  respondent: string;
  claims_published: number;
  claims_refused: number;
}

export interface Claim {
  claim_id: string;
  speaker: string;
  role: "justice" | "advocate";
  stance: "favors_petitioner" | "favors_respondent" | "neutral";
  claim: string;
  quote: string;
  turn_id: string;
  addressed_to: string | null;
  page_line: string;
  pdf_link: string;
  audio_at: string | null;
  quote_check: string;
  verifier: "supported" | "partial";
}

export interface Justice {
  speaker: string;
  lean: Side | "unclear";
  confidence: "low" | "medium" | "high";
  rationale: string;
  rationale_withheld: boolean;
  lean_claim_ids: string[];
  concerns: { summary: string; claim_ids: string[] }[];
  claims: Claim[];
  scdb_vote: Side | "recused" | null;
}

export interface Advocate {
  speaker: string;
  side: Side | null;
  claims: Claim[];
}

export interface CaseMap extends CaseSummary {
  pdf_url: string;
  oyez_url: string;
  run_id: string;
  advocates: Advocate[];
  justices: Justice[];
  note: string;
}

export interface ChatResult {
  docket: string;
  question: string;
  status: "answered" | "refused";
  refusal_reason: string | null;
  statements: {
    statement: string;
    quote: string;
    speaker: string;
    turn_id: string;
    page_line: string;
    pdf_link: string;
    audio_at: string | null;
    verifier: string;
  }[];
  statements_dropped: number;
  answer_text: string;
}

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

export async function api<T>(path: string): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, { cache: "no-store" });
  } catch {
    throw new ApiError(503, "The case data service is not reachable right now. Please try again in a minute.");
  }
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new ApiError(res.status, body.detail ?? res.statusText);
  }
  return res.json() as Promise<T>;
}

export interface EvalSummary {
  cases: number;
  model: string;
  claims_extracted: number;
  claims_published: number;
  claims_refused: number;
  refused_by_quote_check: number;
  refused_by_verifier: number;
  quote_valid_before_check: number;
  quote_valid_published: number;
  verifier_supported_share: number;
  verifier_partial: number;
  citation_recall: number;
  gold_claims: number;
  gold_cases: number;
  gold_reviewed: boolean;
  lean_coverage: number;
  lean_agreement: number;
  lean_majority_baseline: number;
  faithfulness: Record<string, number>;
  refusal_precision: number;
  refusal_recall: number;
  answered_rate: number;
  trick_questions: number;
  answerable_questions: number;
  hand_check: string | null;
  usd_per_case_paid_estimate: number;
  chat: ChatEval | null;
}

/** Case chat on the test conversations (reports/eval.md, "Case chat"). */
export interface ChatEval {
  prompt: string;
  turns: number;
  answered_rate: number;
  trick_refused: number;
  followup_trick_refused: number;
  statements_kept: number;
  both_sides: number | null;
}

/** Chat calls an LLM and needs the database; a host can turn it off with CHAT_ENABLED=false. */
export const CHAT_ENABLED = (process.env.CHAT_ENABLED ?? "true").toLowerCase() !== "false";

export function sideName(side: Side | "unclear" | "recused" | null, c: CaseSummary): string {
  if (side === "petitioner") return shortParty(c.petitioner);
  if (side === "respondent") return shortParty(c.respondent);
  if (side === "recused") return "Recused";
  return "Unclear";
}

/** "Ken Paxton, Attorney General of Texas" -> "Ken Paxton". */
export function shortParty(name: string): string {
  const head = name.split(",")[0].trim();
  return head.length > 4 ? head : name;
}

/** "10/09/24" -> "October 9, 2024". */
export function longDate(mmddyy: string): string {
  const [m, d, y] = mmddyy.split("/").map(Number);
  if (!m || !d || Number.isNaN(y)) return mmddyy;
  return new Date(2000 + y, m - 1, d).toLocaleDateString("en-US", {
    month: "long",
    day: "numeric",
    year: "numeric",
  });
}

/** "10/09/24" -> 20241009, for sorting. */
export function dateKey(mmddyy: string): number {
  const [m, d, y] = mmddyy.split("/").map(Number);
  return (2000 + y) * 10000 + m * 100 + d;
}

/** "Samuel A. Alito, Jr." -> "Alito". */
export function lastName(full: string): string {
  const parts = full.split(",")[0].trim().split(/\s+/);
  return parts[parts.length - 1];
}

const SENIORITY = ["Roberts", "Thomas", "Alito", "Sotomayor", "Kagan", "Gorsuch", "Kavanaugh", "Barrett", "Jackson"];

/** Justices in the Court's seniority order (Chief Justice first). */
export function bySeniority<T extends { speaker: string }>(js: T[]): T[] {
  const rank = (j: T) => {
    const i = SENIORITY.indexOf(lastName(j.speaker));
    return i < 0 ? 99 : i;
  };
  return [...js].sort((a, b) => rank(a) - rank(b));
}

/** "John G. Roberts, Jr." -> "Chief Justice Roberts"; others "Justice Kagan". */
export function justiceTitle(full: string): string {
  const last = lastName(full);
  return last === "Roberts" ? "Chief Justice Roberts" : `Justice ${last}`;
}

/** "12:2-12:5" -> "page 12, lines 2–5"; "90:18-91:12" -> "pages 90:18–91:12". */
export function pageLines(pl: string): string {
  const m = pl.match(/^(\d+):(\d+)-(\d+):(\d+)$/);
  if (!m) return `page ${pl}`;
  const [, p1, l1, p2, l2] = m;
  if (p1 === p2) return l1 === l2 ? `page ${p1}, line ${l1}` : `page ${p1}, lines ${l1}–${l2}`;
  return `pages ${p1}:${l1}–${p2}:${l2}`;
}

export function slug(s: string): string {
  return s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
}

export function pct(x: number | null | undefined, digits = 0): string {
  return x == null ? "n/a" : `${(x * 100).toFixed(digits)}%`;
}
