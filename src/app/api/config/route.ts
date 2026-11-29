import { cfg, normalizeBaseUrl, publicConfig } from "@/lib/venom/engine";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

export async function GET() {
  return Response.json(publicConfig());
}

export async function POST(req: Request) {
  let body: { api_key?: string; base_url?: string; model?: string; max_iter?: number; target?: number; temperature?: number; timeout?: number; call_interval?: number };
  try {
    body = await req.json();
  } catch {
    return Response.json({ error: "invalid json" }, { status: 400 });
  }
  if (typeof body.api_key === "string" && body.api_key.trim() !== "***") cfg.apiKey = body.api_key.trim();
  if (typeof body.base_url === "string") cfg.baseUrl = normalizeBaseUrl(body.base_url) || "https://api.openai.com/v1";
  if (typeof body.model === "string" && body.model.trim()) cfg.model = body.model.trim();
  if (body.max_iter !== undefined) cfg.maxIter = Math.max(1, Math.min(10, Number(body.max_iter) || 5));
  if (body.target !== undefined) cfg.target = Math.max(60, Math.min(100, Number(body.target) || 95));
  if (body.temperature !== undefined) cfg.temperature = Math.max(0, Math.min(1.2, Number(body.temperature) || 0.8));
  if (body.timeout !== undefined) cfg.timeout = Math.max(30, Math.min(300, Number(body.timeout) || 180));
  if (body.call_interval !== undefined) cfg.callInterval = Math.max(0, Math.min(30, Number(body.call_interval)));

  return Response.json({ ok: true, mode: cfg.apiKey ? "llm" : "demo", ...publicConfig() });
}
