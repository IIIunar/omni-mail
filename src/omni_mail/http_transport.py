#!/usr/bin/env python3
"""Zero-dependency Streamable HTTP MCP transport & OpenAPI tool bridge for OmniMail.

Implements:
- MCP Streamable HTTP transport (`2025-03-26` / `2025-06-18`) at `/mcp`:
  - `POST /mcp`: JSON-RPC 2.0 single or batch requests, `Mcp-Session-Id` lifecycle,
    `200 OK` JSON response or `202 Accepted` for notifications.
  - `DELETE /mcp`: closes an active MCP session cleanly (`200 OK`, or `404` if unknown).
  - `GET /mcp`: returns `405 Method Not Allowed` (`Allow: POST, DELETE, OPTIONS`)
    because OmniMail does not emit server-initiated SSE streams.
- Health check at `GET /healthz`.
- Dynamic OpenAPI 3.1.0 schema at `GET /openapi.json` (for ChatGPT Custom Actions,
  Doubao/Coze plugins, and REST bridges).
- Tool discovery at `GET /api/tools` and invocation at `POST /api/tools/<tool_name>`
  (gated by the same Bearer token and Origin checks as `/mcp`).

Security guardrails:
- Defaults to loopback `127.0.0.1:8765`.
- Refuses to bind to any non-loopback address unless `--auth-token` (or
  `OMNI_MAIL_HTTP_TOKEN`) is configured.
- Validates the `Origin` header on every request to prevent DNS rebinding attacks.
- Verifies `Authorization: Bearer <token>` with constant-time `hmac.compare_digest`.
"""

import argparse
import copy
import hmac
import ipaddress
import json
import os
import secrets
import socket
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import unquote, urlparse

# Ensure direct execution (`python3 .../src/omni_mail/http_transport.py`) resolves the package
_SRC_ROOT = str(Path(__file__).resolve().parents[1])
if _SRC_ROOT not in sys.path:
    sys.path.insert(0, _SRC_ROOT)

from omni_mail import __version__
from omni_mail.mcp_server import OmniMailMCPServer

DEFAULT_HTTP_HOST = "127.0.0.1"
DEFAULT_HTTP_PORT = 8765
AUTH_TOKEN_ENV_VAR = "OMNI_MAIL_HTTP_TOKEN"
DEFAULT_MAX_BODY_BYTES = 10 * 1024 * 1024  # 10 MiB
MAX_SESSIONS = 1024
SESSION_TTL_SECONDS = 24 * 60 * 60


def _strip_host_brackets(host: str) -> str:
    h = (host or "").strip()
    if h.startswith("[") and h.endswith("]"):
        return h[1:-1]
    return h


def is_loopback_host(host: str) -> bool:
    """Return True if *host* refers exclusively to a local loopback interface."""
    normalized = _strip_host_brackets(host).lower()
    if not normalized:
        return False
    if normalized == "localhost":
        return True
    try:
        return ipaddress.ip_address(normalized).is_loopback
    except ValueError:
        return False


def _normalize_origin(origin: str) -> str:
    return origin.strip().rstrip("/").lower()


def is_origin_allowed(origin: Optional[str], allowed_origins: Sequence[str] = ()) -> bool:
    """Validate an HTTP `Origin` header to protect against DNS rebinding.

    Rules:
    - Missing / empty `Origin` is allowed (non-browser MCP/CLI/backend clients).
    - Loopback `http://` or `https://` origins (`localhost`, `127.0.0.1`, `[::1]`) are allowed.
    - Any origin explicitly listed in `allowed_origins` (case-insensitive, trailing slash ignored)
      is allowed. Explicit `"*"` in `allowed_origins` permits all origins.
    - Everything else (including `null` or remote websites) is rejected.
    """
    if origin is None or not origin.strip():
        return True

    raw = origin.strip()
    normalized = _normalize_origin(raw)

    for allowed in allowed_origins:
        cand = _normalize_origin(allowed)
        if not cand:
            continue
        if cand == "*" or cand == normalized:
            return True

    if normalized == "null":
        return False

    try:
        parsed = urlparse(raw)
    except ValueError:
        return False

    if parsed.scheme.lower() not in ("http", "https"):
        return False
    hostname = parsed.hostname
    if not hostname:
        return False
    return is_loopback_host(hostname)


def resolve_auth_token(auth_token: Optional[str] = None) -> str:
    """Return explicit *auth_token* if provided, otherwise fall back to OMNI_MAIL_HTTP_TOKEN."""
    if auth_token is not None:
        return auth_token.strip()
    return os.environ.get(AUTH_TOKEN_ENV_VAR, "").strip()


def _extract_bearer_token(auth_header: Optional[str]) -> Optional[str]:
    if not auth_header:
        return None
    parts = auth_header.strip().split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    token = parts[1].strip()
    return token if token else None


def _verify_bearer_token(auth_header: Optional[str], expected_token: str) -> bool:
    if not expected_token:
        return True
    provided = _extract_bearer_token(auth_header)
    if not provided:
        return False
    return hmac.compare_digest(provided.encode("utf-8"), expected_token.encode("utf-8"))


def _get_mcp_tools(mcp_server: OmniMailMCPServer, lock: Optional[threading.RLock] = None) -> List[Dict[str, Any]]:
    req = {"jsonrpc": "2.0", "id": "schema-tools-list", "method": "tools/list", "params": {}}
    if lock is not None:
        with lock:
            resp = mcp_server.handle_request(req)
    else:
        resp = mcp_server.handle_request(req)
    if not isinstance(resp, dict):
        return []
    result = resp.get("result") or {}
    tools = result.get("tools") or []
    return copy.deepcopy(tools)


def build_openai_tools_schema(
    mcp_server: OmniMailMCPServer,
    lock: Optional[threading.RLock] = None,
) -> List[Dict[str, Any]]:
    """Build OpenAI / DeepSeek / Doubao compatible function-calling tool definitions."""
    tools = _get_mcp_tools(mcp_server, lock=lock)
    out: List[Dict[str, Any]] = []
    for tool in tools:
        out.append(
            {
                "type": "function",
                "function": {
                    "name": tool["name"],
                    "description": tool.get("description", ""),
                    "parameters": tool.get("inputSchema") or {"type": "object", "properties": {}},
                },
            }
        )
    return out


def build_openapi_schema(
    mcp_server: OmniMailMCPServer,
    server_url: str = f"http://{DEFAULT_HTTP_HOST}:{DEFAULT_HTTP_PORT}",
    require_auth: bool = False,
    lock: Optional[threading.RLock] = None,
) -> Dict[str, Any]:
    """Generate an OpenAPI 3.1.0 schema exposing OmniMail MCP tools as HTTP POST operations."""
    tools = _get_mcp_tools(mcp_server, lock=lock)
    base_url = server_url.rstrip("/")

    paths: Dict[str, Any] = {
        "/healthz": {
            "get": {
                "operationId": "healthz",
                "summary": "Check OmniMail HTTP bridge health",
                "security": [],
                "responses": {
                    "200": {
                        "description": "Service is healthy",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "status": {"type": "string"},
                                        "server": {"type": "string"},
                                        "version": {"type": "string"},
                                    },
                                }
                            }
                        },
                    }
                },
            }
        }
    }

    for tool in tools:
        name = tool["name"]
        desc = tool.get("description", "")
        summary = desc.split(".", 1)[0].strip() if desc else f"Invoke {name}"
        input_schema = copy.deepcopy(
            tool.get("inputSchema") or {"type": "object", "properties": {}}
        )
        annotations = tool.get("annotations") or {}
        is_consequential = bool(
            annotations.get("destructiveHint", False)
            or not annotations.get("readOnlyHint", True)
        )
        op: Dict[str, Any] = {
            "operationId": name,
            "summary": summary[:120],
            "description": desc,
            "x-openai-isConsequential": is_consequential,
            "requestBody": {
                "required": bool(input_schema.get("required")),
                "content": {
                    "application/json": {
                        "schema": input_schema,
                    }
                },
            },
            "responses": {
                "200": {
                    "description": "Tool execution result",
                    "content": {
                        "application/json": {
                            "schema": {"type": "object", "additionalProperties": True}
                        }
                    },
                },
                "400": {
                    "description": "Invalid parameters or tool execution error",
                    "content": {
                        "application/json": {
                            "schema": {
                                "type": "object",
                                "properties": {"error": {"type": "string"}},
                            }
                        }
                    },
                },
                "401": {"description": "Missing or invalid Bearer token"},
                "404": {"description": "Unknown tool name"},
            },
        }
        if require_auth:
            op["security"] = [{"bearerAuth": []}]
        paths[f"/api/tools/{name}"] = {"post": op}

    schema: Dict[str, Any] = {
        "openapi": "3.1.0",
        "info": {
            "title": "OmniMail HTTP Tool Bridge",
            "version": __version__,
            "description": (
                "HTTP/REST tool bridge for OmniMail (multi-provider IMAP/SMTP email manager). "
                "Compatible with ChatGPT Custom Actions, Doubao/Coze plugins, and DeepSeek API function calling. "
                "Native MCP clients should connect to POST /mcp using Streamable HTTP."
            ),
        },
        "servers": [{"url": base_url}],
        "paths": paths,
        "components": {
            "securitySchemes": {
                "bearerAuth": {
                    "type": "http",
                    "scheme": "bearer",
                    "description": "Optional Bearer token configured via --auth-token or OMNI_MAIL_HTTP_TOKEN.",
                }
            }
        },
    }
    if require_auth:
        schema["security"] = [{"bearerAuth": []}]
    return schema


class _SessionStore:
    """Thread-safe in-memory store for MCP Streamable HTTP session IDs."""

    def __init__(self, max_sessions: int = MAX_SESSIONS, ttl_seconds: int = SESSION_TTL_SECONDS) -> None:
        self._lock = threading.Lock()
        self._sessions: Dict[str, Dict[str, Any]] = {}
        self._max_sessions = max_sessions
        self._ttl_seconds = ttl_seconds

    def _prune_locked(self, now: float) -> None:
        expired = [
            sid for sid, meta in self._sessions.items()
            if (now - meta["last_seen"]) > self._ttl_seconds
        ]
        for sid in expired:
            self._sessions.pop(sid, None)
        while len(self._sessions) >= self._max_sessions:
            oldest_sid = min(self._sessions, key=lambda k: self._sessions[k]["last_seen"])
            self._sessions.pop(oldest_sid, None)

    def create(self, protocol_version: str = "2025-03-26") -> str:
        now = time.monotonic()
        with self._lock:
            self._prune_locked(now)
            sid = secrets.token_urlsafe(24)
            self._sessions[sid] = {
                "created_at": now,
                "last_seen": now,
                "protocol_version": protocol_version,
            }
            return sid

    def touch(self, session_id: str) -> Optional[Dict[str, Any]]:
        now = time.monotonic()
        with self._lock:
            meta = self._sessions.get(session_id)
            if meta is None:
                return None
            if (now - meta["last_seen"]) > self._ttl_seconds:
                self._sessions.pop(session_id, None)
                return None
            meta["last_seen"] = now
            return dict(meta)

    def delete(self, session_id: str) -> bool:
        with self._lock:
            return self._sessions.pop(session_id, None) is not None

    def count(self) -> int:
        with self._lock:
            return len(self._sessions)


class OmniMailHTTPRequestHandler(BaseHTTPRequestHandler):
    """HTTP request handler serving MCP Streamable HTTP and OpenAPI tool bridge."""

    protocol_version = "HTTP/1.1"
    server_version = f"OmniMail/{__version__}"

    # Typed reference to the enclosing OmniMailHTTPServer
    server: "OmniMailHTTPServer"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        if getattr(self.server, "quiet", False):
            return
        sys.stderr.write(
            "[omni-mail-http] %s - %s\n"
            % (self.address_string(), format % args)
        )

    def _cors_headers(self) -> Dict[str, str]:
        origin = self.headers.get("Origin")
        if origin and is_origin_allowed(origin, self.server.allowed_origins):
            return {
                "Access-Control-Allow-Origin": origin.strip(),
                "Access-Control-Allow-Methods": "GET, POST, DELETE, OPTIONS",
                "Access-Control-Allow-Headers": (
                    "Content-Type, Authorization, Accept, Mcp-Session-Id, MCP-Protocol-Version"
                ),
                "Access-Control-Expose-Headers": "Mcp-Session-Id, MCP-Protocol-Version",
                "Vary": "Origin",
            }
        return {}

    def _send_bytes(
        self,
        status: int,
        body: bytes,
        content_type: Optional[str] = None,
        extra_headers: Optional[Dict[str, str]] = None,
    ) -> None:
        self.send_response(status)
        if content_type:
            self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        for k, v in self._cors_headers().items():
            self.send_header(k, v)
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        if body:
            self.wfile.write(body)
        self.close_connection = True

    def _send_json(
        self,
        status: int,
        payload: Any,
        extra_headers: Optional[Dict[str, str]] = None,
    ) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(
            status,
            raw,
            content_type="application/json; charset=utf-8",
            extra_headers=extra_headers,
        )

    def _check_origin(self) -> bool:
        origin = self.headers.get("Origin")
        if not is_origin_allowed(origin, self.server.allowed_origins):
            self._send_json(
                403,
                {"error": f"Forbidden: Origin {origin!r} is not allowed."},
            )
            return False
        return True

    def _check_auth(self) -> bool:
        expected = self.server.auth_token
        if not expected:
            return True
        if not _verify_bearer_token(self.headers.get("Authorization"), expected):
            self._send_json(
                401,
                {"error": "Unauthorized: valid Authorization: Bearer <token> header required."},
                extra_headers={"WWW-Authenticate": 'Bearer realm="omni-mail"'},
            )
            return False
        return True

    def _read_request_body(self) -> Tuple[Optional[bytes], Optional[Tuple[int, str]]]:
        max_bytes = self.server.max_body_bytes
        transfer_encoding = (self.headers.get("Transfer-Encoding") or "").lower()
        if "chunked" in transfer_encoding:
            chunks: List[bytes] = []
            total = 0
            while True:
                line = self.rfile.readline(65536)
                if not line:
                    return None, (400, "Incomplete chunked request body")
                size_str = line.split(b";", 1)[0].strip()
                try:
                    chunk_size = int(size_str, 16)
                except ValueError:
                    return None, (400, "Invalid chunk size")
                if chunk_size < 0:
                    return None, (400, "Negative chunk size")
                if chunk_size == 0:
                    # Consume trailing headers / CRLF
                    while True:
                        trailer = self.rfile.readline(65536)
                        if not trailer or trailer in (b"\r\n", b"\n"):
                            break
                    break
                total += chunk_size
                if total > max_bytes:
                    return None, (413, f"Request body exceeds limit of {max_bytes} bytes")
                data = self.rfile.read(chunk_size)
                if len(data) < chunk_size:
                    return None, (400, "Truncated chunked payload")
                chunks.append(data)
                crlf = self.rfile.read(2)
                if crlf not in (b"\r\n", b"\n", b""):
                    return None, (400, "Malformed chunk terminator")
            return b"".join(chunks), None

        raw_len = self.headers.get("Content-Length")
        if raw_len is None:
            return b"", None
        try:
            length = int(raw_len.strip())
        except ValueError:
            return None, (400, "Invalid Content-Length header")
        if length < 0:
            return None, (400, "Negative Content-Length header")
        if length > max_bytes:
            return None, (413, f"Request body exceeds limit of {max_bytes} bytes")
        if length == 0:
            return b"", None
        return self.rfile.read(length), None

    def _effective_base_url(self) -> str:
        if self.server.public_url:
            return self.server.public_url.rstrip("/")
        host_hdr = self.headers.get("Host")
        if host_hdr:
            proto = (self.headers.get("X-Forwarded-Proto") or "http").split(",")[0].strip()
            if proto not in ("http", "https"):
                proto = "http"
            return f"{proto}://{host_hdr.strip()}"
        return self.server.base_url

    def _route_path(self) -> str:
        parsed = urlparse(self.path)
        path = parsed.path or "/"
        if len(path) > 1 and path.endswith("/"):
            path = path[:-1]
        return path

    def _prefers_sse_only(self) -> bool:
        accept = (self.headers.get("Accept") or "").lower()
        if not accept:
            return False
        wants_sse = "text/event-stream" in accept
        accepts_json = ("application/json" in accept) or ("*/*" in accept) or ("application/*" in accept)
        return wants_sse and not accepts_json

    # ---- HTTP Verb Handlers ----

    def do_OPTIONS(self) -> None:  # noqa: N802
        if not self._check_origin():
            return
        self._send_bytes(204, b"")

    def do_GET(self) -> None:  # noqa: N802
        if not self._check_origin():
            return

        path = self._route_path()
        if path == "/healthz":
            self._send_json(
                200,
                {
                    "status": "ok",
                    "server": "omni-mail",
                    "version": __version__,
                    "transport": "streamable-http",
                },
            )
            return

        if path == "/openapi.json":
            schema = build_openapi_schema(
                self.server.mcp_server,
                server_url=self._effective_base_url(),
                require_auth=bool(self.server.auth_token),
                lock=self.server.lock,
            )
            self._send_json(200, schema)
            return

        if path == "/api/tools":
            if not self._check_auth():
                return
            tools = _get_mcp_tools(self.server.mcp_server, lock=self.server.lock)
            self._send_json(
                200,
                {
                    "count": len(tools),
                    "tools": tools,
                    "openai_tools": build_openai_tools_schema(
                        self.server.mcp_server, lock=self.server.lock
                    ),
                },
            )
            return

        if path == "/mcp":
            if not self._check_auth():
                return
            session_id = self.headers.get("Mcp-Session-Id")
            if session_id and self.server.sessions.touch(session_id) is None:
                self._send_json(404, {"error": "Session not found or expired"})
                return
            self._send_json(
                405,
                {
                    "error": (
                        "Method Not Allowed: OmniMail does not emit server-initiated SSE streams. "
                        "Send MCP JSON-RPC 2.0 requests via POST /mcp."
                    )
                },
                extra_headers={"Allow": "POST, DELETE, OPTIONS"},
            )
            return

        self._send_json(404, {"error": f"Not found: {path}"})

    def do_DELETE(self) -> None:  # noqa: N802
        if not self._check_origin():
            return

        path = self._route_path()
        if path != "/mcp":
            self._send_json(404, {"error": f"Not found: {path}"})
            return

        if not self._check_auth():
            return

        session_id = (self.headers.get("Mcp-Session-Id") or "").strip()
        if not session_id:
            self._send_json(200, {"status": "closed"})
            return

        if self.server.sessions.delete(session_id):
            self._send_json(200, {"status": "closed", "session_id": session_id})
        else:
            self._send_json(404, {"error": "Session not found"})

    def do_POST(self) -> None:  # noqa: N802
        if not self._check_origin():
            return

        path = self._route_path()
        if path == "/mcp":
            if not self._check_auth():
                return
            self._handle_mcp_post()
            return

        if path.startswith("/api/tools/"):
            if not self._check_auth():
                return
            tool_name = unquote(path[len("/api/tools/"):]).strip()
            if not tool_name or "/" in tool_name:
                self._send_json(404, {"error": "Invalid tool path"})
                return
            self._handle_rest_tool_call(tool_name)
            return

        self._send_json(404, {"error": f"Not found: {path}"})

    # ---- MCP Streamable HTTP Core ----

    def _dispatch_single_rpc(self, item: Any) -> Tuple[Optional[Dict[str, Any]], Optional[str], Optional[str]]:
        """Dispatch one JSON-RPC message; returns (response, new_session_id, negotiated_protocol)."""
        if not isinstance(item, dict):
            return (
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32600, "message": "Invalid Request: expected JSON object"},
                },
                None,
                None,
            )

        # Client JSON-RPC response (has result/error, no method) -> acknowledge via 202
        if "method" not in item:
            if "result" in item or "error" in item:
                return None, None, None
            return (
                {
                    "jsonrpc": "2.0",
                    "id": item.get("id"),
                    "error": {"code": -32600, "message": "Invalid Request: missing 'method'"},
                },
                None,
                None,
            )

        try:
            with self.server.lock:
                resp = self.server.mcp_server.handle_request(item)
        except Exception as exc:
            if not self.server.quiet:
                traceback.print_exc(file=sys.stderr)
            resp = {
                "jsonrpc": "2.0",
                "id": item.get("id"),
                "error": {"code": -32603, "message": f"Internal error: {exc}"},
            }

        new_sid: Optional[str] = None
        proto_ver: Optional[str] = None
        if (
            item.get("method") == "initialize"
            and isinstance(resp, dict)
            and isinstance(resp.get("result"), dict)
        ):
            proto_ver = str(resp["result"].get("protocolVersion") or "2025-03-26")
            new_sid = self.server.sessions.create(protocol_version=proto_ver)

        return resp, new_sid, proto_ver

    def _handle_mcp_post(self) -> None:
        raw_body, err = self._read_request_body()
        if err is not None:
            status, msg = err
            self._send_json(
                status,
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": msg}},
            )
            return

        assert raw_body is not None
        if not raw_body.strip():
            self._send_json(
                400,
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": "Parse error: empty request body"},
                },
            )
            return

        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except Exception as exc:
            self._send_json(
                400,
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": f"Parse error: {exc}"},
                },
            )
            return

        is_batch = isinstance(payload, list)
        if is_batch and len(payload) == 0:
            self._send_json(
                400,
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32600, "message": "Invalid Request: empty JSON-RPC batch"},
                },
            )
            return

        items = payload if is_batch else [payload]
        contains_initialize = any(
            isinstance(it, dict) and it.get("method") == "initialize" for it in items
        )

        incoming_sid = (self.headers.get("Mcp-Session-Id") or "").strip()
        session_meta: Optional[Dict[str, Any]] = None
        if incoming_sid and not contains_initialize:
            session_meta = self.server.sessions.touch(incoming_sid)
            if session_meta is None:
                self._send_json(
                    404,
                    {
                        "jsonrpc": "2.0",
                        "id": payload.get("id") if isinstance(payload, dict) else None,
                        "error": {"code": -32001, "message": "Session not found or expired"},
                    },
                )
                return

        responses: List[Dict[str, Any]] = []
        active_sid = incoming_sid
        active_proto = session_meta["protocol_version"] if session_meta else None

        for item in items:
            resp, new_sid, proto_ver = self._dispatch_single_rpc(item)
            if new_sid:
                active_sid = new_sid
            if proto_ver:
                active_proto = proto_ver
            if resp is not None:
                responses.append(resp)

        extra_headers: Dict[str, str] = {}
        if active_sid:
            extra_headers["Mcp-Session-Id"] = active_sid
        if active_proto:
            extra_headers["MCP-Protocol-Version"] = active_proto

        if not responses:
            self._send_bytes(202, b"", extra_headers=extra_headers)
            return

        out_payload: Any = responses if is_batch else responses[0]
        if self._prefers_sse_only():
            sse_data = f"event: message\ndata: {json.dumps(out_payload, ensure_ascii=False)}\n\n"
            self._send_bytes(
                200,
                sse_data.encode("utf-8"),
                content_type="text/event-stream; charset=utf-8",
                extra_headers=extra_headers,
            )
            return

        self._send_json(200, out_payload, extra_headers=extra_headers)

    # ---- REST / OpenAPI Tool Bridge ----

    def _handle_rest_tool_call(self, tool_name: str) -> None:
        raw_body, err = self._read_request_body()
        if err is not None:
            status, msg = err
            self._send_json(status, {"error": msg})
            return

        assert raw_body is not None
        if not raw_body.strip():
            tool_args: Dict[str, Any] = {}
        else:
            try:
                parsed = json.loads(raw_body.decode("utf-8"))
            except Exception as exc:
                self._send_json(400, {"error": f"Invalid JSON body: {exc}"})
                return
            if not isinstance(parsed, dict):
                self._send_json(400, {"error": "Request body must be a JSON object"})
                return
            tool_args = parsed

        rpc_req = {
            "jsonrpc": "2.0",
            "id": "rest-api",
            "method": "tools/call",
            "params": {"name": tool_name, "arguments": tool_args},
        }
        try:
            with self.server.lock:
                rpc_resp = self.server.mcp_server.handle_request(rpc_req)
        except Exception as exc:
            self._send_json(500, {"error": f"Internal error: {exc}"})
            return

        if not isinstance(rpc_resp, dict):
            self._send_json(500, {"error": "Empty response from MCP server"})
            return

        if "error" in rpc_resp:
            err_obj = rpc_resp["error"] or {}
            code = err_obj.get("code")
            status = 404 if code == -32601 else 400
            self._send_json(status, {"error": err_obj.get("message", "Tool call failed")})
            return

        result = rpc_resp.get("result") or {}
        is_error = bool(result.get("isError", False))
        content_items = result.get("content") or []
        text_payload = ""
        for item in content_items:
            if isinstance(item, dict) and item.get("type") == "text":
                text_payload = str(item.get("text", ""))
                break

        try:
            decoded: Any = json.loads(text_payload) if text_payload else {}
        except ValueError:
            decoded = {"text": text_payload}

        if is_error:
            if isinstance(decoded, dict) and "error" in decoded:
                self._send_json(400, decoded)
            else:
                self._send_json(400, {"error": decoded})
            return

        self._send_json(200, decoded)


class OmniMailHTTPServer(ThreadingHTTPServer):
    """Multi-threaded stdlib HTTP server hosting OmniMail Streamable HTTP MCP + REST API."""

    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: Tuple[str, int],
        mcp_server: OmniMailMCPServer,
        *,
        auth_token: str = "",
        allowed_origins: Sequence[str] = (),
        public_url: Optional[str] = None,
        max_body_bytes: int = DEFAULT_MAX_BODY_BYTES,
        quiet: bool = False,
    ) -> None:
        host, port = server_address
        clean_host = _strip_host_brackets(host)
        if ":" in clean_host:
            self.address_family = socket.AF_INET6
        self.mcp_server = mcp_server
        self.auth_token = auth_token
        self.allowed_origins: Tuple[str, ...] = tuple(
            o.strip() for o in allowed_origins if o and o.strip()
        )
        self.public_url = public_url.rstrip("/") if public_url else None
        self.max_body_bytes = max_body_bytes
        self.quiet = quiet
        self.lock = threading.RLock()
        self.sessions = _SessionStore()
        super().__init__((clean_host, port), OmniMailHTTPRequestHandler)

    @property
    def bound_host(self) -> str:
        return str(self.server_address[0])

    @property
    def bound_port(self) -> int:
        return int(self.server_address[1])

    @property
    def base_url(self) -> str:
        host = self.bound_host
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        return f"http://{host}:{self.bound_port}"

    @property
    def mcp_url(self) -> str:
        base = self.public_url or self.base_url
        return f"{base}/mcp"


def create_http_server(
    mcp_server: OmniMailMCPServer,
    host: str = DEFAULT_HTTP_HOST,
    port: int = DEFAULT_HTTP_PORT,
    auth_token: Optional[str] = None,
    allowed_origins: Optional[Sequence[str]] = None,
    public_url: Optional[str] = None,
    max_body_bytes: int = DEFAULT_MAX_BODY_BYTES,
    quiet: bool = False,
) -> OmniMailHTTPServer:
    """Create and validate an `OmniMailHTTPServer` instance without starting its loop.

    Refuses to bind to any non-loopback host unless an auth token is supplied via
    *auth_token* or the `OMNI_MAIL_HTTP_TOKEN` environment variable.
    """
    resolved_token = resolve_auth_token(auth_token)
    if not is_loopback_host(host) and not resolved_token:
        raise ValueError(
            f"Refusing to bind OmniMail HTTP server to non-loopback address {host!r} "
            f"without an authentication token. Set --auth-token or {AUTH_TOKEN_ENV_VAR} first."
        )

    return OmniMailHTTPServer(
        (host, int(port)),
        mcp_server,
        auth_token=resolved_token,
        allowed_origins=tuple(allowed_origins or ()),
        public_url=public_url,
        max_body_bytes=max_body_bytes,
        quiet=quiet,
    )


def serve_http(
    data_dir: Optional[Path] = None,
    host: str = DEFAULT_HTTP_HOST,
    port: int = DEFAULT_HTTP_PORT,
    auth_token: Optional[str] = None,
    allowed_origins: Optional[Sequence[str]] = None,
    public_url: Optional[str] = None,
    quiet: bool = False,
    mcp_server: Optional[OmniMailMCPServer] = None,
) -> int:
    """Start the OmniMail Streamable HTTP MCP & OpenAPI server until interrupted."""
    server_core = mcp_server if mcp_server is not None else OmniMailMCPServer(data_dir=data_dir)
    httpd = create_http_server(
        server_core,
        host=host,
        port=port,
        auth_token=auth_token,
        allowed_origins=allowed_origins,
        public_url=public_url,
        quiet=quiet,
    )
    if not quiet:
        auth_mode = "Bearer token enabled" if httpd.auth_token else "NONE (loopback only)"
        sys.stderr.write(
            f"OmniMail Streamable HTTP MCP server v{__version__} listening on {httpd.base_url}\n"
            f"  MCP endpoint:     {httpd.base_url}/mcp\n"
            f"  OpenAPI schema:   {httpd.base_url}/openapi.json\n"
            f"  REST tool bridge: {httpd.base_url}/api/tools/<tool_name>\n"
            f"  Health check:     {httpd.base_url}/healthz\n"
            f"  Auth:             {auth_mode}\n"
        )
        sys.stderr.flush()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


def _parse_origins(raw_values: Optional[Sequence[str]]) -> List[str]:
    origins: List[str] = []
    for item in raw_values or ():
        for part in item.split(","):
            cleaned = part.strip()
            if cleaned:
                origins.append(cleaned)
    return origins


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="OmniMail Streamable HTTP MCP server and OpenAPI 3.1 tool bridge"
    )
    parser.add_argument(
        "--data-dir",
        "--data_dir",
        dest="data_dir",
        type=Path,
        default=None,
        help="Directory for accounts.json, state.json, and logs (defaults to ~/.config/omni-mail).",
    )
    parser.add_argument(
        "--host",
        default=DEFAULT_HTTP_HOST,
        help=f"Bind address (default {DEFAULT_HTTP_HOST}; non-loopback requires --auth-token).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_HTTP_PORT,
        help=f"TCP port (default {DEFAULT_HTTP_PORT}).",
    )
    parser.add_argument(
        "--auth-token",
        default=None,
        help=f"Bearer token for /mcp and /api/* (falls back to ${AUTH_TOKEN_ENV_VAR}).",
    )
    parser.add_argument(
        "--allowed-origins",
        action="append",
        default=[],
        help="Additional allowed Origin header(s) for CORS/DNS-rebinding protection (comma-separated or repeatable).",
    )
    parser.add_argument(
        "--public-url",
        default=None,
        help="Public HTTPS base URL (e.g. https://mail.example.com) used in /openapi.json servers list.",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Suppress access logs and startup banner.",
    )
    args = parser.parse_args(argv)
    try:
        return serve_http(
            data_dir=args.data_dir,
            host=args.host,
            port=args.port,
            auth_token=args.auth_token,
            allowed_origins=_parse_origins(args.allowed_origins),
            public_url=args.public_url,
            quiet=args.quiet,
        )
    except ValueError as exc:
        sys.stderr.write(f"Error: {exc}\n")
        return 2


if __name__ == "__main__":
    sys.exit(main())
