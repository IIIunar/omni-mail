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
            # Verify tools/list exposes all 14 tools
            tools = by_id[3]["result"]["tools"]
            self.assertEqual(len(tools), 14)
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


if __name__ == "__main__":
    unittest.main()
