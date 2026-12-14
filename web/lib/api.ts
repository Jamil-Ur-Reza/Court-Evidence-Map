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

export interface AskResult {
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
    throw new ApiError(503, `The API at ${API_URL} is not reachable. Start it with: uv run uvicorn sem.api.app:app --port 8000`);
  }
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new ApiError(res.status, body.detail ?? res.statusText);
  }
  return res.json() as Promise<T>;
}

export function sideName(side: Side | "unclear" | "recused" | null, c: CaseSummary): string {
  if (side === "petitioner") return c.petitioner;
  if (side === "respondent") return c.respondent;
  if (side === "recused") return "recused";
  return "unclear";
}
