---
name: omni-mail
description: Manage, search, monitor, draft, and send emails across 22+ IMAP/SMTP providers (163, 126, yeah.net, QQ/Foxmail, Tencent/Aliyun/NetEase/Feishu enterprise mail, Gmail, Outlook/M365 XOAUTH2 Device Flow, iCloud, Yahoo, Fastmail, Zoho, Yandex, GMX, Proton Mail Bridge, custom servers) and local macOS Apple Mail (Mail.app) via the OmniMail MCP server.
---

# OmniMail Skill

Use the bundled `omni-mail` MCP server tools to manage multiple IMAP/SMTP accounts and local macOS Apple Mail (`Mail.app`) mailboxes through one unified interface.

## 1. Account Onboarding (IMAP / SMTP & OAuth2)

1. Call `list_accounts` first to see which IMAP/SMTP mailboxes are already connected.
2. If the user wants to connect a new mailbox, call `list_providers` to show the required auth type (`auth_code`, `app_password`, `xoauth2`, or `password`) and setup hint for their provider.
3. Call `add_account` with a short `alias` (e.g. `163`, `qq`, `work`), `email`, and credentials. Server host/port/security and NetEase IMAP `ID` handling are auto-detected from the domain.
   - For **Outlook / Microsoft 365**, use `oauth2_device_start` (with the user's Entra ID `client_id`) to get a `verification_uri` and `user_code`, ask the user to sign in via browser (supports university SSO & 2FA), and then call `oauth2_device_complete(flow_id=...)`. Or configure `add_account` directly with `auth_type="xoauth2"` (`oauth2_client_id` + `oauth2_refresh_token` or `oauth2_access_token`).
   - For **monitoring-only mailboxes**, set `readonly=true` so sending and modifications are enforced off.
4. Call `test_account` (with `check_smtp=true` if the user plans to send mail) to confirm login and folder visibility.

## 2. Direct macOS Apple Mail (`Mail.app`) Access

On macOS, OmniMail can read and draft directly against local **Apple Mail (`Mail.app`)** without storing extra IMAP passwords (ideal for accounts already signed in via university/enterprise SSO, Exchange, iCloud, or Gmail):

1. Call `apple_mail_status` first to verify Mail.app is running and macOS Automation permission is granted.
   - **macOS Automation Permission Note**: On first access, macOS prompts to allow Automation access to Mail. If denied (`-1743`), instruct the user to open **System Settings → Privacy & Security → Automation**, find their terminal or AI host app (e.g., Antigravity, Terminal, iTerm2, Cursor, Claude, Python), and enable **Mail**.
2. Discover local accounts and folders with `apple_mail_accounts` and `apple_mail_folders(account=...)`.
3. Browse and search without altering unread state:
   - `apple_mail_list(account=..., mailbox="INBOX", limit=15, unread_only=true, include_body=false)`
   - `apple_mail_search(query=..., sender=..., subject=..., account=..., mailbox=..., unread_only=false)`
4. Read full message details and save attachments safely:
   - `apple_mail_read(message_id=..., account=..., mailbox=...)` (accepts numeric Apple Mail `id` or RFC `Message-ID`; never marks messages read)
   - `apple_mail_save_attachment(message_id=..., filename=..., output_dir=...)` (rejects path traversal and symlinks)
5. Draft replies safely with `apple_mail_create_draft(to=[...], subject=..., body=..., cc=[...], bcc=[...], sender=..., visible=true)`:
   - Opens a compose draft in Apple Mail for human review and **never sends automatically**.

## 3. Reading, Searching & Monitoring (IMAP / SMTP)

- **List recent / unread**: `list_emails(account=..., folder="INBOX", limit=10, unread_only=true)` — always uses `BODY.PEEK[]` so unread state is preserved.
- **Cross-mailbox search**: `search_emails(account="all", query=..., from_filter=..., since="YYYY-MM-DD")` searches across every configured account (supports CJK/Unicode queries).
- **Full message & attachments**: `read_email(uid=..., account=...)` and `download_attachment(uid=..., filename=..., output_dir=...)`.
- **Incremental monitoring**: `check_new_emails(account=..., notify=true)` tracks `UIDVALIDITY` and `last_uid` per account/folder so repeated checks return only brand-new messages.

## 4. Drafting, Sending & Organizing Safely

- **Draft first**: Prefer `create_draft` (IMAP) or `apple_mail_create_draft` (macOS Mail.app) whenever the user wants to review before sending (`草稿箱` / `Drafts` / `[Gmail]/Drafts` are auto-resolved for IMAP).
- **2-phase send confirmation**:
  1. Call `send_email(..., confirm=false)` to generate a preview and short-lived `confirm_token`.
  2. Show the user the exact sender, recipients (`to`/`cc`/`bcc`), subject, attachments, and body preview.
  3. Only after explicit user approval, call `send_email(..., confirm=true, confirm_token=...)`.
- **2-phase destructive actions**: `manage_emails` for `move`, `trash`, and `permanent_delete` also requires previewing and confirming with the returned `confirm_token`.
