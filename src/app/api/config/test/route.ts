import { cfg } from "@/lib/venom/engine";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

export async function POST() {
  if (!cfg.apiKey) return Response.json({ ok: false, error: "未填写 API Key" });
  const t0 = Date.now();
  try {
    const res = await fetch(`${cfg.baseUrl}/chat/completions`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${cfg.apiKey}` },
      body: JSON.stringify({ model: cfg.model, temperature: 0, max_tokens: 16, messages: [{ role: "user", content: "Reply with OK" }] }),
      signal: AbortSignal.timeout(Math.min(cfg.timeout, 30) * 1000),
    });
    if (!res.ok) return Response.json({ ok: false, error: `HTTP ${res.status}: ${(await res.text()).slice(0, 160)}` });
    const j = await res.json();
    return Response.json({ ok: true, latency_ms: Date.now() - t0, model: cfg.model, reply: (j.choices?.[0]?.message?.content || "").trim().slice(0, 40) });
  } catch (e) {
    return Response.json({ ok: false, error: e instanceof Error ? e.message : String(e) });
  }
}
