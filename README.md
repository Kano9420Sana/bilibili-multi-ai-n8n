# Bilibili + Multi-AI 工作流模板（FastAPI 微服务 + n8n）
<img width="1440" height="3020" alt="793871eab2f3a3179b87072f27f5cd7c" src="https://github.com/user-attachments/assets/9fb720e2-0dbd-463d-aa6b-8e1a4603d078" />
<img width="1440" height="3008" alt="4c63b72fed7756b2ec955cb5eb2ff0f6" src="https://github.com/user-attachments/assets/746e84f3-53aa-4102-acdc-1fffe762862d" />

本项目由两部分组成：
1. **B 站数据微服务（FastAPI + `bilibili-api-python`）**：处理 WBI 签名、Cookie 鉴权、关键词搜索与字幕批量拉取，暴露标准 HTTP JSON 接口。
2. **n8n 工作流模板**：
   * **主工作流（多 AI + 手机 Webhook 按需触发版）**：`n8n/bilibili-multi-ai-daily-digest.json`
     * 通过**手机 Webhook（GET）** 或**手动触发**按关键词搜索 B 站前 5 条视频并批量抓取字幕（已去除定时自动运行节点）；
     * 支持选择性调用**多种 AI**（Gemini / OpenAI 兼容（OpenRouter、DeepSeek 等）/ Claude）；
     * 生成纯文本深度分析简报，直接通过 HTTP 响应返回给手机端，并可选同步发送邮件。
   * **附带基础示例（原单模型热门榜版）**：`n8n/bilibili-gemini-daily-digest.json`（保留最初的单模型 Gemini + 每日 09:00 定时抓取全站热门榜模板，仅作基础参考）。

---

## 快速部署步骤

### 第一步：获取 B 站 Cookie 并配置 `.env`

1. 在电脑浏览器登录网页版 B 站（**强烈建议使用小号**），按 `F12` 打开开发者工具 → `Application / 存储` → `Cookies`，找到并复制以下三个字段：
   * `SESSDATA`
   * `bili_jct`
   * `buvid3`
2. 在项目根目录复制模板文件生成 `.env`（**请勿把真实密钥直接写进 `.env.example` 并提交到 Git**）：
   ```powershell
   copy .env.example .env
   ```
3. 打开 `.env` 填入刚才获取的 Cookie，并设置一个自定义的接口访问密码（`BRIDGE_API_KEY`，留空则不校验，公网暴露隧道时建议务必设置）：
   ```env
   BILI_SESSDATA=你的SESSDATA
   BILI_BILI_JCT=你的bili_jct
   BILI_BUVID3=你的buvid3
   BRIDGE_API_KEY=随便设一个强密码
   PORT=8000
   ```

---

### 第二步：启动本地服务端口与公网隧道（分两个终端窗口）

> 首次运行前需先创建虚拟环境并安装依赖：
> ```powershell
> cd bilibili-gemini-n8n
> python -m venv .venv
> .venv\Scripts\Activate.ps1
> pip install -r requirements.txt
> ```

**终端窗口 1 — 启动 B 站数据微服务：**
```powershell
cd <你的项目目录>\bilibili-gemini-n8n
.venv\Scripts\Activate.ps1
uvicorn app.main:app --host 0.0.0.0 --port 8000
```
启动后可访问 `http://127.0.0.1:8000/docs` 查看 Swagger 接口文档。

**终端窗口 2 — 启动公网隧道（如果 n8n 部署在云端 / Docker 跨网访问）：**
* 使用 **ngrok**（随机域名）：
  ```powershell
  ngrok http 8000
  ```
* 使用 **ngrok**（固定域名与自定义配置文件）：
  ```powershell
  ngrok http 8000 --url https://<你的固定ngrok域名> --config <你的ngrok.yml路径>
  ```
* 或使用 **Cloudflare Tunnel**（免注册临时公网 HTTPS）：
  ```powershell
  cloudflared tunnel --url http://127.0.0.1:8000
  ```
记下隧道终端输出给你的 **`https://...`** 公网地址。

---

### 第三步：在 n8n 导入并配置工作流

打开 n8n，新建工作流，点击右上角 **`Import from File...`** 导入 **`n8n/bilibili-multi-ai-daily-digest.json`**：

1. **配置 `Webhook` 节点（建议开启鉴权）**：
   * 打开 `Webhook` 节点，把 `Path` 里的占位符 `YOUR_WEBHOOK_PATH` 改成**你自己起的一个路径名**（如 `my-bili-digest`）。
   * **安全提醒**：仅靠随机 Path 属于**弱防护**——公网任何人知道或猜到链接都能触发并消耗你的 AI 额度。强烈建议在 `Webhook` 节点的 **`Authentication`** 中选择 **`Header Auth`**，新建密钥请求头（如 `X-Webhook-Token`），在手机端请求时一并带上。
   * 节点默认配置为 `HTTP Method: GET` 且 `Respond: Using 'Respond to Webhook' Node`，会在生成完成后直接把结果返回给手机端；展开 `Webhook URLs` 复制 **`Production URL`** 备用（形如 `https://<你的n8n域名>/webhook/<你的Path>`）。
2. **配置 `Config` 节点**：
   * `bili_base_url`：填入第二步隧道生成的 `https://...` 公网地址（若本地自建 n8n，可填 `http://127.0.0.1:8000` 或 `http://host.docker.internal:8000`）。
   * `bili_api_key`：填入第一步 `.env` 中设置的 `BRIDGE_API_KEY`。
   * `ai_provider`：填写要启用的 AI 分支（可选 `gemini`、`openai`、`claude`，未匹配时默认回退到 `gemini`）。
   * 填写对应分支的 Model 与 API Key：
     * **`gemini` 分支**：`gemini_model`（如 `gemini-4-hydrogen`）、`gemini_api_key`。
     * **`openai` 分支（兼容 OpenRouter / DeepSeek / OpenAI / 通义千问 / 本地网关）**：
       * 若用 **OpenRouter**：`openai_base_url` 填 `https://openrouter.ai/api/v1`，`openai_model` 填带前缀的完整模型名（如 `qwen/qwen-2.5-72b-instruct`、`deepseek/deepseek-chat`），`openai_api_key` 填 OpenRouter Key。
       * 若用 **DeepSeek 官方**：`openai_base_url` 填 `https://api.deepseek.com/v1`，`openai_model` 填 `deepseek-chat`。
       * 若用 **OpenAI 官方**：保持默认 `https://api.openai.com/v1`。
     * **`claude` 分支**：`claude_base_url`（默认 `https://api.anthropic.com/v1`，使用第三方 Claude 中转时填对应 `/v1` 地址）、`claude_model`、`claude_api_key`。
     * `ai_model`：可选覆盖项，留空则自动使用上面对应分支的 `*_model`。
3. **配置推送节点（`Send a message`，可选）**：
   * 打开末尾的 `Send a message`（Gmail）节点，绑定你自己的 **Gmail OAuth2** 凭证，把 `Send To` 改为你的接收邮箱（节点已预设 `Email Type: Text` 防止换行折叠）。
   * 如果你只想在手机 HTTP 请求里直接接收结果（通过新增的 `Respond to Webhook` 节点返回 JSON），或者想换成飞书 / 钉钉 / Telegram 推送，可以直接删除或替换 `Send a message` 节点。
4. **保存并激活**：
   * 先点 `Manual Trigger` 的 **Test workflow** 测试跑通（未传参数时默认搜索 `Gemini`），确认无误后开启右上角 **Active** 开关。

> **代理提示**：若 n8n 所在环境需要代理才能访问 Google / OpenRouter / Anthropic，请为 n8n 配置 `HTTPS_PROXY`，并在 `NO_PROXY` 中加上 `127.0.0.1,localhost,host.docker.internal`，避免本地服务走代理。

---

### 第四步：手机端 HTTP 触发使用（无需额外部署 MCP）

工作流处于 **Active** 状态后，**不需要**额外配置 MCP 服务，直接使用手机快捷指令（iOS Shortcuts）、HTTP Shortcuts 或任意浏览器发起 **`GET` 请求**即可触发，并会在等待片刻后直接收到包含 `digest` 正文的 JSON 响应（同时同步发邮件）：

* **最推荐：直接传干净关键词**（效果最稳）：
  ```text
  https://<你的n8n域名>/webhook/<你的Path>?keyword=MCP
  ```
* **也支持直接传自然语言口语**（`Config` 节点内置多轮清洗正则；若输入类似“帮我看看B站”这类不含具体主题的空话，会明确报错提示补充关键词，而不会静默乱搜）：
  ```text
  https://<你的n8n域名>/webhook/<你的Path>?keyword=请问哔哩哔哩上有没有讲RAG的内容
  ```
* **如需改用 `POST` 传 JSON Body**：请先将 `Webhook` 节点的 `HTTP Method` 改为 `POST`，然后向同一地址发送 `{"keyword": "MCP"}`（`Config` 节点已兼容 `$json.body?.keyword`）。
* **可选进阶（配合 MCP / AI 助手）**：如果你手机端本身连着支持 MCP 的 AI 助手，由 AI 先把复杂长难句提炼成精准 `keyword` 再调该 Webhook，搜索命中率会更高；但不接 MCP 也能直接用。

---

## 提供的 HTTP 接口说明

| 接口 | 说明 | 示例 |
|---|---|---|
| `GET /health` | 健康检查 | `/health` |
| `GET /bilibili/hot?pn=1&ps=10` | 获取全站热门榜 | `/bilibili/hot?ps=5` |
| `GET /bilibili/search?keyword=AI&limit=5` | 按关键词搜视频 | `/bilibili/search?keyword=MCP&limit=5` |
| `GET /bilibili/video/{bvid}` | 获取视频详情与 `cid` | `/bilibili/video/BV1xx411c7mD` |
| `GET /bilibili/subtitle/{bvid}` | 拉取并拼接字幕全文 | `/bilibili/subtitle/BV1xx411c7mD` |
| `GET /bilibili/user/{uid}/videos?pn=1&ps=10` | 获取指定 UP 主最新投稿 | `/bilibili/user/123456/videos` |

> 若在 `.env` 中设置了 `BRIDGE_API_KEY`，调用业务接口时需携带请求头 `X-API-Key: <你的密钥>`。

---

## 常见报错排查：目标 `127.0.0.1` 被 SSRF 拦截

如果本地自建 n8n 请求 `http://127.0.0.1:8000` 时报错 **“blocked because it resolves to a restricted IP address”**，这是新版 n8n 默认开启 SSRF 防护所致：

1. **本地直接启动 n8n（PowerShell）**：
   ```powershell
   $env:N8N_SSRF_ALLOWED_IP_RANGES="127.0.0.1/32"
   $env:N8N_SSRF_ALLOWED_HOSTNAMES="localhost,host.docker.internal"
   n8n start
   ```
2. **Docker / `docker-compose.yml`**：在 `n8n` 服务的 `environment` 中添加：
   ```yaml
   environment:
     - N8N_SSRF_ALLOWED_IP_RANGES=127.0.0.1/32
     - N8N_SSRF_ALLOWED_HOSTNAMES=localhost,host.docker.internal
   ```
3. **n8n Cloud 用户**：无法访问本机 `127.0.0.1`，请使用第二步的 ngrok / Cloudflare Tunnel 公网 HTTPS 地址并开启 `BRIDGE_API_KEY`。

---

## 免责声明与使用规范

* 本项目基于第三方开源库（`bilibili-api-python`）与非官方公开接口封装，仅用于**个人学习、技术研究与自动化工作流交流**。
* 请严格遵守目标平台与各 AI 服务商的服务条款，**切勿用于高并发爬取、批量营销、商业倒卖或任何违规用途**；建议将 `Fetch Video Subtitles` 保持串行批处理间隔，避免触发平台风控。
* 配置 B 站 Cookie 时请使用低权限测试小号并妥善保管，**切勿将 `.env` 或包含真实密钥的工作流文件上传到公开仓库**。因不当使用导致的账号限制、IP 封禁或接口失效由使用者自行承担。
