import fs from "node:fs/promises";
import path from "node:path";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

const SELF_FILES = [
  "src/lib/venom/engine.ts",
  "src/app/api/evolve/route.ts",
  "src/app/api/health/route.ts",
  "public/index.html",
];

export async function GET() {
  const root = process.cwd();
  const files: { path: string; content: string }[] = [];
  for (const rel of SELF_FILES) {
    try {
      const content = await fs.readFile(path.join(/*turbopackIgnore: true*/ root, rel), "utf8");
      files.push({ path: rel, content });
    } catch {
      /* ignore missing */
    }
  }
  return Response.json({ name: "venom-core-brain", is_self: true, files });
}
