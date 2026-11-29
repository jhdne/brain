# Project VENOM · 零依赖版使用说明

本项目现已重构为 **零依赖架构（无需 `pip install`、无需 `npm install`）**，提供两种极简启动方式：

## 方式一：最简单——直接双击打开网页（0 环境、0 命令）
1. 打开解压后的 `venom` 文件夹，**直接用 Chrome 或 Edge 双击打开 `index.html`**。
2. 即可直接拖入本地项目文件夹运行！
3. 点击右下角 **⚙ API 配置**（`Ctrl+,`），填入自定义 `API Key`、`BASE_URL` 和 `模型名称` 并点 **🔌 测试连通性**，浏览器会直接连大模型运行。

## 方式二：双击 `start_venom.bat` 或在 CMD 运行（零 `pip` 依赖）
如果你希望开启 **“一键核心大脑自迭代”** 和本地 `memory.json` 持久化：
1. 在 `cmd` 进入 `venom` 目录运行：
   ```cmd
   cd venom
   start_venom.bat
   ```
   - 若本机有 Python 3，会**秒级直接启动** `http://127.0.0.1:8000` 并自动打开浏览器（**不需要任何 `pip install`**）。
   - 若本机未装 Python 3，会自动帮你打开浏览器直连版 `index.html`。
