# OmniMail — Universal Multi-Provider Email Plugin & MCP Server

[中文文档](./README.md)

A **zero-dependency (Python 3.9+ stdlib only)** multi-provider IMAP/SMTP email plugin and Model Context Protocol (MCP) server for **Antigravity**, **Claude Desktop**, **Cursor**, and CLI workflows.

## Highlights

- **22+ Built-in Email Provider Presets + Custom Servers**:
  - **NetEase** (`163.com`, `126.com`, `yeah.net`, `qiye.163.com`) with automatic RFC 2971 IMAP `ID` handshake.
  - **QQ / Foxmail**, **Tencent Exmail**, **Aliyun / DingTalk Enterprise Mail**, **Feishu / Lark Mail**, Sina, Sohu, 139, 189.
  - **Global Providers**: Gmail (App Password & XOAUTH2), Outlook / Hotmail / Microsoft 365 (**built-in XOAUTH2 + refresh token renewal**), Apple iCloud, Yahoo, Fastmail, Zoho (Global & CN), Yandex, GMX, Proton Mail Bridge, and any custom IMAP/SMTP server.
- **Full Internationalization**: Built-in RFC 3501 Modified UTF-7 folder encoding/decoding and robust CJK charset handling (`GB18030`, `GBK`, `GB2312`, `Big5`, `UTF-8`).
- **Safety by Default**:
  - Read operations use `BODY.PEEK[]` so unread counts are never altered unintentionally.
  - Two-phase confirmation tokens for `send_email`, `move`, `trash`, and `permanent_delete`.
  - Per-account `readonly` enforcement and mode-`0600` local credential storage outside the repository.
  - Bundled `rules/AGENTS.md` prompt-injection defense rules.

## Installation

### Antigravity Plugin

```bash
agy plugin install https://github.com/IIIunar/omni-mail
```

Or install locally from a clone:

```bash
git clone https://github.com/IIIunar/omni-mail.git
cd omni-mail
bash scripts/install.sh
```

### Generic MCP Client (Claude Desktop / Cursor / etc.)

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

## Verification

```bash
python3 -m unittest discover -s tests -v
agy plugin validate --strict .
```

## License

MIT
