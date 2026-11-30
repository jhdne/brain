import fs from "node:fs/promises";
import path from "node:path";
import { ApiConfigOverride, DATA_DIR, cfg, stepActor, stepEval, stepFinalize, stepSota } from "@/lib/venom/engine";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";
export const maxDuration = 300;

async function resolveApiConfig(raw?: ApiConfigOverride): Promise<ApiConfigOverride | undefined> {
  if (!raw) return undefined;
  let found: any = null;
  try {
    const store = JSON.parse(await fs.readFile(path.join(DATA_DIR, "api_profiles.json"), "utf8"));
    const arr = Array.isArray(store) ? store : store?.profiles || [];
    if (raw.profile_id) found = arr.find((x: any) => x.id === raw.profile_id);
  } catch { /* ignore */ }
  return {
    ...raw,
    api_key: raw.api_key === "***" || !raw.api_key ? (found?.api_key || "") : raw.api_key,
    base_url: raw.base_url || found?.base_url || cfg.baseUrl,
    model: raw.model || found?.model || cfg.model,
    protocol: raw.protocol || found?.protocol || cfg.protocol,
  };
}

export async function POST(req: Request) {
  let body: Record<string, any>;
  try { body = await req.json(); } catch { return Response.json({ ok: false, error: "invalid json" }, { status: 400 }); }

  const action = String(body.action || "");
  const apiConfig = await resolveApiConfig(body.api_config);
  const apiPool = Array.isArray(body.api_pool) ? (await Promise.all(body.api_pool.map((x: any) => resolveApiConfig(x)))).filter(Boolean) as ApiConfigOverride[] : undefined;
  const callInterval = typeof body.call_interval === "number" ? body.call_interval : undefined;

  try {
    if (action === "sota") {
      const data = await stepSota(String(body.name || "host"), body.files || [], apiConfig, apiPool, callInterval);
      return Response.json({ ok: true, ...data });
    }
    if (action === "actor") {
      const data = await stepActor({
        sota: body.sota, files: body.files || {}, original: body.original || {},
        recalled: body.recalled || [], reflection: String(body.reflection || ""),
        iter: Number(body.iter || 1), paradigmShift: Boolean(body.paradigm_shift),
        apiConfig, apiPool,
      });
      return Response.json({ ok: true, ...data });
    }
    if (action === "eval") {
      const data = await stepEval({
        sota: body.sota, original: body.original || {}, current: body.current || {},
        inspiration: body.inspiration || {}, plan: String(body.plan || ""),
        iter: Number(body.iter || 1), apiConfig, apiPool,
      });
      return Response.json({ ok: true, ...data });
    }
    if (action === "finalize") {
      const data = await stepFinalize({
        name: String(body.name || "host"), sota: body.sota, original: body.original || {},
        bestFiles: body.best_files || {}, bestScore: Number(body.best_score || 0),
        passed: Boolean(body.passed), reflection: String(body.reflection || ""),
        inspiration: body.inspiration || null, plan: String(body.plan || ""),
        injectStandard: body.inject_standard !== false, apiConfig, apiPool,
      });
      return Response.json({ ok: true, ...data });
    }
    return Response.json({ ok: false, error: `Unknown action: ${action}` }, { status: 400 });
  } catch (e) {
    return Response.json({ ok: false, error: e instanceof Error ? e.message : String(e) }, { status: 500 });
  }
}
