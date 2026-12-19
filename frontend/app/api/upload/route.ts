import { backendFetch, relay } from "@/lib/backend";

export const dynamic = "force-dynamic";
export const maxDuration = 60;

// Note: Vercel caps a request body at about 4.5 MB, so big PDFs can't go through here.
// Ingest those from your computer instead (docs/DEPLOY_zh.md, step 5).
export async function POST(req: Request) {
  const form = await req.formData();
  return relay(await backendFetch("/upload", { method: "POST", body: form }));
}
