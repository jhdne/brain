import { cfg, loadSkills } from "@/lib/venom/engine";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

export async function GET() {
  try {
    return Response.json({
      ok: true,
      mode: cfg.apiKey ? "llm" : "demo",
      model: cfg.model,
      max_iter: cfg.maxIter,
      target: cfg.target,
      memory_count: (await loadSkills()).length,
    });
  } catch (e) {
    return Response.json({ ok: false, error: e instanceof Error ? e.message : String(e) }, { status: 500 });
  }
}
