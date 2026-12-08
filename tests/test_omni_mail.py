"""Unit and end-to-end MCP JSON-RPC protocol tests for OmniMail."""

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from omni_mail.client import (
    OmniMailEngine,
    decode_mime_header,
    extract_body,
    parse_imap_list_line,
    strip_html,
)
from omni_mail.providers import (
    PROVIDERS,
    decode_imap_utf7,
    detect_provider,
    encode_imap_utf7,
)
from omni_mail import oauth2
from omni_mail.storage import DataStore


class TestProvidersAndEncoding(unittest.TestCase):
    def test_provider_auto_detection(self) -> None:
        cases = {
            "alice@163.com": ("netease_163", True, "imap.163.com"),
            "alice@126.com": ("netease_126", True, "imap.126.com"),
            "alice@yeah.net": ("netease_yeah", True, "imap.yeah.net"),
            "bob@qq.com": ("qq", False, "imap.qq.com"),
            "bob@foxmail.com": ("qq", False, "imap.qq.com"),
            "carol@gmail.com": ("gmail", False, "imap.gmail.com"),
            "dave@outlook.com": ("outlook", False, "outlook.office365.com"),
            "eve@icloud.com": ("icloud", False, "imap.mail.me.com"),
            "frank@fastmail.com": ("fastmail", False, "imap.fastmail.com"),
            "grace@zoho.com.cn": ("zoho_cn", False, "imap.zoho.com.cn"),
            "heidi@proton.me": ("proton_bridge", False, "127.0.0.1"),
            "ivan@aliyun.com": ("aliyun", False, "imap.aliyun.com"),
            "judy@sina.com": ("sina", False, "imap.sina.com"),
            "ken@139.com": ("china_139", False, "imap.139.com"),
            "li@189.cn": ("china_189", False, "imap.189.cn"),
            "me@mycompany.example": ("custom", False, ""),
        }
        for addr, (exp_id, exp_imap_id, exp_host) in cases.items():
            preset = detect_provider(addr)
            self.assertEqual(preset.id, exp_id, f"Failed for {addr}")
            self.assertEqual(preset.send_imap_id, exp_imap_id, f"IMAP ID flag mismatch for {addr}")
            self.assertEqual(preset.imap_host, exp_host, f"Host mismatch for {addr}")

    def test_provider_count(self) -> None:
        self.assertGreaterEqual(len(PROVIDERS), 22)

    def test_imap_modified_utf7_roundtrip(self) -> None:
        samples = [
            "INBOX",
            "草稿箱",
            "已发送",
            "已删除",
            "垃圾邮件",
            "R&D/研发邮件",
            "[Gmail]/Sent Mail",
            "Archive/2026年Q4",
        ]
        for s in samples:
            encoded = encode_imap_utf7(s)
            self.assertTrue(encoded.isascii(), f"Encoded not ASCII: {encoded}")
            decoded = decode_imap_utf7(encoded)
            self.assertEqual(decoded, s)

    def test_parse_imap_list_line(self) -> None:
        raw = b'(\\HasNoChildren \\Drafts) "/" "&g0l6P3ux-"'
        parsed = parse_imap_list_line(raw)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed["name"], "草稿箱")
        self.assertIn("\\Drafts", parsed["flags"])

    def test_decode_mime_header_and_html(self) -> None:
        import base64

        encoded_gbk = base64.b64encode("测试中文主题".encode("gbk")).decode("ascii")
        gbk_b64 = f"=?GBK?B?{encoded_gbk}?="
        self.assertEqual(decode_mime_header(gbk_b64), "测试中文主题")
        cleaned = strip_html("<html><style>a{color:red}</style><body><p>Hello&nbsp;<b>World</b></p><br/>Line2</body></html>")
        self.assertIn("Hello", cleaned)
        self.assertIn("World", cleaned)
        self.assertIn("Line2", cleaned)
        self.assertNotIn("color:red", cleaned)


class TestStorageAndSafety(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.store = DataStore(Path(self.tmp.name))
        self.engine = OmniMailEngine(self.store)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_account_permissions_and_redaction(self) -> None:
        added = self.store.add_account(
            alias="my163",
            email="demo@163.com",
            password="super_secret_auth_code",
            set_default=True,
        )
        self.assertEqual(added["provider"], "netease_163")
        self.assertTrue(added["send_imap_id"])
        self.assertTrue(added["has_secret"])
        self.assertNotIn("password", added)

        mode = stat.S_IMODE(os.stat(self.store.accounts_path).st_mode)
        self.assertEqual(mode, 0o600)

        listed = self.store.list_accounts_public()
        self.assertEqual(len(listed), 1)
        self.assertNotIn("password", listed[0])

        # Lookup by email fallback
        alias, raw = self.store.get_account("demo@163.com")
        self.assertEqual(alias, "my163")
        self.assertEqual(raw["imap_host"], "imap.163.com")

    def test_confirm_token_single_use_and_tamper_resistance(self) -> None:
        payload = {"to": ["a@example.com"], "subject": "Hi", "body": "Body"}
        token = self.store.issue_confirm_token("send_email", payload)

        # Tampered payload must fail
        tampered = dict(payload, to=["evil@example.com"])
        self.assertFalse(self.store.consume_confirm_token(token, "send_email", tampered))

        # Exact payload succeeds once
        self.assertTrue(self.store.consume_confirm_token(token, "send_email", payload))
        # Replay fails
        self.assertFalse(self.store.consume_confirm_token(token, "send_email", payload))

    def test_send_email_requires_confirmation_and_respects_readonly(self) -> None:
        self.store.add_account(alias="ro", email="ro@163.com", password="secret", readonly=True)
        with self.assertRaises(PermissionError):
            self.engine.send_email(to=["x@example.com"], subject="Test", body="Hi", alias="ro")

        self.store.add_account(alias="rw", email="rw@163.com", password="secret", readonly=False)
        res = self.engine.send_email(to=["x@example.com"], subject="Test", body="Hi", alias="rw", confirm=False)
        self.assertEqual(res["status"], "confirmation_required")
        self.assertTrue(res["confirm_token"])
        self.assertEqual(res["preview"]["to"], ["x@example.com"])

    def test_mime_builder_with_attachment(self) -> None:
        att = Path(self.tmp.name) / "report.txt"
        att.write_text("hello attachment", encoding="utf-8")
        _, account = (
            "rw",
            {"email": "sender@163.com", "display_name": "测试用户"},
        )
        msg = self.engine._build_mime_message(
            account=account,
            to=["rcpt@example.com"],
            subject="测试带附件邮件",
            body="正文内容",
            html_body="<p>正文内容</p>",
            attachments=[str(att)],
        )
        body, attachments = extract_body(msg)
        self.assertIn("正文内容", body)
        self.assertEqual(len(attachments), 1)
        self.assertEqual(attachments[0]["filename"], "report.txt")


class TestMCPStdioServer(unittest.TestCase):
    def test_mcp_lifecycle_and_tools(self) -> None:
        server_script = SRC_DIR / "omni_mail" / "mcp_server.py"
        with tempfile.TemporaryDirectory() as tmpdir:
            requests = [
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "test"}},
                },
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "ping"},
                {"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "list_providers", "arguments": {}}},
                {
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "tools/call",
                    "params": {
                        "name": "add_account",
                        "arguments": {
                            "alias": "qq-test",
                            "email": "tester@qq.com",
                            "password": "dummy_auth_code_16",
                            "set_default": True,
                        },
                    },
                },
                {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "list_accounts", "arguments": {}}},
                {
                    "jsonrpc": "2.0",
                    "id": 7,
                    "method": "tools/call",
                    "params": {
                        "name": "send_email",
                        "arguments": {"to": ["friend@example.com"], "subject": "Hello", "body": "Preview me"},
                    },
                },
                {
                    "jsonrpc": "2.0",
                    "id": 8,
                    "method": "tools/call",
                    "params": {"name": "remove_account", "arguments": {"alias": "qq-test"}},
                },
            ]
            stdin_payload = "\n".join(json.dumps(r) for r in requests) + "\n"
            proc = subprocess.run(
                [sys.executable, str(server_script), f"--data-dir={tmpdir}"],
                input=stdin_payload,
                text=True,
                capture_output=True,
                timeout=15,
                check=True,
            )
            lines = [json.loads(ln) for ln in proc.stdout.strip().splitlines() if ln.strip()]
            by_id = {msg["id"]: msg for msg in lines}

            # Verify initialize
            self.assertEqual(by_id[1]["result"]["serverInfo"]["name"], "omni-mail")
            # Verify ping
            self.assertEqual(by_id[2]["result"], {})
            # Verify tools/list exposes all 24 tools (16 IMAP/SMTP/OAuth2 + 8 Apple Mail)
            tools = by_id[3]["result"]["tools"]
            self.assertEqual(len(tools), 24)
            by_name = {t["name"]: t for t in tools}
            tool_names = set(by_name.keys())
            self.assertIn("oauth2_device_start", tool_names)
            self.assertIn("oauth2_device_complete", tool_names)
            expected_apple_ro = (
                "apple_mail_status",
                "apple_mail_accounts",
                "apple_mail_folders",
                "apple_mail_list",
                "apple_mail_search",
                "apple_mail_read",
            )
            expected_apple_rw = (
                "apple_mail_save_attachment",
                "apple_mail_create_draft",
            )
            for name in expected_apple_ro:
                self.assertIn(name, tool_names)
                self.assertTrue(by_name[name]["annotations"]["readOnlyHint"])
            for name in expected_apple_rw:
                self.assertIn(name, tool_names)
                self.assertFalse(by_name[name]["annotations"]["destructiveHint"])
            # Verify list_providers
            prov_res = json.loads(by_id[4]["result"]["content"][0]["text"])
            self.assertGreaterEqual(prov_res["count"], 22)
            # Verify add_account auto-detected QQ
            add_res = json.loads(by_id[5]["result"]["content"][0]["text"])
            self.assertEqual(add_res["provider"], "qq")
            self.assertEqual(add_res["imap_host"], "imap.qq.com")
            self.assertNotIn("password", add_res)
            # Verify list_accounts never leaks secrets
            list_text = by_id[6]["result"]["content"][0]["text"]
            self.assertNotIn("dummy_auth_code_16", list_text)
            # Verify send_email preview gate
            send_res = json.loads(by_id[7]["result"]["content"][0]["text"])
            self.assertEqual(send_res["status"], "confirmation_required")
            self.assertTrue(send_res["confirm_token"])
            # Verify remove_account
            rm_res = json.loads(by_id[8]["result"]["content"][0]["text"])
            self.assertTrue(rm_res["removed"])

    def test_apple_mail_tools_exposed_in_stdio_and_http_openapi(self) -> None:
        import http.client
        import threading
        from omni_mail.http_transport import build_openapi_schema, create_http_server
        from omni_mail.mcp_server import OmniMailMCPServer

        with tempfile.TemporaryDirectory() as tmpdir:
            mcp_srv = OmniMailMCPServer(data_dir=Path(tmpdir))
            list_resp = mcp_srv.handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
            assert list_resp is not None
            stdio_names = {t["name"] for t in list_resp["result"]["tools"]}
            self.assertEqual(len(stdio_names), 24)
            self.assertIn("apple_mail_status", stdio_names)
            self.assertIn("apple_mail_list", stdio_names)

            schema = build_openapi_schema(mcp_srv)
            self.assertIn("/healthz", schema["paths"])
            self.assertIn("/api/tools/apple_mail_status", schema["paths"])
            self.assertIn("/api/tools/apple_mail_list", schema["paths"])
            schema_tool_paths = [p for p in schema["paths"] if p.startswith("/api/tools/")]
            self.assertEqual(len(schema_tool_paths), 24)

            httpd = create_http_server(mcp_srv, host="127.0.0.1", port=0, auth_token="", quiet=True)
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            try:
                conn = http.client.HTTPConnection("127.0.0.1", httpd.bound_port, timeout=5)
                conn.request("GET", "/openapi.json")
                resp = conn.getresponse()
                body = json.loads(resp.read().decode("utf-8"))
                conn.close()
                self.assertEqual(resp.status, 200)
                self.assertIn("/healthz", body["paths"])
                self.assertIn("/api/tools/apple_mail_status", body["paths"])
                self.assertIn("/api/tools/apple_mail_list", body["paths"])
                live_tool_paths = [p for p in body["paths"] if p.startswith("/api/tools/")]
                self.assertEqual(len(live_tool_paths), 24)
            finally:
                httpd.shutdown()
                httpd.server_close()
                thread.join(timeout=2)


class TestMicrosoftOAuth2DeviceFlow(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.store = DataStore(Path(self.tmp.name))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_endpoints_and_scope_presets(self) -> None:
        ep = oauth2.microsoft_endpoints("link.cuhk.edu.cn")
        self.assertEqual(
            ep["device_code_url"],
            "https://login.microsoftonline.com/link.cuhk.edu.cn/oauth2/v2.0/devicecode",
        )
        self.assertEqual(
            ep["token_url"],
            "https://login.microsoftonline.com/link.cuhk.edu.cn/oauth2/v2.0/token",
        )
        self.assertIn("IMAP.AccessAsUser.All", oauth2.resolve_microsoft_scope("imap"))
        self.assertIn("SMTP.Send", oauth2.resolve_microsoft_scope("imap"))
        self.assertNotIn("SMTP.Send", oauth2.resolve_microsoft_scope("imap_readonly"))
        self.assertIn("Mail.Read", oauth2.resolve_microsoft_scope("graph"))

    def test_begin_and_finish_device_login_mocked(self) -> None:
        from unittest.mock import patch

        fake_device_resp = {
            "ok": True,
            "status": 200,
            "payload": {
                "device_code": "SECRET_DEVICE_CODE_123",
                "user_code": "ABCD-EFGH",
                "verification_uri": "https://microsoft.com/devicelogin",
                "expires_in": 900,
                "interval": 5,
                "message": "Go to https://microsoft.com/devicelogin and enter ABCD-EFGH",
            },
        }
        fake_pending_resp = {
            "ok": False,
            "status": 400,
            "payload": {"error": "authorization_pending", "error_description": "Still waiting"},
        }
        fake_token_resp = {
            "ok": True,
            "status": 200,
            "payload": {
                "access_token": "SECRET_ACCESS_TOKEN",
                "refresh_token": "SECRET_REFRESH_TOKEN",
                "expires_in": 3600,
                "scope": "https://outlook.office.com/IMAP.AccessAsUser.All https://outlook.office.com/SMTP.Send",
                "token_type": "Bearer",
            },
        }

        with patch.object(oauth2, "_post_form", return_value=fake_device_resp):
            started = oauth2.begin_device_login(
                store=self.store,
                alias="cuhk",
                email="student@link.cuhk.edu.cn",
                client_id="11111111-2222-3333-4444-555555555555",
                tenant="common",
                preset="imap",
                set_default=True,
            )

        self.assertEqual(started["status"], "authorization_required")
        self.assertEqual(started["user_code"], "ABCD-EFGH")
        self.assertNotIn("device_code", started)
        self.assertNotIn("SECRET_DEVICE_CODE_123", json.dumps(started))
        mode = stat.S_IMODE(os.stat(self.store.pending_oauth_path).st_mode)
        self.assertEqual(mode, 0o600)

        # Pending poll should NOT delete pending flow
        with patch.object(oauth2, "_post_form", return_value=fake_pending_resp):
            mid = oauth2.finish_device_login(self.store, started["flow_id"], wait_seconds=0)
        self.assertEqual(mid["status"], "pending")
        self.assertIsNotNone(self.store.get_pending_oauth(started["flow_id"]))

        # Authorized poll should save account at mode 0600, clear pending flow, and redact secrets
        with patch.object(oauth2, "_post_form", return_value=fake_token_resp):
            done = oauth2.finish_device_login(self.store, started["flow_id"], wait_seconds=0)
        self.assertEqual(done["status"], "authorized")
        self.assertTrue(done["has_refresh_token"])
        self.assertNotIn("SECRET_ACCESS_TOKEN", json.dumps(done))
        self.assertNotIn("SECRET_REFRESH_TOKEN", json.dumps(done))
        self.assertIsNone(self.store.get_pending_oauth(started["flow_id"]))

        alias, raw = self.store.get_account("cuhk")
        self.assertEqual(alias, "cuhk")
        self.assertEqual(raw["provider"], "outlook")
        self.assertEqual(raw["auth_type"], "xoauth2")
        self.assertEqual(raw["imap_host"], "outlook.office365.com")
        self.assertEqual(raw["smtp_host"], "smtp.office365.com")
        self.assertEqual(raw["oauth2_refresh_token"], "SECRET_REFRESH_TOKEN")
        self.assertIn("offline_access", raw["oauth2_scope"])


if __name__ == "__main__":
    unittest.main()
