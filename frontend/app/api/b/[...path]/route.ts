// Proxy for the quest and rooms pages: the browser calls /api/b/quest/... or /api/b/rooms/...,
// this adds the API token on the server and forwards to the backend. Only those two prefixes
// are passed through, so the site password and the token cover the quest pages too.
import { backendFetch, relay } from "@/lib/backend";

export const dynamic = "force-dynamic";
export const maxDuration = 60;

const ALLOWED = new Set(["quest", "rooms"]);

async function forward(req: Request, ctx: { params: Promise<{ path: string[] }> }): Promise<Response> {
  const { path } = await ctx.params;
  if (!path?.length || !ALLOWED.has(path[0])) {
    return Response.json({ detail: "not found" }, { status: 404 });
  }
  const target = "/" + path.map(encodeURIComponent).join("/") + new URL(req.url).search;
  const headers: HeadersInit = {};
  const type = req.headers.get("content-type");
  if (type) headers["Content-Type"] = type;
  const body = req.method === "GET" || req.method === "DELETE" ? undefined : await req.arrayBuffer();
  return relay(await backendFetch(target, { method: req.method, headers, body }));
}

export const GET = forward;
export const POST = forward;
export const DELETE = forward;
