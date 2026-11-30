/**
 * Project VENOM · 进化大脑(TypeScript 移植版,与 venom/venom_brain.py 同协议、同流程)
 * SOTA 对齐 -> 跨界变异(Actor) -> 沙箱 + LLM-as-a-Judge -> Reflexion 递归 -> 宿主标准植入 -> Voyager 记忆反哺
 */
import { execFile } from "node:child_process";
import { createHash } from "node:crypto";
import fs from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { promisify } from "node:util";

const pexec = promisify(execFile);

// ───────── 配置(OPENAI_API_KEY / BASE_URL 预留位，支持运行时热更新)─────────
export function normalizeBaseUrl(raw?: string | null): string {
  let u = (raw || "").trim().replace(/\/+$/, "");
  if (u.endsWith("/chat/completions")) u = u.slice(0, -"/chat/completions".length).replace(/\/+$/, "");
  return u;
}

export function detectProtocol(baseUrl: string, model: string, explicit = "auto"): "openai" | "gemini" | "anthropic" {
  if (explicit === "openai" || explicit === "gemini" || explicit === "anthropic") return explicit;
  const u = (baseUrl || "").toLowerCase(), m = (model || "").toLowerCase();
  if (u.includes("generativelanguage.googleapis.com") && !u.includes("/openai")) return "gemini";
  if (u.includes("api.anthropic.com")) return "anthropic";
  if (m.startsWith("gemini") && u.includes("googleapis.com") && !u.includes("/openai")) return "gemini";
  return "openai";
}

export const cfg = {
  apiKey: (process.env.OPENAI_API_KEY || "").trim(),
  baseUrl: normalizeBaseUrl(process.env.BASE_URL || process.env.OPENAI_BASE_URL) || "https://api.openai.com/v1",
  protocol: (process.env.VENOM_PROTOCOL || "auto").trim() || "auto",
  model: (process.env.VENOM_MODEL || "gpt-4o").trim() || "gpt-4o",
  maxIter: Math.max(1, Math.min(10, Number(process.env.VENOM_MAX_ITER || 5))),
  target: Math.max(60, Math.min(100, Number(process.env.VENOM_TARGET || 95))),
  temperature: Math.max(0, Math.min(1.2, Number(process.env.VENOM_TEMPERATURE || 0.8))),
  timeout: Math.max(30, Math.min(300, Number(process.env.VENOM_TIMEOUT || 180))),
  callInterval: Math.max(0, Math.min(30, Number(process.env.VENOM_CALL_INTERVAL || 3))),
};
export const DATA_DIR = process.env.VERCEL ? path.join(os.tmpdir(), "venom_data") : path.join(/*turbopackIgnore: true*/ process.cwd(), "venom_data");
const MEMORY_FILE = path.join(DATA_DIR, "memory.json");
const EVOLVED_DIR = path.join(DATA_DIR, "evolved");

export function maskApiKey(k: string): string {
  if (!k) return "";
  if (k.length <= 10) return "*".repeat(k.length);
  return `${k.slice(0, 6)}...${k.slice(-4)}`;
}

export function publicConfig() {
  return {
    has_api_key: Boolean(cfg.apiKey),
    api_key_masked: maskApiKey(cfg.apiKey),
    base_url: cfg.baseUrl,
    model: cfg.model,
    max_iter: cfg.maxIter,
    target: cfg.target,
    temperature: cfg.temperature,
    timeout: cfg.timeout,
    call_interval: cfg.callInterval,
  };
}

export type VEvent = { type: string; [k: string]: unknown };
type Files = Record<string, string>;
type Dimension = { name: string; standard: string; weight: number };
type Sota = { domain: string; keywords: string[]; dimensions: Dimension[]; gap_analysis: string };
type Inspiration = { source_domain: string; concept: string; application: string };
type Skill = {
  title: string; domain: string; keywords: string[]; strategy: string; pattern: string; cross_domain_tactic: string;
  score?: number; surpassed?: boolean; source_project?: string; vector?: number[]; created_at?: number;
};
type Static = { ok: boolean; issues: string[]; checks: string[] };

// ───────── 工具 ─────────
const extOf = (p: string) => {
  const b = p.split("/").pop() || "";
  return b.includes(".") ? b.split(".").pop()!.toLowerCase() : "";
};
export function safeRel(p: string): string | null {
  let s = String(p).replace(/\\/g, "/");
  while (s.startsWith("./")) s = s.slice(2);
  if (!s || s.startsWith("/") || s.split("/").includes("..") || /^[A-Za-z]:/.test(s)) return null;
  return s;
}
function extractJson(text: string): Record<string, any> {
  const t = text.trim().replace(/^```(?:json)?\s*|\s*```$/g, "");
  try { return JSON.parse(t); } catch { /* fallthrough */ }
  const s = t.indexOf("{"), e = t.lastIndexOf("}");
  if (s >= 0 && e > s) return JSON.parse(t.slice(s, e + 1));
  throw new Error("LLM 未返回合法 JSON");
}
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

// ───────── LLM(原生 fetch,OpenAI 协议兼容 DeepSeek / OpenRouter-Claude 等)─────────
export type ApiConfigOverride = {
  profile_id?: string; name?: string; protocol?: string; base_url?: string; api_key?: string; model?: string; temperature?: number; timeout?: number;
};

export async function callEndpoint(
  ep: { protocol?: string; base_url: string; api_key: string; model: string; timeout?: number },
  system: string,
  user: string,
  temperature: number,
  jsonMode: boolean,
  maxTokens?: number,
): Promise<string> {
  const base = normalizeBaseUrl(ep.base_url) || "https://api.openai.com/v1";
  const key = String(ep.api_key || "").trim();
  const model = String(ep.model || "gpt-4o").trim();
  const proto = detectProtocol(base, model, String(ep.protocol || "auto"));
  const signal = AbortSignal.timeout((ep.timeout || cfg.timeout) * 1000);

  if (proto === "gemini") {
    let root = base.replace(/\/+$/, "");
    if (!root.includes("/v1beta") && !root.includes("/v1")) root += "/v1beta";
    const url = `${root}/models/${encodeURIComponent(model)}:generateContent?key=${encodeURIComponent(key)}`;
    const genCfg: Record<string, unknown> = { temperature };
    if (jsonMode) genCfg.responseMimeType = "application/json";
    if (maxTokens) genCfg.maxOutputTokens = maxTokens;
    const payload: Record<string, unknown> = { contents: [{ role: "user", parts: [{ text: user }] }], generationConfig: genCfg };
    if (system) payload.systemInstruction = { parts: [{ text: system }] };
    const res = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload), signal });
    if (!res.ok) throw new Error(`HTTP ${res.status} [${url.split("?")[0]}]: ${(await res.text()).slice(0, 260)}`);
    const j = await res.json();
    const parts = j.candidates?.[0]?.content?.parts || [];
    return parts.map((pt: any) => String(pt?.text || "")).join("");
  }

  if (proto === "anthropic") {
    let root = base.replace(/\/+$/, "");
    if (!root.endsWith("/v1")) root += "/v1";
    const url = `${root}/messages`;
    const res = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json", "x-api-key": key, "anthropic-version": "2023-06-01" },
      body: JSON.stringify({ model, max_tokens: maxTokens || 4096, temperature: Math.min(1, temperature), system, messages: [{ role: "user", content: user }] }),
      signal,
    });
    if (!res.ok) throw new Error(`HTTP ${res.status} [${url}]: ${(await res.text()).slice(0, 260)}`);
    const j = await res.json();
    return (j.content || []).filter((b: any) => b?.type === "text").map((b: any) => String(b.text || "")).join("");
  }

  const url = `${base}/chat/completions`;
  const body: Record<string, unknown> = {
    model, temperature,
    messages: [...(system ? [{ role: "system", content: system }] : []), { role: "user", content: user }],
  };
  if (maxTokens) body.max_tokens = maxTokens;
  if (jsonMode) body.response_format = { type: "json_object" };
  const res = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json", Authorization: `Bearer ${key}` }, body: JSON.stringify(body), signal });
  if (!res.ok) {
    const ra = res.headers.get("retry-after");
    const raNote = ra && /^\d+(\.\d+)?$/.test(ra) ? ` (try again in ${ra}s)` : "";
    throw new Error(`HTTP ${res.status}${raNote} [${url}]: ${(await res.text()).slice(0, 240)}`);
  }
  const j = await res.json();
  return j.choices?.[0]?.message?.content || "";
}

async function loadBackupEndpoints(ov?: ApiConfigOverride) {
  const pKey = (ov ? (ov.api_key && ov.api_key !== "***" ? ov.api_key : "") : cfg.apiKey).trim();
  const pUrl = normalizeBaseUrl(ov?.base_url) || cfg.baseUrl;
  const pModel = (ov?.model || cfg.model).trim() || "gpt-4o";
  const pProto = (ov?.protocol || cfg.protocol || "auto").trim();
  const list = [{ name: ov?.name || "当前接口", protocol: pProto, base_url: pUrl, api_key: pKey, model: pModel }];
  try {
    const raw = JSON.parse(await fs.readFile(path.join(DATA_DIR, "api_profiles.json"), "utf8"));
    const arr = Array.isArray(raw) ? raw : raw?.profiles;
    if (Array.isArray(arr)) {
      for (const p of arr) {
        const k = String(p?.api_key || "").trim();
        const u = normalizeBaseUrl(p?.base_url) || pUrl;
        const m = String(p?.model || pModel).trim();
        if (k && (u !== pUrl || m !== pModel || k !== pKey)) {
          list.push({ name: String(p?.name || "备用接口"), protocol: String(p?.protocol || "auto"), base_url: u, api_key: k, model: m });
        }
      }
    }
  } catch { /* ignore */ }
  return list;
}

let activeOverride: ApiConfigOverride | undefined;
let activePool: ApiConfigOverride[] = [];
let poolCursor = 0;
let activeIntervalSec = cfg.callInterval;
let lastCallTs = 0;
let runtimeStatusSink: ((msg: string) => void) | null = null;

async function jsonCall(system: string, user: string, temperature = 0.7, retries = 4): Promise<Record<string, any>> {
  const validPool = activePool.filter((x) => (x.api_key || "").trim() && x.api_key !== "***");
  let endpoints: { name: string; protocol: string; base_url: string; api_key: string; model: string; timeout?: number }[] = [];
  if (validPool.length) {
    const start = poolCursor % validPool.length;
    poolCursor = (poolCursor + 1) % validPool.length;
    const ordered = [...validPool.slice(start), ...validPool.slice(0, start)];
    endpoints = ordered.map((ep) => ({
      name: ep.name || "组合接口",
      protocol: ep.protocol || "auto",
      base_url: normalizeBaseUrl(ep.base_url) || cfg.baseUrl,
      api_key: String(ep.api_key || "").trim(),
      model: String(ep.model || cfg.model).trim() || "gpt-4o",
      timeout: ep.timeout,
    }));
  }
  const backups = await loadBackupEndpoints(activeOverride);
  for (const b of backups) {
    if (b.api_key && !endpoints.some((e) => e.api_key === b.api_key && e.base_url === b.base_url && e.model === b.model)) {
      endpoints.push(b);
    }
  }
  if (!endpoints.length) throw new Error("未配置 API 密钥");

  if (lastCallTs > 0 && activeIntervalSec > 0) {
    const waitMs = activeIntervalSec * 1000 - (Date.now() - lastCallTs);
    if (waitMs > 50) {
      runtimeStatusSink?.(`⏱ 接口间隔保护等待 ${(waitMs / 1000).toFixed(1)}s…`);
      await sleep(waitMs);
    }
  }

  let last: unknown;
  for (let ei = 0; ei < endpoints.length; ei++) {
    const ep = endpoints[ei];
    runtimeStatusSink?.(ei === 0 ? `📡 正在调用「${ep.name}」(${ep.model})…` : `🔄 接口受限/异常，自动切换组合中的下一个接口「${ep.name} (${ep.model})」…`);
    const maxTries = endpoints.length > 1 ? 2 : retries + 1;
    for (let a = 0; a < maxTries; a++) {
      try {
        lastCallTs = Date.now();
        const content = await callEndpoint(ep, system + "\n\n你必须只输出一个合法 JSON 对象,不要输出任何其他文字。", user, temperature, a === 0);
        return extractJson(content);
      } catch (e) {
        last = e;
        if (isSizeLimitError(e)) throw e;
        if (isRateLimitError(e)) {
          const delayMs = parseRetryDelayMs(e, a);
          runtimeStatusSink?.(`⏳ 触发 TPM/RPM 限流，冷却 ${(delayMs / 1000).toFixed(1)}s 后自动重试…`);
          await sleep(delayMs);
        } else {
          await sleep(Math.min(10_000, 1500 * (a + 1)));
        }
      }
    }
  }
  throw new Error(`LLM 调用失败: ${last instanceof Error ? last.message : last}`);
}

// ───────── 情景记忆(本地 JSON + 哈希词袋向量)─────────
const DIM = 256;
function embed(text: string): number[] {
  const v = new Array(DIM).fill(0);
  const toks = text.toLowerCase().match(/[a-z_][a-z0-9_]{1,}|[\u4e00-\u9fff]{1,2}/g) || [];
  for (const t of toks) v[createHash("md5").update(t).digest().readUInt32BE(0) % DIM] += 1;
  const n = Math.sqrt(v.reduce((s, x) => s + x * x, 0)) || 1;
  return v.map((x) => x / n);
}
const cosine = (a: number[], b: number[]) => a.reduce((s, x, i) => s + x * b[i], 0);

export async function loadSkills(): Promise<Skill[]> {
  try { return JSON.parse(await fs.readFile(MEMORY_FILE, "utf8")); } catch { return []; }
}
export async function publicSkills() {
  return (await loadSkills()).map((s) => ({ ...s, vector: undefined }));
}
async function recall(query: string, k = 3, minSim = 0.12) {
  const q = embed(query);
  return (await loadSkills())
    .map((s) => ({ sim: cosine(q, s.vector || []), s }))
    .sort((a, b) => b.sim - a.sim || (b.s.score || 0) - (a.s.score || 0))
    .filter((x) => x.sim >= minSim)
    .slice(0, k)
    .map((x) => ({ ...x.s, vector: undefined, similarity: Math.round(x.sim * 1000) / 1000 }));
}
async function addSkill(skill: Skill): Promise<number> {
  await fs.mkdir(DATA_DIR, { recursive: true });
  const all = (await loadSkills()).filter((s) => s.title !== skill.title);
  all.push({ ...skill, vector: embed([skill.title, skill.domain, (skill.keywords || []).join(" "), skill.strategy].join(" ")), created_at: Date.now() / 1000 });
  await fs.writeFile(MEMORY_FILE, JSON.stringify(all, null, 1), "utf8");
  return all.length;
}

// ───────── 沙箱 / 静态检查 ─────────
function bracketBalance(code: string): boolean {
  const c = code.replace(/("(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`|\/\/[^\n]*|\/\*[\s\S]*?\*\/)/g, "");
  const pairs: Record<string, string> = { ")": "(", "]": "[", "}": "{" };
  const st: string[] = [];
  for (const ch of c) {
    if ("([{".includes(ch)) st.push(ch);
    else if (")]}".includes(ch)) { if (!st.length || st.pop() !== pairs[ch]) return false; }
  }
  return st.length === 0;
}
const VOID = new Set(["area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"]);
function htmlIssue(html: string): string | null {
  const body = html.replace(/<!--[\s\S]*?-->/g, "").replace(/<(script|style)[\s\S]*?<\/\1>/gi, "<$1></$1>");
  const stack: string[] = [];
  for (const m of body.matchAll(/<(\/?)([a-zA-Z][a-zA-Z0-9-]*)[^>]*?(\/?)>/g)) {
    const [, close, tagRaw, self] = m; const tag = tagRaw.toLowerCase();
    if (VOID.has(tag) || self) continue;
    if (!close) stack.push(tag);
    else if (stack.includes(tag)) { while (stack.length && stack[stack.length - 1] !== tag) { const t = stack.pop()!; if (!["p", "li", "html", "body", "head"].includes(t)) return `<${t}> 未闭合`; } stack.pop(); }
    else return `多余的 </${tag}>`;
  }
  const left = stack.find((t) => !["html", "body", "head", "p", "li"].includes(t));
  return left ? `<${left}> 未闭合` : null;
}

export async function sandboxCheck(original: Files, cand: Files): Promise<Static> {
  const issues: string[] = []; const checks = new Set<string>();
  const tmp = await fs.mkdtemp(path.join(os.tmpdir(), "venom_sbx_"));
  try {
    for (const [p, content] of Object.entries(cand)) {
      const rel = safeRel(p);
      if (!rel) { issues.push(`${p}: 非法路径`); continue; }
      if (!content.trim()) { issues.push(`${p}: 内容为空`); continue; }
      const f = path.join(/*turbopackIgnore: true*/ tmp, rel);
      await fs.mkdir(path.dirname(f), { recursive: true });
      await fs.writeFile(f, content, "utf8");
      const e = extOf(rel);
      try {
        if (e === "py") {
          checks.add("py_compile");
          try { await pexec("python3", ["-m", "py_compile", f], { timeout: 20_000 }); }
          catch (err: any) { if (err.code !== "ENOENT") issues.push(`${p}: Python 语法错误 ${String(err.stderr || "").trim().split("\n").pop()?.slice(0, 120)}`); else if (!bracketBalance(content)) issues.push(`${p}: 括号不平衡`); }
        } else if (e === "json") { checks.add("JSON.parse"); JSON.parse(content); }
        else if (["js", "mjs", "cjs"].includes(e)) {
          checks.add("node --check");
          try { await pexec(process.execPath, ["--check", f], { timeout: 20_000 }); }
          catch (err: any) { issues.push(`${p}: ${String(err.stderr || "JS 语法错误").trim().split("\n").find((l: string) => /Error/.test(l))?.slice(0, 120) || "JS 语法错误"}`); }
        } else if (e === "html" || e === "htm") { checks.add("html-balance"); const i = htmlIssue(content); if (i) issues.push(`${p}: ${i}`); }
        else if (["ts", "tsx", "jsx", "css", "scss", "go", "rs", "java", "c", "cpp", "h", "hpp", "php", "kt", "swift"].includes(e)) {
          checks.add("bracket-balance"); if (!bracketBalance(content)) issues.push(`${p}: 括号不平衡`);
        }
      } catch (err) { issues.push(`${p}: ${e === "json" ? "JSON 非法" : "检查异常"} ${err instanceof Error ? err.message.slice(0, 80) : ""}`); }
    }
  } finally { await fs.rm(tmp, { recursive: true, force: true }); }
  for (const [p, c] of Object.entries(cand)) {
    const old = original[p];
    if (old && old.length > 400 && c.length < old.length * 0.4) issues.push(`${p}: 内容缩水 ${100 - Math.floor((c.length * 100) / old.length)}%,疑似删除功能`);
  }
  return { ok: issues.length === 0, issues: issues.slice(0, 8), checks: checks.size ? [...checks].sort() : ["非空检查"] };
}

// ───────── 离线演示模式(无 API Key 的启发式 Actor / Judge)─────────
const LANG_NAMES: Record<string, string> = { py: "Python", js: "JavaScript", ts: "TypeScript", tsx: "React/TSX", jsx: "React/JSX", html: "HTML/Web", css: "CSS", go: "Go", rs: "Rust", java: "Java", md: "文档", json: "配置" };
const CODE_EXT = new Set(["py", "js", "mjs", "ts", "tsx", "jsx", "css", "go", "rs", "java", "c", "cpp", "h", "php", "kt", "swift"]);
const CROSS_POOL: [string, string, string][] = [
  ["游戏引擎", "有限状态机 + 脏标记(Dirty Flag)", "把散落的布尔标志与条件分支收敛为显式状态与单向更新,只重算变化部分"],
  ["神经科学", "预测编码 / 赫布学习", "为交互与缓存引入『预期 vs 实际』误差驱动更新,高频路径自动变快"],
  ["免疫系统", "克隆选择 + 免疫记忆", "对异常输入做早期识别与隔离,把失败样本沉淀为后续的快速防线"],
  ["分布式数据库", "不可变日志 + CRDT", "把状态变更表达为可回放的事件,使撤销、同步、调试天然成立"],
  ["编译器理论", "SSA 与常量折叠", "消除重复计算与隐式副作用,让数据流清晰可推理"],
];
function demoSota(files: Files): Sota {
  const langs: Record<string, number> = {};
  for (const p of Object.keys(files)) langs[extOf(p)] = (langs[extOf(p)] || 0) + 1;
  const main = Object.keys(langs).sort((a, b) => langs[b] - langs[a])[0] || "txt";
  const n = LANG_NAMES[main] || main.toUpperCase();
  return {
    domain: `${n} 项目`, keywords: [n, "可读性", "健壮性", "可维护性"],
    dimensions: [
      { name: "静态正确性", standard: "全部文件通过语法/结构检查,零破坏", weight: 25 },
      { name: "代码整洁度", standard: "无行尾空白、统一文件结尾", weight: 25 },
      { name: "可读性文档", standard: "每个源码文件头部含模块概览与导出清单", weight: 15 },
      { name: "Web 基础规范", standard: "HTML 含 lang / charset / viewport", weight: 10 },
      { name: "进化可追溯", standard: "产出 VENOM_EVOLUTION.md 变更报告", weight: 15 },
      { name: "非破坏性", standard: "不得缩水/删除既有功能", weight: 10 },
    ],
    gap_analysis: "【离线演示模式】未配置 OPENAI_API_KEY,使用启发式规则代替 LLM 对齐。\n设置密钥后,此处将由 LLM 依据你的项目内容生成真正的『全球第一』评估维度与差距分析。",
  };
}
function demoRubric(cand: Files, st: Static) {
  const entries = Object.entries(cand).filter(([p]) => !p.startsWith(".venom/"));
  const code = entries.filter(([p]) => CODE_EXT.has(extOf(p)));
  const html = entries.filter(([p]) => ["html", "htm"].includes(extOf(p)));
  const ws = entries.filter(([p]) => extOf(p) !== "md").every(([, c]) => !/[ \t]+$/m.test(c));
  const nl = entries.every(([, c]) => c.endsWith("\n"));
  const hdr = code.filter(([p]) => extOf(p) !== "css").every(([, c]) => c.slice(0, 600).includes("Venom"));
  const web = html.every(([, c]) => /<html[^>]*\blang=/i.test(c) && /charset/i.test(c) && c.includes('name="viewport"'));
  const rep = "VENOM_EVOLUTION.md" in cand;
  const shrink = !st.issues.some((i) => i.includes("缩水"));
  const items: [string, boolean, number, string][] = [
    ["ws", ws, 15, "存在行尾空白"], ["nl", nl, 10, "存在文件缺少结尾换行"], ["hdr", hdr, 15, "源码文件缺少模块概览头"],
    ["web", web, 10, "HTML 缺少 lang/charset/viewport"], ["rep", rep, 15, "缺少 VENOM_EVOLUTION.md 变更报告"],
  ];
  let score = (st.ok ? 25 : 0) + (shrink ? 10 : 0);
  const missing: [string, string][] = [];
  for (const [k, ok, pts, why] of items) { if (ok) score += pts; else missing.push([k, why]); }
  const dims: Record<string, number> = {
    静态正确性: st.ok ? 100 : 30, 代码整洁度: (ws ? 50 : 0) + (nl ? 50 : 0), 可读性文档: hdr ? 100 : 20,
    "Web 基础规范": web ? 100 : 20, 进化可追溯: rep ? 100 : 0, 非破坏性: shrink ? 100 : 20,
  };
  return { score: st.ok ? Math.min(score, 100) : Math.min(score, 60), dims, missing };
}
function demoApply(cand: Files, keys: string[]): string[] {
  const changed = new Set<string>();
  for (const key of keys.slice(0, 2)) {
    for (const [p, c] of Object.entries(cand)) {
      if (p.startsWith(".venom/")) continue;
      const e = extOf(p); let n = c;
      if (key === "ws" && e !== "md") n = c.replace(/[ \t]+$/gm, "");
      else if (key === "nl") n = c.endsWith("\n") ? c : c + "\n";
      else if (key === "hdr" && CODE_EXT.has(e) && e !== "css" && !c.slice(0, 600).includes("Venom")) {
        const fns = [...c.matchAll(/(?:def|function|class|func|fn)\s+([A-Za-z_][A-Za-z0-9_]*)/g)].map((m) => m[1]).slice(0, 8);
        const note = `模块概览(Venom 自动生成): ${p}; 含 ${c.split("\n").length} 行` + (fns.length ? `; 主要符号: ${fns.join(", ")}` : "");
        if (e === "py") {
          const lines = c.split("\n"); let i = 0;
          while (i < lines.length && (lines[i].startsWith("#!") || /#.*coding[:=]/.test(lines[i]))) i++;
          n = [...lines.slice(0, i), `"""${note}"""`, ...lines[i]].join("\n");
        } else n = `/** ${note} */\n` + c;
      } else if (key === "web" && (e === "html" || e === "htm")) {
        if (!/<html[^>]*\blang=/i.test(n)) n = n.replace(/<html/i, '<html lang="en"');
        if (!/charset/i.test(n)) n = /<head[^>]*>/i.test(n) ? n.replace(/(<head[^>]*>)/i, '$1\n<meta charset="UTF-8">') : '<meta charset="UTF-8">\n' + n;
        if (!n.includes('name="viewport"')) n = /<head[^>]*>/i.test(n) ? n.replace(/(<head[^>]*>)/i, '$1\n<meta name="viewport" content="width=device-width, initial-scale=1">') : '<meta name="viewport" content="width=device-width, initial-scale=1">\n' + n;
      }
      if (n !== c) { cand[p] = n; changed.add(p); }
    }
    if (key === "rep" && !("VENOM_EVOLUTION.md" in cand)) {
      cand["VENOM_EVOLUTION.md"] = "# Venom 进化报告\n\n本文件由离线演示模式生成。配置 OPENAI_API_KEY 后,Venom 将调用 LLM 做真正的跨界重构。\n";
      changed.add("VENOM_EVOLUTION.md");
    }
  }
  return [...changed].sort();
}

// ───────── Prompts ─────────
const SOTA_SYS = `你是全球顶级技术评审委员会主席。给定一个本地项目的文件快照,你要:
1) 提炼领域与关键词;2) 构建该领域『全球第一(SOTA)』的评估维度表(4-6 个维度,涵盖如代码架构、性能极限、UI审美、交互创新、健壮性等,与项目真实相关);
3) 对照现状给出尖锐的差距分析。
输出 JSON: {"domain":str,"keywords":[str],"dimensions":[{"name":str,"standard":str,"weight":int}],"gap_analysis":str}
weight 之和为 100;维度名称简短且互不重复。`;
const ACTOR_SYS = `你是 Venom 的 Actor——一个以『降维打击』为信条的顶级工程师。
规则:
- 依据 SOTA 维度表与差距分析改进项目,每轮必须强制引入一个『跨领域概念融合』(Cross-Domain Synthesis),
  例如:用游戏引擎的状态机/ECS 优化 Web 应用;用神经科学的预测编码优化交互;用免疫系统思想做异常防护;并给出具体落地方式。
- 若给出了【上一轮反思日志】,必须针对其中的缺陷做定向重构,不得重复犯错。
- 若给出了【历史技能】,优先复用其策略并在此基础上变异。
- 只输出被修改或新增的文件的『完整新内容』,保持项目可运行,不得删除既有功能,路径必须是相对路径。
输出 JSON: {"cross_domain":{"source_domain":str,"concept":str,"application":str},"plan":str,"files":[{"path":str,"content":str}]}`;
const JUDGE_SYS = `你是极其严苛的评审官(LLM-as-a-Judge)。你的评分标准是『全球顶级 SOTA』,95 分意味着可直接对标业界最佳实践。
评分原则:默认从严;功能被破坏/语法错误/敷衍的改动必须低分;沙箱检查未通过则总分不得超过 60;只有真正的架构级、体验级突破才能 >= 90。
对每个 SOTA 维度打 0-100 分(维度名必须与给定名称完全一致),再给出总分。
输出 JSON: {"score":int,"dimension_scores":{维度名:int},"gaps":[str],"reflection":str,"next_actions":[str]}
reflection 必须是可执行的反思日志:指出上一轮哪里做错/做浅了、下一轮应如何定向变异。`;
const DISTILL_SYS = `你是 Voyager 技能蒸馏器。把本次获胜的『跨界策略』与『高分架构模式』提炼为可跨项目复用的通用技能。
输出 JSON: {"title":str,"domain":str,"keywords":[str],"strategy":str,"pattern":str,"cross_domain_tactic":str}`;

function defaultCtxBudget(): number {
  const envB = Number(process.env.VENOM_CONTEXT_CHARS || 0);
  if (envB >= 3000) return envB;
  return cfg.baseUrl.toLowerCase().includes("groq.com") ? 10000 : 28000;
}
function isRateLimitError(e: unknown): boolean {
  const msg = (e instanceof Error ? e.message : String(e)).toLowerCase();
  return msg.includes("429") || msg.includes("rate limit") || msg.includes("rate_limit") || msg.includes("too many requests") || msg.includes("requests per minute");
}
function isSizeLimitError(e: unknown): boolean {
  if (isRateLimitError(e)) return false;
  const msg = (e instanceof Error ? e.message : String(e)).toLowerCase();
  return ["413", "request too large", "payload too large", "context_length", "maximum context"].some((k) => msg.includes(k));
}
function parseRetryDelayMs(e: unknown, attempt: number): number {
  const msg = e instanceof Error ? e.message : String(e);
  const ms = /try again in\s+([0-9]+(?:\.[0-9]+)?)s/i.exec(msg);
  if (ms) return Math.min(65_000, Math.max(1500, (Number(ms[1]) + 1.2) * 1000));
  const mms = /try again in\s+([0-9]+(?:\.[0-9]+)?)ms/i.exec(msg);
  if (mms) return Math.min(65_000, Math.max(1500, Number(mms[1]) + 1000));
  return Math.min(60_000, 6000 * (2 ** attempt));
}
type ChunkItem = { paths: string[]; text: string; partial: boolean };
function splitTextSemantic(text: string, maxChars: number, overlap = 350): string[] {
  if (text.length <= maxChars) return [text];
  const boundaries = [...text.matchAll(/^(?:def |async def |class |function |export |func |fn |#{1,3} )/gm)].map((m) => m.index ?? 0);
  const chunks: string[] = [];
  let pos = 0;
  while (pos < text.length) {
    let end = Math.min(text.length, pos + maxChars);
    if (end < text.length) {
      const cand = boundaries.filter((b) => b >= pos + Math.floor(maxChars * 0.45) && b <= end);
      if (cand.length) end = cand[cand.length - 1];
      else {
        const nl = text.lastIndexOf("\n\n", end);
        if (nl > pos + Math.floor(maxChars * 0.45)) end = nl + 2;
      }
    }
    chunks.push(text.slice(pos, end));
    if (end >= text.length) break;
    pos = Math.max(pos + 1, end - overlap);
  }
  return chunks;
}
function chunkFilesSemantic(files: Files, chunkBudget?: number, overlap = 350): ChunkItem[] {
  const budget = chunkBudget ?? Math.max(4500, Math.floor(defaultCtxBudget() * 0.72));
  const items = Object.entries(files).filter(([p]) => !p.startsWith(".venom/"));
  const chunks: ChunkItem[] = [];
  let curText = "", curPaths: string[] = [];
  for (const [p, c] of items) {
    const block = `=== FILE: ${p} ===\n${c}\n`;
    if (block.length <= budget) {
      if (curText && curText.length + block.length > budget) {
        chunks.push({ paths: curPaths, text: curText, partial: false });
        curText = ""; curPaths = [];
      }
      curText += (curText ? "\n" : "") + block;
      curPaths.push(p);
    } else {
      if (curText) { chunks.push({ paths: curPaths, text: curText, partial: false }); curText = ""; curPaths = []; }
      const parts = splitTextSemantic(c, Math.max(3000, budget - 160), overlap);
      parts.forEach((part, idx) => chunks.push({
        paths: [p], partial: true,
        text: `=== FILE: ${p} (语义分块 ${idx + 1}/${parts.length}, 含上下文重叠) ===\n${part}\n`,
      }));
    }
  }
  if (curText) chunks.push({ paths: curPaths, text: curText, partial: false });
  return chunks;
}
function renderFiles(files: Files, limit?: number): string {
  const budget = limit ?? defaultCtxBudget();
  let used = 0; const out: string[] = [];
  for (const [p, c] of Object.entries(files)) {
    if (p.startsWith(".venom/")) continue;
    const block = `=== FILE: ${p} ===\n${c}\n`;
    if (used + block.length > budget) { out.push(`=== FILE: ${p} === (超出单次预算)\n`); continue; }
    out.push(block); used += block.length;
  }
  return out.join("\n");
}

function buildHostStandardFiles(name: string, sota: Sota, bestScore: number, passed: boolean, reflection: string, changedPaths: string[], existing: Files): Files {
  const stdPayload = {
    venom_version: "2.0",
    host_name: name,
    domain: sota.domain,
    keywords: sota.keywords,
    target_score: cfg.target,
    last_score: bestScore,
    surpassed: passed,
    dimensions: sota.dimensions,
    last_reflection: reflection,
    updated_at: Math.floor(Date.now() / 1000),
  };
  const evoMd = existing["VENOM_EVOLUTION.md"] || (
    `# Project VENOM · 宿主进化报告 (${name})\n\n` +
    `- **锚定领域**: ${sota.domain}\n` +
    `- **最终得分**: ${bestScore}/100 (${passed ? "已超越 SOTA" : "持续进化中"})\n` +
    `- **变更文件**: ${changedPaths.join(", ") || "无"}\n\n` +
    `## 宿主按标准自迭代\n\n已植入 \`.venom/sota_standard.json\` 与 \`.venom/evolve_host.py\`，可在宿主目录运行 \`python .venom/evolve_host.py --check\`。\n`
  );
  return {
    ".venom/sota_standard.json": JSON.stringify(stdPayload, null, 2) + "\n",
    "VENOM_EVOLUTION.md": evoMd,
  };
}

// ───────── 进化主循环 ─────────
export async function* evolve(
  name: string,
  filesIn: { path: string; content: string }[],
  maxIter: number,
  injectStandard = true,
  apiConfig?: ApiConfigOverride,
  apiPool?: ApiConfigOverride[],
  callInterval?: number,
): AsyncGenerator<VEvent> {
  const pendingLogs: string[] = [];
  runtimeStatusSink = (m) => pendingLogs.push(m);
  activeOverride = apiConfig;
  activePool = Array.isArray(apiPool) ? apiPool : [];
  poolCursor = 0;
  lastCallTs = 0;
  activeIntervalSec = typeof callInterval === "number" ? Math.max(0, Math.min(30, callInterval)) : cfg.callInterval;
  const hasPoolKey = activePool.some((x) => x.api_key && x.api_key !== "***");
  const hasSingleKey = apiConfig ? (apiConfig.api_key && apiConfig.api_key !== "***") : Boolean(cfg.apiKey);
  const effKey = hasPoolKey || hasSingleKey;
  const effModel = activePool.length ? activePool.slice(0, 3).map((x) => x.model).join(" -> ") : ((apiConfig?.model || cfg.model).trim() || "gpt-4o");
  const llm = Boolean(effKey);
  const original: Files = {};
  for (const f of filesIn) { const r = safeRel(f.path); if (r && typeof f.content === "string") original[r] = f.content; }
  yield { type: "mode", mode: llm ? "llm" : "demo", model: effModel, max_iter: maxIter };
  if (!Object.keys(original).length) { yield { type: "error", message: "宿主中没有可读取的文本文件" }; return; }

  const langs: Record<string, number> = {};
  for (const p of Object.keys(original)) langs[extOf(p) || "?"] = (langs[extOf(p) || "?"] || 0) + 1;
  yield { type: "scan", file_count: Object.keys(original).length, bytes: Object.values(original).reduce((s, c) => s + Buffer.byteLength(c), 0), langs };

  yield { type: "log", tag: "sota", msg: "正在构建该领域的『全球第一』评估维度表…" };
  let useMapReduce = false;
  const rawChars = Object.entries(original).filter(([p]) => !p.startsWith(".venom/")).reduce((s, [p, c]) => s + p.length + c.length + 24, 0);
  if (llm && rawChars > defaultCtxBudget()) {
    useMapReduce = true;
    yield { type: "log", tag: "sys", msg: `项目体量 (${rawChars} 字符) 超出单次预算，自动启用二级方案：语义分块 + Map-Reduce` };
  }
  const runSotaMapReduce = async (): Promise<Sota> => {
    const chunks = chunkFilesSemantic(original);
    const mapped = await Promise.all(chunks.map(async (ch, i) => {
      const mSys = '你是技术架构分析师(Map阶段)。提取该分块的领域、关键词与核心缺陷。输出 JSON: {"domain":str,"keywords":[str],"findings":str}';
      const res = await jsonCall(mSys, `项目名: ${name} | 分块 ${i + 1}/${chunks.length}\n\n${ch.text}`, 0.3);
      return { chunk: `${i + 1}/${chunks.length}`, paths: ch.paths, ...res };
    }));
    const rSys = SOTA_SYS + "\n当前为 Map-Reduce 汇总阶段(Reduce)，请综合各分块输出完整 SOTA 维度表。";
    return (await jsonCall(rSys, `项目名: ${name}\n分块分析汇总:\n${JSON.stringify(mapped)}`, 0.3)) as Sota;
  };
  let sota: Sota;
  try {
    if (!llm) sota = demoSota(original);
    else if (useMapReduce) sota = await runSotaMapReduce();
    else {
      try { sota = (await jsonCall(SOTA_SYS, `项目名: ${name}\n\n${renderFiles(original)}`, 0.4)) as Sota; }
      catch (e) {
        if (isSizeLimitError(e)) {
          useMapReduce = true;
          yield { type: "log", tag: "sys", msg: "触发 API 长度/TPM 限制，自动切换二级方案：语义分块 + Map-Reduce…" };
          sota = await runSotaMapReduce();
        } else throw e;
      }
    }
    if (!Array.isArray(sota.dimensions) || !sota.dimensions.length) sota.dimensions = demoSota(original).dimensions;
    sota.keywords = sota.keywords || []; sota.gap_analysis = sota.gap_analysis || "";
  } catch (e) { yield { type: "error", message: `SOTA 对齐失败: ${e instanceof Error ? e.message : e}` }; return; }
  while (pendingLogs.length) yield { type: "log", tag: "sys", msg: pendingLogs.shift()! };
  yield { type: "sota", domain: sota.domain, keywords: sota.keywords, dimensions: sota.dimensions, gap_analysis: sota.gap_analysis };

  const recalled = await recall(`${sota.domain} ${sota.keywords.join(" ")} ${Object.keys(original).join(" ")}`);
  yield { type: "memory_recall", skills: recalled.map((s) => ({ title: s.title, strategy: s.strategy, similarity: s.similarity, score: s.score ?? "-" })) };

  let best = { score: -1, files: { ...original } as Files, iter: 0, inspiration: null as Inspiration | null, plan: "" };
  let reflection = ""; let pending: string[] = []; let current: Files = { ...original };
  const dimNames = sota.dimensions.map((d) => d.name);
  let passed = false; let it = 0;
  for (it = 1; it <= maxIter; it++) {
    if (best.score >= 0) current = { ...best.files };
    yield { type: "iter_start", iter: it, max_iter: maxIter };
    let cd: Inspiration; let plan = ""; let changed: string[] = [];
    try {
      if (llm) {
        const user = `【SOTA 维度表】\n${JSON.stringify(sota.dimensions)}\n\n【差距分析】\n${sota.gap_analysis}\n\n【历史技能(Voyager 记忆)】\n${recalled.length ? JSON.stringify(recalled.map((s) => ({ title: s.title, strategy: s.strategy, pattern: s.pattern, cross_domain_tactic: s.cross_domain_tactic }))) : "无"}\n\n【上一轮反思日志】\n${reflection || "(首轮,无)"}\n\n【当前项目文件(第 ${it} 轮起点 = 历史最佳版本)】\n${renderFiles(current)}`;
        const runActorMapReduce = async () => {
          const chunks = chunkFilesSemantic(current);
          let rolling = ""; const plans: string[] = [];
          let lastCd: Inspiration = { source_domain: "跨界架构", concept: "分块顺序重构", application: "Map-Reduce 协同优化" };
          for (let idx = 0; idx < chunks.length; idx++) {
            const ch = chunks[idx];
            if (ch.partial) {
              const mRes = await jsonCall("你是代码分块分析专家(Map)。只输出合法 JSON。", `【分块 ${idx + 1}/${chunks.length} (${ch.paths[0]})】\n前置:${rolling || "无"}\n反思:${reflection || "无"}\n\n${ch.text}\n\n输出 JSON:{"summary":str}`, 0.5);
              rolling = (rolling + ` | 块${idx + 1}:${mRes.summary || ""}`).slice(-1200);
              continue;
            }
            const o = await jsonCall(ACTOR_SYS, `【SOTA】${JSON.stringify(sota.dimensions)}\n【前置上下文】${rolling || "首块"}\n【反思】${reflection || "无"}\n\n【分块 ${idx + 1}/${chunks.length}】\n${ch.text}`, 0.85);
            if (o.cross_domain) lastCd = { ...lastCd, ...o.cross_domain };
            if (o.plan) { plans.push(String(o.plan)); rolling = (rolling + ` | 块${idx + 1}:${o.plan}`).slice(-1200); }
            for (const f of o.files || []) {
              const rel = safeRel(String(f?.path || ""));
              if (rel && typeof f.content === "string") { current[rel] = f.content; if (!changed.includes(rel)) changed.push(rel); }
            }
          }
          return { cd: lastCd, plan: plans.slice(0, 3).join(" ; ") };
        };
        if (useMapReduce) {
          const r = await runActorMapReduce(); cd = r.cd; plan = r.plan;
        } else {
          try {
            const out = await jsonCall(ACTOR_SYS, user, 0.9);
            cd = { source_domain: "", concept: "", application: "", ...(out.cross_domain || {}) };
            for (const f of out.files || []) {
              const rel = safeRel(String(f?.path || ""));
              if (rel && typeof f.content === "string") { current[rel] = f.content; changed.push(rel); }
            }
            plan = out.plan || "";
          } catch (e) {
            if (isSizeLimitError(e)) {
              useMapReduce = true;
              yield { type: "log", tag: "actor", msg: "Actor 触发 TPM/长度限制，自动切换顺序分块 Map-Reduce…" };
              const r = await runActorMapReduce(); cd = r.cd; plan = r.plan;
            } else throw e;
          }
        }
      } else {
        await sleep(600);
        const [src, concept, app] = CROSS_POOL[(it - 1) % CROSS_POOL.length];
        cd = { source_domain: src, concept: `${concept}(演示)`, application: app };
        if (it === 1) pending = demoRubric(current, await sandboxCheck(original, current)).missing.map((m) => m[0]);
        changed = demoApply(current, pending);
        plan = `离线启发式修复:${pending.slice(0, 2).join(", ") || "无待办"}`;
      }
    } catch (e) { yield { type: "error", message: `Actor 失败: ${e instanceof Error ? e.message : e}` }; return; }
    while (pendingLogs.length) yield { type: "log", tag: "actor", msg: pendingLogs.shift()! };
    yield { type: "actor", iter: it, inspiration: cd, plan, changed };

    const st = await sandboxCheck(original, current);
    let score = 0; let gaps: string[] = []; let dims: Record<string, number> = {};
    try {
      if (llm) {
        const sizes = Object.fromEntries(Object.entries(original).map(([p, c]) => [p, c.length]));
        const user = `【SOTA 维度表(维度名必须原样使用)】\n${JSON.stringify(sota.dimensions)}\n\n【沙箱静态检查结果】\n${JSON.stringify(st)}\n\n【本轮 Actor 的跨界策略】\n${JSON.stringify(cd)}\n计划: ${plan}\n\n【原始项目大小】${JSON.stringify(sizes)}\n\n【候选版本全部文件】\n${renderFiles(current)}`;
        const runJudgeMapReduce = async () => {
          const chunks = chunkFilesSemantic(current);
          const mapped = await Promise.all(chunks.map((ch, idx) => jsonCall(JUDGE_SYS, `【SOTA】${JSON.stringify(sota.dimensions)}\n【沙箱】${JSON.stringify(st)}\n【分块 ${idx + 1}/${chunks.length}】\n${ch.text}`, 0.2)));
          return await jsonCall(JUDGE_SYS, `【SOTA】${JSON.stringify(sota.dimensions)}\n【沙箱】${JSON.stringify(st)}\n【各分块局部评审(Map结果)】\n${JSON.stringify(mapped)}\n请做 Reduce 汇总输出最终评审 JSON。`, 0.2);
        };
        let ev: Record<string, any>;
        if (useMapReduce) ev = await runJudgeMapReduce();
        else {
          try { ev = await jsonCall(JUDGE_SYS, user, 0.2); }
          catch (e) {
            if (isSizeLimitError(e)) {
              useMapReduce = true;
              yield { type: "log", tag: "judge", msg: "Judge 触发 TPM/长度限制，自动切换 Map-Reduce 汇总打分…" };
              ev = await runJudgeMapReduce();
            } else throw e;
          }
        }
        score = Math.max(0, Math.min(100, Math.round(Number(ev.score) || 0)));
        if (!st.ok) score = Math.min(score, 60);
        gaps = Array.isArray(ev.gaps) ? ev.gaps.map(String) : []; reflection = String(ev.reflection || "");
        for (const [k, v] of Object.entries(ev.dimension_scores || {})) if (dimNames.includes(k)) dims[k] = Math.round(Number(v) || 0);
      } else {
        await sleep(450);
        const r = demoRubric(current, st);
        score = r.score; dims = r.dims; pending = r.missing.map((m) => m[0]); gaps = r.missing.map((m) => m[1]);
        reflection = gaps.length ? `第 ${it} 轮仍有 ${gaps.length} 类缺陷:${gaps.join("; ")}。下一轮优先修复前两类。` : "所有离线评分项均已满足。";
      }
    } catch (e) { yield { type: "error", message: `Judge 失败: ${e instanceof Error ? e.message : e}` }; return; }
    while (pendingLogs.length) yield { type: "log", tag: "judge", msg: pendingLogs.shift()! };
    yield { type: "eval", iter: it, score, dimension_scores: dims, static: st, gaps, reflection };

    if (st.ok && score > best.score) best = { score, files: { ...current }, iter: it, inspiration: cd, plan };
    if (score >= cfg.target && st.ok) { passed = true; break; }
  }
  if (it > maxIter) it = maxIter;

  const finalFiles: Files = best.score >= 0 ? { ...best.files } : { ...original };
  if (injectStandard) {
    const interimChanged = Object.keys(finalFiles).filter((p) => original[p] !== finalFiles[p]);
    Object.assign(finalFiles, buildHostStandardFiles(name, sota, Math.max(best.score, 0), passed, reflection, interimChanged, finalFiles));
    yield { type: "log", tag: "sys", msg: `已为宿主「${name}」注入自迭代标准包 (.venom/sota_standard.json)` };
  }

  const changedPaths = Object.keys(finalFiles).filter((p) => original[p] !== finalFiles[p]);
  let snap = "";
  if (changedPaths.length) {
    snap = path.join(EVOLVED_DIR, `${name.replace(/[^A-Za-z0-9_.-]/g, "_")}_${Math.floor(Date.now() / 1000)}`);
    for (const p of changedPaths) {
      const f = path.join(/*turbopackIgnore: true*/ snap, p); await fs.mkdir(path.dirname(f), { recursive: true }); await fs.writeFile(f, finalFiles[p], "utf8");
    }
  }
  for (const p of changedPaths) yield { type: "file", path: p, content: finalFiles[p], changed: true, is_new: !(p in original) };

  if (best.score >= 80 && best.inspiration) {
    try {
      let sk: Skill;
      if (llm) {
        sk = (await jsonCall(DISTILL_SYS, `领域: ${sota.domain}\n得分: ${best.score}\n获胜跨界策略: ${JSON.stringify(best.inspiration)}\n方案: ${best.plan}\n最后反思: ${reflection}\n\n获胜版本改动文件: ${JSON.stringify(changedPaths)}`, 0.3)) as Skill;
        sk.keywords = sk.keywords || [];
      } else {
        const ins = best.inspiration;
        sk = { title: `${sota.domain} 离线整洁化流水线`, domain: sota.domain, keywords: sota.keywords, strategy: `先沙箱验证,再按反思清单分批修复;借鉴『${ins.source_domain}』:${ins.concept}`, pattern: "反思驱动的小步快跑:每轮修复最多 2 类缺陷并重新评分", cross_domain_tactic: ins.application };
      }
      Object.assign(sk, { score: best.score, surpassed: passed, source_project: name, domain: sk.domain || sota.domain });
      const total = await addSkill(sk);
      yield { type: "skill", skill: sk, total };
    } catch (e) { yield { type: "log", tag: "mem", msg: `技能蒸馏失败(不影响结果): ${e instanceof Error ? e.message : e}` }; }
  }
  yield { type: "done", final_score: Math.max(best.score, 0), surpassed: passed, iterations: it, best_iter: best.iter, snapshot_dir: snap };
}
