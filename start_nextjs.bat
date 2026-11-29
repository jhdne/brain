@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ==================================================
echo   Project VENOM · Next.js 版 Windows CMD 启动器
echo ==================================================

where node >nul 2>nul
if errorlevel 1 (
    echo [错误] 未检测到 Node.js，请先安装 Node.js 18+ (https://nodejs.org/)
    pause
    exit /b 1
)

if not exist "node_modules" (
    echo [1/2] 正在安装依赖 npm install ...
    call npm install
)

echo [2/2] 启动 Next.js 服务 (http://127.0.0.1:3000) ...
call npm run dev
pause
