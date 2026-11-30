#!/usr/bin/env python3
"""
Project VENOM · 进化大脑 v4.0 (venom_brain.py)
==============================================
纯 Python 标准库实现（零 pip install 依赖，开箱即用，适合 GitHub / Docker / Render 部署）。
核心算法：
  1. SOTA Benchmark Anchoring（领域维度锚定与差距诊断）
  2. UCB1 Cross-Domain Bandit（跨领域灵感多臂老虎机探索与利用）
  3. Tree-of-Thoughts (ToT) + Reflexion（多假设推演 + 反思驱动定向变异 + 停滞逃逸范式跃迁）
  4. AlphaCodium Sandbox + Security Guard（真实落盘编译/语法/括号/HTML/防偷懒/安全审计）
  5. Voyager Episodic Memory（余弦相似度技能蒸馏与跨项目反哺）
  6. Multi-Profile Custom AI API Manager（支持新增/切换/删除/实测多个自定义 AI API 接口）
"""
from __future__ import annotations

import difflib
import hashlib
import http.server
import json
import math
import os
import py_compile
import re
import shutil
import socketserver
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Iterator, Optional

ROOT = Path(__file__).parent.resolve()
DATA_DIR = ROOT / "venom_data"
MEMORY_FILE = DATA_DIR / "memory.json"
PROFILES_FILE = DATA_DIR / "api_profiles.json"
EVOLVED_DIR = DATA_DIR / "evolved"
ENV_FILE = ROOT / ".env"
DATA_DIR.mkdir(exist_ok=True)
EVOLVED_DIR.mkdir(exist_ok=True)


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    try:
        for raw in path.read_text("utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip().strip('"').strip("'")
            if k and k not in os.environ:
                os.environ[k] = v
    except Exception:
        pass


_load_dotenv(ENV_FILE)


def normalize_base_url(raw: Optional[str]) -> str:
    u = (raw or "").strip().rstrip("/")
    if u.endswith("/chat/completions"):
        u = u[: -len("/chat/completions")].rstrip("/")
    return u or "https://api.openai.com/v1"


def detect_protocol(base_url: str, model: str, explicit: str = "auto") -> str:
    if explicit in ("openai", "gemini", "anthropic"):
        return explicit
    u = (base_url or "").lower()
    m = (model or "").lower()
    if "generativelanguage.googleapis.com" in u and "/openai" not in u:
        return "gemini"
    if "api.anthropic.com" in u:
        return "anthropic"
    if m.startswith("gemini") and "googleapis.com" in u and "/openai" not in u:
        return "gemini"
    return "openai"


def mask_key(k: str) -> str:
    if not k:
        return ""
    if len(k) <= 10:
        return "*" * len(k)
    return f"{k[:6]}...{k[-4:]}"


# ════════════════════════════════════════════════════════════════
# 运行时配置与多接口管理器 (Custom AI API Profiles)
# ════════════════════════════════════════════════════════════════
class RuntimeConfig:
    def __init__(self) -> None:
        self.api_key: str = os.getenv("OPENAI_API_KEY", "").strip()
        self.base_url: str = normalize_base_url(os.getenv("BASE_URL") or os.getenv("OPENAI_BASE_URL"))
        self.model: str = os.getenv("VENOM_MODEL", "gpt-4o").strip() or "gpt-4o"
        self.max_iter: int = max(1, min(10, int(os.getenv("VENOM_MAX_ITER", "5"))))
        self.target: int = max(60, min(100, int(os.getenv("VENOM_TARGET", "95"))))
        self.temperature: float = max(0.0, min(1.2, float(os.getenv("VENOM_TEMPERATURE", "0.8"))))
        self.timeout: int = max(30, min(300, int(os.getenv("VENOM_TIMEOUT", "180"))))
        self.call_interval: float = max(0.0, min(30.0, float(os.getenv("VENOM_CALL_INTERVAL", "3.0"))))
        self.protocol: str = os.getenv("VENOM_PROTOCOL", "auto").strip() or "auto"
        self.active_profile_id: str = ""

    def to_public(self) -> dict[str, Any]:
        return {
            "has_api_key": bool(self.api_key),
            "api_key_masked": mask_key(self.api_key),
            "base_url": self.base_url,
            "model": self.model,
            "max_iter": self.max_iter,
            "target": self.target,
            "temperature": self.temperature,
            "timeout": self.timeout,
            "call_interval": self.call_interval,
            "protocol": self.protocol,
            "active_profile_id": self.active_profile_id,
        }

    def save_dotenv(self) -> None:
        lines = [
            "# Project VENOM 运行时配置",
            f"OPENAI_API_KEY={self.api_key}",
            f"BASE_URL={self.base_url}",
            f"VENOM_MODEL={self.model}",
            f"VENOM_MAX_ITER={self.max_iter}",
            f"VENOM_TARGET={self.target}",
            f"VENOM_TEMPERATURE={self.temperature}",
            f"VENOM_TIMEOUT={self.timeout}",
            f"VENOM_CALL_INTERVAL={self.call_interval}",
        ]
        ENV_FILE.write_text("\n".join(lines) + "\n", "utf-8")


CFG = RuntimeConfig()


class ApiProfileStore:
    """持久化管理多个自定义 AI API 接口配置。"""

    def __init__(self, path: Path = PROFILES_FILE) -> None:
        self.path = path
        self.profiles: list[dict[str, Any]] = []
        self._load()

    def _load(self) -> None:
        if self.path.exists():
            try:
                raw = json.loads(self.path.read_text("utf-8"))
                if isinstance(raw, list):
                    self.profiles = [x for x in raw if x.get("id") != "default"]
                elif isinstance(raw, dict):
                    self.profiles = [x for x in raw.get("profiles", []) if x.get("id") != "default"]
                    self.active_profile_id = raw.get("active_id", "")
                    if self.active_profile_id == "default":
                        self.active_profile_id = ""
            except Exception:
                self.profiles = []
        if self.profiles and not any(x["id"] == CFG.active_profile_id for x in self.profiles):
            self.activate(self.profiles[0]["id"])

    def _flush(self) -> None:
        self.path.write_text(json.dumps(self.profiles, ensure_ascii=False, indent=2), "utf-8")

    def list_public(self) -> list[dict[str, Any]]:
        out = []
        for p in self.profiles:
            out.append(
                {
                    "id": p["id"],
                    "name": p["name"],
                    "base_url": p.get("base_url", ""),
                    "has_api_key": bool(p.get("api_key")),
                    "api_key_masked": mask_key(p.get("api_key", "")),
                    "protocol": p.get("protocol", "auto"),
                    "model": p.get("model", "gpt-4o"),
                    "temperature": p.get("temperature", 0.8),
                    "timeout": p.get("timeout", 180),
                    "active": p["id"] == CFG.active_profile_id,
                }
            )
        return out

    def upsert(self, data: dict[str, Any]) -> dict[str, Any]:
        pid = str(data.get("id") or "").strip() or f"api_{uuid.uuid4().hex[:8]}"
        existing = next((x for x in self.profiles if x["id"] == pid), None)
        raw_key = data.get("api_key")
        if raw_key is not None and str(raw_key).strip() != "***":
            api_key = str(raw_key).strip()
        else:
            api_key = existing.get("api_key", "") if existing else ""

        item = {
            "id": pid,
            "name": str(data.get("name") or f"自定义接口 ({data.get('model') or 'gpt-4o'})").strip(),
            "base_url": normalize_base_url(str(data.get("base_url") or "")),
            "api_key": api_key,
            "protocol": str(data.get("protocol") or "auto").strip() or "auto",
            "model": str(data.get("model") or "gpt-4o").strip() or "gpt-4o",
            "temperature": max(0.0, min(1.2, float(data.get("temperature", 0.8)))),
            "timeout": max(30, min(300, int(data.get("timeout", 180)))),
            "created_at": existing.get("created_at", int(time.time())) if existing else int(time.time()),
        }
        self.profiles = [x for x in self.profiles if x["id"] != pid] + [item]
        self._flush()
        if data.get("activate", True):
            self.activate(pid)
        return item

    def activate(self, pid: str) -> Optional[dict[str, Any]]:
        target = next((x for x in self.profiles if x["id"] == pid), None)
        if not target:
            return None
        CFG.active_profile_id = pid
        CFG.api_key = target.get("api_key", "")
        CFG.base_url = normalize_base_url(target.get("base_url", ""))
        CFG.protocol = target.get("protocol", "auto")
        CFG.model = target.get("model", "gpt-4o")
        CFG.temperature = float(target.get("temperature", 0.8))
        CFG.timeout = int(target.get("timeout", 180))
        CFG.save_dotenv()
        return target

    def delete(self, pid: str) -> bool:
        before = len(self.profiles)
        self.profiles = [x for x in self.profiles if x["id"] != pid]
        if len(self.profiles) == before:
            return False
        self._flush()
        if CFG.active_profile_id == pid:
            if self.profiles:
                self.activate(self.profiles[0]["id"])
            else:
                CFG.active_profile_id = ""
                CFG.api_key = ""
        return True

    def get_raw(self, pid: str) -> Optional[dict[str, Any]]:
        return next((x for x in self.profiles if x["id"] == pid), None)


PROFILES = ApiProfileStore()


# ════════════════════════════════════════════════════════════════
# 工具函数
# ════════════════════════════════════════════════════════════════
def ext_of(path: str) -> str:
    return path.rsplit(".", 1)[-1].lower() if "." in path.rsplit("/", 1)[-1] else ""


def safe_rel(path: str) -> Optional[str]:
    p = path.replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    if not p or p.startswith("/") or ".." in p.split("/") or re.match(r"^[A-Za-z]:", p):
        return None
    return p


def extract_json(text: str) -> dict:
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t, flags=re.S)
    try:
        return json.loads(t)
    except Exception:
        pass
    s, e = t.find("{"), t.rfind("}")
    if s >= 0 and e > s:
        return json.loads(t[s : e + 1])
    raise ValueError("LLM 未返回合法 JSON")


def diff_stats(old: str, new: str) -> dict[str, int]:
    if old == new:
        return {"added": 0, "removed": 0}
    added = removed = 0
    for line in difflib.ndiff(old.splitlines(), new.splitlines()):
        if line.startswith("+ "):
            added += 1
        elif line.startswith("- "):
            removed += 1
    return {"added": added, "removed": removed}


# ════════════════════════════════════════════════════════════════
# 零依赖 LLM 客户端
# ════════════════════════════════════════════════════════════════
class LLM:
    def __init__(self) -> None:
        self.on_status: Any = None
        self.override: Optional[dict[str, Any]] = None
        self.pool: list[dict[str, Any]] = []
        self.pool_cursor: int = 0
        self.call_interval: float = CFG.call_interval
        self._last_call_ts: float = 0.0

    @property
    def enabled(self) -> bool:
        if any(ep.get("api_key") for ep in self.pool):
            return True
        if self.override and self.override.get("api_key"):
            return True
        return bool(CFG.api_key)

    def _notify(self, msg: str) -> None:
        if callable(self.on_status):
            try:
                self.on_status(msg)
            except Exception:
                pass

    def _raw_post(self, url: str, headers: dict[str, str], payload: dict[str, Any], timeout: int) -> dict[str, Any]:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", "User-Agent": "ProjectVenom/4.1", **headers}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as ex:
            ra = ex.headers.get("Retry-After") if ex.headers else None
            body = ex.read().decode("utf-8", errors="replace")[:300]
            ra_note = f" (try again in {ra}s)" if ra and ra.replace(".", "", 1).isdigit() else ""
            raise RuntimeError(f"HTTP {ex.code}{ra_note} [{url}]: {body}") from ex
        except urllib.error.URLError as ex:
            raise RuntimeError(f"网络连接失败 [{url}]: {ex.reason}") from ex

    def _call_endpoint(self, ep: dict[str, Any], system: str, user: str, temperature: float, json_mode: bool, max_tokens: int | None = None) -> str:
        base = normalize_base_url(ep.get("base_url"))
        key = str(ep.get("api_key") or "").strip()
        model = str(ep.get("model") or "gpt-4o").strip()
        proto = detect_protocol(base, model, str(ep.get("protocol") or "auto"))

        if proto == "gemini":
            root = base.rstrip("/")
            if "/v1beta" not in root and "/v1" not in root:
                root += "/v1beta"
            url = f"{root}/models/{urllib.parse.quote(model, safe='.-_:')}:generateContent?key={urllib.parse.quote(key, safe='')}"
            gen_cfg: dict[str, Any] = {"temperature": temperature}
            if json_mode:
                gen_cfg["responseMimeType"] = "application/json"
            if max_tokens:
                gen_cfg["maxOutputTokens"] = max_tokens
            payload: dict[str, Any] = {
                "contents": [{"role": "user", "parts": [{"text": user}]}],
                "generationConfig": gen_cfg,
            }
            if system:
                payload["systemInstruction"] = {"parts": [{"text": system}]}
            j = self._raw_post(url, {}, payload, timeout=int(ep.get("timeout") or CFG.timeout))
            parts = j.get("candidates", [{}])[0].get("content", {}).get("parts", [])
            return "".join(str(pt.get("text", "")) for pt in parts)

        if proto == "anthropic":
            root = base.rstrip("/")
            if not root.endswith("/v1"):
                root += "/v1"
            url = f"{root}/messages"
            payload = {
                "model": model,
                "max_tokens": max_tokens or 4096,
                "temperature": min(1.0, temperature),
                "system": system,
                "messages": [{"role": "user", "content": user}],
            }
            j = self._raw_post(url, {"x-api-key": key, "anthropic-version": "2023-06-01"}, payload, timeout=int(ep.get("timeout") or CFG.timeout))
            blocks = j.get("content", [])
            return "".join(str(b.get("text", "")) for b in blocks if b.get("type") == "text")

        # OpenAI compatible
        url = f"{base}/chat/completions"
        payload = {
            "model": model,
            "temperature": temperature,
            "messages": [
                {"role": "system", "content": system} if system else None,
                {"role": "user", "content": user},
            ],
        }
        payload["messages"] = [m for m in payload["messages"] if m is not None]
        if max_tokens:
            payload["max_tokens"] = max_tokens
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        j = self._raw_post(url, {"Authorization": f"Bearer {key}"}, payload, timeout=int(ep.get("timeout") or CFG.timeout))
        return j.get("choices", [{}])[0].get("message", {}).get("content") or ""

    def ping(self, base_url: Optional[str] = None, api_key: Optional[str] = None, model: Optional[str] = None, protocol: str = "auto") -> dict[str, Any]:
        k = (api_key if api_key is not None else CFG.api_key).strip()
        u = normalize_base_url(base_url if base_url is not None else CFG.base_url)
        m = (model if model is not None else CFG.model).strip() or "gpt-4o"
        p = detect_protocol(u, m, protocol)
        if not k:
            return {"ok": False, "protocol": p, "error": "未填写 API 密钥"}
        t0 = time.perf_counter()
        reply = self._call_endpoint(
            {"base_url": u, "api_key": k, "model": m, "protocol": p, "timeout": 25},
            system="",
            user="Reply with OK",
            temperature=0,
            json_mode=False,
            max_tokens=16,
        ).strip()
        ms = int((time.perf_counter() - t0) * 1000)
        return {"ok": True, "latency_ms": ms, "model": m, "protocol": p, "base_url": u, "reply": reply[:40]}

    def json_call(self, system: str, user: str, temperature: float = 0.7, retries: int = 4) -> dict:
        # 1. 构造轮询队列：优先使用前端传入的 API 调用组合 (pool)
        candidates: list[dict[str, Any]] = []
        valid_pool = [ep for ep in self.pool if str(ep.get("api_key") or "").strip()]
        if valid_pool:
            start = self.pool_cursor % len(valid_pool)
            self.pool_cursor = (self.pool_cursor + 1) % len(valid_pool)
            ordered = valid_pool[start:] + valid_pool[:start]
            for ep in ordered:
                candidates.append({
                    "name": str(ep.get("name") or "组合接口"),
                    "base_url": normalize_base_url(ep.get("base_url") or CFG.base_url),
                    "api_key": str(ep.get("api_key") or "").strip(),
                    "model": str(ep.get("model") or CFG.model).strip() or "gpt-4o",
                    "protocol": str(ep.get("protocol") or "auto"),
                    "timeout": int(ep.get("timeout") or CFG.timeout),
                })
        else:
            ov = self.override or {}
            primary_key = str(ov.get("api_key") or CFG.api_key).strip()
            primary_url = normalize_base_url(ov.get("base_url") or CFG.base_url)
            primary_model = str(ov.get("model") or CFG.model).strip() or "gpt-4o"
            primary_proto = str(ov.get("protocol") or CFG.protocol or "auto")
            if primary_key:
                candidates.append({"name": str(ov.get("name") or "当前接口"), "base_url": primary_url, "api_key": primary_key, "model": primary_model, "protocol": primary_proto, "timeout": int(ov.get("timeout") or CFG.timeout)})

        for p in PROFILES.profiles:
            k = (p.get("api_key") or "").strip()
            u = normalize_base_url(p.get("base_url"))
            m = p.get("model", CFG.model)
            if k and not any(c["api_key"] == k and c["base_url"] == u and c["model"] == m for c in candidates):
                candidates.append({"name": p.get("name", "备用接口"), "base_url": u, "api_key": k, "model": m, "protocol": p.get("protocol", "auto"), "timeout": int(p.get("timeout") or CFG.timeout)})

        if not candidates:
            raise RuntimeError("未配置 API 密钥")

        # 2. 强制执行 API 调用间隔（防止高频连续触发 TPM/RPM）
        interval = max(0.0, float(self.call_interval))
        if self._last_call_ts > 0 and interval > 0:
            wait_sec = interval - (time.monotonic() - self._last_call_ts)
            if wait_sec > 0.05:
                self._notify(f"⏱ 接口间隔保护等待 {wait_sec:.1f}s…")
                time.sleep(wait_sec)

        last: Exception | None = None
        for c_idx, ep in enumerate(candidates):
            if c_idx == 0:
                self._notify(f"📡 正在调用「{ep['name']}」({ep['model']})…")
            else:
                self._notify(f"🔄 接口受限/异常，自动切换组合中的下一个接口「{ep['name']} ({ep['model']})」…")
            max_tries = 2 if len(candidates) > 1 else (retries + 1)
            for attempt in range(max_tries):
                try:
                    self._last_call_ts = time.monotonic()
                    content = self._call_endpoint(
                        ep,
                        system=system + "\n\n你必须只输出一个合法 JSON 对象,不要输出任何其他文字。",
                        user=user,
                        temperature=temperature,
                        json_mode=(attempt == 0),
                    )
                    return extract_json(content)
                except Exception as ex:  # noqa: BLE001
                    last = ex
                    if is_size_limit_error(ex):
                        # 单次包体超限（413/context_length），立即上抛给 Map-Reduce 分块处理
                        raise RuntimeError(f"LLM 调用失败: {ex}") from ex
                    if is_rate_limit_error(ex):
                        delay = parse_retry_delay(ex, attempt)
                        self._notify(f"触发 TPM/RPM 速率限制，智能冷却 {delay:.1f}s 后自动续跑（不影响输出）…")
                        time.sleep(delay)
                    else:
                        time.sleep(min(10.0, 1.5 * (attempt + 1)))
        raise RuntimeError(f"LLM 调用失败: {last}")


# ════════════════════════════════════════════════════════════════
# UCB1 跨界策略多臂老虎机 (Adaptive Cross-Domain Bandit)
# ════════════════════════════════════════════════════════════════
CROSS_POOL = [
    ("游戏引擎", "有限状态机 + 脏标记(Dirty Flag)", "把散落的布尔标志与条件分支收敛为显式状态与单向更新,只重算变化部分"),
    ("神经科学", "预测编码 / 赫布学习", "为交互与缓存引入『预期 vs 实际』误差驱动更新,高频路径自动变快"),
    ("免疫系统", "克隆选择 + 免疫记忆", "对异常输入做早期识别与隔离,把失败样本沉淀为后续的快速防线"),
    ("分布式系统", "不可变日志 + CRDT", "把状态变更表达为可回放的事件,使撤销、同步、调试天然成立"),
    ("编译器理论", "SSA 与常量折叠", "消除重复计算与隐式副作用,让数据流清晰可推理"),
    ("信息论", "最小描述长度 (MDL) 压缩", "消除冗余抽象与胶水代码，以最小信息熵表达核心业务逻辑"),
]


class UCB1Bandit:
    """用 UCB1 算法在跨领域策略池中平衡探索(Exploration)与利用(Exploitation)。"""

    def __init__(self, arms: list[tuple[str, str, str]]) -> None:
        self.arms = arms
        self.counts = [0] * len(arms)
        self.rewards = [0.0] * len(arms)
        self.total = 0

    def select(self, exclude_indices: set[int] | None = None) -> tuple[int, tuple[str, str, str]]:
        excl = exclude_indices or set()
        candidates = [i for i in range(len(self.arms)) if i not in excl] or list(range(len(self.arms)))
        for i in candidates:
            if self.counts[i] == 0:
                return i, self.arms[i]
        best_i, best_ucb = candidates[0], -1.0
        for i in candidates:
            avg = self.rewards[i] / self.counts[i]
            bonus = math.sqrt(2.0 * math.log(max(1, self.total)) / self.counts[i])
            val = avg + bonus
            if val > best_ucb:
                best_ucb, best_i = val, i
        return best_i, self.arms[best_i]

    def update(self, idx: int, delta_score: float) -> None:
        self.counts[idx] += 1
        self.total += 1
        norm = max(0.0, min(1.0, (delta_score + 10.0) / 30.0))
        self.rewards[idx] += norm


# ════════════════════════════════════════════════════════════════
# 情景记忆库 (Voyager 式技能库)
# ════════════════════════════════════════════════════════════════
DIM = 256


def embed(text: str) -> list[float]:
    vec = [0.0] * DIM
    toks = re.findall(r"[A-Za-z_][A-Za-z0-9_]{1,}|[\u4e00-\u9fff]{1,2}", text.lower())
    for t in toks:
        h = int(hashlib.md5(t.encode()).hexdigest(), 16)
        vec[h % DIM] += 1.0
    n = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / n for v in vec]


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


class SkillMemory:
    def __init__(self, path: Path = MEMORY_FILE) -> None:
        self.path = path
        self.skills: list[dict] = []
        if path.exists():
            try:
                self.skills = json.loads(path.read_text("utf-8"))
            except Exception:
                self.skills = []

    def _flush(self) -> None:
        self.path.write_text(json.dumps(self.skills, ensure_ascii=False, indent=1), "utf-8")

    def recall(self, query: str, k: int = 3, min_sim: float = 0.12) -> list[dict]:
        q = embed(query)
        scored = [(cosine(q, s["vector"]), s) for s in self.skills]
        scored.sort(key=lambda x: (x[0], x[1].get("score", 0)), reverse=True)
        return [
            {**{kk: vv for kk, vv in s.items() if kk != "vector"}, "similarity": round(sim, 3)}
            for sim, s in scored[:k]
            if sim >= min_sim
        ]

    def add(self, skill: dict) -> int:
        text = " ".join([skill["title"], skill["domain"], " ".join(skill.get("keywords", [])), skill["strategy"]])
        skill = {**skill, "vector": embed(text), "created_at": int(time.time())}
        self.skills = [s for s in self.skills if s["title"] != skill["title"]] + [skill]
        self._flush()
        return len(self.skills)


# ════════════════════════════════════════════════════════════════
# 沙箱 / 静态检查 + 防偷懒与安全审计
# ════════════════════════════════════════════════════════════════
class _TagBalance(HTMLParser):
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}

    def __init__(self) -> None:
        super().__init__()
        self.stack: list[str] = []
        self.errors: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag not in self.VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if tag in self.VOID:
            return
        if tag in self.stack:
            while self.stack and self.stack[-1] != tag:
                self.errors.append(f"<{self.stack.pop()}> 未闭合")
            self.stack.pop()
        else:
            self.errors.append(f"多余的 </{tag}>")


def bracket_balance(code: str) -> bool:
    code = re.sub(r"(\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`|//[^\n]*|/\*.*?\*/)", "", code, flags=re.S)
    pairs, st = {")": "(", "]": "[", "}": "{"}, []
    for ch in code:
        if ch in "([{":
            st.append(ch)
        elif ch in ")]}":
            if not st or st.pop() != pairs[ch]:
                return False
    return not st


LAZY_STUB_RE = re.compile(
    r"(?://|#)\s*(?:\.\.\.\s*(?:rest|existing|remaining)\s+code|TODO:\s*implement|省略其余代码)",
    re.I,
)


def sandbox_check(original: dict[str, str], candidate: dict[str, str]) -> dict:
    issues: list[str] = []
    checks: set[str] = set()
    has_node = shutil.which("node") is not None
    with tempfile.TemporaryDirectory(prefix="venom_sbx_") as tmp:
        for path, content in candidate.items():
            rel = safe_rel(path)
            if rel is None:
                issues.append(f"{path}: 非法路径")
                continue
            if not content.strip():
                issues.append(f"{path}: 内容为空")
                continue
            f = Path(tmp) / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(content, "utf-8")
            e = ext_of(rel)
            try:
                if e == "py":
                    checks.add("py_compile")
                    py_compile.compile(str(f), doraise=True)
                elif e == "json":
                    checks.add("json.loads")
                    json.loads(content)
                elif e in ("js", "mjs", "cjs") and has_node:
                    checks.add("node --check")
                    r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True, timeout=20)
                    if r.returncode != 0:
                        issues.append(f"{path}: {r.stderr.strip().splitlines()[-1][:120] if r.stderr.strip() else 'JS 语法错误'}")
                elif e in ("html", "htm"):
                    checks.add("html-balance")
                    p = _TagBalance()
                    p.feed(content)
                    errs = p.errors + [f"<{t}> 未闭合" for t in p.stack if t not in ("html", "body", "head", "p", "li")]
                    if errs:
                        issues.append(f"{path}: {errs[0]}")
                elif e in ("ts", "tsx", "jsx", "css", "scss", "go", "rs", "java", "c", "cpp", "h", "hpp", "php", "kt", "swift"):
                    checks.add("bracket-balance")
                    if not bracket_balance(content):
                        issues.append(f"{path}: 括号不平衡")
            except py_compile.PyCompileError as ex:
                issues.append(f"{path}: Python 语法错误 {str(ex).strip().splitlines()[-1][:120]}")
            except json.JSONDecodeError as ex:
                issues.append(f"{path}: JSON 非法 ({ex.msg})")
            except Exception as ex:  # noqa: BLE001
                issues.append(f"{path}: 检查异常 {ex}")

    for path, content in candidate.items():
        old = original.get(path, "")
        if old and len(old) > 400 and len(content) < len(old) * 0.4:
            issues.append(f"{path}: 内容缩水 {100 - int(len(content) * 100 / len(old))}%,疑似删除功能")
        if LAZY_STUB_RE.search(content) and not LAZY_STUB_RE.search(old):
            checks.add("anti-stub")
            issues.append(f"{path}: 检测到偷懒省略占位符,必须输出完整可运行代码")

    return {"ok": not issues, "issues": issues[:8], "checks": sorted(checks) or ["非空检查"]}


# ════════════════════════════════════════════════════════════════
# 离线演示模式
# ════════════════════════════════════════════════════════════════
LANG_NAMES = {"py": "Python", "js": "JavaScript", "ts": "TypeScript", "tsx": "React/TSX", "jsx": "React/JSX", "html": "HTML/Web", "css": "CSS", "go": "Go", "rs": "Rust", "java": "Java", "md": "文档", "json": "配置"}
CODE_EXT = {"py", "js", "mjs", "ts", "tsx", "jsx", "css", "go", "rs", "java", "c", "cpp", "h", "php", "kt", "swift"}


def demo_sota(files: dict[str, str]) -> dict:
    langs: dict[str, int] = {}
    for p in files:
        langs[ext_of(p)] = langs.get(ext_of(p), 0) + 1
    main = max(langs, key=lambda k: langs[k]) if langs else "txt"
    names = LANG_NAMES.get(main, main.upper())
    return {
        "domain": f"{names} 项目",
        "keywords": [names, "可读性", "健壮性", "可维护性"],
        "dimensions": [
            {"name": "静态正确性", "standard": "全部文件通过语法/结构检查,零破坏", "weight": 25},
            {"name": "代码整洁度", "standard": "无行尾空白、统一文件结尾", "weight": 25},
            {"name": "可读性文档", "standard": "每个源码文件头部含模块概览与导出清单", "weight": 15},
            {"name": "Web 基础规范", "standard": "HTML 含 lang / charset / viewport", "weight": 10},
            {"name": "进化可追溯", "standard": "产出 VENOM_EVOLUTION.md 变更报告", "weight": 15},
            {"name": "非破坏性", "standard": "不得缩水/删除既有功能", "weight": 10},
        ],
        "gap_analysis": "【离线演示模式】未配置 API Key，使用启发式规则代替 LLM 对齐。\n在右上角「API 接口管理」新增或激活大模型接口后，将启用 UCB1 + ToT + Reflexion 全自动跨界进化。",
    }


def _demo_rubric(original: dict[str, str], cand: dict[str, str], static: dict) -> dict:
    code = [p for p in cand if ext_of(p) in CODE_EXT and not p.startswith(".venom/")]
    html = [p for p in cand if ext_of(p) in ("html", "htm")]
    ws = all(not re.search(r"[ \t]+$", c, re.M) for p, c in cand.items() if ext_of(p) != "md")
    nl = all(c.endswith("\n") for c in cand.values())
    hdr = all("Venom" in c[:600] for p, c in cand.items() if p in code and ext_of(p) != "css") if code else True
    web = all(re.search(r"<html[^>]*\blang=", cand[p], re.I) and "charset" in cand[p].lower() and 'name="viewport"' in cand[p] for p in html) if html else True
    rep = "VENOM_EVOLUTION.md" in cand
    shrink = not any("缩水" in i for i in static["issues"])
    items = {
        "ws": (ws, 15, "存在行尾空白"),
        "nl": (nl, 10, "存在文件缺少结尾换行"),
        "hdr": (hdr, 15, "源码文件缺少模块概览头"),
        "web": (web, 10, "HTML 缺少 lang/charset/viewport"),
        "rep": (rep, 15, "缺少 VENOM_EVOLUTION.md 变更报告"),
    }
    score = (25 if static["ok"] else 0) + (10 if shrink else 0)
    dims = {
        "静态正确性": 100 if static["ok"] else 30,
        "代码整洁度": (50 if ws else 0) + (50 if nl else 0),
        "可读性文档": 100 if hdr else 20,
        "Web 基础规范": 100 if web else 20,
        "进化可追溯": 100 if rep else 0,
        "非破坏性": 100 if shrink else 20,
    }
    missing = []
    for k, (ok, pts, why) in items.items():
        if ok:
            score += pts
        else:
            missing.append((k, why))
    return {"score": min(score if static["ok"] else min(score, 60), 100), "dims": dims, "missing": missing}


def demo_apply(cand: dict[str, str], missing_keys: list[str]) -> list[str]:
    changed: set[str] = set()
    for key in missing_keys[:2]:
        for p, c in list(cand.items()):
            if p.startswith(".venom/"):
                continue
            e = ext_of(p)
            new = c
            if key == "ws" and e != "md":
                new = re.sub(r"[ \t]+$", "", c, flags=re.M)
            elif key == "nl":
                new = c if c.endswith("\n") else c + "\n"
            elif key == "hdr" and e in CODE_EXT and e != "css" and "Venom" not in c[:600]:
                fns = re.findall(r"(?:def|function|class|func|fn)\s+([A-Za-z_][A-Za-z0-9_]*)", c)[:8]
                note = f"模块概览(Venom 自动生成): {p}; 含 {len(c.splitlines())} 行" + (f"; 主要符号: {', '.join(fns)}" if fns else "")
                if e == "py":
                    lines = c.split("\n")
                    i = 0
                    while i < len(lines) and (lines[i].startswith("#!") or re.match(r"#.*coding[:=]", lines[i])):
                        i += 1
                    new = "\n".join(lines[:i] + [f'"""{note}"""'] + lines[i:])
                else:
                    new = f"/** {note} */\n" + c
            elif key == "web" and e in ("html", "htm"):
                new = c
                if not re.search(r"<html[^>]*\blang=", new, re.I):
                    new = re.sub(r"<html", '<html lang="en"', new, count=1, flags=re.I)
                if "charset" not in new.lower():
                    new = re.sub(r"(<head[^>]*>)", r'\1\n<meta charset="UTF-8">', new, count=1, flags=re.I) if re.search(r"<head[^>]*>", new, re.I) else '<meta charset="UTF-8">\n' + new
                if 'name="viewport"' not in new:
                    new = re.sub(r"(<head[^>]*>)", r'\1\n<meta name="viewport" content="width=device-width, initial-scale=1">', new, count=1, flags=re.I) if re.search(r"<head[^>]*>", new, re.I) else '<meta name="viewport" content="width=device-width, initial-scale=1">\n' + new
            elif key == "rep":
                continue
            if new != c:
                cand[p] = new
                changed.add(p)
        if key == "rep" and "VENOM_EVOLUTION.md" not in cand:
            cand["VENOM_EVOLUTION.md"] = "# Venom 进化报告\n\n本文件由离线演示模式生成。配置 API Key 后,Venom 将调用 LLM 做真正的跨界重构。\n"
            changed.add("VENOM_EVOLUTION.md")
    return sorted(changed)


# ════════════════════════════════════════════════════════════════
# 宿主寄生标准包 (.venom/sota_standard.json + .venom/evolve_host.py)
# ════════════════════════════════════════════════════════════════
HOST_SYMBIOTE_SCRIPT = '''#!/usr/bin/env python3
"""
Venom Symbiote · 宿主自迭代引擎 (.venom/evolve_host.py，零第三方依赖)
"""
from __future__ import annotations

import argparse
import json
import os
import py_compile
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STD_FILE = Path(__file__).resolve().parent / "sota_standard.json"
BACKUP_DIR = ROOT / ".venom_backup"
SKIP_DIRS = {".git", ".venom", ".venom_backup", "node_modules", ".next", "dist", "build", "__pycache__", "venv", ".venv"}
CODE_EXT = {"py", "js", "mjs", "ts", "tsx", "jsx", "css", "html", "htm", "json"}


def load_standard() -> dict:
    if STD_FILE.exists():
        return json.loads(STD_FILE.read_text("utf-8"))
    return {"domain": "Unknown", "target_score": 95, "dimensions": []}


def scan_files() -> dict[str, str]:
    files: dict[str, str] = {}
    for p in ROOT.rglob("*"):
        if not p.is_file():
            continue
        rel = p.relative_to(ROOT).as_posix()
        if any(part in SKIP_DIRS or part.startswith(".") for part in Path(rel).parts):
            continue
        ext = p.suffix.lstrip(".").lower()
        if ext not in CODE_EXT and p.name not in {"README.md", "VENOM_EVOLUTION.md"}:
            continue
        try:
            text = p.read_text("utf-8")
            if "\\x00" not in text and len(text) <= 120_000:
                files[rel] = text
        except Exception:
            pass
    return files


def check_syntax(files: dict[str, str]) -> list[str]:
    issues: list[str] = []
    has_node = shutil.which("node") is not None
    for rel, content in files.items():
        ext = rel.rsplit(".", 1)[-1].lower() if "." in rel else ""
        full = ROOT / rel
        if ext == "py":
            try:
                py_compile.compile(str(full), doraise=True)
            except py_compile.PyCompileError as ex:
                issues.append(f"{rel}: {ex}")
        elif ext == "json":
            try:
                json.loads(content)
            except json.JSONDecodeError as ex:
                issues.append(f"{rel}: JSON 非法 ({ex.msg})")
        elif ext in {"js", "mjs", "cjs"} and has_node:
            r = subprocess.run(["node", "--check", str(full)], capture_output=True, text=True)
            if r.returncode != 0:
                issues.append(f"{rel}: {r.stderr.strip().splitlines()[-1] if r.stderr else 'JS 语法错误'}")
    return issues


def heuristic_audit(files: dict[str, str], syntax_issues: list[str]) -> tuple[int, list[str]]:
    gaps: list[str] = []
    score = 100
    if syntax_issues:
        score -= 40
        gaps.extend(syntax_issues)
    ws_bad = [p for p, c in files.items() if not p.endswith(".md") and re.search(r"[ \\t]+$", c, re.M)]
    if ws_bad:
        score -= 15
        gaps.append(f"存在行尾空白: {', '.join(ws_bad[:5])}")
    nl_bad = [p for p, c in files.items() if not c.endswith("\\n")]
    if nl_bad:
        score -= 10
        gaps.append(f"缺少结尾换行: {', '.join(nl_bad[:5])}")
    if "VENOM_EVOLUTION.md" not in files:
        score -= 10
        gaps.append("缺少 VENOM_EVOLUTION.md")
    return max(0, score), gaps


def backup_and_write(rel: str, content: str) -> None:
    src = ROOT / rel
    if src.exists():
        dst = BACKUP_DIR / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
    src.write_text(content, "utf-8")


def llm_iterate(std: dict, files: dict[str, str], gaps: list[str]) -> list[str]:
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        changed: list[str] = []
        for rel, c in files.items():
            new = c
            if not rel.endswith(".md"):
                new = re.sub(r"[ \\t]+$", "", new, flags=re.M)
            if not new.endswith("\\n"):
                new += "\\n"
            if new != c:
                backup_and_write(rel, new)
                changed.append(rel)
        return changed

    base_url = (os.getenv("BASE_URL") or "https://api.openai.com/v1").strip().rstrip("/")
    if base_url.endswith("/chat/completions"):
        base_url = base_url[: -len("/chat/completions")].rstrip("/")
    model = os.getenv("VENOM_MODEL", "gpt-4o")
    snapshot = "\\n".join(f"=== FILE: {p} ===\\n{c}" for p, c in list(files.items())[:20])[:45000]
    prompt = (
        f"SOTA 标准: {json.dumps(std.get('dimensions', []), ensure_ascii=False)}\\n"
        f"当前差距: {json.dumps(gaps, ensure_ascii=False)}\\n\\n"
        f"项目文件:\\n{snapshot}\\n\\n"
        "请按 SOTA 标准修复差距并做架构优化，输出 JSON: {\\"files\\":[{\\"path\\":str,\\"content\\":str}],\\"summary\\":str}"
    )
    req = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=json.dumps({
            "model": model,
            "temperature": 0.5,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": "你是宿主自迭代引擎，只输出合法 JSON 对象，保持所有功能完整。"},
                {"role": "user", "content": prompt},
            ],
        }).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=180) as resp:
        j = json.loads(resp.read().decode("utf-8"))
    data = json.loads(j["choices"][0]["message"]["content"])
    changed = []
    for item in data.get("files", []):
        rel = str(item.get("path", "")).replace("\\\\", "/").lstrip("./")
        content = item.get("content")
        if rel and not rel.startswith("/") and ".." not in rel.split("/") and isinstance(content, str):
            backup_and_write(rel, content)
            changed.append(rel)
    return changed


def main() -> int:
    parser = argparse.ArgumentParser(description="Venom 宿主按标准自迭代引擎")
    parser.add_argument("--check", action="store_true", help="仅检查不修改文件")
    args = parser.parse_args()

    std = load_standard()
    files = scan_files()
    syntax_issues = check_syntax(files)
    score, gaps = heuristic_audit(files, syntax_issues)
    print(f"[Venom Symbiote] 领域: {std.get('domain')} | 当前基础分: {score}/100 | 目标: {std.get('target_score', 95)}")
    if gaps:
        for g in gaps:
            print(f"  - {g}")
    if args.check:
        return 0 if not syntax_issues else 1

    changed = llm_iterate(std, files, gaps)
    std["last_self_iteration"] = int(time.time())
    std["last_score"] = score
    STD_FILE.write_text(json.dumps(std, ensure_ascii=False, indent=2) + "\\n", "utf-8")
    print(f"[Venom Symbiote] 自迭代完成，更新文件 {len(changed)} 个: {changed}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
'''


def build_host_standard_files(
    name: str,
    sota: dict,
    best_score: int,
    passed: bool,
    reflection: str,
    changed_paths: list[str],
    existing: dict[str, str],
) -> dict[str, str]:
    std_payload = {
        "venom_version": "4.0",
        "host_name": name,
        "domain": sota.get("domain", ""),
        "keywords": sota.get("keywords", []),
        "target_score": CFG.target,
        "last_score": best_score,
        "surpassed": passed,
        "dimensions": sota.get("dimensions", []),
        "last_reflection": reflection,
        "updated_at": int(time.time()),
    }
    evo_md = existing.get("VENOM_EVOLUTION.md") or (
        f"# Project VENOM · 宿主进化报告 ({name})\n\n"
        f"- **锚定领域**: {sota.get('domain', '-')}\n"
        f"- **最终得分**: {best_score}/100 ({'已超越 SOTA' if passed else '持续进化中'})\n"
        f"- **变更文件**: {', '.join(changed_paths) or '无'}\n\n"
        f"## 宿主按标准自迭代命令\n\n"
        f"```cmd\n"
        f"python .venom\\evolve_host.py --check\n"
        f"python .venom\\evolve_host.py\n"
        f"```\n"
    )
    return {
        ".venom/sota_standard.json": json.dumps(std_payload, ensure_ascii=False, indent=2) + "\n",
        ".venom/evolve_host.py": HOST_SYMBIOTE_SCRIPT,
        "VENOM_EVOLUTION.md": evo_md,
    }


# ════════════════════════════════════════════════════════════════
# 进化引擎 v4.0 (UCB1 Bandit + Tree-of-Thoughts + Reflexion)
# ════════════════════════════════════════════════════════════════
def default_ctx_budget() -> int:
    env_b = os.getenv("VENOM_CONTEXT_CHARS")
    if env_b and env_b.isdigit():
        return max(3000, int(env_b))
    return 10000 if "groq.com" in (CFG.base_url or "").lower() else 28000


def is_rate_limit_error(ex: Exception) -> bool:
    msg = str(ex).lower()
    return "429" in msg or "rate limit" in msg or "rate_limit" in msg or "too many requests" in msg or "requests per minute" in msg


def is_size_limit_error(ex: Exception) -> bool:
    if is_rate_limit_error(ex):
        return False
    msg = str(ex).lower()
    return any(k in msg for k in ("413", "request too large", "payload too large", "context_length", "maximum context"))


def parse_retry_delay(ex: Exception, attempt: int) -> float:
    msg = str(ex)
    m_s = re.search(r"try again in\s+([0-9]+(?:\.[0-9]+)?)s", msg, re.I)
    if m_s:
        return min(65.0, max(1.5, float(m_s.group(1)) + 1.2))
    m_ms = re.search(r"try again in\s+([0-9]+(?:\.[0-9]+)?)ms", msg, re.I)
    if m_ms:
        return min(65.0, max(1.5, float(m_ms.group(1)) / 1000.0 + 1.0))
    return min(60.0, 6.0 * (2 ** attempt))


BOUNDARY_RE = re.compile(r"(?m)^(?:def |async def |class |function |export |func |fn |#{1,3} )")


def split_text_semantic(text: str, max_chars: int, overlap: int = 350) -> list[str]:
    """按自然边界（函数/类/章节/空行）+ 重叠分块，避免切断上下文。"""
    if len(text) <= max_chars:
        return [text]
    boundaries = [m.start() for m in BOUNDARY_RE.finditer(text)]
    chunks: list[str] = []
    pos = 0
    n = len(text)
    while pos < n:
        end = min(n, pos + max_chars)
        if end < n:
            # 优先在自然边界切分
            cand = [b for b in boundaries if pos + int(max_chars * 0.45) <= b <= end]
            if cand:
                end = cand[-1]
            else:
                nl = text.rfind("\n\n", pos + int(max_chars * 0.45), end)
                if nl > pos:
                    end = nl + 2
                else:
                    nl1 = text.rfind("\n", pos + int(max_chars * 0.5), end)
                    if nl1 > pos:
                        end = nl1 + 1
        chunks.append(text[pos:end])
        if end >= n:
            break
        pos = max(pos + 1, end - overlap)
    return chunks


def chunk_files_semantic(files: dict[str, str], chunk_budget: int | None = None, overlap: int = 350) -> list[dict[str, Any]]:
    """将项目文件按文件/语义边界拆分为多个安全大小的 Chunk。"""
    budget = chunk_budget if chunk_budget is not None else max(4500, int(default_ctx_budget() * 0.72))
    items = [(p, c) for p, c in files.items() if not p.startswith(".venom/")]
    chunks: list[dict[str, Any]] = []
    cur_text = ""
    cur_paths: list[str] = []

    for p, c in items:
        block = f"=== FILE: {p} ===\n{c}\n"
        if len(block) <= budget:
            if cur_text and len(cur_text) + len(block) > budget:
                chunks.append({"paths": cur_paths, "text": cur_text, "partial": False})
                cur_text, cur_paths = "", []
            cur_text += ("\n" if cur_text else "") + block
            cur_paths.append(p)
        else:
            if cur_text:
                chunks.append({"paths": cur_paths, "text": cur_text, "partial": False})
                cur_text, cur_paths = "", []
            parts = split_text_semantic(c, max(3000, budget - 160), overlap=overlap)
            for idx, part in enumerate(parts, 1):
                chunks.append({
                    "paths": [p],
                    "partial": True,
                    "part_info": f"{idx}/{len(parts)}",
                    "text": f"=== FILE: {p} (语义分块 {idx}/{len(parts)}, 含上下文重叠) ===\n{part}\n",
                })
    if cur_text:
        chunks.append({"paths": cur_paths, "text": cur_text, "partial": False})
    return chunks


def render_files(files: dict[str, str], limit: int | None = None) -> str:
    budget = limit if limit is not None else default_ctx_budget()
    out, used = [], 0
    for p, c in files.items():
        if p.startswith(".venom/"):
            continue
        block = f"=== FILE: {p} ===\n{c}\n"
        if used + len(block) > budget:
            out.append(f"=== FILE: {p} === (超出单次预算)\n")
            continue
        out.append(block)
        used += len(block)
    return "\n".join(out)


SOTA_SYS = """你是全球顶级技术评审委员会主席。给定一个本地项目的文件快照,你要:
1) 提炼领域与关键词;2) 构建该领域『全球第一(SOTA)』的评估维度表(4-6 个维度,涵盖如代码架构、性能极限、UI审美、交互创新、健壮性等,与项目真实相关);
3) 对照现状给出尖锐的差距分析。
输出 JSON: {"domain":str,"keywords":[str],"dimensions":[{"name":str,"standard":str,"weight":int}],"gap_analysis":str}
weight 之和为 100;维度名称简短且互不重复。"""

ACTOR_SYS = """你是 Venom 的 Actor——一个采用 Tree-of-Thoughts (ToT) 与跨领域降维打击的顶级架构师。
规则:
1) 先在心中推演 2 个候选重构假设 (hypotheses)，选择收益最高、风险最低的一个落地。
2) 必须结合系统分配的【UCB1 推荐跨界策略】或自行引入更优的『跨领域概念融合』。
3) 若给出了【上一轮反思日志】，必须精准修复其中指出的所有扣分点。
4) 若触发【停滞逃逸 · 范式跃迁】，必须放弃局部微调，进行模块抽象/状态流/性能架构级跃迁。
5) 只输出被修改或新增文件的『完整新内容』，严禁省略占位符，保持功能完整且可运行，路径必须是相对路径。
输出 JSON: {"hypotheses":[str],"selected_hypothesis":str,"cross_domain":{"source_domain":str,"concept":str,"application":str},"plan":str,"files":[{"path":str,"content":str}]}"""

JUDGE_SYS = """你是极其严苛的评审官(LLM-as-a-Judge)。你的评分标准是『全球顶级 SOTA』,95 分意味着可直接对标业界最佳实践。
评分原则:默认从严;功能被破坏/语法错误/敷衍改动/出现省略占位符必须低分;沙箱检查未通过则总分不得超过 60;只有真正的架构级、体验级突破才能 >= 90。
对每个 SOTA 维度打 0-100 分(维度名必须与给定名称完全一致),再给出总分。
输出 JSON: {"score":int,"dimension_scores":{维度名:int},"gaps":[str],"reflection":str,"next_actions":[str]}"""

DISTILL_SYS = """你是 Voyager 技能蒸馏器。把本次获胜的『跨界策略』与『高分架构模式』提炼为可跨项目复用的通用技能。
输出 JSON: {"title":str,"domain":str,"keywords":[str],"strategy":str,"pattern":str,"cross_domain_tactic":str}"""


class VenomBrain:
    def __init__(self) -> None:
        self.llm = LLM()
        self.memory = SkillMemory()

    @property
    def mode(self) -> str:
        return "llm" if self.llm.enabled else "demo"

    def evolve(self, name: str, files_in: list[dict], max_iter: int, inject_standard: bool = True) -> Iterator[dict]:
        _pending_logs: list[str] = []
        self.llm.on_status = _pending_logs.append
        original = {safe_rel(f["path"]): f["content"] for f in files_in if safe_rel(f["path"])}
        active_model = " -> ".join(str(x.get("model")) for x in self.llm.pool[:3]) if self.llm.pool else str((self.llm.override or {}).get("model") or CFG.model)
        yield {"type": "mode", "mode": self.mode, "model": active_model, "max_iter": max_iter}
        if not original:
            yield {"type": "error", "message": "宿主中没有可读取的文本文件"}
            return

        langs: dict[str, int] = {}
        for p in original:
            langs[ext_of(p) or "?"] = langs.get(ext_of(p) or "?", 0) + 1
        yield {"type": "scan", "file_count": len(original), "bytes": sum(len(c.encode()) for c in original.values()), "langs": langs}

        yield {"type": "log", "tag": "sota", "msg": "正在构建该领域的『全球第一』评估维度表…"}
        use_mapreduce = False
        raw_total_chars = sum(len(c) + len(p) + 24 for p, c in original.items() if not p.startswith(".venom/"))
        if self.llm.enabled and raw_total_chars > default_ctx_budget():
            use_mapreduce = True
            yield {"type": "log", "tag": "sys", "msg": f"项目体量 ({raw_total_chars} 字符) 超出单次预算，自动启用二级方案：语义分块 + Map-Reduce"}

        def run_sota_mapreduce() -> dict:
            chunks = chunk_files_semantic(original)
            mapped = []
            for idx, ch in enumerate(chunks, 1):
                m_sys = "你是技术架构分析师(Map阶段)。提取该代码分块的领域、关键词、核心功能与缺陷。输出 JSON: {\"domain\":str,\"keywords\":[str],\"findings\":str}"
                res = self.llm.json_call(m_sys, f"项目名: {name} | 分块 {idx}/{len(chunks)}\n\n{ch['text']}", 0.3)
                mapped.append({"chunk": f"{idx}/{len(chunks)}", "paths": ch["paths"], **res})
            r_sys = SOTA_SYS + "\n当前为 Map-Reduce 汇总阶段(Reduce)，请综合各分块分析输出完整 SOTA 维度表。"
            return self.llm.json_call(r_sys, f"项目名: {name}\n分块分析汇总:\n{json.dumps(mapped, ensure_ascii=False)}", 0.3)

        try:
            if not self.llm.enabled:
                sota = demo_sota(original)
            elif use_mapreduce:
                sota = run_sota_mapreduce()
            else:
                try:
                    sota = self.llm.json_call(SOTA_SYS, f"项目名: {name}\n\n{render_files(original)}", 0.4)
                except Exception as ex:  # noqa: BLE001
                    if is_size_limit_error(ex):
                        use_mapreduce = True
                        yield {"type": "log", "tag": "sys", "msg": "触发 API 长度/TPM 限制，自动切换二级方案：语义分块 + Map-Reduce…"}
                        sota = run_sota_mapreduce()
                    else:
                        raise
            sota["dimensions"] = sota.get("dimensions") or demo_sota(original)["dimensions"]
        except Exception as ex:  # noqa: BLE001
            yield {"type": "error", "message": f"SOTA 对齐失败: {ex}"}
            return
        while _pending_logs:
            yield {"type": "log", "tag": "sys", "msg": _pending_logs.pop(0)}
        yield {"type": "sota", **{k: sota.get(k) for k in ("domain", "keywords", "dimensions", "gap_analysis")}}

        query = f"{sota.get('domain', '')} {' '.join(sota.get('keywords', []))} {' '.join(original.keys())}"
        recalled = self.memory.recall(query)
        yield {
            "type": "memory_recall",
            "skills": [{"title": s["title"], "strategy": s["strategy"], "similarity": s["similarity"], "score": s.get("score", "-")} for s in recalled],
        }

        bandit = UCB1Bandit(CROSS_POOL)
        best = {"score": -1, "files": dict(original), "iter": 0, "inspiration": None, "plan": ""}
        reflection = ""
        pending_keys: list[str] = []
        current = dict(original)
        dim_names = [d["name"] for d in sota["dimensions"]]
        passed = False
        stagnation = 0
        tried_arms: set[int] = set()
        it = 0

        for it in range(1, max_iter + 1):
            if best["score"] >= 0:
                current = dict(best["files"])
            paradigm_shift = stagnation >= 2
            arm_idx, (arm_src, arm_concept, arm_app) = bandit.select(tried_arms if paradigm_shift else None)
            tried_arms.add(arm_idx)

            if paradigm_shift:
                yield {"type": "log", "tag": "actor", "msg": f"连续 {stagnation} 轮停滞 → UCB1 切换至「{arm_src}」并触发架构范式跃迁！"}
            yield {"type": "iter_start", "iter": it, "max_iter": max_iter, "paradigm_shift": paradigm_shift}

            hypotheses: list[str] = []
            try:
                if self.llm.enabled:
                    shift_note = (
                        f"\n\n【停滞逃逸 · 范式跃迁】连续 {stagnation} 轮未突破最高分 {best['score']}！必须进行架构级重构。"
                        if paradigm_shift
                        else ""
                    )
                    user = (
                        f"【SOTA 维度表】\n{json.dumps(sota['dimensions'], ensure_ascii=False)}\n\n【差距分析】\n{sota.get('gap_analysis', '')}\n\n"
                        f"【UCB1 推荐跨界策略】{arm_src} · {arm_concept}：{arm_app}\n\n"
                        f"【历史技能(Voyager 记忆)】\n{json.dumps([{k: s[k] for k in ('title', 'strategy', 'pattern', 'cross_domain_tactic') if k in s} for s in recalled], ensure_ascii=False) or '无'}\n\n"
                        f"【上一轮反思日志】\n{reflection or '(首轮,无)'}{shift_note}\n\n"
                        f"【当前项目文件(第 {it} 轮起点 = 历史最佳版本)】\n{render_files(current)}"
                    )
                    temp = min(1.1, CFG.temperature + (0.2 if paradigm_shift else 0.0))

                    def run_actor_mapreduce() -> tuple[dict, list[str], list[str], str]:
                        chunks = chunk_files_semantic(current)
                        rolling_ctx = ""
                        all_hyps: list[str] = []
                        all_changed: list[str] = []
                        plans: list[str] = []
                        last_cd = {"source_domain": arm_src, "concept": arm_concept, "application": arm_app}
                        for idx, ch in enumerate(chunks, 1):
                            if ch.get("partial"):
                                # 超大单文件分块：Map 阶段提出局部补丁建议，防止截断覆盖丢失代码
                                m_usr = (
                                    f"【分块 {idx}/{len(chunks)} (部分文件 {ch['paths'][0]})】\n"
                                    f"【前置上下文】{rolling_ctx or '无'}\n【反思】{reflection or '无'}\n\n{ch['text']}\n\n"
                                    "请针对该分块提出可执行的局部改进摘要，输出 JSON: {\"summary\":str,\"suggestions\":[str]}"
                                )
                                m_res = self.llm.json_call("你是代码分块分析专家(Map)。只输出合法 JSON。", m_usr, temp)
                                rolling_ctx = (rolling_ctx + f" | 块{idx}: " + str(m_res.get("summary", "")))[-1200:]
                                plans.append(f"块{idx}分析: {m_res.get('summary', '')}")
                                continue
                            ch_usr = (
                                f"【SOTA 维度】{json.dumps(sota['dimensions'], ensure_ascii=False)}\n"
                                f"【UCB1 策略】{arm_src} · {arm_concept}：{arm_app}\n"
                                f"【顺序处理前置上下文】{rolling_ctx or '首块'}\n"
                                f"【上一轮反思】{reflection or '无'}{shift_note}\n\n"
                                f"【当前分块 {idx}/{len(chunks)}】\n{ch['text']}"
                            )
                            o = self.llm.json_call(ACTOR_SYS, ch_usr, temp)
                            if o.get("cross_domain"):
                                last_cd = o["cross_domain"]
                            all_hyps.extend([str(h) for h in (o.get("hypotheses") or [])][:2])
                            p_txt = str(o.get("selected_hypothesis") or o.get("plan") or "")
                            if p_txt:
                                plans.append(p_txt)
                                rolling_ctx = (rolling_ctx + f" | 块{idx}: {p_txt}")[-1200:]
                            for f in o.get("files", []):
                                rel = safe_rel(str(f.get("path", "")))
                                if rel and isinstance(f.get("content"), str):
                                    current[rel] = f["content"]
                                    if rel not in all_changed:
                                        all_changed.append(rel)
                        return last_cd, all_hyps[:3], all_changed, " ; ".join(plans[:3])

                    if use_mapreduce:
                        cd, hypotheses, changed, plan = run_actor_mapreduce()
                    else:
                        try:
                            out = self.llm.json_call(ACTOR_SYS, user, temp)
                            cd = out.get("cross_domain") or {"source_domain": arm_src, "concept": arm_concept, "application": arm_app}
                            hypotheses = [str(h) for h in (out.get("hypotheses") or [])][:3]
                            changed = []
                            for f in out.get("files", []):
                                rel = safe_rel(str(f.get("path", "")))
                                if rel and isinstance(f.get("content"), str):
                                    current[rel] = f["content"]
                                    changed.append(rel)
                            plan = out.get("selected_hypothesis") or out.get("plan", "")
                        except Exception as ex:  # noqa: BLE001
                            if is_size_limit_error(ex):
                                use_mapreduce = True
                                yield {"type": "log", "tag": "actor", "msg": "Actor 触发 TPM/长度限制，自动切换顺序分块 Map-Reduce 重构…"}
                                cd, hypotheses, changed, plan = run_actor_mapreduce()
                            else:
                                raise
                else:
                    time.sleep(0.35)
                    cd = {"source_domain": arm_src, "concept": f"{arm_concept}(UCB1)", "application": arm_app}
                    if it == 1:
                        pending_keys = [k for k, _ in _demo_rubric(original, current, sandbox_check(original, current))["missing"]]
                    hypotheses = [
                        f"假设 A：基于 {arm_src} 修复 {', '.join(pending_keys[:2]) or '代码规范'}",
                        "假设 B：全量扫描并补充可追溯文档",
                    ]
                    changed = demo_apply(current, pending_keys)
                    plan = f"ToT 选定假设 A → 修复 {', '.join(pending_keys[:2]) or '无待办'}"
            except Exception as ex:  # noqa: BLE001
                yield {"type": "error", "message": f"Actor 失败: {ex}"}
                return
            while _pending_logs:
                yield {"type": "log", "tag": "actor", "msg": _pending_logs.pop(0)}
            yield {"type": "actor", "iter": it, "inspiration": cd, "plan": plan, "hypotheses": hypotheses, "changed": changed, "paradigm_shift": paradigm_shift}

            static = sandbox_check(original, current)
            try:
                if self.llm.enabled:
                    user = (
                        f"【SOTA 维度表(维度名必须原样使用)】\n{json.dumps(sota['dimensions'], ensure_ascii=False)}\n\n"
                        f"【沙箱静态检查结果】\n{json.dumps(static, ensure_ascii=False)}\n\n"
                        f"【本轮 Actor 的跨界策略】\n{json.dumps(cd, ensure_ascii=False)}\n计划: {plan}\n\n"
                        f"【原始项目大小】{ {p: len(c) for p, c in original.items()} }\n\n【候选版本全部文件】\n{render_files(current)}"
                    )
                    def run_judge_mapreduce() -> dict:
                        chunks = chunk_files_semantic(current)
                        chunk_evals = []
                        for idx, ch in enumerate(chunks, 1):
                            m_usr = (
                                f"【SOTA 维度】{json.dumps(sota['dimensions'], ensure_ascii=False)}\n"
                                f"【沙箱检查】{json.dumps(static, ensure_ascii=False)}\n"
                                f"【评估分块 {idx}/{len(chunks)}】\n{ch['text']}"
                            )
                            chunk_evals.append(self.llm.json_call(JUDGE_SYS, m_usr, 0.2))
                        r_usr = (
                            f"【SOTA 维度(原样使用)】{json.dumps(sota['dimensions'], ensure_ascii=False)}\n"
                            f"【沙箱检查】{json.dumps(static, ensure_ascii=False)}\n"
                            f"【各分块局部评审(Map结果)】\n{json.dumps(chunk_evals, ensure_ascii=False)}\n"
                            "请做 Reduce 汇总，输出最终完整评审 JSON。"
                        )
                        return self.llm.json_call(JUDGE_SYS, r_usr, 0.2)

                    if use_mapreduce:
                        ev = run_judge_mapreduce()
                    else:
                        try:
                            ev = self.llm.json_call(JUDGE_SYS, user, 0.2)
                        except Exception as ex:  # noqa: BLE001
                            if is_size_limit_error(ex):
                                use_mapreduce = True
                                yield {"type": "log", "tag": "judge", "msg": "Judge 触发 TPM/长度限制，自动切换 Map-Reduce 汇总打分…"}
                                ev = run_judge_mapreduce()
                            else:
                                raise
                    score = int(max(0, min(100, float(ev.get("score", 0)))))
                    if not static["ok"]:
                        score = min(score, 60)
                    gaps, reflection = ev.get("gaps", []), ev.get("reflection", "")
                    dims = {k: int(v) for k, v in (ev.get("dimension_scores") or {}).items() if k in dim_names}
                else:
                    time.sleep(0.25)
                    r = _demo_rubric(original, current, static)
                    score, dims = r["score"], r["dims"]
                    pending_keys = [k for k, _ in r["missing"]]
                    gaps = [w for _, w in r["missing"]]
                    reflection = f"第 {it} 轮仍有 {len(gaps)} 类缺陷:{'; '.join(gaps)}。下一轮优先修复前两类。" if gaps else "所有离线评分项均已满足。"
            except Exception as ex:  # noqa: BLE001
                yield {"type": "error", "message": f"Judge 失败: {ex}"}
                return
            while _pending_logs:
                yield {"type": "log", "tag": "judge", "msg": _pending_logs.pop(0)}
            yield {"type": "eval", "iter": it, "score": score, "dimension_scores": dims, "static": static, "gaps": gaps, "reflection": reflection}

            prev_best = best["score"] if best["score"] >= 0 else 50
            bandit.update(arm_idx, score - prev_best if static["ok"] else -10.0)

            if score > best["score"] and static["ok"]:
                best = {"score": score, "files": dict(current), "iter": it, "inspiration": cd, "plan": plan}
                stagnation = 0
            else:
                stagnation += 1

            if score >= CFG.target and static["ok"]:
                passed = True
                break

        final_files = dict(best["files"]) if best["score"] >= 0 else dict(original)
        if inject_standard:
            interim_changed = [p for p, c in final_files.items() if original.get(p) != c]
            std_files = build_host_standard_files(
                name=name,
                sota=sota,
                best_score=max(best["score"], 0),
                passed=passed,
                reflection=reflection,
                changed_paths=interim_changed,
                existing=final_files,
            )
            final_files.update(std_files)
            yield {"type": "log", "tag": "sys", "msg": f"已为宿主「{name}」注入自迭代标准包 (.venom/sota_standard.json + .venom/evolve_host.py)"}

        changed_paths = [p for p, c in final_files.items() if original.get(p) != c]
        snap = EVOLVED_DIR / f"{re.sub(r'[^A-Za-z0-9_.-]', '_', name)}_{int(time.time())}"
        for p in changed_paths:
            f = snap / p
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(final_files[p], "utf-8")
        for p in changed_paths:
            yield {"type": "file", "path": p, "content": final_files[p], "changed": True, "is_new": p not in original, "diff": diff_stats(original.get(p, ""), final_files[p])}

        if best["score"] >= 80 and best["inspiration"]:
            try:
                if self.llm.enabled:
                    sk = self.llm.json_call(
                        DISTILL_SYS,
                        f"领域: {sota.get('domain')}\n得分: {best['score']}\n获胜跨界策略: {json.dumps(best['inspiration'], ensure_ascii=False)}\n方案: {best['plan']}\n最后反思: {reflection}\n\n获胜版本改动文件: {changed_paths}",
                        0.3,
                    )
                else:
                    ins = best["inspiration"]
                    sk = {
                        "title": f"{sota['domain']} UCB1+ToT 进化策略",
                        "domain": sota["domain"],
                        "keywords": sota["keywords"],
                        "strategy": f"UCB1 优选『{ins['source_domain']}』:{ins['concept']}，结合沙箱检验迭代",
                        "pattern": "ToT 双假设推演 + 停滞逃逸范式跃迁",
                        "cross_domain_tactic": ins["application"],
                    }
                sk.update(score=best["score"], surpassed=passed, source_project=name)
                total = self.memory.add(sk)
                yield {"type": "skill", "skill": sk, "total": total}
            except Exception as ex:  # noqa: BLE001
                yield {"type": "log", "tag": "mem", "msg": f"技能蒸馏失败(不影响结果): {ex}"}

        yield {
            "type": "done",
            "final_score": max(best["score"], 0),
            "surpassed": passed,
            "iterations": it,
            "best_iter": best["iter"],
            "snapshot_dir": str(snap) if changed_paths else "",
        }


# ════════════════════════════════════════════════════════════════
# 零依赖多线程 HTTP + SSE 服务器
# ════════════════════════════════════════════════════════════════
brain = VenomBrain()
CORE_SELF_FILES = ["venom_brain.py", "index.html", "README.md"]


class ThreadedHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True


class VenomHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: Any) -> None:
        pass

    def _cors_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def _send_json(self, obj: Any, status: int = 200) -> None:
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self._cors_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or 0)
        raw = self.rfile.read(length) if length > 0 else b"{}"
        return json.loads(raw.decode("utf-8") or "{}")

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self._cors_headers()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            html = (ROOT / "index.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)
        elif path == "/api/health":
            self._send_json(
                {
                    "ok": True,
                    "mode": brain.mode,
                    "model": CFG.model,
                    "max_iter": CFG.max_iter,
                    "target": CFG.target,
                    "memory_count": len(brain.memory.skills),
                    "profile_count": len(PROFILES.profiles),
                }
            )
        elif path == "/api/config":
            self._send_json(CFG.to_public())
        elif path == "/api/profiles":
            self._send_json({"profiles": PROFILES.list_public(), "active_id": CFG.active_profile_id})
        elif path == "/api/memory":
            self._send_json([{k: v for k, v in s.items() if k != "vector"} for s in brain.memory.skills])
        elif path == "/api/self-host":
            files = []
            for rel in CORE_SELF_FILES:
                p = ROOT / rel
                if p.exists() and p.is_file():
                    files.append({"path": rel, "content": p.read_text("utf-8")})
            self._send_json({"name": "venom-core-brain", "is_self": True, "files": files})
        else:
            self._send_json({"error": "Not Found"}, 404)

    def do_DELETE(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path.startswith("/api/profiles/"):
            pid = path[len("/api/profiles/") :]
            ok = PROFILES.delete(pid)
            self._send_json({"ok": ok, "profiles": PROFILES.list_public(), "active_id": CFG.active_profile_id}, 200 if ok else 400)
        else:
            self._send_json({"error": "Not Found"}, 404)

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        try:
            body = self._read_json()
        except Exception:
            self._send_json({"ok": False, "error": "Invalid JSON"}, 400)
            return

        if path == "/api/config":
            if body.get("api_key") is not None and str(body["api_key"]).strip() != "***":
                CFG.api_key = str(body["api_key"]).strip()
            if body.get("base_url") is not None:
                CFG.base_url = normalize_base_url(str(body["base_url"]))
            if body.get("model") is not None and str(body["model"]).strip():
                CFG.model = str(body["model"]).strip()
            if body.get("max_iter") is not None:
                CFG.max_iter = max(1, min(10, int(body["max_iter"])))
            if body.get("target") is not None:
                CFG.target = max(60, min(100, int(body["target"])))
            if body.get("temperature") is not None:
                CFG.temperature = max(0.0, min(1.2, float(body["temperature"])))
            if body.get("timeout") is not None:
                CFG.timeout = max(30, min(300, int(body["timeout"])))
            if body.get("call_interval") is not None:
                CFG.call_interval = max(0.0, min(30.0, float(body["call_interval"])))
            if body.get("save_env", True):
                CFG.save_dotenv()
            self._send_json({"ok": True, "mode": brain.mode, **CFG.to_public()})
        elif path == "/api/profiles":
            item = PROFILES.upsert(body)
            self._send_json({"ok": True, "profile": {**item, "api_key": "***", "api_key_masked": mask_key(item["api_key"])}, "profiles": PROFILES.list_public(), "active_id": CFG.active_profile_id, "mode": brain.mode})
        elif path == "/api/profiles/activate":
            pid = str(body.get("id") or "")
            res = PROFILES.activate(pid)
            if not res:
                self._send_json({"ok": False, "error": "接口不存在"}, 404)
                return
            self._send_json({"ok": True, "mode": brain.mode, "profiles": PROFILES.list_public(), **CFG.to_public()})
        elif path == "/api/config/test":
            try:
                pid = body.get("profile_id")
                if pid:
                    raw = PROFILES.get_raw(str(pid))
                    if not raw:
                        self._send_json({"ok": False, "error": "接口不存在"}, 404)
                        return
                    self._send_json(brain.llm.ping(raw.get("base_url"), raw.get("api_key"), raw.get("model"), raw.get("protocol", "auto")))
                else:
                    b_url = body.get("base_url")
                    a_key = body.get("api_key")
                    if a_key == "***":
                        a_key = None
                    mdl = body.get("model")
                    prt = str(body.get("protocol") or "auto")
                    self._send_json(brain.llm.ping(b_url, a_key, mdl, prt))
            except Exception as ex:  # noqa: BLE001
                prt_fb = detect_protocol(str(body.get("base_url") or CFG.base_url), str(body.get("model") or CFG.model), str(body.get("protocol") or "auto"))
                self._send_json({"ok": False, "protocol": prt_fb, "error": str(ex)})
        elif path == "/api/self-writeback":
            cand = {}
            for f in body.get("files", []):
                rel = safe_rel(str(f.get("path", "")))
                if not rel or not isinstance(f.get("content"), str):
                    self._send_json({"ok": False, "error": f"非法路径: {f.get('path')}"}, 400)
                    return
                cand[rel] = f["content"]
            check = sandbox_check({}, cand)
            if not check["ok"]:
                self._send_json({"ok": False, "error": f"沙箱校验未通过: {'; '.join(check['issues'])}"}, 400)
                return
            backup_root = ROOT / ".venom_backup" / str(int(time.time()))
            written = []
            for rel, content in cand.items():
                dst = ROOT / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                if dst.exists():
                    bk = backup_root / rel
                    bk.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(dst, bk)
                dst.write_text(content, "utf-8")
                written.append(rel)
            self._send_json({"ok": True, "written": written, "backup_dir": str(backup_root)})
        elif path == "/api/step":
            action = str(body.get("action") or "")
            brain.llm.call_interval = 0.0  # 步间间隔由前端调度，避免双重等待
            brain.llm.pool_cursor = int(body.get("pool_cursor") or 0)
            raw_pool = body.get("api_pool")
            resolved_pool = []
            if isinstance(raw_pool, list):
                for item in raw_pool:
                    if isinstance(item, dict) and str(item.get("api_key") or "").strip():
                        resolved_pool.append(dict(item))
            brain.llm.pool = resolved_pool
            api_cfg = body.get("api_config")
            brain.llm.override = api_cfg if isinstance(api_cfg, dict) else None
            try:
                if action == "sota":
                    orig = {safe_rel(f["path"]): f["content"] for f in (body.get("files") or []) if safe_rel(f["path"])}
                    langs: dict[str, int] = {}
                    for fp in orig:
                        langs[ext_of(fp) or "?"] = langs.get(ext_of(fp) or "?", 0) + 1
                    scan = {"file_count": len(orig), "bytes": sum(len(c.encode()) for c in orig.values()), "langs": langs}
                    sota = brain.llm.json_call(SOTA_SYS, f"项目名: {body.get('name', 'host')}\n\n{render_files(orig)}", 0.4) if brain.llm.enabled else demo_sota(orig)
                    sota["dimensions"] = sota.get("dimensions") or demo_sota(orig)["dimensions"]
                    recalled = brain.memory.recall(f"{sota.get('domain', '')} {' '.join(sota.get('keywords', []))}")
                    eff_model = " -> ".join(str(x.get("model")) for x in brain.llm.pool[:3]) if brain.llm.pool else str((brain.llm.override or {}).get("model") or CFG.model)
                    self._send_json({"ok": True, "mode": brain.mode, "model": eff_model, "scan": scan, "sota": sota, "recalled": [{"title": s["title"], "strategy": s["strategy"], "similarity": s["similarity"], "score": s.get("score", "-")} for s in recalled]})
                elif action == "actor":
                    sota = body.get("sota") or {}
                    cur = dict(body.get("files") or {})
                    orig = dict(body.get("original") or {})
                    it = int(body.get("iter") or 1)
                    shift = bool(body.get("paradigm_shift"))
                    if brain.llm.enabled:
                        shift_note = "\n\n【停滞逃逸 · 范式跃迁】连续未突破最高分，请做架构级重构。" if shift else ""
                        usr = f"【SOTA 维度表】\n{json.dumps(sota.get('dimensions', []), ensure_ascii=False)}\n\n【差距分析】\n{sota.get('gap_analysis', '')}\n\n【历史技能】\n{json.dumps(body.get('recalled') or [], ensure_ascii=False) or '无'}\n\n【上一轮反思】\n{body.get('reflection') or '(首轮,无)'}{shift_note}\n\n【当前项目文件(第 {it} 轮)】\n{render_files(cur)}"
                        out = brain.llm.json_call(ACTOR_SYS, usr, min(1.1, CFG.temperature + (0.2 if shift else 0.0)))
                        cd = out.get("cross_domain") or {}
                        hyps = [str(h) for h in (out.get("hypotheses") or [])][:3]
                        chg = []
                        for f in out.get("files", []):
                            rel = safe_rel(str(f.get("path", "")))
                            if rel and isinstance(f.get("content"), str):
                                cur[rel] = f["content"]
                                chg.append(rel)
                        plan = out.get("selected_hypothesis") or out.get("plan", "")
                    else:
                        src, concept, app = CROSS_POOL[(it - 1) % len(CROSS_POOL)]
                        cd = {"source_domain": src, "concept": f"{concept}(演示)", "application": app}
                        missing = [k for k, _ in _demo_rubric(orig, cur, sandbox_check(orig, cur))["missing"]]
                        chg = demo_apply(cur, missing)
                        hyps = [f"假设 A: 修复 {', '.join(missing[:2]) or '规范'}"]
                        plan = f"离线启发式修复: {', '.join(missing[:2]) or '无待办'}"
                    self._send_json({"ok": True, "inspiration": cd, "plan": plan, "hypotheses": hyps, "changed": chg, "files": cur})
                elif action == "eval":
                    sota = body.get("sota") or {}
                    orig = dict(body.get("original") or {})
                    cur = dict(body.get("current") or {})
                    it = int(body.get("iter") or 1)
                    static = sandbox_check(orig, cur)
                    dim_names = [d["name"] for d in sota.get("dimensions", [])]
                    if brain.llm.enabled:
                        usr = f"【SOTA 维度表(维度名原样使用)】\n{json.dumps(sota.get('dimensions', []), ensure_ascii=False)}\n\n【沙箱静态检查】\n{json.dumps(static, ensure_ascii=False)}\n\n【跨界策略】\n{json.dumps(body.get('inspiration') or {}, ensure_ascii=False)}\n计划: {body.get('plan', '')}\n\n【候选文件】\n{render_files(cur)}"
                        ev = brain.llm.json_call(JUDGE_SYS, usr, 0.2)
                        sc = int(max(0, min(100, float(ev.get("score", 0)))))
                        if not static["ok"]:
                            sc = min(sc, 60)
                        gaps, refl = ev.get("gaps", []), ev.get("reflection", "")
                        dims = {k: int(v) for k, v in (ev.get("dimension_scores") or {}).items() if k in dim_names}
                    else:
                        r = _demo_rubric(orig, cur, static)
                        sc, dims = r["score"], r["dims"]
                        gaps = [w for _, w in r["missing"]]
                        refl = f"第 {it} 轮仍有 {len(gaps)} 类缺陷: {'; '.join(gaps)}" if gaps else "所有离线评分项均已满足。"
                    self._send_json({"ok": True, "score": sc, "dimension_scores": dims, "static": static, "gaps": gaps, "reflection": refl})
                elif action == "finalize":
                    orig = dict(body.get("original") or {})
                    best_files = dict(body.get("best_files") or {})
                    best_score = int(body.get("best_score") or 0)
                    passed = bool(body.get("passed"))
                    sota = body.get("sota") or {}
                    if body.get("inject_standard", True):
                        interim = [fp for fp, c in best_files.items() if orig.get(fp) != c]
                        best_files.update(build_host_standard_files(str(body.get("name") or "host"), sota, best_score, passed, str(body.get("reflection") or ""), interim, best_files))
                    out_files = [{"path": fp, "content": c, "changed": True, "is_new": fp not in orig, "diff": diff_stats(orig.get(fp, ""), c)} for fp, c in best_files.items() if orig.get(fp) != c]
                    sk = None
                    total = len(brain.memory.skills)
                    if best_score >= 80 and body.get("inspiration"):
                        ins = body["inspiration"]
                        sk = {"title": f"{sota.get('domain', '项目')} 进化策略", "domain": sota.get("domain", ""), "keywords": sota.get("keywords", []), "strategy": str(body.get("plan") or ins.get("concept", "")), "pattern": "Step-by-Step Reflexion", "cross_domain_tactic": str(ins.get("application", "")), "score": best_score, "surpassed": passed, "source_project": str(body.get("name") or "host")}
                        total = brain.memory.add(sk)
                    self._send_json({"ok": True, "files": out_files, "skill": sk, "total": total})
                else:
                    self._send_json({"ok": False, "error": f"Unknown action: {action}"}, 400)
            except Exception as ex:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(ex)}, 500)
        elif path == "/api/evolve":
            self.send_response(200)
            self._cors_headers()
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-transform")
            self.send_header("Connection", "close")
            self.end_headers()
            max_iter = max(1, min(10, int(body.get("max_iter") or CFG.max_iter)))
            inject_std = body.get("inject_standard", True) is not False
            brain.llm.call_interval = max(0.0, min(30.0, float(body.get("call_interval") if body.get("call_interval") is not None else CFG.call_interval)))
            brain.llm.pool_cursor = 0
            brain.llm._last_call_ts = 0.0
            raw_pool = body.get("api_pool")
            resolved_pool = []
            if isinstance(raw_pool, list):
                for item in raw_pool:
                    if not isinstance(item, dict):
                        continue
                    it = dict(item)
                    if it.get("api_key") == "***" and it.get("profile_id"):
                        found = PROFILES.get_raw(str(it["profile_id"]))
                        if found:
                            it["api_key"] = found.get("api_key", "")
                    if it.get("api_key") == "***":
                        it["api_key"] = CFG.api_key
                    if str(it.get("api_key") or "").strip():
                        resolved_pool.append(it)
            brain.llm.pool = resolved_pool

            api_cfg = body.get("api_config")
            if isinstance(api_cfg, dict):
                if api_cfg.get("profile_id"):
                    PROFILES.activate(str(api_cfg["profile_id"]))
                if api_cfg.get("api_key") == "***":
                    found = PROFILES.get_raw(str(api_cfg.get("profile_id") or ""))
                    api_cfg["api_key"] = found.get("api_key", "") if found else CFG.api_key
                brain.llm.override = api_cfg
            else:
                brain.llm.override = None
            try:
                for ev in brain.evolve(str(body.get("name") or "host"), body.get("files") or [], max_iter, inject_std):
                    chunk = f"data: {json.dumps(ev, ensure_ascii=False)}\n\n".encode("utf-8")
                    self.wfile.write(chunk)
                    self.wfile.flush()
            except Exception as ex:  # noqa: BLE001
                err = f"data: {json.dumps({'type': 'error', 'message': str(ex)}, ensure_ascii=False)}\n\n".encode("utf-8")
                self.wfile.write(err)
                self.wfile.flush()
        else:
            self._send_json({"error": "Not Found"}, 404)


def run_server(host: str = "0.0.0.0", port: int = int(os.getenv("PORT", "8000"))) -> None:
    srv = ThreadedHTTPServer((host, port), VenomHandler)
    print(f"[Project VENOM v4.0] Server running at http://{host}:{port}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        srv.shutdown()


if __name__ == "__main__":
    run_server()
