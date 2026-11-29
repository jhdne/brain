# Project VENOM · GitHub 与云端部署清单 & 详细步骤

## 一、部署前核查清单 (Checklist)
- [x] `.gitignore` 已排除 `.env`、`venom_data/`、`.venom_backup/`、`node_modules/`，不会泄露密钥
- [x] `.env.example` 已就绪，云端通过环境变量注入 `OPENAI_API_KEY` / `BASE_URL` / `VENOM_MODEL`
- [x] `venom/venom_brain.py` 零第三方依赖（纯 Python 标准库），支持 `PORT` 环境变量与 Docker/Render 部署
- [x] `vercel.json` 已配置 Next.js 流式接口超时时间
- [x] `.github/workflows/ci.yml` 已配置每次 Push 自动校验 Python 与 Next.js 构建

---

## 二、推送到 GitHub（Windows CMD 命令）

1. 在 GitHub 网页右上角点击 **+ → New repository**，创建一个空仓库（例如 `project-venom-evolution-engine`，不要勾选 README）。
2. 在本地项目根目录打开 `cmd`，依次执行：

```cmd
git init
git add .
git commit -m "feat: Project VENOM v4.0 (UCB1+ToT+Multi-API+Hacker UI)"
git branch -M main
git remote add origin https://github.com/你的用户名/project-venom-evolution-engine.git
git push -u origin main
```

---

## 三、云端一键部署（二选一）

### 方案 A：部署 Python 零依赖核心大脑到 Render（推荐，无超时限制）
1. 登录 [Render](https://render.com/) → **New + → Blueprint**（或 **Web Service**）。
2. 连接你的 GitHub 仓库 `project-venom-evolution-engine`（Render 会自动读取 `render.yaml` 与 `Dockerfile`）。
3. 在 **Environment Variables** 中填入 `OPENAI_API_KEY`、`BASE_URL`、`VENOM_MODEL`，点击 **Deploy** 即可获得公网 HTTPS 地址。

### 方案 B：部署 Next.js 全栈版到 Vercel
1. 登录 [Vercel](https://vercel.com/) → **Add New → Project**，导入你的 GitHub 仓库。
2. 在 **Environment Variables** 中添加 `OPENAI_API_KEY`、`BASE_URL`、`VENOM_MODEL`。
3. 点击 **Deploy**，约 1 分钟完成部署。
