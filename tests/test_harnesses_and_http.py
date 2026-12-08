"""Unit and integration tests for OmniMail Streamable HTTP transport and multi-harness adapters."""

import http.client
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
REPO_ROOT = Path(__file__).resolve().parents[1]
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from omni_mail.harnesses import (
    HARNESS_IDS,
    generate_harness_config,
    install_harness,
    list_harnesses,
    merge_dsh_cordis_patch,
    merge_json_mcp_server,
    merge_toml_mcp_server,
    normalize_harness_id,
)
from omni_mail.http_transport import (
    AUTH_TOKEN_ENV_VAR,
    OmniMailHTTPServer,
    build_openai_tools_schema,
    build_openapi_schema,
    create_http_server,
    is_loopback_host,
    is_origin_allowed,
    resolve_auth_token,
)
from omni_mail.mcp_server import OmniMailMCPServer


def _http_request(
    port: int,
    method: str,
    path: str,
    body: Optional[bytes] = None,
    headers: Optional[Dict[str, str]] = None,
) -> Tuple[int, Dict[str, str], bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        req_headers = dict(headers or {})
        if body is not None and "Content-Type" not in req_headers:
            req_headers["Content-Type"] = "application/json"
        conn.request(method, path, body=body, headers=req_headers)
        resp = conn.getresponse()
        raw = resp.read()
        resp_headers = {k.lower(): v for k, v in resp.getheaders()}
        return resp.status, resp_headers, raw
    finally:
        conn.close()


class TestSecurityHelpers(unittest.TestCase):
    def test_is_loopback_host(self) -> None:
        self.assertTrue(is_loopback_host("127.0.0.1"))
        self.assertTrue(is_loopback_host("localhost"))
        self.assertTrue(is_loopback_host("LOCALHOST"))
        self.assertTrue(is_loopback_host("::1"))
        self.assertTrue(is_loopback_host("[::1]"))
        self.assertTrue(is_loopback_host("127.0.0.42"))
        self.assertFalse(is_loopback_host("0.0.0.0"))
        self.assertFalse(is_loopback_host("::"))
        self.assertFalse(is_loopback_host("192.168.1.10"))
        self.assertFalse(is_loopback_host("example.com"))
        self.assertFalse(is_loopback_host(""))

    def test_is_origin_allowed(self) -> None:
        self.assertTrue(is_origin_allowed(None))
        self.assertTrue(is_origin_allowed(""))
        self.assertTrue(is_origin_allowed("http://localhost:3000"))
        self.assertTrue(is_origin_allowed("http://127.0.0.1:8765"))
        self.assertTrue(is_origin_allowed("https://[::1]:8443"))
        self.assertFalse(is_origin_allowed("https://evil.example"))
        self.assertFalse(is_origin_allowed("http://127.0.0.1.evil.example"))
        self.assertFalse(is_origin_allowed("http://localhost.evil.example"))
        self.assertFalse(is_origin_allowed("null"))
        self.assertFalse(is_origin_allowed("file:///tmp/x.html"))
        self.assertTrue(
            is_origin_allowed("https://chatgpt.com/", allowed_origins=["https://chatgpt.com"])
        )
        self.assertFalse(
            is_origin_allowed("https://other.example", allowed_origins=["https://chatgpt.com"])
        )

    def test_non_loopback_requires_auth_token_and_env_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mcp = OmniMailMCPServer(data_dir=Path(tmp))
            old_env = os.environ.pop(AUTH_TOKEN_ENV_VAR, None)
            try:
                with self.assertRaises(ValueError) as ctx:
                    create_http_server(mcp, host="0.0.0.0", port=0)
                self.assertIn("non-loopback", str(ctx.exception).lower())

                os.environ[AUTH_TOKEN_ENV_VAR] = "env-secret-token"
                self.assertEqual(resolve_auth_token(None), "env-secret-token")
                self.assertEqual(resolve_auth_token("explicit"), "explicit")
            finally:
                os.environ.pop(AUTH_TOKEN_ENV_VAR, None)
                if old_env is not None:
                    os.environ[AUTH_TOKEN_ENV_VAR] = old_env


class TestStreamableHTTPTransport(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.mcp = OmniMailMCPServer(data_dir=Path(self.tmp.name))
        self.httpd: OmniMailHTTPServer = create_http_server(
            self.mcp,
            host="127.0.0.1",
            port=0,
            auth_token="",
            allowed_origins=["https://chatgpt.com"],
            quiet=True,
        )
        self.port = self.httpd.bound_port
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=3)
        self.tmp.cleanup()

    def test_healthz(self) -> None:
        status, _, raw = _http_request(self.port, "GET", "/healthz")
        self.assertEqual(status, 200)
        data = json.loads(raw.decode("utf-8"))
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["server"], "omni-mail")
        self.assertEqual(data["transport"], "streamable-http")

    def test_mcp_full_session_lifecycle(self) -> None:
        # 1. initialize
        init_req = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "clientInfo": {"name": "test-client", "version": "1.0"},
            },
        }
        status, headers, raw = _http_request(
            self.port, "POST", "/mcp", json.dumps(init_req).encode("utf-8")
        )
        self.assertEqual(status, 200)
        session_id = headers.get("mcp-session-id")
        self.assertTrue(session_id, "Expected Mcp-Session-Id header on initialize")
        self.assertEqual(headers.get("mcp-protocol-version"), "2025-06-18")
        init_resp = json.loads(raw.decode("utf-8"))
        self.assertEqual(init_resp["result"]["serverInfo"]["name"], "omni-mail")
        self.assertEqual(init_resp["result"]["protocolVersion"], "2025-06-18")

        # 2. notifications/initialized -> 202 Accepted
        notif_req = {"jsonrpc": "2.0", "method": "notifications/initialized"}
        status, _, raw = _http_request(
            self.port,
            "POST",
            "/mcp",
            json.dumps(notif_req).encode("utf-8"),
            headers={"Mcp-Session-Id": session_id},
        )
        self.assertEqual(status, 202)
        self.assertEqual(raw, b"")

        # 3. tools/list
        list_req = {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}
        status, _, raw = _http_request(
            self.port,
            "POST",
            "/mcp",
            json.dumps(list_req).encode("utf-8"),
            headers={"Mcp-Session-Id": session_id},
        )
        self.assertEqual(status, 200)
        list_resp = json.loads(raw.decode("utf-8"))
        tool_names = [t["name"] for t in list_resp["result"]["tools"]]
        self.assertIn("list_providers", tool_names)
        self.assertIn("list_emails", tool_names)
        self.assertIn("send_email", tool_names)

        # 4. tools/call list_providers
        call_req = {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "list_providers", "arguments": {}},
        }
        status, _, raw = _http_request(
            self.port,
            "POST",
            "/mcp",
            json.dumps(call_req).encode("utf-8"),
            headers={"Mcp-Session-Id": session_id},
        )
        self.assertEqual(status, 200)
        call_resp = json.loads(raw.decode("utf-8"))
        self.assertFalse(call_resp["result"]["isError"])
        payload = json.loads(call_resp["result"]["content"][0]["text"])
        self.assertGreaterEqual(payload["count"], 22)

        # 5. GET /mcp -> 405 Method Not Allowed
        status, headers, _ = _http_request(
            self.port, "GET", "/mcp", headers={"Mcp-Session-Id": session_id}
        )
        self.assertEqual(status, 405)
        self.assertIn("POST", headers.get("allow", ""))

        # 6. DELETE /mcp -> 200 OK
        status, _, raw = _http_request(
            self.port, "DELETE", "/mcp", headers={"Mcp-Session-Id": session_id}
        )
        self.assertEqual(status, 200)
        del_resp = json.loads(raw.decode("utf-8"))
        self.assertEqual(del_resp["status"], "closed")

        # 7. Reusing deleted session -> 404 Not Found
        status, _, _ = _http_request(
            self.port,
            "POST",
            "/mcp",
            json.dumps(list_req).encode("utf-8"),
            headers={"Mcp-Session-Id": session_id},
        )
        self.assertEqual(status, 404)

    def test_mcp_batch_and_sse_accept(self) -> None:
        batch = [
            {"jsonrpc": "2.0", "id": 10, "method": "ping"},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {
                "jsonrpc": "2.0",
                "id": 11,
                "method": "tools/call",
                "params": {"name": "list_providers", "arguments": {}},
            },
        ]
        status, _, raw = _http_request(
            self.port, "POST", "/mcp", json.dumps(batch).encode("utf-8")
        )
        self.assertEqual(status, 200)
        items = json.loads(raw.decode("utf-8"))
        self.assertIsInstance(items, list)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["id"], 10)
        self.assertEqual(items[1]["id"], 11)

        # Notification-only batch -> 202 Accepted
        notif_batch = [{"jsonrpc": "2.0", "method": "notifications/initialized"}]
        status, _, raw = _http_request(
            self.port, "POST", "/mcp", json.dumps(notif_batch).encode("utf-8")
        )
        self.assertEqual(status, 202)
        self.assertEqual(raw, b"")

        # SSE-only Accept header returns text/event-stream framing
        ping = {"jsonrpc": "2.0", "id": 99, "method": "ping"}
        status, headers, raw = _http_request(
            self.port,
            "POST",
            "/mcp",
            json.dumps(ping).encode("utf-8"),
            headers={"Accept": "text/event-stream"},
        )
        self.assertEqual(status, 200)
        self.assertIn("text/event-stream", headers.get("content-type", ""))
        text = raw.decode("utf-8")
        self.assertIn("event: message", text)
        self.assertIn('"id": 99', text)

    def test_origin_dns_rebinding_protection(self) -> None:
        for method, path in [
            ("GET", "/healthz"),
            ("GET", "/openapi.json"),
            ("POST", "/mcp"),
            ("POST", "/api/tools/list_providers"),
        ]:
            status, _, _ = _http_request(
                self.port,
                method,
                path,
                body=b"{}" if method == "POST" else None,
                headers={"Origin": "https://evil.example"},
            )
            self.assertEqual(status, 403, f"Expected 403 for {method} {path} with evil Origin")

        status, headers, _ = _http_request(
            self.port, "GET", "/healthz", headers={"Origin": "http://localhost:3000"}
        )
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("access-control-allow-origin"), "http://localhost:3000")

        status, headers, _ = _http_request(
            self.port, "OPTIONS", "/mcp", headers={"Origin": "https://chatgpt.com"}
        )
        self.assertEqual(status, 204)
        self.assertEqual(headers.get("access-control-allow-origin"), "https://chatgpt.com")

    def test_openapi_and_rest_tool_bridge(self) -> None:
        status, _, raw = _http_request(self.port, "GET", "/openapi.json")
        self.assertEqual(status, 200)
        spec = json.loads(raw.decode("utf-8"))
        self.assertEqual(spec["openapi"], "3.1.0")
        self.assertIn("/api/tools/list_providers", spec["paths"])
        self.assertIn("/api/tools/send_email", spec["paths"])
        self.assertTrue(
            spec["paths"]["/api/tools/send_email"]["post"]["x-openai-isConsequential"]
        )
        self.assertFalse(
            spec["paths"]["/api/tools/list_providers"]["post"]["x-openai-isConsequential"]
        )
        self.assertIn("bearerAuth", spec["components"]["securitySchemes"])

        # OpenAI function-calling schema helper + GET /api/tools
        openai_tools = build_openai_tools_schema(self.mcp)
        self.assertTrue(any(t["function"]["name"] == "list_providers" for t in openai_tools))
        status, _, raw = _http_request(self.port, "GET", "/api/tools")
        self.assertEqual(status, 200)
        tools_payload = json.loads(raw.decode("utf-8"))
        self.assertGreaterEqual(tools_payload["count"], 10)
        self.assertIn("openai_tools", tools_payload)

        # POST /api/tools/list_providers
        status, _, raw = _http_request(self.port, "POST", "/api/tools/list_providers", b"{}")
        self.assertEqual(status, 200)
        data = json.loads(raw.decode("utf-8"))
        self.assertGreaterEqual(data["count"], 22)

        # Unknown tool -> 404
        status, _, _ = _http_request(self.port, "POST", "/api/tools/does_not_exist", b"{}")
        self.assertEqual(status, 404)

        # Missing required args -> 400
        status, _, raw = _http_request(self.port, "POST", "/api/tools/add_account", b"{}")
        self.assertEqual(status, 400)
        self.assertIn("error", json.loads(raw.decode("utf-8")))

        # Malformed JSON -> 400 Parse error
        status, _, raw = _http_request(self.port, "POST", "/mcp", b"{not-json")
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(raw.decode("utf-8"))["error"]["code"], -32700)


class TestBearerAuthEnforcement(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.mcp = OmniMailMCPServer(data_dir=Path(self.tmp.name))
        self.token = "super-secret-omni-token-123"
        self.httpd = create_http_server(
            self.mcp,
            host="127.0.0.1",
            port=0,
            auth_token=self.token,
            max_body_bytes=128,
            quiet=True,
        )
        self.port = self.httpd.bound_port
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=3)
        self.tmp.cleanup()

    def test_bearer_token_required_on_mcp_and_api(self) -> None:
        status, _, _ = _http_request(self.port, "GET", "/healthz")
        self.assertEqual(status, 200)

        status, _, raw = _http_request(self.port, "GET", "/openapi.json")
        self.assertEqual(status, 200)
        spec = json.loads(raw.decode("utf-8"))
        self.assertEqual(spec.get("security"), [{"bearerAuth": []}])

        ping_body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}).encode("utf-8")

        # Missing token -> 401
        for method, path, body in [
            ("POST", "/mcp", ping_body),
            ("DELETE", "/mcp", None),
            ("GET", "/mcp", None),
            ("GET", "/api/tools", None),
            ("POST", "/api/tools/list_providers", b"{}"),
        ]:
            status, headers, _ = _http_request(self.port, method, path, body=body)
            self.assertEqual(status, 401, f"Expected 401 for unauthenticated {method} {path}")
            self.assertIn("bearer", headers.get("www-authenticate", "").lower())

        # Wrong token -> 401
        status, _, _ = _http_request(
            self.port,
            "POST",
            "/mcp",
            ping_body,
            headers={"Authorization": "Bearer wrong-token"},
        )
        self.assertEqual(status, 401)

        # Correct token -> 200
        auth_hdr = {"Authorization": f"Bearer {self.token}"}
        status, _, raw = _http_request(self.port, "POST", "/mcp", ping_body, headers=auth_hdr)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw.decode("utf-8"))["result"], {})

        status, _, raw = _http_request(
            self.port, "POST", "/api/tools/list_providers", b"{}", headers=auth_hdr
        )
        self.assertEqual(status, 200)
        self.assertGreaterEqual(json.loads(raw.decode("utf-8"))["count"], 22)

        # Oversized body -> 413
        status, _, _ = _http_request(
            self.port, "POST", "/mcp", b"x" * 256, headers=auth_hdr
        )
        self.assertEqual(status, 413)


class TestHarnessesCatalogAndGeneration(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.fake_home = Path(self.tmp.name) / "home"
        self.fake_home.mkdir()
        self.data_dir = Path(self.tmp.name) / "data"
        self.data_dir.mkdir()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_list_harnesses_complete_and_honest(self) -> None:
        items = list_harnesses(platform_name="darwin", home_dir=self.fake_home)
        ids = [item["id"] for item in items]
        self.assertEqual(tuple(ids), HARNESS_IDS)
        expected_required = {
            "antigravity",
            "claude-code",
            "codex",
            "gemini-cli",
            "trae",
            "deepseek-harness",
            "deepseek",
            "chatgpt",
            "doubao",
            "cursor",
            "claude-desktop",
            "windsurf",
        }
        self.assertEqual(set(ids), expected_required)

        by_id = {item["id"]: item for item in items}
        for hid, info in by_id.items():
            for field in ("id", "name", "category", "transport", "config_path", "supports_auto_install", "notes"):
                self.assertIn(field, info, f"Missing {field} in harness {hid}")

        # Cloud / UI-only harnesses must NOT claim auto-install or fake local config paths
        for manual_id in ("chatgpt", "doubao", "deepseek"):
            self.assertFalse(by_id[manual_id]["supports_auto_install"])
            self.assertIsNone(by_id[manual_id]["config_path"])

        # Local harnesses must support auto-install with resolved config paths
        for local_id in (
            "antigravity",
            "claude-code",
            "codex",
            "gemini-cli",
            "trae",
            "deepseek-harness",
            "cursor",
            "claude-desktop",
            "windsurf",
        ):
            self.assertTrue(by_id[local_id]["supports_auto_install"], local_id)
            self.assertIsNotNone(by_id[local_id]["config_path"], local_id)

        # Cross-platform paths
        linux_by_id = {i["id"]: i for i in list_harnesses(platform_name="linux", home_dir=self.fake_home)}
        self.assertTrue(linux_by_id["claude-desktop"]["config_path"].endswith(".config/Claude/claude_desktop_config.json"))
        self.assertTrue(linux_by_id["trae"]["config_path"].endswith(".config/Trae/User/mcp.json"))

    def test_aliases_and_unknown_harness(self) -> None:
        self.assertEqual(normalize_harness_id("dsh"), "deepseek-harness")
        self.assertEqual(normalize_harness_id("豆包"), "doubao")
        self.assertEqual(normalize_harness_id("agy"), "antigravity")
        self.assertEqual(normalize_harness_id("Claude_Code"), "claude-code")
        with self.assertRaises(ValueError):
            normalize_harness_id("nonexistent-harness")

    def test_generate_harness_config_for_all_harnesses(self) -> None:
        for hid in HARNESS_IDS:
            cfg = generate_harness_config(
                hid,
                project_root=REPO_ROOT,
                data_dir=self.data_dir,
                http_url="http://127.0.0.1:8765/mcp",
                auth_token="demo-token",
                home_dir=self.fake_home,
            )
            self.assertEqual(cfg["harness_id"], hid)
            self.assertTrue(cfg["config_text"], f"Empty config_text for {hid}")
            self.assertTrue(cfg["steps"], f"Empty steps for {hid}")
            for cmd in cfg["cli_commands"]:
                self.assertNotIn("--data-dir=--data-dir=", cmd, f"Double flag in {hid}: {cmd}")

        # Verify harness-specific critical schema details
        codex_cfg = generate_harness_config("codex", REPO_ROOT, self.data_dir, home_dir=self.fake_home)
        self.assertEqual(codex_cfg["config_format"], "toml")
        self.assertIn("[mcp_servers.omni-mail]", codex_cfg["config_text"])
        self.assertIn("codex mcp add omni-mail", codex_cfg["cli_commands"][0])

        gemini_cfg = generate_harness_config("gemini-cli", REPO_ROOT, self.data_dir, home_dir=self.fake_home)
        self.assertIn('"httpUrl"', gemini_cfg["http_config_text"])
        self.assertNotIn('"url"', gemini_cfg["http_config_text"])
        self.assertIn("adapters/gemini-cli/gemini-extension.json", gemini_cfg["manifests"])

        claude_cfg = generate_harness_config("claude-code", REPO_ROOT, self.data_dir, home_dir=self.fake_home)
        self.assertEqual(claude_cfg["config"]["mcpServers"]["omni-mail"]["type"], "stdio")
        self.assertIn("adapters/claude-code/.claude-plugin/plugin.json", claude_cfg["manifests"])

        dsh_cfg = generate_harness_config("deepseek-harness", REPO_ROOT, self.data_dir, home_dir=self.fake_home)
        self.assertEqual(dsh_cfg["config_format"], "yaml")
        self.assertIn("- insert:", dsh_cfg["config_text"])
        self.assertIn("id: mcp-omni-mail", dsh_cfg["config_text"])
        self.assertIn("@deepseek-ai/dsh-mcp-client", dsh_cfg["config_text"])

        trae_cfg = generate_harness_config("trae", REPO_ROOT, self.data_dir, home_dir=self.fake_home)
        self.assertNotIn("type", trae_cfg["config"]["mcpServers"]["omni-mail"])

        windsurf_cfg = generate_harness_config("windsurf", REPO_ROOT, self.data_dir, home_dir=self.fake_home)
        self.assertIn('"serverUrl"', windsurf_cfg["http_config_text"])

        chatgpt_cfg = generate_harness_config("chatgpt", REPO_ROOT, self.data_dir, home_dir=self.fake_home)
        self.assertIn("openapi.json", chatgpt_cfg["config_text"])
        self.assertTrue(any("stdio" in c.lower() for c in chatgpt_cfg["caveats"]))

        doubao_cfg = generate_harness_config("doubao", REPO_ROOT, self.data_dir, home_dir=self.fake_home)
        self.assertIn("ark-beta-mcp", doubao_cfg["config_text"])
        self.assertIn("技能·连接器", doubao_cfg["config_text"])
        self.assertIsNone(doubao_cfg["config_path"])

        deepseek_cfg = generate_harness_config("deepseek", REPO_ROOT, self.data_dir, home_dir=self.fake_home)
        self.assertTrue(any("chat.deepseek.com" in c for c in deepseek_cfg["caveats"]))
        self.assertIn("/api/tools", deepseek_cfg["http_config_text"])

    def test_trae_cn_auto_detection(self) -> None:
        trae_cn_dir = self.fake_home / "Library" / "Application Support" / "Trae CN"
        trae_cn_dir.mkdir(parents=True)
        cfg = generate_harness_config(
            "trae", REPO_ROOT, self.data_dir, platform_name="darwin", home_dir=self.fake_home
        )
        self.assertTrue(cfg["config_path"].endswith("Trae CN/User/mcp.json"))


class TestHarnessInstallersAndMergers(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.fake_home = Path(self.tmp.name) / "home"
        self.fake_home.mkdir()
        self.data_dir = Path(self.tmp.name) / "data"
        self.data_dir.mkdir()
        self._old_home = os.environ.get("HOME")
        self._old_dsh = os.environ.pop("DSH_HOME", None)
        os.environ["HOME"] = str(self.fake_home)

    def tearDown(self) -> None:
        if self._old_home is not None:
            os.environ["HOME"] = self._old_home
        else:
            os.environ.pop("HOME", None)
        if self._old_dsh is not None:
            os.environ["DSH_HOME"] = self._old_dsh
        self.tmp.cleanup()

    def test_dry_run_makes_no_writes(self) -> None:
        for hid in ("claude-code", "codex", "gemini-cli", "deepseek-harness", "trae", "cursor"):
            res = install_harness(hid, REPO_ROOT, self.data_dir, dry_run=True, scope="user")
            self.assertEqual(res["status"], "dry_run")
            self.assertFalse(res["installed"])
            self.assertTrue(res["preview"])
            self.assertFalse(Path(res["config_path"]).exists(), f"dry_run created file for {hid}")

        for manual_id in ("chatgpt", "doubao", "deepseek"):
            res = install_harness(manual_id, REPO_ROOT, self.data_dir, dry_run=False)
            self.assertEqual(res["status"], "manual_required")
            self.assertFalse(res["installed"])
            self.assertIsNone(res["config_path"])

    def test_json_install_preserves_existing_keys_and_creates_backup(self) -> None:
        claude_path = self.fake_home / ".claude.json"
        original = {
            "numStartups": 42,
            "projects": {"/Users/demo/app": {"allowedTools": ["Bash"]}},
            "mcpServers": {
                "existing-server": {"command": "npx", "args": ["-y", "some-mcp"]},
            },
        }
        original_text = json.dumps(original, indent=2) + "\n"
        claude_path.write_text(original_text, encoding="utf-8")

        res = install_harness("claude-code", REPO_ROOT, self.data_dir, dry_run=False, scope="user")
        self.assertEqual(res["status"], "installed")
        self.assertTrue(res["installed"])
        self.assertEqual(Path(res["config_path"]).resolve(), claude_path.resolve())
        backup = Path(res["backup_path"])
        self.assertTrue(backup.exists())
        self.assertEqual(backup.read_text(encoding="utf-8"), original_text)

        merged = json.loads(claude_path.read_text(encoding="utf-8"))
        self.assertEqual(merged["numStartups"], 42)
        self.assertEqual(merged["projects"], original["projects"])
        self.assertIn("existing-server", merged["mcpServers"])
        self.assertIn("omni-mail", merged["mcpServers"])
        self.assertEqual(merged["mcpServers"]["omni-mail"]["command"], "python3")

        # Malformed JSON must fail cleanly without destroying file
        bad_gemini = self.fake_home / ".gemini" / "settings.json"
        bad_gemini.parent.mkdir(parents=True, exist_ok=True)
        bad_gemini.write_text("{broken json", encoding="utf-8")
        with self.assertRaises(ValueError):
            install_harness("gemini-cli", REPO_ROOT, self.data_dir, dry_run=False)
        self.assertEqual(bad_gemini.read_text(encoding="utf-8"), "{broken json")

    def test_codex_toml_merge_preserves_existing_tables_and_updates_in_place(self) -> None:
        codex_path = self.fake_home / ".codex" / "config.toml"
        codex_path.parent.mkdir(parents=True, exist_ok=True)
        existing_toml = (
            '# User Codex config\n'
            'model = "gpt-5"\n'
            '\n'
            '[mcp_servers.other]\n'
            'command = "node"\n'
            'args = ["other.js"]\n'
            '\n'
            '[profiles.fast]\n'
            'approval_policy = "on-request"\n'
        )
        codex_path.write_text(existing_toml, encoding="utf-8")

        res1 = install_harness("codex", REPO_ROOT, self.data_dir, dry_run=False, scope="user")
        self.assertTrue(res1["installed"])
        self.assertTrue(Path(res1["backup_path"]).exists())
        content1 = codex_path.read_text(encoding="utf-8")
        self.assertIn('model = "gpt-5"', content1)
        self.assertIn("[mcp_servers.other]", content1)
        self.assertIn("[profiles.fast]", content1)
        self.assertEqual(content1.count("[mcp_servers.omni-mail]"), 1)
        self.assertIn('command = "python3"', content1)

        # Re-install with streamable-http replaces existing section cleanly without duplicating
        res2 = install_harness(
            "codex",
            REPO_ROOT,
            self.data_dir,
            dry_run=False,
            scope="user",
            transport="streamable-http",
        )
        self.assertTrue(res2["installed"])
        content2 = codex_path.read_text(encoding="utf-8")
        self.assertEqual(content2.count("[mcp_servers.omni-mail]"), 1)
        self.assertIn('url = "http://127.0.0.1:8765/mcp"', content2)
        self.assertIn('bearer_token_env_var = "OMNI_MAIL_HTTP_TOKEN"', content2)
        self.assertIn("[mcp_servers.other]", content2)
        self.assertIn("[profiles.fast]", content2)

        # Quoted header replacement helper test
        quoted_toml = '[mcp_servers."omni-mail"]\ncommand = "old"\n\n[other]\nx = 1\n'
        merged_quoted = merge_toml_mcp_server(quoted_toml, "omni-mail", {"command": "python3"})
        self.assertNotIn('command = "old"', merged_quoted)
        self.assertIn("[mcp_servers.omni-mail]", merged_quoted)
        self.assertIn("[other]\nx = 1", merged_quoted)

    def test_dsh_cordis_yaml_merge_and_skill_install(self) -> None:
        dsh_path = self.fake_home / ".dsh" / "cordis.patch.yml"
        dsh_path.parent.mkdir(parents=True, exist_ok=True)

        # Case 1: Existing `[]` empty patch list replaced cleanly
        dsh_path.write_text("[]\n", encoding="utf-8")
        res1 = install_harness(
            "deepseek-harness", REPO_ROOT, self.data_dir, dry_run=False, install_skill=True
        )
        self.assertTrue(res1["installed"])
        text1 = dsh_path.read_text(encoding="utf-8")
        self.assertNotIn("[]", text1)
        self.assertIn("- insert:", text1)
        self.assertIn("id: mcp-omni-mail", text1)
        self.assertTrue(res1["skill_installed_path"])
        self.assertTrue(Path(res1["skill_installed_path"]).exists())

        # Case 2: Existing user mcp-manager patch preserved alongside omni-mail insert
        existing_patch = (
            "- id: mcp-manager\n"
            "  config:\n"
            "    servers:\n"
            "      filesystem:\n"
            "        transport: stdio\n"
            "        command: npx\n"
            "        args: ['-y', '@modelcontextprotocol/server-filesystem']\n"
            "        enabled: true\n"
        )
        dsh_path.write_text(existing_patch, encoding="utf-8")
        res2 = install_harness("deepseek-harness", REPO_ROOT, self.data_dir, dry_run=False)
        self.assertTrue(res2["installed"])
        self.assertTrue(Path(res2["backup_path"]).exists())
        text2 = dsh_path.read_text(encoding="utf-8")
        self.assertIn("- id: mcp-manager", text2)
        self.assertIn("filesystem:", text2)
        self.assertEqual(text2.count("id: mcp-omni-mail"), 1)

        # Case 3: Repeated install is idempotent (replaces managed block in place)
        res3 = install_harness(
            "deepseek-harness",
            REPO_ROOT,
            self.data_dir,
            dry_run=False,
            transport="streamable-http",
            auth_token="dsh-tok",
        )
        self.assertTrue(res3["installed"])
        text3 = dsh_path.read_text(encoding="utf-8")
        self.assertIn("- id: mcp-manager", text3)
        self.assertEqual(text3.count("id: mcp-omni-mail"), 1)
        self.assertIn("transport: streamable-http", text3)
        self.assertIn("Bearer dsh-tok", text3)

    def test_all_local_harnesses_real_install_into_temp_home(self) -> None:
        for hid in ("antigravity", "gemini-cli", "trae", "cursor", "claude-desktop", "windsurf"):
            res = install_harness(hid, REPO_ROOT, self.data_dir, dry_run=False, scope="user")
            self.assertEqual(res["status"], "installed", f"Failed installing {hid}")
            cfg_path = Path(res["config_path"])
            self.assertTrue(cfg_path.exists(), f"Config not created for {hid}")
            self.assertTrue(
                str(cfg_path.resolve()).startswith(str(self.fake_home.resolve())),
                f"Escaped temp HOME: {cfg_path}",
            )
            parsed = json.loads(cfg_path.read_text(encoding="utf-8"))
            self.assertIn("omni-mail", parsed["mcpServers"])


if __name__ == "__main__":
    unittest.main()
