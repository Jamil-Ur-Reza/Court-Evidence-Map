import { API_URL, CHAT_ENABLED } from "@/lib/api";
import { limited, visitor } from "@/lib/ratelimit";

// Proxy to the FastAPI chat endpoint, so the browser never needs the API's address.
export async function POST(request: Request, { params }: { params: Promise<{ docket: string }> }) {
  if (!CHAT_ENABLED) {
    return Response.json({ error: "Chat is turned off on this site." }, { status: 403 });
  }
  if (limited(visitor(request))) {
    return Response.json(
      { error: "You have asked several questions in a short time. Please wait a few minutes and try again." },
      { status: 429 },
    );
  }
  const { docket } = await params;
  const body = await request.text();
  try {
    const res = await fetch(`${API_URL}/cases/${encodeURIComponent(docket)}/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body,
      cache: "no-store",
    });
    if (res.ok) {
      return new Response(await res.text(), { status: 200, headers: { "Content-Type": "application/json" } });
    }
    const error =
      res.status === 422
        ? "Please enter a question between 3 and 500 characters."
        : res.status === 404
          ? "This case was not found."
          : "The AI service is busy or unavailable right now. Please try again in a minute.";
    return Response.json({ error }, { status: res.status });
  } catch {
    return Response.json({ error: "The chat service is not reachable right now. Please try again later." }, { status: 503 });
  }
}
