import { backendFetch, relay } from "@/lib/backend";

export const dynamic = "force-dynamic";

// Lets you check from the site that the backend is up and the token matches (/ready needs it).
export async function GET() {
  return relay(await backendFetch("/ready"));
}
