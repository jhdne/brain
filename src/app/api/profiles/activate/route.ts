import fs from "node:fs/promises";
import path from "node:path";
import { cfg, normalizeBaseUrl, publicConfig } from "@/lib/venom/engine";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

const PROFILES_FILE = path.join(/*turbopackIgnore: true*/ process.cwd(), "venom_data", "api_profiles.json");

export async function POST(req: Request) {
  let body: { id?: string };
  try { body = await req.json(); } catch { return Response.json({ ok: false, error: "invalid json" }, { status: 400 }); }
  const pid = String(body.id || "");
  let list: any[] = [];
  try { list = JSON.parse(await fs.readFile(PROFILES_FILE, "utf8")); } catch { /* empty */ }
  const target = list.find((x) => x.id === pid);
  if (!target) return Response.json({ ok: false, error: "接口不存在" }, { status: 404 });
  (globalThis as any).__venomActiveProfile = pid;
  cfg.apiKey = target.api_key || "";
  cfg.baseUrl = normalizeBaseUrl(target.base_url) || "https://api.openai.com/v1";
  cfg.model = target.model || "gpt-4o";
  cfg.temperature = Number(target.temperature ?? 0.8);
  cfg.timeout = Number(target.timeout ?? 180);
  return Response.json({ ok: true, mode: cfg.apiKey ? "llm" : "demo", ...publicConfig(), active_id: pid });
}
