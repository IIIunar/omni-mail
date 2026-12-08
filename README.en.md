# OmniMail — Universal Multi-Provider Email & macOS Apple Mail MCP Server

[中文文档](./README.md)

A **zero-dependency (Python 3.9+ stdlib only)** multi-provider IMAP/SMTP + direct **macOS Apple Mail (`Mail.app`)** email engine, CLI, and **Model Context Protocol (MCP)** server supporting both **stdio** and **Streamable HTTP + OpenAPI 3.1**. Ships with safe installers and verified configurations for **12 AI harnesses & platforms**.

---

## Highlights

- **22+ Built-in IMAP/SMTP Provider Presets + Custom Servers**:
  - **NetEase** (`163.com`, `126.com`, `yeah.net`, `qiye.163.com`) with automatic RFC 2971 IMAP `ID` handshake.
  - **QQ / Foxmail**, **Tencent Exmail**, **Aliyun / DingTalk Enterprise Mail**, **Feishu / Lark Mail**, Sina, Sohu, 139, 189.
  - **Global Providers**: Gmail (App Password & XOAUTH2), Outlook / Hotmail / Microsoft 365 (**built-in OAuth2 Device Code Flow + automatic refresh token renewal** for SSO & 2FA), Apple iCloud, Yahoo, Fastmail, Zoho (Global & CN), Yandex, GMX, Proton Mail Bridge, and any custom IMAP/SMTP server.
- **Direct macOS Apple Mail (`Mail.app`) Integration**:
  - Access accounts already signed into macOS Mail (university/enterprise SSO, Exchange, iCloud, Gmail) with **zero extra IMAP passwords** via static JXA scripts (`osascript -l JavaScript`, strictly parameterized through `argv` JSON).
  - Exposes 8 `apple_mail_*` tools: status & permission diagnostics, account/folder listing, read-only listing/search/reading, traversal-safe attachment saving, and **draft-only** compose (`apple_mail_create_draft` never calls `.send()`).
- **12 AI Harnesses & Platforms Supported**:
  - Atomic auto-installers (`omni-mail harness install <target>`) with automatic `.bak` backups for 9 local harnesses (`antigravity`, `claude-code`, `codex`, `gemini-cli`, `deepseek-harness` / `dsh`, `trae`, `cursor`, `claude-desktop`, `windsurf`) plus optional `--install-skill`.
  - Honest Streamable HTTP / OpenAPI 3.1 / UI setup guides for 3 cloud/UI platforms (`chatgpt`, `deepseek`, `doubao` / Coze / Volcengine Ark) without fabricating invalid local config files.
- **Pure-Stdlib Streamable HTTP MCP & OpenAPI 3.1 Bridge**:
  - Implements MCP Streamable HTTP (`2025-03-26` / `2025-06-18`) at `/mcp`, dynamic `/openapi.json`, `/api/tools/<name>`, and `/healthz`.
  - Defaults to loopback `127.0.0.1:8765`, refuses non-loopback binds without `--auth-token` / `OMNI_MAIL_HTTP_TOKEN`, enforces `Origin` DNS-rebinding checks, and uses constant-time `hmac.compare_digest` Bearer auth.
- **Full Internationalization**: RFC 3501 Modified UTF-7 folder encoding/decoding (`草稿箱`, `已发送`, `[Gmail]/Drafts`) and robust CJK charset handling (`GB18030`, `GBK`, `GB2312`, `Big5`, `UTF-8`).
- **Safety by Default**:
  - Read operations use `BODY.PEEK[]` (IMAP) and never mutate `readStatus` (Apple Mail).
  - Two-phase confirmation tokens for `send_email`, `move`, `trash`, and `permanent_delete`.
  - Per-account `readonly` mode, mode-`0600` local credential storage outside the repo, and `rules/AGENTS.md` prompt-injection defenses covering both IMAP and Apple Mail.

---

## Supported AI Harnesses & Platforms (12 Total)

| Harness / Platform | CLI Target / Aliases | Transports | Auto-Install | Notes / Config Path |
| :--- | :--- | :--- | :---: | :--- |
| **Antigravity** | `antigravity`, `agy` | Native Plugin (`stdio` + Skill + Rules) | Yes | `agy plugin install` or `bash scripts/install.sh` (repo root stays pure Antigravity and passes `agy plugin validate --strict`) |
| **Claude Code** | `claude-code`, `claude` | `stdio`, `streamable-http`, `SKILL.md` | Yes | Merges into `~/.claude.json` (or `.mcp.json`); plugin templates in `adapters/claude-code/` |
| **OpenAI Codex** | `codex` | `stdio`, `streamable-http`, `SKILL.md` | Yes | Merges `[mcp_servers.omni-mail]` into `~/.codex/config.toml` (or `.codex/config.toml`) |
| **Gemini CLI** | `gemini-cli`, `gemini` | `stdio`, `streamable-http` (`httpUrl`), `SKILL.md` | Yes | Merges into `~/.gemini/settings.json` (or `.gemini/settings.json`); extension template in `adapters/gemini-cli/` |
| **DeepSeek Harness (`dsh`)** | `deepseek-harness`, `dsh` | `stdio`, `streamable-http`, `SKILL.md` | Yes | Non-destructive `- insert:` Cordis YAML overlay merged into `~/.dsh/cordis.patch.yml` |
| **Trae / Trae CN** | `trae`, `trae-cn` | `stdio`, `streamable-http`, `SKILL.md` | Yes | Auto-detects `Trae` vs `Trae CN` `User/mcp.json` or project `.trae/mcp.json` |
| **Cursor** | `cursor` | `stdio`, `streamable-http` | Yes | Merges into `~/.cursor/mcp.json` (or `.cursor/mcp.json`) |
| **Claude Desktop** | `claude-desktop` | `stdio` | Yes | Merges into OS `claude_desktop_config.json` |
| **Windsurf** | `windsurf`, `codeium` | `stdio`, `streamable-http` (`serverUrl`) | Yes | Merges into `~/.codeium/windsurf/mcp_config.json` |
| **ChatGPT** | `chatgpt`, `gpt` | `streamable-http`, OpenAPI Actions | Manual UI | **No local `stdio`**; expose HTTP server over HTTPS tunnel for Developer Mode Connectors (`/mcp`) or Custom GPT Actions (`/openapi.json` + Bearer) |
| **DeepSeek** | `deepseek` | API OpenAPI bridge / `dsh` / Cherry Studio / Cline | Manual / API | `chat.deepseek.com` has **no built-in MCP loader**; use `dsh`, Cherry Studio / Cline (`stdio`), or DeepSeek API function calling against `/openapi.json` + `/api/tools/*` |
| **Doubao (豆包) / Coze (扣子) / Volcengine Ark (火山方舟)** | `doubao`, `豆包`, `coze`, `ark` | Desktop UI `stdio` form, Remote MCP, OpenAPI | Manual UI / API | **No public local config file**; configure Doubao Desktop Connector UI form (`stdio`, build-dependent), Volcengine Ark Responses API (`ark-beta-mcp: true` + `/mcp`), or Coze OpenAPI plugin (`/openapi.json` + Bearer) |

---

## Installation

### 1. Antigravity Plugin (Recommended)

```bash
agy plugin install https://github.com/IIIunar/omni-mail
```

Or install locally from a clone:

```bash
git clone https://github.com/IIIunar/omni-mail.git
cd omni-mail
bash scripts/install.sh
```

### 2. Multi-Harness Auto-Installer & Config Generator

```bash
# Inspect all 12 supported harnesses
python3 src/omni_mail/cli.py harness list

# Preview generated config, CLI commands, and steps (read-only)
python3 src/omni_mail/cli.py harness config claude-code
python3 src/omni_mail/cli.py harness config dsh
python3 src/omni_mail/cli.py harness install codex --dry-run

# Atomically install with automatic .bak backup (+ optional SKILL.md)
python3 src/omni_mail/cli.py harness install claude-code --install-skill
python3 src/omni_mail/cli.py harness install codex --install-skill
python3 src/omni_mail/cli.py harness install gemini-cli --install-skill
python3 src/omni_mail/cli.py harness install dsh --install-skill
python3 src/omni_mail/cli.py harness install trae --install-skill
python3 src/omni_mail/cli.py harness install cursor

# Equivalent shortcut via scripts/install.sh
bash scripts/install.sh claude-code --install-skill
```

For manual cloud/UI platforms, inspect exact snippets and commands with:
`python3 src/omni_mail/cli.py harness config chatgpt` / `deepseek` / `doubao`.

### 3. Streamable HTTP MCP & OpenAPI 3.1 Server

```bash
export OMNI_MAIL_HTTP_TOKEN="replace-with-a-strong-random-token"
python3 src/omni_mail/cli.py mcp --transport http --host 127.0.0.1 --port 8765 \
  --allowed-origins https://chatgpt.com \
  --public-url https://your-tunnel.example.com
```

Endpoints exposed:
- `POST /mcp` (and `DELETE /mcp`): MCP Streamable HTTP JSON-RPC 2.0 endpoint
- `GET /openapi.json`: Dynamically generated OpenAPI 3.1.0 schema covering all 24 tools
- `GET /api/tools` and `POST /api/tools/<tool_name>`: Bearer-authenticated REST / OpenAI tool bridge
- `GET /healthz`: Health endpoint

> **Security Warning**: Never expose an unauthenticated public tunnel to your mailbox. Always configure a strong `OMNI_MAIL_HTTP_TOKEN` (and/or an OAuth access proxy) and restrict `--allowed-origins`.

---

## Direct macOS Apple Mail (`Mail.app`) Usage

```bash
# Diagnose Mail.app status, Automation permission, and unread count
python3 src/omni_mail/cli.py apple-mail status

# List local Apple Mail accounts & folders
python3 src/omni_mail/cli.py apple-mail accounts
python3 src/omni_mail/cli.py apple-mail folders

# List & search messages without changing unread state
python3 src/omni_mail/cli.py apple-mail list --mailbox INBOX --unread --limit 15
python3 src/omni_mail/cli.py apple-mail search --query "invoice" --limit 20

# Read full message and save attachment safely
python3 src/omni_mail/cli.py apple-mail read <message_id>
python3 src/omni_mail/cli.py apple-mail save-attachment <message_id> "report.pdf" --output-dir ./downloads

# Create a draft in Mail.app for human review (never auto-sends)
python3 src/omni_mail/cli.py apple-mail draft --to colleague@example.com --subject "Draft" --body "Hello"
```

**macOS Automation Permission**: On first run, macOS prompts for Automation access to Mail. If denied (`-1743`), enable **Mail** for your terminal or AI host app (Antigravity, Terminal, iTerm2, Cursor, Claude, Python) in **System Settings → Privacy & Security → Automation**.

---

## Outlook / Microsoft 365 OAuth2 Device Flow

For Outlook, Hotmail, and Microsoft 365 (including university/enterprise SSO & 2FA):

- **MCP Tools**: Call `oauth2_device_start(alias=..., email=..., client_id=...)` → user opens `verification_uri` and enters `user_code` → call `oauth2_device_complete(flow_id=...)` to persist XOAUTH2 credentials locally at mode `0600`.
- **CLI**:

```bash
python3 src/omni_mail/cli.py oauth2 login work you@company.com \
  --client-id "<AZURE_CLIENT_ID>" --tenant organizations --preset imap --default
```

---

## All 24 MCP Tools

| Category | Count | Tools | Purpose |
| :--- | :---: | :--- | :--- |
| IMAP Accounts & Providers | 5 | `list_providers`, `list_accounts`, `add_account`, `remove_account`, `test_account` | 22+ provider presets, mode-`0600` account management, live connectivity checks |
| OAuth2 Device Flow | 2 | `oauth2_device_start`, `oauth2_device_complete` | Interactive Microsoft 365 / Outlook XOAUTH2 login (supports SSO & 2FA) |
| IMAP Reading & Search | 5 | `list_folders`, `list_emails`, `search_emails`, `read_email`, `download_attachment` | `BODY.PEEK[]` read-only browsing, cross-mailbox search, full bodies & attachments |
| Incremental Monitoring | 1 | `check_new_emails` | `UIDVALIDITY` + `last_uid` cursor polling, filter rules, macOS notifications |
| IMAP Draft, Send & Manage | 3 | `create_draft`, `send_email`, `manage_emails` | Drafts folder creation, 2-phase confirmed sending/replies & batch management |
| macOS Apple Mail | 8 | `apple_mail_status`, `apple_mail_accounts`, `apple_mail_folders`, `apple_mail_list`, `apple_mail_search`, `apple_mail_read`, `apple_mail_save_attachment`, `apple_mail_create_draft` | Direct local `Mail.app` diagnostics, accounts/folders, read-only listing/search/read, safe attachment saving, draft-only compose |

---

## Verification

```bash
python3 -m unittest discover -s tests -v
agy plugin validate --strict .
```

---

## License

MIT
