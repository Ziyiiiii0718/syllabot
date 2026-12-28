import { backendFetch, relay } from "@/lib/backend";

export const dynamic = "force-dynamic";
// The first question after the backend has been asleep can take about a minute.
export const maxDuration = 60;

export async function POST(req: Request) {
  const body = await req.text();
  const res = await backendFetch("/ask", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body,
  });
  return relay(res);
}
