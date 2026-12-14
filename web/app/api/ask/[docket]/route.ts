import { API_URL } from "@/lib/api";

// Proxy to the FastAPI ask endpoint, so the browser never needs the API's address.
export async function POST(request: Request, { params }: { params: Promise<{ docket: string }> }) {
  const { docket } = await params;
  const body = await request.text();
  try {
    const res = await fetch(`${API_URL}/cases/${encodeURIComponent(docket)}/ask`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body,
      cache: "no-store",
    });
    return new Response(await res.text(), {
      status: res.status,
      headers: { "Content-Type": "application/json" },
    });
  } catch {
    return Response.json({ error: `The API at ${API_URL} is not reachable.` }, { status: 503 });
  }
}
