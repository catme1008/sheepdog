# SheepDog

本机 Agent 远程控制台：用浏览器登录后，与本机上的 **Codex / Claude Code / Antigravity** 聊天，并在系统授权后操控桌面（含无 CLI 的 GUI 应用）。

Django + Channels 提供 HTTPS 友好的鉴权与 WebSocket；React 前端负责登录与聊天。服务只监听 `127.0.0.1`。当前推荐用 **Tailscale Serve** 暴露 HTTPS；日后可用 **Caddy + frp** 接到公网，无需改应用代码。

## 架构

```
浏览器 --(Tailscale HTTPS / 日后 frp+Caddy)--> 127.0.0.1:8000 Daphne
                                              ├─ Session Cookie 鉴
                                              ├─ /api/* REST
                                              ├─ /ws/sessions/<id>/
                                              ├─ CLI runners (codex / claude / agy)
                                              └─ Desktop driver (Mac AX / Windows UIA)
```

## 要求

- Python 3.12+
- Node.js 20+
- macOS：系统设置中授予 **辅助功能**、**屏幕录制**（桌面操控需要）
- Windows：在已登录的交互桌面会话中运行（不要装成 Session 0 服务）
- 本机已安装并登录对应 CLI（可选）：`codex`、`claude`、`agy`

## 快速开始

```bash
cd SheepDog
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
cd backend
python manage.py migrate
python manage.py create_owner --username you --password 'strong-password'
cd ..

# 终端 1：后端（仅本机）
./scripts/run_backend.sh

# 终端 2：前端开发服务器（代理 /api 与 /ws）
cd frontend && npm install && npm run dev
```

打开 <http://127.0.0.1:5173> 登录。

### Tailscale HTTPS（推荐）

后端保持监听 `127.0.0.1:8000`：

```bash
tailscale serve --bg http://127.0.0.1:8000
```

在 `.env` 中设置（把主机名换成你的 Tailscale 机器名）：

```env
DJANGO_DEBUG=false
ALLOWED_HOSTS=your-machine.tailnet-name.ts.net,127.0.0.1,localhost
CSRF_TRUSTED_ORIGINS=https://your-machine.tailnet-name.ts.net
CORS_ALLOWED_ORIGINS=https://your-machine.tailnet-name.ts.net
PUBLIC_SITE_URL=https://your-machine.tailnet-name.ts.net
SESSION_COOKIE_SECURE=true
CSRF_COOKIE_SECURE=true
```

生产静态资源：

```bash
cd frontend && npm run build
cd ../backend && python manage.py collectstatic --noinput
./scripts/run_backend.sh
```

然后用 Tailscale 域名打开站点（同一源托管前端与 API）。

## 安全要点

- **不开放注册**。只用 `create_owner` 创建/重置账号。
- Session Cookie：`HttpOnly` + `SameSite=Lax`；在 HTTPS 代理后开启 `Secure`。
- 信任 `X-Forwarded-Proto`，以便 Tailscale / 日后 frp 终止 TLS 后仍能下发 Secure Cookie。
- 桌面操控默认关闭；网页显式开启；本机菜单栏可暂停；操作写入审计日志。
- 不读取、不上传各 Agent 的 API Key；CLI 批准请求转发到网页，由你确认。
- **不会**绕过 macOS / Windows 系统权限弹窗，也不会改 TCC 数据库。

## 桌面权限

### macOS

1. 登录 SheepDog 后查看顶部权限条。
2. 点击「授权辅助功能」「授权屏幕录制」，按系统弹窗/设置页打开开关。
3. 权限齐备后才能打开「桌面操控」。

### Windows

- 使用 UI Automation + `SendInput`。
- 若目标窗口完整性更高被 UIPI 拦住，按页面提示以当前用户提升后重启（不要声明 `uiAccess`，不要注入其他进程）。

## Agent 说明

| 类型 | 调用方式 |
|------|----------|
| Codex | `codex exec --json`，续聊 `codex exec resume <id>` |
| Claude Code | `claude --print --output-format stream-json`，续聊 `--resume <id>` |
| Antigravity | 优先 `agy -p`；无 CLI 时用桌面驱动操作 GUI |
| 桌面任务 | 有限步数的观察-行动循环（规划依赖本机 `claude`） |

## 日后 frp 公网访问（本版不部署）

1. 本机用 Caddy 终止你自己的 TLS，反代到 `127.0.0.1:8000`。
2. frpc 用 TCP/HTTPS 把公网端口转到 Caddy。
3. 只改环境变量，例如：

```env
ALLOWED_HOSTS=your.domain.example
CSRF_TRUSTED_ORIGINS=https://your.domain.example
CORS_ALLOWED_ORIGINS=https://your.domain.example
PUBLIC_SITE_URL=https://your.domain.example
SESSION_COOKIE_SECURE=true
CSRF_COOKIE_SECURE=true
DJANGO_DEBUG=false
```

frp token 只保护隧道，**不能**代替 SheepDog 登录。

## 目录

```
backend/          Django + Channels
  accounts/       登录会话（无注册）
  chat/           会话 / 消息 / WebSocket
  agents/         CLI runners
  desktop/        权限检测 + Mac/Windows 驱动
frontend/         Vite + React + TypeScript
scripts/          启动脚本
.env.example      环境变量模板
```

## API 摘要

- `POST /api/auth/login/` `POST /api/auth/logout/` `GET /api/auth/me/`
- `GET/POST /api/chat/sessions/` …
- `WS /ws/sessions/<id>/`
- `GET /api/desktop/permissions/` `POST /api/desktop/permissions/prompt/`
- `POST /api/desktop/pause/`
