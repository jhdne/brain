import { DATA_DIR } from "@/lib/venom/engine";
import fs from "node:fs/promises";
import path from "node:path";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

const PROFILES_FILE = path.join(DATA_DIR, "api_profiles.json");

export async function DELETE(_req: Request, ctx: { params: Promise<{ id: string }> }) {
  const { id } = await ctx.params;
  if (id === "default") return Response.json({ ok: false, error: "默认接口不可删除" }, { status: 400 });
  let list: any[] = [];
  try { list = JSON.parse(await fs.readFile(PROFILES_FILE, "utf-8")); } catch { /* empty */ }
  const next = list.filter((x) => x.id !== id);
  if (next.length === list.length) return Response.json({ ok: false, error: "接口不存在" }, { status: 404 });
  await fs.writeFile(PROFILES_FILE, JSON.stringify(next, null, 2), "utf8");
  return Response.json({ ok: true });
}
