import { publicSkills } from "@/lib/venom/engine";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

export async function GET() {
  return Response.json(await publicSkills());
}
