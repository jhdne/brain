# Project VENOM · Vercel & GitHub 部署清单（最新版）

## 一、架构与部署前核查清单 (Checklist)
- [x] **无默认 API 锁定**：已移除预设默认接口，部署后可在网页右上角 **⚙ API 接口管理** 自由新增 OpenAI / Google Gemini 原生 / Anthropic Claude 原生 / Groq / DeepSeek 等任意格式接口。
- [x] **Serverless 强一致**：前端将配置与真实密钥保存在浏览器本地 `localStorage`，每次请求直接透传给 `/api/evolve`，彻底解决 Vercel 多实例状态不同步问题。
- [x] **防断流与自动修复**：`/api/evolve` 内置 3 秒 SSE `: keepalive` 心跳，`maxDuration = 300`（符合 Vercel Hobby 上限），前端支持最多 10 次断点自动续跑 + 调用间隔保护 + 轮询组合故障转移。
- [x] **零数据库依赖**：`/api/health` 与记忆库不强依赖 PostgreSQL；Vercel 只读盘下自动切换 `os.tmpdir()`。

---

## 二、推送到 GitHub（Windows CMD）

在本地项目根目录打开 `cmd`：

```cmd
git init
git add .
git commit -m "feat: Project VENOM v4.2 (Zero-Default Multi-API + Auto-Heal)"
git branch -M main
git remote add origin https://github.com/你的用户名/project-venom-evolution-engine.git
git push -u origin main
```

---

## 三、部署到 Vercel（3 步完成，无需填写任何环境变量）

1. 打开 **[https://vercel.com/new](https://vercel.com/new)**，使用 GitHub 登录并导入 `project-venom-evolution-engine` 仓库。
2. **Framework Preset** 保持自动识别的 `Next.js`，**Environment Variables 可留空**（也可以按需填写）。
3. 点击 **Deploy**，约 1 分钟部署完成。打开生成的 `https://xxx.vercel.app`，点击右上角 **⚙ API 接口管理** → **+ 新增 AI API 接口** 即可使用。

> **备选方案（Render Docker 部署 Python 零依赖版）**：若进化超大项目需要超过 300 秒的单次连接时长，可在 [Render](https://dashboard.render.com) 导入同一 GitHub 仓库（自动识别 `render.yaml` 与 `Dockerfile`）。
