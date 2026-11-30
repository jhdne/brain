import fs from "node:fs/promises";
import path from "node:path";
import crypto from "node:crypto";
import { DATA_DIR, cfg, maskApiKey, normalizeBaseUrl } from "@/lib/venom/engine";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

const PROFILES_FILE = path.join(DATA_DIR, "api_profiles.json");

type Profile = {
  id: string; name: string; protocol: string; base_url: string; api_key: string; model: string;
  temperature: number; timeout: number; created_at: number;
};
type Store = { active_id: string; profiles: Profile[] };

async function readStore(): Promise<Store> {
  try {
    const raw = JSON.parse(await fs.readFile(PROFILES_FILE, "utf8"));
    if (Array.isArray(raw)) {
      const list = raw.filter((x: any) => x?.id !== "default");
      return { active_id: list[0]?.id || "", profiles: list };
    }
    if (raw && Array.isArray(raw.profiles)) {
      const list = raw.profiles.filter((x: any) => x?.id !== "default");
      const act = raw.active_id && list.some((x: any) => x.id === raw.active_id) ? raw.active_id : (list[0]?.id || "");
      return { active_id: act, profiles: list };
    }
  } catch { /* empty */ }
  return { active_id: "", profiles: [] };
}

async function writeStore(store: Store) {
  await fs.mkdir(DATA_DIR, { recursive: true });
  await fs.writeFile(PROFILES_FILE, JSON.stringify(store, null, 2), "utf8");
}

function toPublic(list: Profile[], activeId: string) {
  return list.map((p) => ({
    id: p.id, name: p.name, protocol: p.protocol || "auto", base_url: p.base_url,
    has_api_key: Boolean(p.api_key), api_key_masked: maskApiKey(p.api_key),
    model: p.model, temperature: p.temperature, timeout: p.timeout, active: p.id === activeId,
  }));
}

export async function GET() {
  const store = await readStore();
  return Response.json({ profiles: toPublic(store.profiles, store.active_id), active_id: store.active_id });
}

export async function POST(req: Request) {
  let body: Record<string, any>;
  try { body = await req.json(); } catch { return Response.json({ ok: false, error: "invalid json" }, { status: 400 }); }
  const store = await readStore();
  const pid = String(body.id || "").trim() || `api_${crypto.randomBytes(4).toString("hex")}`;
  const existing = store.profiles.find((x) => x.id === pid);
  const rawKey = body.api_key;
  const apiKey = rawKey !== undefined && String(rawKey).trim() !== "***" ? String(rawKey).trim() : (existing?.api_key || "");
  const item: Profile = {
    id: pid,
    name: String(body.name || `自定义接口 (${body.model || "gpt-4o"})`).trim(),
    protocol: String(body.protocol || "auto").trim() || "auto",
    base_url: normalizeBaseUrl(String(body.base_url || "")) || "https://api.openai.com/v1",
    api_key: apiKey,
    model: String(body.model || "gpt-4o").trim() || "gpt-4o",
    temperature: Math.max(0, Math.min(1.2, Number(body.temperature ?? 0.8))),
    timeout: Math.max(30, Math.min(300, Number(body.timeout ?? 180))),
    created_at: existing?.created_at || Math.floor(Date.now() / 1000),
  };
  store.profiles = [...store.profiles.filter((x) => x.id !== pid), item];
  if (body.activate !== false) {
    store.active_id = pid;
    cfg.apiKey = item.api_key;
    cfg.baseUrl = item.base_url;
    cfg.model = item.model;
    cfg.protocol = item.protocol;
    cfg.temperature = item.temperature;
    cfg.timeout = item.timeout;
  }
  await writeStore(store);
  return Response.json({
    ok: true,
    profile: { ...item, api_key: "***", api_key_masked: maskApiKey(item.api_key) },
    profiles: toPublic(store.profiles, store.active_id),
    active_id: store.active_id,
    mode: cfg.apiKey ? "llm" : "demo",
  });
}
