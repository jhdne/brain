import fs from "node:fs/promises";
import path from "node:path";
import { DATA_DIR, cfg, loadSkills } from "@/lib/venom/engine";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

export async function GET() {
  let activeModel = "";
  let hasKey = false;
  try {
    const store = JSON.parse(await fs.readFile(path.join(DATA_DIR, "api_profiles.json"), "utf8"));
    const arr = Array.isArray(store) ? store : store?.profiles || [];
    const found = arr.find((x: any) => x.id === store?.active_id) || arr[0];
    if (found) {
      activeModel = found.model || "";
      hasKey = Boolean(found.api_key);
    }
  } catch { /* ignore */ }

  if (!hasKey && cfg.apiKey) {
    activeModel = cfg.model;
    hasKey = true;
  }

  return Response.json({
    ok: true,
    mode: hasKey ? "llm" : "demo",
    model: activeModel || "DEMO",
    max_iter: cfg.maxIter,
    target: cfg.target,
    memory_count: (await loadSkills()).length,
  });
}
