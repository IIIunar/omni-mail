#!/usr/bin/env python3
"""Standalone CLI for OmniMail (multi-provider IMAP/SMTP manager & monitor)."""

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
from omni_mail.client import OmniMailEngine
from omni_mail.mcp_server import OmniMailMCPServer
from omni_mail.providers import list_all_providers
from omni_mail.storage import DataStore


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
    p_add.add_argument("--readonly", action="store_true")
    p_add.add_argument("--default", action="store_true", dest="set_default")

    p_rm = acc_sub.add_parser("remove", help="Remove an account")
    p_rm.add_argument("alias")

    p_test = acc_sub.add_parser("test", help="Test IMAP/SMTP connectivity")
    p_test.add_argument("--account", default=None)
    p_test.add_argument("--smtp", action="store_true", help="Also verify SMTP login")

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

    # mcp
    sub.add_parser("mcp", help="Run the MCP JSON-RPC 2.0 stdio server")

    args = parser.parse_args(argv)
    store = DataStore(args.data_dir)
    engine = OmniMailEngine(store)

    if args.cmd == "mcp":
        return OmniMailMCPServer(data_dir=args.data_dir).serve_stdio()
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
                    readonly=args.readonly,
                    set_default=args.set_default,
                )
            )
        elif args.acc_cmd == "remove":
            _print_json({"alias": args.alias, "removed": store.remove_account(args.alias)})
        elif args.acc_cmd == "test":
            _print_json(engine.test_account(alias=args.account, check_smtp=args.smtp))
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
