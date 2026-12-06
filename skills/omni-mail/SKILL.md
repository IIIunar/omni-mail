---
name: omni-mail
description: Manage, search, monitor, draft, and send emails across 22+ IMAP/SMTP email providers (163, 126, yeah.net, QQ/Foxmail, Tencent/Aliyun/NetEase/Feishu enterprise mail, Gmail, Outlook/M365 XOAUTH2, iCloud, Yahoo, Fastmail, Zoho, Yandex, GMX, Proton Mail Bridge, and custom servers) via the OmniMail MCP server.
---

# OmniMail Skill

Use the bundled `omni-mail` MCP server tools to manage multiple email accounts through one unified interface.

## 1. Account Onboarding

1. Call `list_accounts` first to see which mailboxes are already connected.
2. If the user wants to connect a new mailbox, call `list_providers` to show the required auth type (`auth_code`, `app_password`, `xoauth2`, or `password`) and setup hint for their provider.
3. Call `add_account` with a short `alias` (e.g. `163`, `qq`, `work`), `email`, and credentials. Server host/port/security and NetEase IMAP `ID` handling are auto-detected from the domain.
   - For **Outlook / Microsoft 365**, configure `auth_type="xoauth2"` with OAuth2 credentials (`oauth2_client_id` + `oauth2_refresh_token` or `oauth2_access_token`).
   - For **monitoring-only mailboxes**, set `readonly=true` so sending and modifications are enforced off.
4. Call `test_account` (with `check_smtp=true` if the user plans to send mail) to confirm login and folder visibility.

## 2. Reading, Searching & Monitoring

- **List recent / unread**: `list_emails(account=..., folder="INBOX", limit=10, unread_only=true)` — always uses `BODY.PEEK[]` so unread state is preserved.
- **Cross-mailbox search**: `search_emails(account="all", query=..., from_filter=..., since="YYYY-MM-DD")` searches across every configured account (supports CJK/Unicode queries).
- **Full message & attachments**: `read_email(uid=..., account=...)` and `download_attachment(uid=..., filename=..., output_dir=...)`.
- **Incremental monitoring**: `check_new_emails(account=..., notify=true)` tracks `UIDVALIDITY` and `last_uid` per account/folder so repeated checks return only brand-new messages.

## 3. Drafting, Sending & Organizing Safely

- **Draft first**: Prefer `create_draft` whenever the user wants to review in their mailbox Drafts folder (`草稿箱` / `Drafts` / `[Gmail]/Drafts` are auto-resolved).
- **2-phase send confirmation**:
  1. Call `send_email(..., confirm=false)` to generate a preview and short-lived `confirm_token`.
  2. Show the user the exact sender, recipients (`to`/`cc`/`bcc`), subject, attachments, and body preview.
  3. Only after explicit user approval, call `send_email(..., confirm=true, confirm_token=...)`.
- **2-phase destructive actions**: `manage_emails` for `move`, `trash`, and `permanent_delete` also requires previewing and confirming with the returned `confirm_token`.
