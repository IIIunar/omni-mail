#!/usr/bin/env python3
"""Standalone CLI for OmniMail (multi-provider IMAP/SMTP + Apple Mail manager, harness installer & MCP server)."""

import argparse
import getpass
import json
import sys
import time
from pathlib import Path
from typing import Any, List, Optional

_SRC_ROOT = str(Path(__file__).resolve().parents[1])
if _SRC_ROOT not in sys.path:
    sys.path.insert(0, _SRC_ROOT)

from omni_mail import __version__
from omni_mail.apple_mail import AppleMailClient
from omni_mail.client import OmniMailEngine
from omni_mail.harnesses import (
    DEFAULT_HTTP_URL,
    generate_harness_config,
    install_harness,
    list_harnesses,
)
from omni_mail.http_transport import DEFAULT_HTTP_HOST, DEFAULT_HTTP_PORT, serve_http
from omni_mail.mcp_server import OmniMailMCPServer, _parse_allowed_origins
from omni_mail.oauth2 import begin_device_login, finish_device_login
from omni_mail.providers import list_all_providers
from omni_mail.storage import DataStore


def _detect_project_root() -> Path:
    candidate = Path(__file__).resolve().parents[2]
    if (candidate / "src" / "omni_mail" / "mcp_server.py").exists():
        return candidate
    return Path.cwd().resolve()


def _print_json(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="omni-mail",
        description="Universal multi-provider IMAP/SMTP email manager, monitor, and MCP server.",
    )
    parser.add_argument("--version", action="version", version=f"omni-mail {__version__}")
    parser.add_argument("--data-dir", type=Path, default=None, help="Override data directory (~/.config/omni-mail)")

    sub = parser.add_subparsers(dest="cmd", required=True)

    # providers
    sub.add_parser("providers", help="List all 22+ built-in email provider presets")

    # accounts
    p_acc = sub.add_parser("accounts", help="Manage local email accounts")
    acc_sub = p_acc.add_subparsers(dest="acc_cmd", required=True)
    acc_sub.add_parser("list", help="List configured accounts")

    p_add = acc_sub.add_parser("add", help="Add or update an email account")
    p_add.add_argument("alias", help="Short alias, e.g. 163, qq, icloud")
    p_add.add_argument("email", help="Email address")
    p_add.add_argument("--password", default="", help="Authorization code / app password (prompts securely if omitted)")
    p_add.add_argument("--provider", default=None, help="Explicit provider id")
    p_add.add_argument("--display-name", default="")
    p_add.add_argument("--username", default=None)
    p_add.add_argument("--imap-host", default=None)
    p_add.add_argument("--imap-port", type=int, default=None)
    p_add.add_argument("--imap-security", choices=("ssl", "starttls", "plain"), default=None)
    p_add.add_argument("--smtp-host", default=None)
    p_add.add_argument("--smtp-port", type=int, default=None)
    p_add.add_argument("--smtp-security", choices=("ssl", "starttls", "plain"), default=None)
    p_add.add_argument("--auth-type", choices=("password", "xoauth2"), default=None)
    p_add.add_argument("--oauth2-client-id", default="")
    p_add.add_argument("--oauth2-client-secret", default="")
    p_add.add_argument("--oauth2-refresh-token", default="")
    p_add.add_argument("--oauth2-access-token", default="")
    p_add.add_argument("--oauth2-token-url", default="")
    p_add.add_argument("--oauth2-scope", default="")
    p_add.add_argument("--readonly", action="store_true")
    p_add.add_argument("--default", action="store_true", dest="set_default")

    p_rm = acc_sub.add_parser("remove", help="Remove an account")
    p_rm.add_argument("alias")

    p_test = acc_sub.add_parser("test", help="Test IMAP/SMTP connectivity")
    p_test.add_argument("--account", default=None)
    p_test.add_argument("--smtp", action="store_true", help="Also verify SMTP login")

    # oauth2 (Microsoft 365 / Outlook Device Code Flow)
    p_oauth = sub.add_parser("oauth2", help="Interactive Microsoft 365 / Outlook OAuth2 Device Code login")
    oauth_sub = p_oauth.add_subparsers(dest="oauth_cmd", required=True)

    p_ostart = oauth_sub.add_parser("start", help="Start non-blocking Microsoft Device Code authorization")
    p_ostart.add_argument("alias", help="Account alias, e.g. cuhk or outlook")
    p_ostart.add_argument("email", help="Full Outlook / Microsoft 365 email address")
    p_ostart.add_argument("--client-id", required=True, help="Microsoft Entra ID / Azure App Registration client ID")
    p_ostart.add_argument("--tenant", default="common", help="Entra tenant: common, organizations, consumers, domain, or GUID")
    p_ostart.add_argument("--preset", choices=("imap", "imap_readonly", "graph", "graph_readonly"), default="imap")
    p_ostart.add_argument("--scope", default="", help="Optional custom space-separated OAuth2 scope")
    p_ostart.add_argument("--provider", default="outlook")
    p_ostart.add_argument("--display-name", default="")
    p_ostart.add_argument("--readonly", action="store_true")
    p_ostart.add_argument("--default", action="store_true", dest="set_default")

    p_ocomp = oauth_sub.add_parser("complete", help="Complete a pending Device Code login and save account")
    p_ocomp.add_argument("flow_id", help="flow_id returned by 'oauth2 start'")
    p_ocomp.add_argument("--wait", type=int, default=0, help="Seconds to poll while waiting for user sign-in")

    p_ologin = oauth_sub.add_parser("login", help="One-shot interactive Microsoft Device Code login")
    p_ologin.add_argument("alias", help="Account alias, e.g. cuhk or outlook")
    p_ologin.add_argument("email", help="Full Outlook / Microsoft 365 email address")
    p_ologin.add_argument("--client-id", required=True, help="Microsoft Entra ID / Azure App Registration client ID")
    p_ologin.add_argument("--tenant", default="common")
    p_ologin.add_argument("--preset", choices=("imap", "imap_readonly", "graph", "graph_readonly"), default="imap")
    p_ologin.add_argument("--scope", default="")
    p_ologin.add_argument("--provider", default="outlook")
    p_ologin.add_argument("--display-name", default="")
    p_ologin.add_argument("--readonly", action="store_true")
    p_ologin.add_argument("--default", action="store_true", dest="set_default")
    p_ologin.add_argument("--timeout", type=int, default=300, help="Max seconds to wait for browser authorization")

    # folders
    p_fld = sub.add_parser("folders", help="List mailbox folders")
    p_fld.add_argument("--account", default=None)

    # list
    p_lst = sub.add_parser("list", help="List recent or unread emails")
    p_lst.add_argument("--account", default=None)
    p_lst.add_argument("--folder", default="INBOX")
    p_lst.add_argument("--limit", type=int, default=10)
    p_lst.add_argument("--unread", action="store_true")

    # search
    p_srch = sub.add_parser("search", help="Search emails (use --account all for cross-mailbox search)")
    p_srch.add_argument("--account", default=None)
    p_srch.add_argument("--folder", default="INBOX")
    p_srch.add_argument("--query", default="")
    p_srch.add_argument("--from", dest="from_filter", default="")
    p_srch.add_argument("--subject", dest="subject_filter", default="")
    p_srch.add_argument("--since", default="")
    p_srch.add_argument("--before", default="")
    p_srch.add_argument("--unread", action="store_true")
    p_srch.add_argument("--limit", type=int, default=20)

    # read
    p_rd = sub.add_parser("read", help="Read full email by UID")
    p_rd.add_argument("uid", type=int)
    p_rd.add_argument("--account", default=None)
    p_rd.add_argument("--folder", default="INBOX")
    p_rd.add_argument("--mark-read", action="store_true")

    # download
    p_dl = sub.add_parser("download", help="Download an attachment by UID and filename")
    p_dl.add_argument("uid", type=int)
    p_dl.add_argument("filename")
    p_dl.add_argument("--output-dir", default=".")
    p_dl.add_argument("--account", default=None)
    p_dl.add_argument("--folder", default="INBOX")

    # check
    p_chk = sub.add_parser("check", help="Incremental check for newly arrived emails")
    p_chk.add_argument("--account", default=None)
    p_chk.add_argument("--folder", default="INBOX")
    p_chk.add_argument("--dry-run", action="store_true")
    p_chk.add_argument("--init-recent", type=int, default=0)
    p_chk.add_argument("--unread", action="store_true")
    p_chk.add_argument("--notify", action="store_true")

    # daemon
    p_dm = sub.add_parser("daemon", help="Continuously poll for new emails")
    p_dm.add_argument("--account", default=None)
    p_dm.add_argument("--folder", default="INBOX")
    p_dm.add_argument("--interval", type=int, default=300)
    p_dm.add_argument("--notify", action="store_true")

    # draft
    p_dr = sub.add_parser("draft", help="Save a draft email")
    p_dr.add_argument("--account", default=None)
    p_dr.add_argument("--to", nargs="+", required=True)
    p_dr.add_argument("--cc", nargs="*", default=None)
    p_dr.add_argument("--subject", required=True)
    p_dr.add_argument("--body", required=True)
    p_dr.add_argument("--html", default=None)
    p_dr.add_argument("--attach", nargs="*", default=None)

    # send
    p_sd = sub.add_parser("send", help="Send an email (2-phase confirmation unless --confirm + --token provided)")
    p_sd.add_argument("--account", default=None)
    p_sd.add_argument("--to", nargs="+", required=True)
    p_sd.add_argument("--cc", nargs="*", default=None)
    p_sd.add_argument("--bcc", nargs="*", default=None)
    p_sd.add_argument("--subject", required=True)
    p_sd.add_argument("--body", required=True)
    p_sd.add_argument("--html", default=None)
    p_sd.add_argument("--attach", nargs="*", default=None)
    p_sd.add_argument("--reply-to-uid", type=int, default=None)
    p_sd.add_argument("--confirm", action="store_true")
    p_sd.add_argument("--token", default="")

    # manage
    p_mg = sub.add_parser("manage", help="Mark read/unread, flag, move, or delete messages")
    p_mg.add_argument("action", choices=("mark_read", "mark_unread", "flag", "unflag", "move", "trash", "permanent_delete"))
    p_mg.add_argument("uids", nargs="+", type=int)
    p_mg.add_argument("--account", default=None)
    p_mg.add_argument("--folder", default="INBOX")
    p_mg.add_argument("--dest", default=None)
    p_mg.add_argument("--confirm", action="store_true")
    p_mg.add_argument("--token", default="")

    # apple-mail (macOS Mail.app JXA integration)
    p_am = sub.add_parser("apple-mail", help="Access local macOS Apple Mail (Mail.app) directly")
    am_sub = p_am.add_subparsers(dest="am_cmd", required=True)
    am_sub.add_parser("status", help="Check Apple Mail running state, Automation permission, and unread summary")
    am_sub.add_parser("accounts", help="List configured accounts in Apple Mail")

    p_am_fld = am_sub.add_parser("folders", help="List Apple Mail folders/mailboxes")
    p_am_fld.add_argument("--account", default=None, help="Filter by Apple Mail account name or email")

    p_am_lst = am_sub.add_parser("list", help="List recent or unread messages from Apple Mail")
    p_am_lst.add_argument("--account", default=None)
    p_am_lst.add_argument("--mailbox", default="INBOX")
    p_am_lst.add_argument("--limit", type=int, default=15)
    p_am_lst.add_argument("--unread", action="store_true")
    p_am_lst.add_argument("--include-body", action="store_true")
    p_am_lst.add_argument("--max-body-chars", type=int, default=400)

    p_am_srch = am_sub.add_parser("search", help="Search messages in Apple Mail")
    p_am_srch.add_argument("--query", default="")
    p_am_srch.add_argument("--sender", default="")
    p_am_srch.add_argument("--subject", default="")
    p_am_srch.add_argument("--account", default=None)
    p_am_srch.add_argument("--mailbox", default=None)
    p_am_srch.add_argument("--unread", action="store_true")
    p_am_srch.add_argument("--limit", type=int, default=20)
    p_am_srch.add_argument("--max-body-chars", type=int, default=400)

    p_am_rd = am_sub.add_parser("read", help="Read full message from Apple Mail by id or Message-ID")
    p_am_rd.add_argument("message_id", help="Apple Mail numeric id or RFC Message-ID")
    p_am_rd.add_argument("--account", default=None)
    p_am_rd.add_argument("--mailbox", default=None)
    p_am_rd.add_argument("--max-body-chars", type=int, default=8000)

    p_am_att = am_sub.add_parser("save-attachment", help="Save an attachment from an Apple Mail message")
    p_am_att.add_argument("message_id", help="Apple Mail numeric id or RFC Message-ID")
    p_am_att.add_argument("filename", help="Exact attachment filename")
    p_am_att.add_argument("--output-dir", default=".")
    p_am_att.add_argument("--account", default=None)
    p_am_att.add_argument("--mailbox", default=None)

    p_am_dr = am_sub.add_parser("draft", help="Create a draft compose message in Apple Mail (never auto-sends)")
    p_am_dr.add_argument("--to", nargs="+", required=True)
    p_am_dr.add_argument("--subject", required=True)
    p_am_dr.add_argument("--body", required=True)
    p_am_dr.add_argument("--cc", nargs="*", default=None)
    p_am_dr.add_argument("--bcc", nargs="*", default=None)
    p_am_dr.add_argument("--sender", default=None)
    p_am_dr.add_argument("--hidden", action="store_true", help="Create draft without opening compose window")

    # harness (Multi-harness MCP / skill adapter & safe installer)
    p_hrn = sub.add_parser("harness", help="List, generate configs for, or install OmniMail across AI harnesses")
    hrn_sub = p_hrn.add_subparsers(dest="hrn_cmd", required=True)
    hrn_sub.add_parser("list", help="List all 12 supported AI harnesses and platforms")

    p_hrn_cfg = hrn_sub.add_parser("config", help="Generate config snippet, CLI commands, and setup steps for a harness")
    p_hrn_cfg.add_argument("target", help="Harness ID or alias (e.g. antigravity, claude-code, codex, gemini-cli, trae, dsh, chatgpt, doubao, deepseek, cursor, claude-desktop, windsurf)")
    p_hrn_cfg.add_argument("--http-url", default=DEFAULT_HTTP_URL, help=f"Streamable HTTP MCP URL (default {DEFAULT_HTTP_URL})")
    p_hrn_cfg.add_argument("--auth-token", default="", help="Optional Bearer token placeholder/value for HTTP config")
    p_hrn_cfg.add_argument("--transport", choices=("auto", "stdio", "http", "streamable-http"), default="auto")
    p_hrn_cfg.add_argument("--scope", choices=("user", "project"), default="user")

    p_hrn_inst = hrn_sub.add_parser("install", help="Safely merge/install OmniMail into a target harness config (with .bak backup)")
    p_hrn_inst.add_argument("target", help="Harness ID or alias")
    p_hrn_inst.add_argument("--dry-run", action="store_true", help="Preview changes without writing any files")
    p_hrn_inst.add_argument("--scope", choices=("user", "project"), default="user")
    p_hrn_inst.add_argument("--install-skill", action="store_true", help="Also install skills/omni-mail/SKILL.md for supported harnesses")
    p_hrn_inst.add_argument("--http-url", default=DEFAULT_HTTP_URL, help=f"Streamable HTTP MCP URL (default {DEFAULT_HTTP_URL})")
    p_hrn_inst.add_argument("--auth-token", default="", help="Optional Bearer token for HTTP config")
    p_hrn_inst.add_argument("--transport", choices=("auto", "stdio", "http", "streamable-http"), default="auto")

    # mcp
    p_mcp = sub.add_parser("mcp", help="Run the MCP JSON-RPC 2.0 server (stdio or Streamable HTTP)")
    p_mcp.add_argument("--transport", choices=("stdio", "http"), default="stdio", help="MCP transport mode (default stdio)")
    p_mcp.add_argument("--host", default=DEFAULT_HTTP_HOST, help=f"HTTP bind host when --transport=http (default {DEFAULT_HTTP_HOST})")
    p_mcp.add_argument("--port", type=int, default=DEFAULT_HTTP_PORT, help=f"HTTP TCP port when --transport=http (default {DEFAULT_HTTP_PORT})")
    p_mcp.add_argument("--auth-token", default=None, help="Bearer token for --transport=http (falls back to $OMNI_MAIL_HTTP_TOKEN)")
    p_mcp.add_argument("--allowed-origins", action="append", default=[], help="Additional allowed Origin header(s) for --transport=http")
    p_mcp.add_argument("--public-url", default=None, help="Public HTTPS base URL used in /openapi.json when --transport=http")
    p_mcp.add_argument("--quiet", action="store_true", help="Suppress HTTP access logs and startup banner")

    args = parser.parse_args(argv)
    store = DataStore(args.data_dir)
    engine = OmniMailEngine(store)

    if args.cmd == "mcp":
        server = OmniMailMCPServer(data_dir=args.data_dir)
        if args.transport == "http":
            try:
                return serve_http(
                    data_dir=args.data_dir,
                    host=args.host,
                    port=args.port,
                    auth_token=args.auth_token,
                    allowed_origins=_parse_allowed_origins(args.allowed_origins),
                    public_url=args.public_url,
                    quiet=args.quiet,
                    mcp_server=server,
                )
            except ValueError as exc:
                print(f"Error: {exc}", file=sys.stderr)
                return 2
        return server.serve_stdio()
    if args.cmd == "apple-mail":
        am = AppleMailClient()
        if args.am_cmd == "status":
            _print_json(am.status())
        elif args.am_cmd == "accounts":
            _print_json(am.list_accounts())
        elif args.am_cmd == "folders":
            _print_json(am.list_folders(account=args.account))
        elif args.am_cmd == "list":
            _print_json(
                am.list_messages(
                    account=args.account,
                    mailbox=args.mailbox,
                    limit=args.limit,
                    unread_only=args.unread,
                    include_body=args.include_body,
                    max_body_chars=args.max_body_chars,
                )
            )
        elif args.am_cmd == "search":
            _print_json(
                am.search_messages(
                    query=args.query,
                    sender=args.sender,
                    subject=args.subject,
                    account=args.account,
                    mailbox=args.mailbox,
                    unread_only=args.unread,
                    limit=args.limit,
                    max_body_chars=args.max_body_chars,
                )
            )
        elif args.am_cmd == "read":
            _print_json(
                am.read_message(
                    message_id=args.message_id,
                    account=args.account,
                    mailbox=args.mailbox,
                    max_body_chars=args.max_body_chars,
                )
            )
        elif args.am_cmd == "save-attachment":
            _print_json(
                am.save_attachment(
                    message_id=args.message_id,
                    filename=args.filename,
                    output_dir=args.output_dir,
                    account=args.account,
                    mailbox=args.mailbox,
                )
            )
        elif args.am_cmd == "draft":
            _print_json(
                am.create_draft(
                    to=args.to,
                    subject=args.subject,
                    body=args.body,
                    cc=args.cc,
                    bcc=args.bcc,
                    sender=args.sender,
                    visible=not args.hidden,
                )
            )
        return 0
    if args.cmd == "harness":
        project_root = _detect_project_root()
        if args.hrn_cmd == "list":
            _print_json(list_harnesses())
        elif args.hrn_cmd == "config":
            try:
                _print_json(
                    generate_harness_config(
                        harness_id=args.target,
                        project_root=project_root,
                        data_dir=store.data_dir,
                        http_url=args.http_url,
                        auth_token=args.auth_token,
                        transport=args.transport,
                        scope=args.scope,
                    )
                )
            except ValueError as exc:
                print(f"Error: {exc}", file=sys.stderr)
                return 2
        elif args.hrn_cmd == "install":
            try:
                _print_json(
                    install_harness(
                        harness_id=args.target,
                        project_root=project_root,
                        data_dir=store.data_dir,
                        dry_run=args.dry_run,
                        scope=args.scope,
                        http_url=args.http_url,
                        auth_token=args.auth_token,
                        transport=args.transport,
                        install_skill=args.install_skill,
                    )
                )
            except ValueError as exc:
                print(f"Error: {exc}", file=sys.stderr)
                return 2
        return 0
    if args.cmd == "providers":
        _print_json(list_all_providers())
        return 0
    if args.cmd == "accounts":
        if args.acc_cmd == "list":
            _print_json(store.list_accounts_public())
        elif args.acc_cmd == "add":
            secret = args.password
            if (args.auth_type or "password") == "password" and not secret and not args.oauth2_refresh_token and not args.oauth2_access_token:
                if sys.stdin.isatty():
                    secret = getpass.getpass(f"Password / Authorization code for {args.email}: ")
            _print_json(
                store.add_account(
                    alias=args.alias,
                    email=args.email,
                    password=secret,
                    provider=args.provider,
                    display_name=args.display_name,
                    username=args.username,
                    imap_host=args.imap_host,
                    imap_port=args.imap_port,
                    imap_security=args.imap_security,
                    smtp_host=args.smtp_host,
                    smtp_port=args.smtp_port,
                    smtp_security=args.smtp_security,
                    auth_type=args.auth_type,
                    oauth2_client_id=args.oauth2_client_id,
                    oauth2_client_secret=args.oauth2_client_secret,
                    oauth2_refresh_token=args.oauth2_refresh_token,
                    oauth2_access_token=args.oauth2_access_token,
                    oauth2_token_url=args.oauth2_token_url,
                    oauth2_scope=args.oauth2_scope,
                    readonly=args.readonly,
                    set_default=args.set_default,
                )
            )
        elif args.acc_cmd == "remove":
            _print_json({"alias": args.alias, "removed": store.remove_account(args.alias)})
        elif args.acc_cmd == "test":
            _print_json(engine.test_account(alias=args.account, check_smtp=args.smtp))
        return 0
    if args.cmd == "oauth2":
        if args.oauth_cmd == "start":
            _print_json(
                begin_device_login(
                    store=store,
                    alias=args.alias,
                    email=args.email,
                    client_id=args.client_id,
                    tenant=args.tenant,
                    preset=args.preset,
                    custom_scope=args.scope,
                    provider=args.provider,
                    display_name=args.display_name,
                    readonly=args.readonly,
                    set_default=args.set_default,
                )
            )
        elif args.oauth_cmd == "complete":
            _print_json(finish_device_login(store=store, flow_id=args.flow_id, wait_seconds=args.wait))
        elif args.oauth_cmd == "login":
            started = begin_device_login(
                store=store,
                alias=args.alias,
                email=args.email,
                client_id=args.client_id,
                tenant=args.tenant,
                preset=args.preset,
                custom_scope=args.scope,
                provider=args.provider,
                display_name=args.display_name,
                readonly=args.readonly,
                set_default=args.set_default,
            )
            print(
                f"Open {started['verification_uri']} and enter code: {started['user_code']}",
                file=sys.stderr,
                flush=True,
            )
            _print_json(finish_device_login(store=store, flow_id=started["flow_id"], wait_seconds=args.timeout))
        return 0
    if args.cmd == "folders":
        _print_json(engine.list_folders(alias=args.account))
        return 0
    if args.cmd == "list":
        _print_json(engine.list_emails(alias=args.account, folder=args.folder, limit=args.limit, unread_only=args.unread))
        return 0
    if args.cmd == "search":
        _print_json(
            engine.search_emails(
                alias=args.account,
                folder=args.folder,
                query=args.query,
                from_filter=args.from_filter,
                subject_filter=args.subject_filter,
                since=args.since,
                before=args.before,
                unread_only=args.unread,
                limit=args.limit,
            )
        )
        return 0
    if args.cmd == "read":
        _print_json(engine.read_email(uid=args.uid, alias=args.account, folder=args.folder, mark_as_read=args.mark_read))
        return 0
    if args.cmd == "download":
        _print_json(engine.download_attachment(uid=args.uid, filename=args.filename, output_dir=args.output_dir, alias=args.account, folder=args.folder))
        return 0
    if args.cmd == "check":
        _print_json(
            engine.check_new_emails(
                alias=args.account,
                folder=args.folder,
                dry_run=args.dry_run,
                init_recent=args.init_recent,
                unread_only=args.unread,
                notify=args.notify,
            )
        )
        return 0
    if args.cmd == "daemon":
        interval = max(30, args.interval)
        while True:
            try:
                _print_json(engine.check_new_emails(alias=args.account, folder=args.folder, notify=args.notify))
            except Exception as exc:
                print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
            sys.stdout.flush()
            time.sleep(interval)
    if args.cmd == "draft":
        _print_json(
            engine.create_draft(
                to=args.to,
                subject=args.subject,
                body=args.body,
                alias=args.account,
                html_body=args.html,
                cc=args.cc,
                attachments=args.attach,
            )
        )
        return 0
    if args.cmd == "send":
        _print_json(
            engine.send_email(
                to=args.to,
                subject=args.subject,
                body=args.body,
                alias=args.account,
                html_body=args.html,
                cc=args.cc,
                bcc=args.bcc,
                attachments=args.attach,
                reply_to_uid=args.reply_to_uid,
                confirm=args.confirm,
                confirm_token=args.token,
            )
        )
        return 0
    if args.cmd == "manage":
        _print_json(
            engine.manage_emails(
                action=args.action,
                uids=args.uids,
                alias=args.account,
                folder=args.folder,
                destination_folder=args.dest,
                confirm=args.confirm,
                confirm_token=args.token,
            )
        )
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
