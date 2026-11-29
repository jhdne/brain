import fs from "node:fs/promises";
import path from "node:path";
import { DATA_DIR, maskApiKey } from "@/lib/venom/engine";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

const PROFILES_FILE = path.join(DATA_DIR, "api_profiles.json");

export async function DELETE(_req: Request, ctx: { params: Promise<{ id: string }> }) {
  const { id } = await ctx.params;
  if (id === "default") return Response.json({ ok: false, error: "默认接口不可删除" }, { status: 400 });
  let store: { active_id: string; profiles: any[] } = { active_id: "default", profiles: [] };
  try {
    const raw = JSON.parse(await fs.readFile(PROFILES_FILE, "utf8"));
    store = Array.isArray(raw) ? { active_id: "default", profiles: raw } : raw;
  } catch { /* empty */ }
  const next = (store.profiles || []).filter((x: any) => x.id !== id);
  if (next.length === (store.profiles || []).length) return Response.json({ ok: false, error: "接口不存在" }, { status: 404 });
  store.profiles = next;
  if (store.active_id === id) store.active_id = next[0]?.id || "default";
  await fs.writeFile(PROFILES_FILE, JSON.stringify(store, null, 2), "utf8");
  return Response.json({
    ok: true,
    active_id: store.active_id,
    profiles: next.map((p: any) => ({ ...p, api_key: undefined, has_api_key: Boolean(p.api_key), api_key_masked: maskApiKey(p.api_key || ""), active: p.id === store.active_id })),
  });
}
