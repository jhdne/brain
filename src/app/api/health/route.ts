import fs from "node:fs/promises";
import path from "node:path";
import { DATA_DIR, cfg, loadSkills } from "@/lib/venom/engine";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

export async function GET() {
  let activeModel = cfg.model;
  let hasKey = Boolean(cfg.apiKey);
  try {
    const store = JSON.parse(await fs.readFile(path.join(DATA_DIR, "api_profiles.json"), "utf8"));
    const arr = Array.isArray(store) ? store : store?.profiles || [];
    const found = arr.find((x: any) => x.id === store?.active_id);
    if (found) {
      activeModel = found.model || activeModel;
      hasKey = Boolean(found.api_key || cfg.apiKey);
    }
  } catch { /* ignore */ }

  return Response.json({
    ok: true,
    mode: hasKey ? "llm" : "demo",
    model: activeModel,
    max_iter: cfg.maxIter,
    target: cfg.target,
    memory_count: (await loadSkills()).length,
  });
}
