import fs from "node:fs/promises";
import path from "node:path";
import { DATA_DIR, cfg, normalizeBaseUrl, publicConfig } from "@/lib/venom/engine";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

const PROFILES_FILE = path.join(DATA_DIR, "api_profiles.json");

export async function POST(req: Request) {
  let body: { id?: string };
  try { body = await req.json(); } catch { return Response.json({ ok: false, error: "invalid json" }, { status: 400 }); }
  const pid = String(body.id || "");
  let store: { active_id: string; profiles: any[] } = { active_id: "default", profiles: [] };
  try {
    const raw = JSON.parse(await fs.readFile(PROFILES_FILE, "utf8"));
    store = Array.isArray(raw) ? { active_id: "default", profiles: raw } : raw;
  } catch { /* empty */ }
  const target = (store.profiles || []).find((x: any) => x.id === pid);
  if (!target) return Response.json({ ok: false, error: "接口不存在" }, { status: 404 });
  store.active_id = pid;
  await fs.mkdir(DATA_DIR, { recursive: true });
  await fs.writeFile(PROFILES_FILE, JSON.stringify(store, null, 2), "utf8");
  cfg.apiKey = target.api_key || "";
  cfg.baseUrl = normalizeBaseUrl(target.base_url) || "https://api.openai.com/v1";
  cfg.model = target.model || "gpt-4o";
  cfg.protocol = target.protocol || "auto";
  cfg.temperature = Number(target.temperature ?? 0.8);
  cfg.timeout = Number(target.timeout ?? 180);
  return Response.json({ ok: true, mode: cfg.apiKey ? "llm" : "demo", ...publicConfig(), active_id: pid });
}
