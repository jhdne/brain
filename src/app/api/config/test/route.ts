import fs from "node:fs/promises";
import path from "node:path";
import { DATA_DIR, callEndpoint, cfg, detectProtocol, normalizeBaseUrl } from "@/lib/venom/engine";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

export async function POST(req: Request) {
  let body: { profile_id?: string; protocol?: string; base_url?: string; api_key?: string; model?: string } = {};
  try { body = await req.json(); } catch { /* empty */ }

  let baseUrl = normalizeBaseUrl(body.base_url) || cfg.baseUrl;
  let apiKey = (body.api_key && body.api_key !== "***" ? body.api_key : "").trim();
  let model = (body.model || cfg.model).trim() || "gpt-4o";
  let protocol = (body.protocol || cfg.protocol || "auto").trim();

  if (!apiKey || body.profile_id) {
    try {
      const store = JSON.parse(await fs.readFile(path.join(DATA_DIR, "api_profiles.json"), "utf8"));
      const arr = Array.isArray(store) ? store : store?.profiles || [];
      const found = arr.find((x: any) => x.id === body.profile_id) || arr.find((x: any) => x.id === store?.active_id);
      if (found) {
        if (!apiKey) apiKey = String(found.api_key || "").trim();
        if (!body.base_url) baseUrl = normalizeBaseUrl(found.base_url) || baseUrl;
        if (!body.model) model = found.model || model;
        if (!body.protocol) protocol = found.protocol || protocol;
      }
    } catch { /* ignore */ }
  }
  if (!apiKey) apiKey = cfg.apiKey;
  const resolvedProto = detectProtocol(baseUrl, model, protocol);
  if (!apiKey) {
    return Response.json({ ok: false, protocol: resolvedProto, error: "未填写 API 密钥，无法测试连接" });
  }

  const t0 = Date.now();
  try {
    const reply = await callEndpoint(
      { protocol: resolvedProto, base_url: baseUrl, api_key: apiKey, model, timeout: 25 },
      "",
      "Reply with OK",
      0,
      false,
      16,
    );
    return Response.json({
      ok: true,
      latency_ms: Date.now() - t0,
      model,
      protocol: resolvedProto,
      base_url: baseUrl,
      reply: reply.trim().slice(0, 40),
    });
  } catch (e) {
    return Response.json({
      ok: false,
      protocol: resolvedProto,
      base_url: baseUrl,
      model,
      error: e instanceof Error ? e.message : String(e),
    });
  }
}
