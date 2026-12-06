"""Core IMAP & SMTP client engine supporting 22+ email providers with zero third-party deps."""

import base64
import datetime
import email
import email.header
import email.message
import email.mime.application
import email.mime.multipart
import email.mime.text
import email.utils
import html
import imaplib
import mimetypes
import os
import re
import smtplib
import ssl
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .providers import PROVIDERS, decode_imap_utf7, encode_imap_utf7
from .storage import DataStore

if "ID" not in imaplib.Commands:
    imaplib.Commands["ID"] = ("AUTH", "SELECTED")


# ---------------------------------------------------------------------------
# Decoding helpers
# ---------------------------------------------------------------------------

def normalize_charset(charset: Optional[str]) -> str:
    if not charset:
        return "utf-8"
    c = charset.strip().lower()
    if c in ("gb2312", "gbk", "gb_2312-80", "x-gbk", "cp936"):
        return "gb18030"
    if c in ("unknown-8bit", "x-unknown", "default"):
        return "utf-8"
    return c


def decode_bytes(data: bytes, charset: Optional[str]) -> str:
    enc = normalize_charset(charset)
    for candidate in (enc, "utf-8", "gb18030", "big5", "latin-1"):
        try:
            return data.decode(candidate, errors="strict")
        except (LookupError, UnicodeDecodeError):
            continue
    return data.decode("utf-8", errors="replace")


def decode_mime_header(value: Optional[str]) -> str:
    if not value:
        return ""
    try:
        decoded = email.header.decode_header(value)
    except Exception:
        return str(value).strip()
    parts: List[str] = []
    for chunk, charset in decoded:
        if isinstance(chunk, bytes):
            parts.append(decode_bytes(chunk, charset))
        else:
            parts.append(str(chunk))
    return re.sub(r"\s+", " ", "".join(parts)).strip()


def format_address(raw: Optional[str]) -> Tuple[str, str]:
    if not raw:
        return "", ""
    name, addr = email.utils.parseaddr(raw)
    return decode_mime_header(name), addr.strip()


def format_address_list(raw_values: List[str]) -> List[str]:
    out: List[str] = []
    for name, addr in email.utils.getaddresses(raw_values):
        dname = decode_mime_header(name)
        if dname and addr:
            out.append(f"{dname} <{addr}>")
        elif addr:
            out.append(addr)
    return out


def strip_html(raw_html: str) -> str:
    cleaned = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", raw_html)
    cleaned = re.sub(r"(?is)<br\s*/?>", "\n", cleaned)
    cleaned = re.sub(r"(?is)</(p|div|li|tr|h[1-6])>", "\n", cleaned)
    cleaned = re.sub(r"(?s)<[^>]+>", " ", cleaned)
    cleaned = html.unescape(cleaned)
    cleaned = re.sub(r"[ \t\r\f\v]+", " ", cleaned)
    cleaned = re.sub(r"\n\s*\n+", "\n", cleaned)
    return cleaned.strip()


def parse_date(raw_date: Optional[str]) -> str:
    if not raw_date:
        return ""
    try:
        dt = email.utils.parsedate_to_datetime(raw_date)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
    except Exception:
        return raw_date.strip()


def extract_body(msg: email.message.Message, max_chars: Optional[int] = None) -> Tuple[str, List[Dict[str, Any]]]:
    plain_parts: List[str] = []
    html_parts: List[str] = []
    attachments: List[Dict[str, Any]] = []

    if msg.is_multipart():
        for part in msg.walk():
            disposition = (part.get("Content-Disposition") or "").lower()
            filename = part.get_filename()
            if filename or "attachment" in disposition:
                payload = part.get_payload(decode=True) or b""
                attachments.append(
                    {
                        "filename": decode_mime_header(filename) if filename else "unnamed_attachment",
                        "content_type": part.get_content_type(),
                        "size_bytes": len(payload),
                    }
                )
                continue
            ctype = (part.get_content_type() or "").lower()
            if ctype not in ("text/plain", "text/html"):
                continue
            payload = part.get_payload(decode=True)
            if not payload:
                continue
            text = decode_bytes(payload, part.get_content_charset())
            if ctype == "text/plain":
                plain_parts.append(text)
            else:
                html_parts.append(text)
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            text = decode_bytes(payload, msg.get_content_charset())
            if (msg.get_content_type() or "").lower() == "text/html":
                html_parts.append(text)
            else:
                plain_parts.append(text)

    body = "\n".join(plain_parts).strip()
    if not body and html_parts:
        body = strip_html("\n".join(html_parts))

    body = re.sub(r"\r\n?", "\n", body)
    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    if max_chars is not None and len(body) > max_chars:
        body = body[: max_chars - 1].rstrip() + "…"
    return body, attachments


def quote_imap_mailbox(folder_unicode: str) -> str:
    encoded = encode_imap_utf7(folder_unicode)
    escaped = encoded.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def parse_imap_list_line(line_bytes: bytes) -> Optional[Dict[str, Any]]:
    line = line_bytes.decode("utf-8", errors="replace")
    m = re.match(r'^\(([^)]*)\)\s+(?:"([^"]*)"|NIL)\s+(.*)$', line)
    if not m:
        return None
    flags = [f.strip() for f in m.group(1).split() if f.strip()]
    delimiter = m.group(2) or "/"
    raw_name = m.group(3).strip()
    if raw_name.startswith('"') and raw_name.endswith('"'):
        raw_name = raw_name[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    return {
        "raw_name": raw_name,
        "name": decode_imap_utf7(raw_name),
        "delimiter": delimiter,
        "flags": flags,
    }


def _ssl_context(host: str, allow_insecure_loopback: bool) -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    if allow_insecure_loopback and host in ("127.0.0.1", "localhost", "::1"):
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _build_xoauth2_string(username: str, access_token: str) -> str:
    return f"user={username}\x01auth=Bearer {access_token}\x01\x01"


def send_macos_notification(title: str, body: str) -> None:
    if sys.platform != "darwin":
        return
    try:
        subprocess.run(
            [
                "osascript",
                "-e",
                "on run argv",
                "-e",
                "display notification (item 2 of argv) with title (item 1 of argv)",
                "-e",
                "end run",
                "--",
                title[:100],
                body[:200],
            ],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
    except Exception:
        pass


# ---------------------------------------------------------------------------
# High-level Mail Engine
# ---------------------------------------------------------------------------

class OmniMailEngine:
    def __init__(self, store: DataStore) -> None:
        self.store = store

    # ---- Connection Management ----

    def connect_imap(self, alias: str, account: Dict[str, Any]) -> imaplib.IMAP4:
        host = account["imap_host"]
        port = int(account.get("imap_port", 993))
        security = account.get("imap_security", "ssl").lower()
        allow_loopback = bool(account.get("allow_insecure_loopback", False))
        ctx = _ssl_context(host, allow_loopback)

        if security == "ssl":
            conn: imaplib.IMAP4 = imaplib.IMAP4_SSL(host, port, ssl_context=ctx, timeout=30)
        elif security == "starttls":
            conn = imaplib.IMAP4(host, port, timeout=30)
            conn.starttls(ssl_context=ctx)
        elif security == "plain":
            conn = imaplib.IMAP4(host, port, timeout=30)
        else:
            raise ValueError(f"Unsupported imap_security: {security}")

        username = account.get("username") or account["email"]
        auth_type = account.get("auth_type", "password").lower()
        if auth_type == "xoauth2":
            token = self.store.resolve_access_token(alias, account)
            auth_str = _build_xoauth2_string(username, token)
            conn.authenticate("XOAUTH2", lambda _challenge: auth_str.encode("utf-8"))
        else:
            conn.login(username, account["password"])

        if account.get("send_imap_id"):
            id_arg = f'("name" "OmniMail" "version" "1.0" "vendor" "OmniMail" "contact" "{account["email"]}")'
            typ, dat = conn._simple_command("ID", id_arg)
            conn._untagged_response(typ, dat, "ID")
        return conn

    def connect_smtp(self, alias: str, account: Dict[str, Any]) -> smtplib.SMTP:
        host = account.get("smtp_host", "")
        if not host:
            raise RuntimeError(f"Account '{alias}' has no smtp_host configured.")
        port = int(account.get("smtp_port", 465))
        security = account.get("smtp_security", "ssl").lower()
        allow_loopback = bool(account.get("allow_insecure_loopback", False))
        ctx = _ssl_context(host, allow_loopback)

        if security == "ssl":
            smtp: smtplib.SMTP = smtplib.SMTP_SSL(host, port, context=ctx, timeout=30)
            smtp.ehlo()
        elif security == "starttls":
            smtp = smtplib.SMTP(host, port, timeout=30)
            smtp.ehlo()
            smtp.starttls(context=ctx)
            smtp.ehlo()
        elif security == "plain":
            smtp = smtplib.SMTP(host, port, timeout=30)
            smtp.ehlo()
        else:
            raise ValueError(f"Unsupported smtp_security: {security}")

        username = account.get("username") or account["email"]
        auth_type = account.get("auth_type", "password").lower()
        if auth_type == "xoauth2":
            token = self.store.resolve_access_token(alias, account)
            auth_b64 = base64.b64encode(_build_xoauth2_string(username, token).encode("utf-8")).decode("ascii")
            code, resp = smtp.docmd("AUTH", f"XOAUTH2 {auth_b64}")
            if code != 235:
                raise smtplib.SMTPAuthenticationError(code, resp)
        else:
            smtp.login(username, account["password"])
        return smtp

    def _select_folder(self, conn: imaplib.IMAP4, folder: str, readonly: bool = True) -> Tuple[int, Optional[int]]:
        target = "INBOX" if folder.upper() == "INBOX" else quote_imap_mailbox(folder)
        typ, data = conn.select(target, readonly=readonly)
        if typ != "OK":
            raise RuntimeError(f"Failed to SELECT folder '{folder}': {data}")
        total = int(data[0].decode("ascii")) if data and data[0] else 0
        uidvalidity: Optional[int] = None
        uv_typ, uv_data = conn.response("UIDVALIDITY")
        if uv_typ == "UIDVALIDITY" and uv_data and uv_data[0]:
            try:
                uidvalidity = int(uv_data[0].decode("ascii"))
            except Exception:
                uidvalidity = None
        return total, uidvalidity

    def _list_folders_conn(self, conn: imaplib.IMAP4) -> List[Dict[str, Any]]:
        typ, data = conn.list()
        if typ != "OK" or not data:
            return []
        folders: List[Dict[str, Any]] = []
        for row in data:
            if isinstance(row, bytes):
                parsed = parse_imap_list_line(row)
                if parsed:
                    folders.append(parsed)
        return folders

    def _resolve_special_folder(
        self, conn: imaplib.IMAP4, account: Dict[str, Any], role: str
    ) -> str:
        """Find the actual Drafts / Sent / Trash / Junk folder name for this mailbox."""
        role_flag_map = {
            "drafts": "\\Drafts",
            "sent": "\\Sent",
            "trash": "\\Trash",
            "junk": "\\Junk",
        }
        folders = self._list_folders_conn(conn)
        flag_target = role_flag_map.get(role, "")
        for f in folders:
            if any(fl.lower() == flag_target.lower() for fl in f.get("flags", [])):
                return f["name"]

        preset = PROVIDERS.get(account.get("provider", "custom"), PROVIDERS["custom"])
        candidates = getattr(preset, f"{role}_candidates", ("Drafts",))
        folder_names_lower = {f["name"].lower(): f["name"] for f in folders}
        for cand in candidates:
            if cand.lower() in folder_names_lower:
                return folder_names_lower[cand.lower()]
        return candidates[0] if candidates else "Drafts"

    @staticmethod
    def _search_uids(conn: imaplib.IMAP4, criteria: List[str]) -> List[int]:
        typ, data = conn.uid("SEARCH", None, *criteria)
        if typ != "OK" or not data or not data[0]:
            return []
        return [int(x) for x in data[0].decode("ascii").split() if x.isdigit()]

    @staticmethod
    def _fetch_message(
        conn: imaplib.IMAP4,
        uid: int,
        max_body_chars: Optional[int] = 600,
        mark_as_read: bool = False,
    ) -> Optional[Dict[str, Any]]:
        fetch_spec = "(FLAGS BODY[])" if mark_as_read else "(FLAGS BODY.PEEK[])"
        typ, data = conn.uid("FETCH", str(uid), fetch_spec)
        if typ != "OK" or not data:
            return None

        raw_msg: Optional[bytes] = None
        flags_str = ""
        for item in data:
            if isinstance(item, tuple) and len(item) >= 2:
                meta = item[0].decode("utf-8", errors="replace") if isinstance(item[0], bytes) else str(item[0])
                m = re.search(r"FLAGS\s*\(([^)]*)\)", meta)
                if m:
                    flags_str = m.group(1)
                raw_msg = item[1]
                break
        if raw_msg is None:
            return None

        msg = email.message_from_bytes(raw_msg)
        from_name, from_addr = format_address(msg.get("From"))
        to_list = format_address_list(msg.get_all("To", []))
        cc_list = format_address_list(msg.get_all("Cc", []))
        subject = decode_mime_header(msg.get("Subject")) or "(无主题)"
        date_str = parse_date(msg.get("Date"))
        message_id = (msg.get("Message-ID") or "").strip()
        references = (msg.get("References") or "").strip()
        body, attachments = extract_body(msg, max_chars=max_body_chars)

        return {
            "uid": uid,
            "unread": "\\Seen" not in flags_str,
            "flagged": "\\Flagged" in flags_str,
            "from_name": from_name,
            "from_address": from_addr,
            "from_display": f"{from_name} <{from_addr}>" if from_name else from_addr,
            "to": to_list,
            "cc": cc_list,
            "subject": subject,
            "date": date_str,
            "message_id": message_id,
            "references": references,
            "attachments": attachments,
            "body": body,
        }

    # ---- High-Level Operations ----

    def test_account(self, alias: Optional[str] = None, check_smtp: bool = False) -> Dict[str, Any]:
        acc_alias, account = self.store.get_account(alias)
        conn = self.connect_imap(acc_alias, account)
        try:
            folders = self._list_folders_conn(conn)
            total, uidvalidity = self._select_folder(conn, "INBOX", readonly=True)
            unseen = self._search_uids(conn, ["UNSEEN"])
            all_uids = self._search_uids(conn, ["ALL"])
        finally:
            try:
                conn.logout()
            except Exception:
                pass

        smtp_ok: Optional[bool] = None
        smtp_error: Optional[str] = None
        if check_smtp:
            try:
                smtp = self.connect_smtp(acc_alias, account)
                try:
                    smtp.noop()
                    smtp_ok = True
                finally:
                    try:
                        smtp.quit()
                    except Exception:
                        pass
            except Exception as exc:
                smtp_ok = False
                smtp_error = str(exc)

        return {
            "status": "ok",
            "alias": acc_alias,
            "email": account["email"],
            "provider": account["provider"],
            "imap_host": account["imap_host"],
            "folder_count": len(folders),
            "folders": [f["name"] for f in folders],
            "inbox_total": total,
            "inbox_unread": len(unseen),
            "uidvalidity": uidvalidity,
            "highest_uid": max(all_uids) if all_uids else 0,
            "smtp_tested": check_smtp,
            "smtp_ok": smtp_ok,
            "smtp_error": smtp_error,
            "checked_at": datetime.datetime.now().astimezone().isoformat(),
        }

    def list_folders(self, alias: Optional[str] = None) -> Dict[str, Any]:
        acc_alias, account = self.store.get_account(alias)
        conn = self.connect_imap(acc_alias, account)
        try:
            folders = self._list_folders_conn(conn)
        finally:
            try:
                conn.logout()
            except Exception:
                pass
        return {
            "alias": acc_alias,
            "email": account["email"],
            "folders": [{"name": f["name"], "flags": f["flags"]} for f in folders],
        }

    def list_emails(
        self,
        alias: Optional[str] = None,
        folder: str = "INBOX",
        limit: int = 10,
        unread_only: bool = False,
        max_body_chars: int = 400,
    ) -> Dict[str, Any]:
        acc_alias, account = self.store.get_account(alias)
        conn = self.connect_imap(acc_alias, account)
        try:
            total, uidvalidity = self._select_folder(conn, folder, readonly=True)
            uids = self._search_uids(conn, ["UNSEEN"] if unread_only else ["ALL"])
            selected = uids[-limit:] if limit > 0 else uids
            selected.reverse()
            items: List[Dict[str, Any]] = []
            for uid in selected:
                item = self._fetch_message(conn, uid, max_body_chars=max_body_chars, mark_as_read=False)
                if item:
                    items.append(item)
        finally:
            try:
                conn.logout()
            except Exception:
                pass

        return {
            "alias": acc_alias,
            "email": account["email"],
            "folder": folder,
            "total_messages": total,
            "matching_count": len(uids),
            "returned_count": len(items),
            "uidvalidity": uidvalidity,
            "emails": items,
        }

    def search_emails(
        self,
        alias: Optional[str] = None,
        folder: str = "INBOX",
        query: str = "",
        from_filter: str = "",
        subject_filter: str = "",
        since: str = "",
        before: str = "",
        unread_only: bool = False,
        limit: int = 20,
        max_body_chars: int = 400,
    ) -> Dict[str, Any]:
        # Support searching across all configured accounts when alias == "all"
        if alias and alias.strip().lower() == "all":
            raw = self.store.load_accounts_raw()
            aliases = list(raw.get("accounts", {}).keys())
            combined: List[Dict[str, Any]] = []
            errors: Dict[str, str] = {}
            for a in aliases:
                try:
                    res = self.search_emails(
                        alias=a,
                        folder=folder,
                        query=query,
                        from_filter=from_filter,
                        subject_filter=subject_filter,
                        since=since,
                        before=before,
                        unread_only=unread_only,
                        limit=limit,
                        max_body_chars=max_body_chars,
                    )
                    for item in res["emails"]:
                        item["account_alias"] = a
                        item["account_email"] = res["email"]
                        combined.append(item)
                except Exception as exc:
                    errors[a] = str(exc)
            return {
                "alias": "all",
                "accounts_searched": aliases,
                "errors": errors,
                "returned_count": len(combined),
                "emails": combined[:limit],
            }

        acc_alias, account = self.store.get_account(alias)
        conn = self.connect_imap(acc_alias, account)
        try:
            self._select_folder(conn, folder, readonly=True)
            criteria: List[str] = []
            if unread_only:
                criteria.append("UNSEEN")
            if since:
                dt = datetime.date.fromisoformat(since)
                criteria.extend(["SINCE", dt.strftime("%d-%b-%Y")])
            if before:
                dt = datetime.date.fromisoformat(before)
                criteria.extend(["BEFORE", dt.strftime("%d-%b-%Y")])

            # Use ASCII IMAP server-side filtering when safe, and Unicode client-side filtering for CJK/general queries
            if from_filter and from_filter.isascii():
                criteria.extend(["FROM", f'"{from_filter}"'])
            if subject_filter and subject_filter.isascii():
                criteria.extend(["SUBJECT", f'"{subject_filter}"'])
            if not criteria:
                criteria = ["ALL"]

            uids = self._search_uids(conn, criteria)
            uids.reverse()  # newest first

            q_low = query.strip().lower()
            from_low = from_filter.strip().lower()
            subj_low = subject_filter.strip().lower()
            need_client_filter = bool(q_low or (from_low and not from_low.isascii()) or (subj_low and not subj_low.isascii()))

            # Cap scan window for client-side Unicode search so huge mailboxes remain responsive
            scan_uids = uids[: max(limit * 8, 120)] if need_client_filter else uids[:limit]
            matched: List[Dict[str, Any]] = []
            for uid in scan_uids:
                item = self._fetch_message(conn, uid, max_body_chars=max_body_chars, mark_as_read=False)
                if not item:
                    continue
                if from_low and from_low not in item["from_display"].lower():
                    continue
                if subj_low and subj_low not in item["subject"].lower():
                    continue
                if q_low:
                    blob = f"{item['subject']} {item['from_display']} {item['body']}".lower()
                    if q_low not in blob:
                        continue
                matched.append(item)
                if len(matched) >= limit:
                    break
        finally:
            try:
                conn.logout()
            except Exception:
                pass

        return {
            "alias": acc_alias,
            "email": account["email"],
            "folder": folder,
            "returned_count": len(matched),
            "emails": matched,
        }

    def read_email(
        self,
        uid: int,
        alias: Optional[str] = None,
        folder: str = "INBOX",
        mark_as_read: bool = False,
        max_body_chars: int = 8000,
    ) -> Dict[str, Any]:
        acc_alias, account = self.store.get_account(alias)
        if mark_as_read and account.get("readonly"):
            raise PermissionError(f"Account '{acc_alias}' is configured as read-only.")
        conn = self.connect_imap(acc_alias, account)
        try:
            self._select_folder(conn, folder, readonly=(not mark_as_read))
            item = self._fetch_message(conn, int(uid), max_body_chars=max_body_chars, mark_as_read=mark_as_read)
            if not item:
                raise LookupError(f"Email UID {uid} not found in '{folder}'.")
        finally:
            try:
                conn.logout()
            except Exception:
                pass
        item["alias"] = acc_alias
        item["account_email"] = account["email"]
        item["folder"] = folder
        return item

    def download_attachment(
        self,
        uid: int,
        filename: str,
        output_dir: str,
        alias: Optional[str] = None,
        folder: str = "INBOX",
    ) -> Dict[str, Any]:
        acc_alias, account = self.store.get_account(alias)
        out_root = Path(output_dir).expanduser().resolve()
        out_root.mkdir(parents=True, exist_ok=True)

        conn = self.connect_imap(acc_alias, account)
        try:
            self._select_folder(conn, folder, readonly=True)
            typ, data = conn.uid("FETCH", str(uid), "(BODY.PEEK[])")
            if typ != "OK" or not data:
                raise LookupError(f"Email UID {uid} not found.")
            raw_msg = None
            for item in data:
                if isinstance(item, tuple) and len(item) >= 2:
                    raw_msg = item[1]
                    break
            if raw_msg is None:
                raise LookupError(f"Email UID {uid} had empty body.")

            msg = email.message_from_bytes(raw_msg)
            target_low = filename.strip().lower()
            for part in msg.walk():
                part_name = part.get_filename()
                if not part_name:
                    continue
                decoded_name = decode_mime_header(part_name)
                if decoded_name.lower() == target_low:
                    safe_name = Path(decoded_name).name
                    if not safe_name or safe_name in (".", ".."):
                        safe_name = f"attachment_{uid}"
                    dest = (out_root / safe_name).resolve()
                    if out_root not in dest.parents and dest != out_root:
                        raise ValueError("Refused path traversal in attachment filename.")
                    payload = part.get_payload(decode=True) or b""
                    dest.write_bytes(payload)
                    return {
                        "status": "downloaded",
                        "alias": acc_alias,
                        "uid": uid,
                        "filename": safe_name,
                        "saved_path": str(dest),
                        "size_bytes": len(payload),
                    }
        finally:
            try:
                conn.logout()
            except Exception:
                pass
        raise LookupError(f"Attachment '{filename}' not found in email UID {uid}.")

    def check_new_emails(
        self,
        alias: Optional[str] = None,
        folder: str = "INBOX",
        dry_run: bool = False,
        init_recent: int = 0,
        unread_only: bool = False,
        sender_whitelist: Optional[List[str]] = None,
        sender_blacklist: Optional[List[str]] = None,
        keyword_filters: Optional[List[str]] = None,
        notify: bool = False,
        max_body_chars: int = 600,
    ) -> Dict[str, Any]:
        acc_alias, account = self.store.get_account(alias)
        cursor = self.store.get_monitor_cursor(acc_alias, folder)

        conn = self.connect_imap(acc_alias, account)
        try:
            total, uidvalidity = self._select_folder(conn, folder, readonly=True)
            all_uids = self._search_uids(conn, ["ALL"])
            unseen_uids = self._search_uids(conn, ["UNSEEN"])
            highest_uid = max(all_uids) if all_uids else 0

            prev_uv = cursor.get("uidvalidity")
            prev_uid = cursor.get("last_uid")
            initialized = False

            if prev_uid is None or (uidvalidity is not None and prev_uv != uidvalidity):
                initialized = True
                new_uids = all_uids[-init_recent:] if init_recent > 0 else []
            else:
                new_uids = [u for u in all_uids if u > int(prev_uid)]

            wl = [s.lower() for s in (sender_whitelist or []) if s]
            bl = [s.lower() for s in (sender_blacklist or []) if s]
            kw = [k.lower() for k in (keyword_filters or []) if k]

            matched: List[Dict[str, Any]] = []
            for uid in sorted(new_uids, reverse=True):
                item = self._fetch_message(conn, uid, max_body_chars=max_body_chars, mark_as_read=False)
                if not item:
                    continue
                if unread_only and not item["unread"]:
                    continue
                sender_blob = item["from_display"].lower()
                if any(b in sender_blob for b in bl):
                    continue
                if wl and not any(w in sender_blob for w in wl):
                    continue
                if kw:
                    content_blob = f"{item['subject']} {item['body']} {sender_blob}".lower()
                    if not any(k in content_blob for k in kw):
                        continue
                matched.append(item)
        finally:
            try:
                conn.logout()
            except Exception:
                pass

        now_iso = datetime.datetime.now().astimezone().isoformat()
        payload = {
            "alias": acc_alias,
            "email": account["email"],
            "folder": folder,
            "total_messages": total,
            "unread_messages": len(unseen_uids),
            "uidvalidity": uidvalidity,
            "previous_last_uid": prev_uid,
            "current_highest_uid": highest_uid,
            "initialized_baseline": initialized,
            "new_raw_count": len(new_uids),
            "new_matched_count": len(matched),
            "checked_at": now_iso,
            "emails": matched,
        }

        if not dry_run:
            self.store.set_monitor_cursor(
                acc_alias,
                folder,
                {
                    "email": account["email"],
                    "uidvalidity": uidvalidity,
                    "last_uid": highest_uid,
                    "last_checked_at": now_iso,
                },
            )
            self.store.append_check_log(payload)

        if notify and matched and not dry_run:
            if len(matched) == 1:
                m0 = matched[0]
                send_macos_notification(
                    f"[{acc_alias}] 新邮件: {m0['from_name'] or m0['from_address']}",
                    m0["subject"],
                )
            else:
                subj = "；".join(m["subject"] for m in matched[:3])
                send_macos_notification(f"[{acc_alias}] 收到 {len(matched)} 封新邮件", subj)

        return payload

    # ---- Composing, Drafting, Sending & Managing ----

    def _build_mime_message(
        self,
        account: Dict[str, Any],
        to: List[str],
        subject: str,
        body: str,
        html_body: Optional[str] = None,
        cc: Optional[List[str]] = None,
        bcc: Optional[List[str]] = None,
        attachments: Optional[List[str]] = None,
        in_reply_to: Optional[str] = None,
        references: Optional[str] = None,
    ) -> email.message.Message:
        from_addr = account["email"]
        display_name = account.get("display_name", "")
        from_header = email.utils.formataddr((display_name, from_addr)) if display_name else from_addr

        has_attachments = bool(attachments)
        if has_attachments:
            root: email.message.Message = email.mime.multipart.MIMEMultipart("mixed")
            if html_body:
                alt = email.mime.multipart.MIMEMultipart("alternative")
                alt.attach(email.mime.text.MIMEText(body or strip_html(html_body), "plain", "utf-8"))
                alt.attach(email.mime.text.MIMEText(html_body, "html", "utf-8"))
                root.attach(alt)
            else:
                root.attach(email.mime.text.MIMEText(body, "plain", "utf-8"))
            for path_str in attachments or []:
                fpath = Path(path_str).expanduser().resolve()
                if not fpath.is_file():
                    raise FileNotFoundError(f"Attachment file not found: {fpath}")
                ctype, _ = mimetypes.guess_type(str(fpath))
                maintype, subtype = (ctype.split("/", 1) if ctype and "/" in ctype else ("application", "octet-stream"))
                part = email.mime.application.MIMEApplication(fpath.read_bytes(), _subtype=subtype)
                part.add_header("Content-Disposition", "attachment", filename=fpath.name)
                root.attach(part)
        elif html_body:
            root = email.mime.multipart.MIMEMultipart("alternative")
            root.attach(email.mime.text.MIMEText(body or strip_html(html_body), "plain", "utf-8"))
            root.attach(email.mime.text.MIMEText(html_body, "html", "utf-8"))
        else:
            root = email.mime.text.MIMEText(body, "plain", "utf-8")

        root["From"] = from_header
        root["To"] = ", ".join(to)
        if cc:
            root["Cc"] = ", ".join(cc)
        root["Subject"] = str(email.header.Header(subject, "utf-8"))
        root["Date"] = email.utils.formatdate(localtime=True)
        root["Message-ID"] = email.utils.make_msgid(domain=from_addr.rsplit("@", 1)[1])
        if in_reply_to:
            root["In-Reply-To"] = in_reply_to
        if references:
            root["References"] = references
        return root

    def create_draft(
        self,
        to: List[str],
        subject: str,
        body: str,
        alias: Optional[str] = None,
        html_body: Optional[str] = None,
        cc: Optional[List[str]] = None,
        attachments: Optional[List[str]] = None,
        drafts_folder: Optional[str] = None,
    ) -> Dict[str, Any]:
        acc_alias, account = self.store.get_account(alias)
        if account.get("readonly"):
            raise PermissionError(f"Account '{acc_alias}' is configured as read-only.")
        msg = self._build_mime_message(
            account=account,
            to=to,
            subject=subject,
            body=body,
            html_body=html_body,
            cc=cc,
            attachments=attachments,
        )
        conn = self.connect_imap(acc_alias, account)
        try:
            target_folder = drafts_folder or self._resolve_special_folder(conn, account, "drafts")
            typ, resp = conn.append(
                quote_imap_mailbox(target_folder),
                "(\\Draft \\Seen)",
                imaplib.Time2Internaldate(datetime.datetime.now().timestamp()),
                msg.as_bytes(),
            )
            if typ != "OK":
                raise RuntimeError(f"Failed to save draft into '{target_folder}': {resp}")
        finally:
            try:
                conn.logout()
            except Exception:
                pass
        return {
            "status": "draft_saved",
            "alias": acc_alias,
            "from": account["email"],
            "to": to,
            "cc": cc or [],
            "subject": subject,
            "folder": target_folder,
            "message_id": msg["Message-ID"],
        }

    def send_email(
        self,
        to: List[str],
        subject: str,
        body: str,
        alias: Optional[str] = None,
        html_body: Optional[str] = None,
        cc: Optional[List[str]] = None,
        bcc: Optional[List[str]] = None,
        attachments: Optional[List[str]] = None,
        reply_to_uid: Optional[int] = None,
        reply_folder: str = "INBOX",
        confirm: bool = False,
        confirm_token: str = "",
        save_to_sent: bool = False,
    ) -> Dict[str, Any]:
        acc_alias, account = self.store.get_account(alias)
        if account.get("readonly"):
            raise PermissionError(f"Account '{acc_alias}' is configured as read-only.")
        if not to:
            raise ValueError("Recipient list 'to' must not be empty.")

        in_reply_to: Optional[str] = None
        references: Optional[str] = None
        final_subject = subject
        if reply_to_uid is not None:
            orig = self.read_email(uid=reply_to_uid, alias=acc_alias, folder=reply_folder, max_body_chars=200)
            in_reply_to = orig.get("message_id") or None
            prev_refs = orig.get("references") or ""
            references = f"{prev_refs} {in_reply_to}".strip() if in_reply_to else prev_refs or None
            if not final_subject:
                orig_subj = orig.get("subject", "")
                final_subject = orig_subj if orig_subj.lower().startswith("re:") else f"Re: {orig_subj}"

        action_payload = {
            "alias": acc_alias,
            "to": to,
            "cc": cc or [],
            "bcc": bcc or [],
            "subject": final_subject,
            "body": body,
            "html_body": html_body or "",
            "attachments": attachments or [],
            "reply_to_uid": reply_to_uid,
        }

        if not confirm or not self.store.consume_confirm_token(confirm_token, "send_email", action_payload):
            token = self.store.issue_confirm_token("send_email", action_payload)
            return {
                "status": "confirmation_required",
                "message": "Preview generated. Present this preview to the user and call send_email again with confirm=true and this confirm_token after user approval.",
                "confirm_token": token,
                "preview": {
                    "from": account["email"],
                    "alias": acc_alias,
                    "to": to,
                    "cc": cc or [],
                    "bcc": bcc or [],
                    "subject": final_subject,
                    "body_preview": body[:1000],
                    "has_html": bool(html_body),
                    "attachments": [Path(a).name for a in (attachments or [])],
                    "in_reply_to": in_reply_to,
                },
            }

        msg = self._build_mime_message(
            account=account,
            to=to,
            subject=final_subject,
            body=body,
            html_body=html_body,
            cc=cc,
            bcc=bcc,
            attachments=attachments,
            in_reply_to=in_reply_to,
            references=references,
        )
        all_recipients = list(to) + list(cc or []) + list(bcc or [])

        smtp = self.connect_smtp(acc_alias, account)
        try:
            smtp.sendmail(account["email"], all_recipients, msg.as_bytes())
        finally:
            try:
                smtp.quit()
            except Exception:
                pass

        sent_saved = False
        if save_to_sent:
            try:
                conn = self.connect_imap(acc_alias, account)
                try:
                    sent_folder = self._resolve_special_folder(conn, account, "sent")
                    conn.append(
                        quote_imap_mailbox(sent_folder),
                        "(\\Seen)",
                        imaplib.Time2Internaldate(datetime.datetime.now().timestamp()),
                        msg.as_bytes(),
                    )
                    sent_saved = True
                finally:
                    conn.logout()
            except Exception:
                sent_saved = False

        return {
            "status": "sent",
            "alias": acc_alias,
            "from": account["email"],
            "to": to,
            "cc": cc or [],
            "bcc_count": len(bcc or []),
            "subject": final_subject,
            "message_id": msg["Message-ID"],
            "saved_to_sent": sent_saved,
            "sent_at": datetime.datetime.now().astimezone().isoformat(),
        }

    def manage_emails(
        self,
        action: str,
        uids: List[int],
        alias: Optional[str] = None,
        folder: str = "INBOX",
        destination_folder: Optional[str] = None,
        confirm: bool = False,
        confirm_token: str = "",
    ) -> Dict[str, Any]:
        """Perform mark_read, mark_unread, flag, unflag, move, trash, or permanent_delete."""
        acc_alias, account = self.store.get_account(alias)
        if account.get("readonly"):
            raise PermissionError(f"Account '{acc_alias}' is configured as read-only.")
        if not uids:
            raise ValueError("uids list must not be empty.")

        valid_actions = ("mark_read", "mark_unread", "flag", "unflag", "move", "trash", "permanent_delete")
        act = action.strip().lower()
        if act not in valid_actions:
            raise ValueError(f"Unsupported action '{action}'. Must be one of: {', '.join(valid_actions)}")

        if act == "move" and not destination_folder:
            raise ValueError("destination_folder is required for action='move'.")

        # Require two-step confirmation for move / trash / permanent_delete
        if act in ("move", "trash", "permanent_delete"):
            action_payload = {
                "alias": acc_alias,
                "folder": folder,
                "action": act,
                "uids": [int(u) for u in uids],
                "destination_folder": destination_folder or "",
            }
            if not confirm or not self.store.consume_confirm_token(confirm_token, "manage_emails", action_payload):
                token = self.store.issue_confirm_token("manage_emails", action_payload)
                return {
                    "status": "confirmation_required",
                    "message": f"Action '{act}' modifies or deletes {len(uids)} message(s). Confirm with user and call manage_emails again with confirm=true and confirm_token.",
                    "confirm_token": token,
                    "preview": action_payload,
                }

        uid_set = ",".join(str(int(u)) for u in uids)
        conn = self.connect_imap(acc_alias, account)
        try:
            self._select_folder(conn, folder, readonly=False)
            if act == "mark_read":
                typ, resp = conn.uid("STORE", uid_set, "+FLAGS.SILENT", "(\\Seen)")
            elif act == "mark_unread":
                typ, resp = conn.uid("STORE", uid_set, "-FLAGS.SILENT", "(\\Seen)")
            elif act == "flag":
                typ, resp = conn.uid("STORE", uid_set, "+FLAGS.SILENT", "(\\Flagged)")
            elif act == "unflag":
                typ, resp = conn.uid("STORE", uid_set, "-FLAGS.SILENT", "(\\Flagged)")
            elif act in ("move", "trash"):
                dest = destination_folder if act == "move" else self._resolve_special_folder(conn, account, "trash")
                quoted_dest = quote_imap_mailbox(dest)
                typ, resp = conn.uid("COPY", uid_set, quoted_dest)
                if typ != "OK":
                    raise RuntimeError(f"COPY to '{dest}' failed: {resp}")
                typ, resp = conn.uid("STORE", uid_set, "+FLAGS.SILENT", "(\\Deleted)")
                conn.expunge()
                destination_folder = dest
            elif act == "permanent_delete":
                typ, resp = conn.uid("STORE", uid_set, "+FLAGS.SILENT", "(\\Deleted)")
                conn.expunge()
            else:
                raise ValueError(act)

            if typ != "OK":
                raise RuntimeError(f"IMAP command failed for '{act}': {resp}")
        finally:
            try:
                conn.logout()
            except Exception:
                pass

        return {
            "status": "ok",
            "alias": acc_alias,
            "folder": folder,
            "action": act,
            "uids": [int(u) for u in uids],
            "destination_folder": destination_folder,
        }
