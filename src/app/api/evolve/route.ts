import fs from "node:fs/promises";
import path from "node:path";
import { ApiConfigOverride, DATA_DIR, cfg, evolve } from "@/lib/venom/engine";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";
export const maxDuration = 300;

async function resolveApiConfig(raw?: ApiConfigOverride): Promise<ApiConfigOverride | undefined> {
  try {
    const store = JSON.parse(await fs.readFile(path.join(DATA_DIR, "api_profiles.json"), "utf8"));
    const arr = Array.isArray(store) ? store : store?.profiles || [];
    const activeId = raw?.profile_id || (!Array.isArray(store) && store?.active_id) || "default";
    const found = arr.find((x: any) => x.id === activeId) || arr[0];
    if (raw) {
      return {
        ...raw,
        api_key: raw.api_key === "***" || !raw.api_key ? (found?.api_key || cfg.apiKey) : raw.api_key,
        base_url: raw.base_url || found?.base_url || cfg.baseUrl,
        model: raw.model || found?.model || cfg.model,
        protocol: raw.protocol || found?.protocol || cfg.protocol,
      };
    }
    if (found) return found;
  } catch { /* fallback to cfg */ }
  return raw;
}

export async function POST(req: Request) {
  let body: { name?: string; files?: { path: string; content: string }[]; max_iter?: number; inject_standard?: boolean; api_config?: ApiConfigOverride; api_pool?: ApiConfigOverride[]; call_interval?: number };
  try {
    body = await req.json();
  } catch {
    return Response.json({ error: "invalid json" }, { status: 400 });
  }
  const files = Array.isArray(body.files) ? body.files : [];
  const maxIter = Math.max(1, Math.min(10, Number(body.max_iter) || 5));
  const injectStandard = body.inject_standard !== false;
  const apiConfig = await resolveApiConfig(body.api_config);
  const apiPool = Array.isArray(body.api_pool) ? await Promise.all(body.api_pool.map((x) => resolveApiConfig(x))) : undefined;
  const callInterval = typeof body.call_interval === 'number' ? body.call_interval : undefined;
  const enc = new TextEncoder();

  const stream = new ReadableStream({
    async start(controller) {
      const send = (o: unknown) => controller.enqueue(enc.encode(`data: ${JSON.stringify(o)}\n\n`));
      const hb = setInterval(() => {
        try { controller.enqueue(enc.encode(": keepalive\n\n")); } catch { /* closed */ }
      }, 4000);
      try {
        for await (const ev of evolve(String(body.name || "host"), files, maxIter, injectStandard, apiConfig, apiPool?.filter(Boolean) as ApiConfigOverride[], callInterval)) send(ev);
      } catch (e) {
        send({ type: "error", message: e instanceof Error ? e.message : String(e) });
      } finally {
        clearInterval(hb);
        controller.close();
      }
    },
  });

  return new Response(stream, {
    headers: {
      "Content-Type": "text/event-stream; charset=utf-8",
      "Cache-Control": "no-cache, no-transform",
      Connection: "keep-alive",
      "X-Accel-Buffering": "no",
    },
  });
}
