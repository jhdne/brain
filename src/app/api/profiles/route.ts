import fs from "node:fs/promises";
import path from "node:path";
import crypto from "node:crypto";
import { cfg, maskApiKey, normalizeBaseUrl } from "@/lib/venom/engine";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

const DATA_DIR = path.join(/*turbopackIgnore: true*/ process.cwd(), "venom_data");
const PROFILES_FILE = path.join(DATA_DIR, "api_profiles.json");

type Profile = {
  id: string; name: string; base_url: string; api_key: string; model: string;
  temperature: number; timeout: number; created_at: number;
};

async function readProfiles(): Promise<Profile[]> {
  try {
    const arr = JSON.parse(await fs.readFile(PROFILES_FILE, "utf8"));
    if (Array.isArray(arr) && arr.length) return arr;
  } catch { /* init default */ }
  return [{
    id: "default", name: "默认接口 (Env / Custom)", base_url: cfg.baseUrl, api_key: cfg.apiKey,
    model: cfg.model, temperature: cfg.temperature, timeout: cfg.timeout, created_at: Math.floor(Date.now() / 1000),
  }];
}

async function writeProfiles(list: Profile[]) {
  await fs.mkdir(DATA_DIR, { recursive: true });
  await fs.writeFile(PROFILES_FILE, JSON.stringify(list, null, 2), "utf8");
}

function toPublic(list: Profile[], activeId: string) {
  return list.map((p) => ({
    id: p.id, name: p.name, base_url: p.base_url, has_api_key: Boolean(p.api_key),
    api_key_masked: maskApiKey(p.api_key), model: p.model, temperature: p.temperature,
    timeout: p.timeout, active: p.id === activeId,
  }));
}

export async function GET() {
  const list = await readProfiles();
  const activeId = (globalThis as any).__venomActiveProfile || "default";
  return Response.json({ profiles: toPublic(list, activeId), active_id: activeId });
}

export async function POST(req: Request) {
  let body: Record<string, any>;
  try { body = await req.json(); } catch { return Response.json({ ok: false, error: "invalid json" }, { status: 400 }); }
  const list = await readProfiles();
  const pid = String(body.id || "").trim() || `api_${crypto.randomBytes(4).toString("hex")}`;
  const existing = list.find((x) => x.id === pid);
  const rawKey = body.api_key;
  const apiKey = rawKey !== undefined && String(rawKey).trim() !== "***" ? String(rawKey).trim() : (existing?.api_key || "");
  const item: Profile = {
    id: pid,
    name: String(body.name || `自定义接口 (${body.model || "gpt-4o"})`).trim(),
    base_url: normalizeBaseUrl(String(body.base_url || "")) || "https://api.openai.com/v1",
    api_key: apiKey,
    model: String(body.model || "gpt-4o").trim() || "gpt-4o",
    temperature: Math.max(0, Math.min(1.2, Number(body.temperature ?? 0.8))),
    timeout: Math.max(30, Math.min(300, Number(body.timeout ?? 180))),
    created_at: existing?.created_at || Math.floor(Date.now() / 1000),
  };
  const next = [...list.filter((x) => x.id !== pid), item];
  await writeProfiles(next);
  let activeId = (globalThis as any).__venomActiveProfile || "default";
  if (body.activate !== false) {
    activeId = pid;
    (globalThis as any).__venomActiveProfile = pid;
    cfg.apiKey = item.api_key;
    cfg.baseUrl = item.base_url;
    cfg.model = item.model;
    cfg.temperature = item.temperature;
    cfg.timeout = item.timeout;
  }
  return Response.json({
    ok: true,
    profile: { ...item, api_key: "***", api_key_masked: maskApiKey(item.api_key) },
    profiles: toPublic(next, activeId),
    active_id: activeId,
    mode: cfg.apiKey ? "llm" : "demo",
  });
}
