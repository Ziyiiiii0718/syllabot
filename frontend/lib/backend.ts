// Server-only helper: the browser never talks to the FastAPI backend directly and never sees
// the API token. Route handlers under app/api/ call the backend with the token added here.
import "server-only";

export const BACKEND_URL = (process.env.SYLLABOT_API_URL ?? "http://localhost:8000").replace(/\/+$/, "");
const TOKEN = process.env.SYLLABOT_API_TOKEN ?? "";

export async function backendFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  if (TOKEN) headers.set("Authorization", `Bearer ${TOKEN}`);
  try {
    return await fetch(`${BACKEND_URL}${path}`, { ...init, headers, cache: "no-store" });
  } catch (err) {
    // Free hosts put the backend to sleep; the first request after a while can fail or be slow.
    return Response.json(
      { detail: `Backend not reachable (${String(err)}). If it was asleep, try again in a minute.` },
      { status: 502 },
    );
  }
}

/** Pass the backend's status and JSON body through to the browser. */
export async function relay(res: Response): Promise<Response> {
  const text = await res.text();
  return new Response(text || "{}", {
    status: res.status,
    headers: { "Content-Type": res.headers.get("Content-Type") ?? "application/json" },
  });
}
