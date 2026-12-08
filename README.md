# OmniMail — 通用多邮箱 & macOS Apple Mail 多平台 MCP 插件

[English Documentation](./README.en.md)

**零第三方依赖（纯 Python 3.9+ 标准库）** 的多邮箱管理、搜索、增量监控、发信与 **macOS Apple Mail 直连** 引擎。内置 **stdio + Streamable HTTP MCP Server** 与 **OpenAPI 3.1 工具桥接**，一套代码原生适配 **12 个主流 AI Harness / 客户端**（Antigravity、Claude Code、Codex、Gemini CLI、DeepSeek Harness `dsh`、Trae / Trae CN、Cursor、Claude Desktop、Windsurf、ChatGPT、DeepSeek、豆包 / 扣子 / 火山方舟）及独立命令行工具。

---

## 核心特性

- **开箱适配 22+ 国内外主流邮箱 + 自定义 IMAP/SMTP**
  - **网易系**（`163.com` / `126.com` / `yeah.net` / `qiye.163.com`）：自动完成 RFC 2971 IMAP `ID` 握手，彻底规避 `Unsafe Login` 报错。
  - **腾讯系**（QQ 邮箱 / Foxmail / 腾讯企业邮）、**阿里系**（阿里云邮箱 / 阿里企业邮 / 钉钉邮箱）、**飞书邮箱**、新浪、搜狐、139、189 邮箱。
  - **海外主流邮箱**：Gmail（App Password / XOAUTH2）、Outlook / Hotmail / Microsoft 365（**内置 OAuth2 Device Code 交互式登录与自动刷新 Token**，支持高校/企业 SSO 与 2FA）、Apple iCloud、Yahoo、Fastmail、Zoho（全球/中国区）、Yandex、GMX、Proton Mail Bridge。
  - **自建邮局 / 企业域名**：支持任意自定义 IMAP/SMTP 主机、端口与 `ssl` / `starttls` / `plain`。
- **macOS Apple Mail (`Mail.app`) 直连（免存密码）**
  - 通过静态 JXA（`osascript -l JavaScript`，参数经 `argv` JSON 传递，零脚本注入）直接读取本机 Apple Mail 中已登录的邮箱（尤其适合高校/企业 SSO、Exchange、iCloud、Gmail 等免额外申请授权码的场景）。
  - 提供 8 个专用工具（`apple_mail_*`）：状态与权限诊断、账号/文件夹列表、只读列信/搜信/读信、带路径穿越与软链防护的附件保存、以及**仅存草稿绝不自动发送**的草稿创建。
- **12 个 AI Harness 统一适配与安全自动安装**
  - 9 个本地客户端支持 `omni-mail harness install <target>` 一键原子合并配置（写前自动生成 `.bak` 备份，绝不破坏用户现有配置键/表），可选 `--install-skill` 同步安装 `SKILL.md`。
  - 3 个云端/UI 客户端（ChatGPT、DeepSeek、豆包/扣子/火山方舟）诚实提供对应 Streamable HTTP MCP、OpenAPI 3.1 (`/openapi.json`) 与 UI 表单接入指引，绝不伪造无效本地配置文件。
- **Streamable HTTP MCP + OpenAPI 3.1 桥接**
  - 纯标准库 `ThreadingHTTPServer` 实现 MCP Streamable HTTP（`2025-03-26` / `2025-06-18`）`/mcp`、动态 `/openapi.json`、`/api/tools/<name>` 与 `/healthz`。
  - 默认仅绑定回环地址 `127.0.0.1:8765`；非回环监听强制要求 `--auth-token` / `OMNI_MAIL_HTTP_TOKEN`；内置 `Origin` 防 DNS 重绑定校验与恒定时间 Bearer Token 比对。
- **完整中文兼容性**：内置 RFC 3501 Modified UTF-7 文件夹名编解码（自动识别 `草稿箱` / `已发送` / `已删除` / `垃圾邮件`），完美解析 `GB2312` / `GBK` / `GB18030` / `Big5` / `UTF-8` 邮件头与 HTML 正文。
- **默认安全设计**：
  - **零污染读信**：IMAP 读取使用 `BODY.PEEK[]`，Apple Mail 读取不改动 `readStatus`，绝不误标已读。
  - **两阶段发送与删除确认**：`send_email` 及 `move` / `trash` / `permanent_delete` 必须先预览生成短效 `confirm_token`，用户确认后再执行；`apple_mail_create_draft` 仅打开/保存草稿，绝不调用 `.send()`。
  - **只读账户模式与凭证隔离**：支持 `readonly: true`；账号与 OAuth2 Token 以 `0600` 权限保存在本地数据目录（绝不写入插件代码仓库）。
  - **Prompt Injection 防护**：内置 `rules/AGENTS.md` 与安全提示，将 IMAP 与 Apple Mail 邮件正文统一视为不可信外部数据。

---

## 支持的 12 个 AI Harness / 客户端一览

| Harness / 平台 | CLI Target / 别名 | 支持协议与方式 | 自动安装 | 说明 / 配置路径 |
| :--- | :--- | :--- | :---: | :--- |
| **Antigravity** | `antigravity`, `agy` | 原生插件 (`stdio` + Skill + Rules) | ✅ | `agy plugin install` 或 `bash scripts/install.sh`（根仓库保持纯 Antigravity 结构，通过 `agy plugin validate --strict`） |
| **Claude Code** | `claude-code`, `claude` | `stdio` / `streamable-http` / Skill | ✅ | 合并至 `~/.claude.json`（或项目 `.mcp.json`），模板位于 `adapters/claude-code/` |
| **OpenAI Codex** | `codex` | `stdio` / `streamable-http` / Skill | ✅ | 合并至 `~/.codex/config.toml`（或 `.codex/config.toml`） |
| **Gemini CLI** | `gemini-cli`, `gemini` | `stdio` / `streamable-http` (`httpUrl`) / Skill | ✅ | 合并至 `~/.gemini/settings.json`（或 `.gemini/settings.json`），扩展模板位于 `adapters/gemini-cli/` |
| **DeepSeek Harness (`dsh`)** | `deepseek-harness`, `dsh` | `stdio` / `streamable-http` / Skill | ✅ | 非破坏性 `- insert:` Cordis YAML 合并至 `~/.dsh/cordis.patch.yml` |
| **Trae / Trae CN** | `trae`, `trae-cn` | `stdio` / `streamable-http` / Skill | ✅ | 自动识别 `Trae` / `Trae CN` 的 `User/mcp.json` 或项目 `.trae/mcp.json` |
| **Cursor** | `cursor` | `stdio` / `streamable-http` | ✅ | 合并至 `~/.cursor/mcp.json`（或 `.cursor/mcp.json`） |
| **Claude Desktop** | `claude-desktop` | `stdio` | ✅ | 合并至系统 `claude_desktop_config.json` |
| **Windsurf** | `windsurf`, `codeium` | `stdio` / `streamable-http` (`serverUrl`) | ✅ | 合并至 `~/.codeium/windsurf/mcp_config.json` |
| **ChatGPT** | `chatgpt`, `gpt` | `streamable-http` / OpenAPI Actions | 手动 UI | **不支持本地 `stdio`**；需启动 HTTP 服务并配公网 HTTPS 隧道，在 Developer Mode Connectors (`/mcp`) 或 Custom GPT Actions (`/openapi.json` + Bearer) 中配置 |
| **DeepSeek** | `deepseek` | API OpenAPI 桥 / `dsh` / Cherry Studio / Cline | 手动 / API | `chat.deepseek.com` 官方网页/App **无内置 MCP 加载器**；推荐使用 `dsh`、Cherry Studio / Cline，或通过 DeepSeek API Function Calling 对接 `/openapi.json` + `/api/tools/*` |
| **豆包 / 扣子 / 火山方舟** | `doubao`, `豆包`, `coze`, `ark` | UI `stdio` 表单 / 远程 MCP / OpenAPI 插件 | 手动 UI / API | 豆包桌面端**无公开稳定本地配置文件**；可通过豆包桌面端「技能·连接器」UI 表单填 `stdio`、火山方舟 Responses API (`ark-beta-mcp: true`) 接入 `/mcp`，或扣子导入 `/openapi.json` 插件 |

---

## 快速安装

### 方式 1：Antigravity 原生插件（推荐）

从 GitHub 仓库直接安装：

```bash
agy plugin install https://github.com/IIIunar/omni-mail
```

或者克隆到本地后安装：

```bash
git clone https://github.com/IIIunar/omni-mail.git
cd omni-mail
bash scripts/install.sh
```

### 方式 2：一键安装到其他 AI Harness（Claude Code / Codex / Gemini CLI / `dsh` / Trae / Cursor 等）

```bash
# 查看全部 12 个支持的 Harness 与本地路径状态
python3 src/omni_mail/cli.py harness list

# 预览将要生成的配置与命令（不修改任何文件）
python3 src/omni_mail/cli.py harness config claude-code
python3 src/omni_mail/cli.py harness config dsh
python3 src/omni_mail/cli.py harness install codex --dry-run

# 自动安全写入（自动生成 .bak 备份，并可选同步安装 SKILL.md）
python3 src/omni_mail/cli.py harness install claude-code --install-skill
python3 src/omni_mail/cli.py harness install codex --install-skill
python3 src/omni_mail/cli.py harness install gemini-cli --install-skill
python3 src/omni_mail/cli.py harness install dsh --install-skill
python3 src/omni_mail/cli.py harness install trae --install-skill
python3 src/omni_mail/cli.py harness install cursor

# 也可直接通过 install.sh 快捷分发
bash scripts/install.sh claude-code --install-skill
bash scripts/install.sh dsh --dry-run
```

> 查看 ChatGPT、DeepSeek、豆包/扣子/火山方舟 的详细接入命令与载荷模板：
> `python3 src/omni_mail/cli.py harness config chatgpt` / `deepseek` / `doubao`

### 方式 3：启动 Streamable HTTP MCP & OpenAPI 3.1 服务

适用于远程 MCP 客户端、ChatGPT Connectors / Custom GPT Actions、火山方舟 Responses API、扣子 OpenAPI 插件或 DeepSeek API 桥接：

```bash
# 仅本地回环监听（127.0.0.1:8765）
export OMNI_MAIL_HTTP_TOKEN="replace-with-a-strong-random-token"
python3 src/omni_mail/cli.py mcp --transport http --host 127.0.0.1 --port 8765

# 或直接运行 mcp_server.py / http_transport.py
python3 src/omni_mail/mcp_server.py --transport http --host 127.0.0.1 --port 8765 \
  --allowed-origins https://chatgpt.com \
  --public-url https://your-tunnel.example.com
```

服务端点：
- `POST /mcp`（以及 `DELETE /mcp` 关闭会话）：MCP Streamable HTTP JSON-RPC 2.0 端点
- `GET /openapi.json`：自动从全部 24 个实时注册工具生成的 OpenAPI 3.1.0 Schema
- `GET /api/tools` 与 `POST /api/tools/<tool_name>`：带同等 Bearer 鉴权与 `Origin` 校验的 REST / OpenAI Tool 桥接
- `GET /healthz`：健康检查

> **安全提醒**：切勿将无认证的公网隧道暴露到你的邮箱服务。对外暴露前务必设置强随机 `OMNI_MAIL_HTTP_TOKEN`（或前置 OAuth/Access 网关），并仅放行可信的 `--allowed-origins`。

---

## macOS Apple Mail (`Mail.app`) 直连使用

在 macOS 上，如果邮箱已经登录系统自带的「邮件」App（如高校/企业 Microsoft 365 SSO、Exchange、iCloud、Gmail 等），无需再次配置 IMAP 授权码即可直接操作：

```bash
# 检查 Mail.app 运行状态、Automation 权限与未读数
python3 src/omni_mail/cli.py apple-mail status

# 列出本机 Apple Mail 账号与文件夹
python3 src/omni_mail/cli.py apple-mail accounts
python3 src/omni_mail/cli.py apple-mail folders

# 列出最近未读邮件（不改动未读状态）
python3 src/omni_mail/cli.py apple-mail list --mailbox INBOX --unread --limit 15

# 搜索邮件（支持中文/Unicode）
python3 src/omni_mail/cli.py apple-mail search --query "发票" --limit 20

# 阅读完整邮件与保存附件
python3 src/omni_mail/cli.py apple-mail read <message_id>
python3 src/omni_mail/cli.py apple-mail save-attachment <message_id> "report.pdf" --output-dir ./downloads

# 在 Mail.app 中创建草稿供人工审阅（绝不自动发送）
python3 src/omni_mail/cli.py apple-mail draft --to colleague@example.com --subject "周报草稿" --body "请查收"
```

**macOS 自动化权限提示**：首次访问时，macOS 会弹窗请求允许控制「邮件」。若遇到 `-1743` 权限错误，请打开 **系统设置 → 隐私与安全性 → 自动化 (System Settings → Privacy & Security → Automation)**，找到当前终端或 AI 宿主应用（如 Antigravity、Terminal、iTerm2、Cursor、Claude、Python）并勾选 **邮件 (Mail)**。

---

## Microsoft 365 / Outlook OAuth2 Device Flow 登录

微软已全面停用 Basic Auth IMAP，对于 Outlook / Hotmail 及启用了 SSO + 2FA 的高校/企业 Microsoft 365 邮箱，可使用内置的 **OAuth2 Device Code Flow**：

- **MCP 工具**：先调用 `oauth2_device_start(alias="outlook", email="you@outlook.com", client_id="<Entra App Client ID>")` 获取 `verification_uri` 与 `user_code` → 用户在浏览器完成登录 → 调用 `oauth2_device_complete(flow_id=...)` 自动换取并本地保存（`0600`）XOAUTH2 刷新凭证。
- **CLI 命令**：

```bash
# 一键交互式登录（支持 --tenant common|organizations|consumers|<domain> 与 --preset imap|imap_readonly|graph|graph_readonly）
python3 src/omni_mail/cli.py oauth2 login work you@company.com --client-id "<AZURE_CLIENT_ID>" --tenant organizations --default

# 或分两步非阻塞执行（适合 Agent / 脚本编排）
python3 src/omni_mail/cli.py oauth2 start work you@company.com --client-id "<AZURE_CLIENT_ID>"
python3 src/omni_mail/cli.py oauth2 complete <flow_id> --wait 30
```

---

## 支持的 22+ IMAP/SMTP 邮箱一览

| 邮箱类型 | Provider ID | 自动识别域名 | 认证方式 | 备注 |
| :--- | :--- | :--- | :--- | :--- |
| 网易 163 邮箱 | `netease_163` | `163.com` | 客户端授权码 | 自动发送 IMAP `ID` |
| 网易 126 / Yeah | `netease_126` / `netease_yeah` | `126.com`, `yeah.net` | 客户端授权码 | 自动发送 IMAP `ID` |
| 网易企业邮箱 | `netease_qiye` | `qiye.163.com` | 客户端授权密码 | 自动发送 IMAP `ID` |
| QQ / Foxmail | `qq` | `qq.com`, `foxmail.com`, `vip.qq.com` | 16 位授权码 | SSL 993 / 465 |
| 腾讯企业邮箱 | `tencent_exmail` | `exmail.qq.com` | 客户端专用密码 | SSL 993 / 465 |
| 阿里云 / 阿里企业邮 / 钉钉 | `aliyun` / `aliyun_qiye` | `aliyun.com`, `mxhichina.com` | 密码 / 安全密码 | SSL 993 / 465 |
| 飞书邮箱 | `feishu` | `feishu.cn`, `larksuite.com` | 三方专用密码 | SSL 993 / 465 |
| 新浪 / 搜狐 / 139 / 189 | `sina`, `sohu`, `china_139`, `china_189` | 对应主域名 | 客户端授权码 | SSL 993 / 465 |
| Gmail / Google Workspace | `gmail` | `gmail.com`, `googlemail.com` | App Password / XOAUTH2 | 支持 `[Gmail]/Drafts` 等 |
| Outlook / Hotmail / M365 | `outlook` | `outlook.com`, `hotmail.com`, `live.com` | **XOAUTH2 / Device Flow** | 内置 Device Flow 与自动刷新 Token |
| Apple iCloud Mail | `icloud` | `icloud.com`, `me.com`, `mac.com` | App 专用密码 | IMAP SSL / SMTP STARTTLS |
| Yahoo / Fastmail / Zoho / Yandex / GMX | `yahoo`, `fastmail`, `zoho`, `zoho_cn`, `yandex`, `gmx` | 对应域名 | App Password / 密码 | 全预设 |
| Proton Mail Bridge | `proton_bridge` | `proton.me`, `protonmail.com`, `pm.me` | Bridge 本地密码 | `127.0.0.1` 1143 / 1025 |
| 自定义邮局 / 企业域名 | `custom` | 任意域名 | 密码 / XOAUTH2 | 自定义主机、端口与加密 |

---

## 全部 24 个 MCP 工具一览

| 分类 | 数量 | 工具名 | 说明 |
| :--- | :---: | :--- | :--- |
| IMAP 账号与预设 | 5 | `list_providers`, `list_accounts`, `add_account`, `remove_account`, `test_account` | 22+ 邮箱预设查询、多账号安全增删（`0600`）与连通性自检 |
| OAuth2 登录 | 2 | `oauth2_device_start`, `oauth2_device_complete` | Microsoft 365 / Outlook Device Code Flow 交互式登录（支持 SSO & 2FA） |
| IMAP 读信与检索 | 5 | `list_folders`, `list_emails`, `search_emails`, `read_email`, `download_attachment` | `BODY.PEEK[]` 只读拉取、跨邮箱检索、完整正文与附件下载 |
| 增量监控 | 1 | `check_new_emails` | `UIDVALIDITY` + `last_uid` 游标增量监控、过滤规则与 macOS 通知 |
| IMAP 发信与整理 | 3 | `create_draft`, `send_email`, `manage_emails` | 存草稿箱、两阶段确认发信/回复与邮件批量整理 |
| macOS Apple Mail | 8 | `apple_mail_status`, `apple_mail_accounts`, `apple_mail_folders`, `apple_mail_list`, `apple_mail_search`, `apple_mail_read`, `apple_mail_save_attachment`, `apple_mail_create_draft` | 直连本机 `Mail.app` 状态检测、列账号/文件夹、只读浏览/搜索/读信、安全保存附件与仅存草稿（绝不自动发送） |

---

## 常用 IMAP CLI 命令示例

```bash
# 查看支持的 22+ 邮箱预设
python3 src/omni_mail/cli.py providers

# 添加 163 邮箱（自动识别 imap.163.com / smtp.163.com 与 IMAP ID）
python3 src/omni_mail/cli.py accounts add 163 yourname@163.com --default

# 测试 IMAP + SMTP 连通性
python3 src/omni_mail/cli.py accounts test --account 163 --smtp

# 查看最近 10 封未读邮件（不改动未读状态）
python3 src/omni_mail/cli.py list --account 163 --unread --limit 10

# 跨所有已配置邮箱搜索关键词
python3 src/omni_mail/cli.py search --account all --query "账单"

# 增量监控新邮件并弹出 macOS 通知
python3 src/omni_mail/cli.py check --account 163 --notify
```

---

## 本地测试与插件规范校验

```bash
# 运行全部单元测试（IMAP/OAuth2/MCP stdio、Apple Mail JXA、Streamable HTTP & 12 Harness）
python3 -m unittest discover -s tests -v

# 使用 Antigravity 官方校验器做严格检查（要求 exit 0 且 0 warning）
agy plugin validate --strict .
```

---

## 常见问题排查

- **163 / 126 邮箱报 `Unsafe Login`**：请确认账户配置中 `send_imap_id` 为 `true`（使用 `163.com` / `126.com` / `yeah.net` 域名时 OmniMail 已自动开启）。
- **IMAP 正常但 SMTP 报 `Connection unexpectedly closed`**：常见于本地代理 / VPN 出口默认封禁了 `25` / `465` / `587` 发信端口（防垃圾邮件策略）。在代理规则中将对应邮箱 SMTP 域名设为 `DIRECT` 直连即可恢复。
- **Outlook / Hotmail / 高校 M365 无法用密码登录**：微软已全面停用 Basic Auth IMAP，请使用 `oauth2_device_start` / `oauth2_device_complete`（或在 macOS 上直接通过 `apple_mail_*` 读取已登录的 Mail.app）。
- **Apple Mail 返回 `-1743` 或 `-600`**：`-1743` 表示未授予 macOS 自动化权限，请在「系统设置 → 隐私与安全性 → 自动化」中为宿主程序开启「邮件」权限；`-600` 表示 `Mail.app` 未运行或当前处于禁用 Apple Events IPC 的沙盒环境中。

---

## License

MIT License
