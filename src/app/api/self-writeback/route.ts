import fs from "node:fs/promises";
import path from "node:path";
import { safeRel, sandboxCheck } from "@/lib/venom/engine";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

export async function POST(req: Request) {
  if (process.env.VERCEL) return Response.json({ ok: false, error: "Vercel 云端环境为只读文件系统，请点击「下载产物」或在本地运行" }, { status: 400 });
  let body: { files?: { path: string; content: string }[] };
  try {
    body = await req.json();
  } catch {
    return Response.json({ ok: false, error: "invalid json" }, { status: 400 });
  }
  const cand: Record<string, string> = {};
  for (const f of body.files || []) {
    const rel = safeRel(String(f?.path || ""));
    if (!rel || typeof f?.content !== "string") {
      return Response.json({ ok: false, error: `非法路径: ${f?.path}` }, { status: 400 });
    }
    cand[rel] = f.content;
  }
  const check = await sandboxCheck({}, cand);
  if (!check.ok) {
    return Response.json({ ok: false, error: `沙箱校验未通过: ${check.issues.join("; ")}` }, { status: 400 });
  }
  const root = process.cwd();
  const backupRoot = path.join(/*turbopackIgnore: true*/ root, ".venom_backup", String(Math.floor(Date.now() / 1000)));
  const written: string[] = [];
  for (const [rel, content] of Object.entries(cand)) {
    const dst = path.join(/*turbopackIgnore: true*/ root, rel);
    await fs.mkdir(path.dirname(dst), { recursive: true });
    try {
      const old = await fs.readFile(dst, "utf8");
      const bk = path.join(/*turbopackIgnore: true*/ backupRoot, rel);
      await fs.mkdir(path.dirname(bk), { recursive: true });
      await fs.writeFile(bk, old, "utf8");
    } catch {
      /* new file */
    }
    await fs.writeFile(dst, content, "utf8");
    written.push(rel);
  }
  return Response.json({ ok: true, written, backup_dir: backupRoot });
}
