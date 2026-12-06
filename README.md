# OmniMail — 通用多邮箱 Antigravity 插件 & MCP Server

[English Documentation](./README.en.md)

**零第三方依赖（纯 Python 3.9+ 标准库）** 的多邮箱管理、搜索、增量监控与发信插件。同时支持作为 **Antigravity 原生插件**、**通用 MCP Server**（Claude Desktop / Cursor / Windsurf / Gemini CLI）以及 **独立命令行工具** 运行。

---

## 核心特性

- **开箱适配 22+ 国内外主流邮箱与自定义 IMAP/SMTP**
  - **网易系**（`163.com` / `126.com` / `yeah.net` / `qiye.163.com`）：自动完成 RFC 2971 IMAP `ID` 握手，彻底规避 `Unsafe Login` 报错。
  - **腾讯系**（QQ 邮箱 / Foxmail / 腾讯企业邮）、**阿里系**（阿里云邮箱 / 阿里企业邮 / 钉钉邮箱）、**飞书邮箱**、新浪、搜狐、139、189 邮箱。
  - **海外主流邮箱**：Gmail（App Password / XOAUTH2）、Outlook / Hotmail / Microsoft 365（**内置 XOAUTH2 与自动刷新 Token**）、Apple iCloud、Yahoo、Fastmail、Zoho（全球/中国区）、Yandex、GMX、Proton Mail Bridge。
  - **自建邮局 / 企业域名**：支持任意自定义 IMAP/SMTP 主机、端口与 `ssl` / `starttls` / `plain`。
- **完整中文兼容性**：内置 RFC 3501 Modified UTF-7 文件夹名编解码（自动识别 `草稿箱` / `已发送` / `已删除` / `垃圾邮件`），完美解析 `GB2312` / `GBK` / `GB18030` / `Big5` / `UTF-8` 邮件头与 HTML 正文。
- **多账号跨邮箱管理**：支持同时挂载多个邮箱别名（如 `163`、`qq`、`icloud`），`search_emails(account="all")` 一句话跨邮箱检索。
- **增量监控**：基于 `UIDVALIDITY` + `last_uid` 游标增量追踪新邮件，支持发件人黑白名单、关键词过滤、按天 JSONL 归档与 macOS 系统通知。
- **默认安全设计**：
  - **零污染读信**：全部读取/搜索/监控均使用 `BODY.PEEK[]`，绝不误把未读邮件标为已读。
  - **两阶段发送与删除确认**：`send_email` 及 `move` / `trash` / `permanent_delete` 必须先预览生成短效 `confirm_token`，用户确认后再真正执行。
  - **只读账户模式**：可为监控专用账号开启 `readonly: true`，物理禁止发信和修改操作。
  - **凭证本地隔离**：账号与授权码以 `0600` 权限保存在数据目录（绝不写入插件代码仓库）。
  - **Prompt Injection 防护**：内置 `rules/AGENTS.md` 与安全提示，防止 AI 误执行邮件正文中的恶意指令。

---

## 支持的邮箱一览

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
| Outlook / Hotmail / M365 | `outlook` | `outlook.com`, `hotmail.com`, `live.com` | **XOAUTH2** | 内置自动刷新 access token |
| Apple iCloud Mail | `icloud` | `icloud.com`, `me.com`, `mac.com` | App 专用密码 | IMAP SSL / SMTP STARTTLS |
| Yahoo / Fastmail / Zoho / Yandex / GMX | `yahoo`, `fastmail`, `zoho`, `zoho_cn`, `yandex`, `gmx` | 对应域名 | App Password / 密码 | 全预设 |
| Proton Mail Bridge | `proton_bridge` | `proton.me`, `protonmail.com`, `pm.me` | Bridge 本地密码 | `127.0.0.1` 1143 / 1025 |
| 自定义邮局 / 企业域名 | `custom` | 任意域名 | 密码 / XOAUTH2 | 自定义主机、端口与加密 |

---

## 快速安装

### 方式 1：作为 Antigravity 插件安装（推荐）

从 GitHub 仓库直接安装：

```bash
agy plugin install https://github.com/IIIunar/omni-mail
```

或者克隆到本地后运行安装脚本：

```bash
git clone https://github.com/IIIunar/omni-mail.git
cd omni-mail
bash scripts/install.sh
```

安装后重启或刷新 MCP Servers，即可在任意 Antigravity 对话中直接使用全部 14 个邮件工具。

### 方式 2：接入 Claude Desktop / Cursor / 其他 MCP 客户端

在客户端的 `mcp_config.json` / `claude_desktop_config.json` 中添加：

```json
{
  "mcpServers": {
    "omni-mail": {
      "command": "python3",
      "args": [
        "/path/to/omni-mail/src/omni_mail/mcp_server.py",
        "--data-dir",
        "/Users/<you>/.config/omni-mail"
      ]
    }
  }
}
```

### 方式 3：直接作为 CLI 命令行工具使用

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

## 提供的 14 个 MCP 工具

| 分类 | 工具名 | 说明 |
| :--- | :--- | :--- |
| 账号与预设 | `list_providers`, `list_accounts`, `add_account`, `remove_account`, `test_account` | 邮箱预设查询、多账号安全增删与连通性自检 |
| 读信与检索 | `list_folders`, `list_emails`, `search_emails`, `read_email`, `download_attachment` | 只读拉取、跨邮箱检索、完整正文与附件下载 |
| 增量监控 | `check_new_emails` | UID 游标增量监控、过滤规则与 macOS 通知 |
| 发信与整理 | `create_draft`, `send_email`, `manage_emails` | 存草稿箱、带两阶段确认的发信/回复与邮件整理 |

---

## 本地测试与插件规范校验

```bash
# 运行完整单元测试与 MCP JSON-RPC 协议测试
python3 -m unittest discover -s tests -v

# 使用 Antigravity 官方校验器做严格检查
agy plugin validate --strict .
```

---

## 常见问题排查

- **163 / 126 邮箱报 `Unsafe Login`**：请确认账户配置中 `send_imap_id` 为 `true`（使用 `163.com` / `126.com` / `yeah.net` 域名时 OmniMail 已自动开启）。
- **IMAP 正常但 SMTP 报 `Connection unexpectedly closed`**：常见于本地代理 / VPN 出口默认封禁了 `25` / `465` / `587` 发信端口（防垃圾邮件策略）。在代理规则中将 `DOMAIN-SUFFIX,163.com`（或对应邮箱 SMTP 域名）设为 `DIRECT` 直连即可恢复。
- **Outlook / Hotmail 无法使用密码登录**：微软已全面停用 Basic Auth IMAP，请改用 `auth_type="xoauth2"` 模式。

---

## License

MIT License
