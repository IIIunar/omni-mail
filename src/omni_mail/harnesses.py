"""Multi-harness adapter, config generator, and safe atomic installer for OmniMail.

Supports 12 AI harnesses and platforms with verified schemas and honest capability reporting:
- Auto-installable local harnesses:
  antigravity, claude-code, codex, gemini-cli, trae, deepseek-harness,
  cursor, claude-desktop, windsurf
- Cloud / UI-configured platforms (manual instructions + HTTP/OpenAPI/MCP bridges):
  chatgpt, doubao, deepseek

All file modifications perform atomic temp-file writes (`os.replace`) and create a `.bak`
backup of any existing config file before editing, preserving all unrelated user keys,
tables, and entries.
"""

import json
import os
import re
import shlex
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from omni_mail import __version__

DEFAULT_HTTP_URL = "http://127.0.0.1:8765/mcp"
MCP_SERVER_NAME = "omni-mail"
DSH_MANAGED_BEGIN = "# BEGIN omni-mail"
DSH_MANAGED_END = "# END omni-mail"

HARNESS_IDS: Tuple[str, ...] = (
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
)

_HARNESS_ALIASES: Dict[str, str] = {
    "agy": "antigravity",
    "google-antigravity": "antigravity",
    "claude": "claude-code",
    "claudecode": "claude-code",
    "claude_code": "claude-code",
    "claude_desktop": "claude-desktop",
    "openai-codex": "codex",
    "codex-cli": "codex",
    "gemini": "gemini-cli",
    "gemini_cli": "gemini-cli",
    "trae-cn": "trae",
    "trae_cn": "trae",
    "dsh": "deepseek-harness",
    "deepseek_harness": "deepseek-harness",
    "deepseek-dsh": "deepseek-harness",
    "deepseek-chat": "deepseek",
    "deepseek-api": "deepseek",
    "gpt": "chatgpt",
    "openai": "chatgpt",
    "chatgpt-desktop": "chatgpt",
    "豆包": "doubao",
    "coze": "doubao",
    "ark": "doubao",
    "volcengine-ark": "doubao",
    "codeium": "windsurf",
}


def normalize_harness_id(harness_id: str) -> str:
    """Resolve *harness_id* (or common alias) to a canonical harness ID."""
    key = (harness_id or "").strip().lower()
    if key in HARNESS_IDS:
        return key
    if key in _HARNESS_ALIASES:
        return _HARNESS_ALIASES[key]
    raise ValueError(
        f"Unknown harness {harness_id!r}. Supported harnesses: {', '.join(HARNESS_IDS)}"
    )


def _resolve_home(home_dir: Optional[Path] = None) -> Path:
    if home_dir is not None:
        return Path(home_dir).expanduser().resolve()
    env_home = os.environ.get("HOME")
    if env_home:
        return Path(env_home).expanduser().resolve()
    return Path.home().resolve()


def _resolve_platform(platform_name: Optional[str] = None) -> str:
    return (platform_name or sys.platform).lower()


def _resolve_trae_user_config(home: Path, plat: str) -> Path:
    if plat == "darwin":
        base = home / "Library" / "Application Support"
    elif plat.startswith("win"):
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) if appdata else (home / "AppData" / "Roaming")
    else:
        base = home / ".config"
    trae_dir = base / "Trae"
    trae_cn_dir = base / "Trae CN"
    if trae_cn_dir.exists() and not trae_dir.exists():
        return trae_cn_dir / "User" / "mcp.json"
    return trae_dir / "User" / "mcp.json"


def _resolve_claude_desktop_config(home: Path, plat: str) -> Path:
    if plat == "darwin":
        return home / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    if plat.startswith("win"):
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) if appdata else (home / "AppData" / "Roaming")
        return base / "Claude" / "claude_desktop_config.json"
    return home / ".config" / "Claude" / "claude_desktop_config.json"


def _resolve_dsh_home(home: Path, explicit_home: bool = False) -> Path:
    if not explicit_home:
        env_dsh = os.environ.get("DSH_HOME", "").strip()
        if env_dsh:
            return Path(env_dsh).expanduser().resolve()
    return home / ".dsh"


def _user_config_path(
    hid: str,
    home: Path,
    plat: str,
    explicit_home: bool = False,
) -> Optional[Path]:
    if hid == "antigravity":
        return home / ".gemini" / "antigravity" / "mcp_config.json"
    if hid == "claude-code":
        return home / ".claude.json"
    if hid == "codex":
        return home / ".codex" / "config.toml"
    if hid == "gemini-cli":
        return home / ".gemini" / "settings.json"
    if hid == "trae":
        return _resolve_trae_user_config(home, plat)
    if hid == "deepseek-harness":
        return _resolve_dsh_home(home, explicit_home=explicit_home) / "cordis.patch.yml"
    if hid == "cursor":
        return home / ".cursor" / "mcp.json"
    if hid == "claude-desktop":
        return _resolve_claude_desktop_config(home, plat)
    if hid == "windsurf":
        return home / ".codeium" / "windsurf" / "mcp_config.json"
    # Cloud / UI-only harnesses have no stable local config file
    return None


def _project_config_path(hid: str, project_root: Path) -> Optional[Path]:
    if hid == "claude-code":
        return project_root / ".mcp.json"
    if hid == "codex":
        return project_root / ".codex" / "config.toml"
    if hid == "gemini-cli":
        return project_root / ".gemini" / "settings.json"
    if hid == "trae":
        return project_root / ".trae" / "mcp.json"
    if hid == "cursor":
        return project_root / ".cursor" / "mcp.json"
    if hid == "deepseek-harness":
        return project_root / "omni-mail.dsh.patch.yml"
    return None


def _skill_path(
    hid: str,
    home: Path,
    project_root: Path,
    scope: str = "user",
    explicit_home: bool = False,
) -> Optional[Path]:
    if hid == "claude-code":
        base = home / ".claude" / "skills" if scope == "user" else project_root / ".claude" / "skills"
        return base / "omni-mail" / "SKILL.md"
    if hid == "codex":
        base = home / ".codex" / "skills" if scope == "user" else project_root / ".codex" / "skills"
        return base / "omni-mail" / "SKILL.md"
    if hid == "gemini-cli":
        base = home / ".gemini" / "skills" if scope == "user" else project_root / ".gemini" / "skills"
        return base / "omni-mail" / "SKILL.md"
    if hid == "trae":
        return project_root / ".trae" / "skills" / "omni-mail" / "SKILL.md"
    if hid == "deepseek-harness":
        if scope == "user":
            return _resolve_dsh_home(home, explicit_home=explicit_home) / "skills" / "omni-mail" / "SKILL.md"
        return project_root / ".dsh" / "skills" / "omni-mail" / "SKILL.md"
    if hid == "antigravity":
        return project_root / "skills" / "omni-mail" / "SKILL.md"
    return None


# ---- Low-level Safe Formatters & Mergers (Python 3.9+ stdlib only) ----


def _toml_quote(value: str) -> str:
    escaped = (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\b", "\\b")
        .replace("\t", "\\t")
        .replace("\n", "\\n")
        .replace("\f", "\\f")
        .replace("\r", "\\r")
    )
    return f'"{escaped}"'


def _format_toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        return _toml_quote(value)
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_format_toml_value(v) for v in value) + "]"
    raise TypeError(f"Unsupported TOML value type: {type(value).__name__}")


def render_toml_mcp_section(server_key: str, fields: Dict[str, Any]) -> str:
    """Render a `[mcp_servers.<server_key>]` TOML table."""
    lines = [f"[mcp_servers.{server_key}]"]
    for key, val in fields.items():
        if val is None:
            continue
        lines.append(f"{key} = {_format_toml_value(val)}")
    return "\n".join(lines) + "\n"


_TOML_HEADER_RE = re.compile(r"^\s*\[(\[)?\s*([^\]]+?)\s*\](\])?\s*(?:#.*)?$")


def _normalize_toml_table_path(header_body: str) -> str:
    parts: List[str] = []
    for raw in header_body.split("."):
        part = raw.strip()
        if len(part) >= 2 and part[0] == part[-1] and part[0] in ('"', "'"):
            part = part[1:-1]
        parts.append(part)
    return ".".join(parts)


def merge_toml_mcp_server(
    existing_text: str,
    server_key: str,
    fields: Dict[str, Any],
) -> str:
    """Insert or replace `[mcp_servers.<server_key>]` in a TOML document cleanly.

    Preserves all unrelated top-level keys, comments, and other `[tables]`.
    """
    new_block = render_toml_mcp_section(server_key, fields).rstrip("\n")
    if not existing_text or not existing_text.strip():
        return new_block + "\n"

    target_table = f"mcp_servers.{server_key}"
    target_prefix = f"{target_table}."

    lines = existing_text.splitlines(keepends=True)
    out_lines: List[str] = []
    idx = 0
    replaced = False

    while idx < len(lines):
        line = lines[idx]
        match = _TOML_HEADER_RE.match(line)
        if match:
            norm_path = _normalize_toml_table_path(match.group(2))
            if norm_path == target_table or norm_path.startswith(target_prefix):
                # Consume this table (and any immediately following child subtable of it)
                idx += 1
                while idx < len(lines):
                    nxt_match = _TOML_HEADER_RE.match(lines[idx])
                    if nxt_match:
                        nxt_path = _normalize_toml_table_path(nxt_match.group(2))
                        if nxt_path == target_table or nxt_path.startswith(target_prefix):
                            idx += 1
                            continue
                        break
                    idx += 1
                if not replaced:
                    out_lines.append(new_block + "\n")
                    if idx < len(lines) and not lines[idx].startswith("\n"):
                        out_lines.append("\n")
                    replaced = True
                continue
        out_lines.append(line)
        idx += 1

    if not replaced:
        joined = "".join(out_lines)
        if joined and not joined.endswith("\n"):
            joined += "\n"
        if joined and not joined.endswith("\n\n"):
            joined += "\n"
        return joined + new_block + "\n"

    result = "".join(out_lines)
    if not result.endswith("\n"):
        result += "\n"
    return result


def _yaml_single_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def render_dsh_cordis_patch(
    mcp_script: str,
    data_dir: str,
    *,
    transport: str = "stdio",
    http_url: str = DEFAULT_HTTP_URL,
    auth_token: str = "",
) -> str:
    """Render an additive Cordis YAML patch for DeepSeek Harness (`dsh`)."""
    lines = [
        "- insert:",
        "    - id: mcp-omni-mail",
        "      name: '@deepseek-ai/dsh-mcp-client'",
        "      config:",
        f"        serverName: {MCP_SERVER_NAME}",
    ]
    if transport == "streamable-http":
        lines.append("        transport: streamable-http")
        lines.append(f"        url: {_yaml_single_quote(http_url)}")
        if auth_token:
            lines.append("        headers:")
            lines.append(f"          Authorization: {_yaml_single_quote(f'Bearer {auth_token}')}")
    else:
        lines.extend(
            [
                "        transport: stdio",
                "        command: python3",
                "        args:",
                f"          - {_yaml_single_quote(mcp_script)}",
                f"          - {_yaml_single_quote(f'--data-dir={data_dir}')}",
            ]
        )
    return "\n".join(lines) + "\n"


def _is_empty_yaml_patch(text: str) -> bool:
    meaningful = [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    if not meaningful:
        return True
    return len(meaningful) == 1 and meaningful[0] == "[]"


def merge_dsh_cordis_patch(existing_text: str, patch_yaml: str) -> str:
    """Merge an OmniMail `- insert:` entry into DeepSeek Harness `cordis.patch.yml`.

    - Replaces empty / `[]` documents cleanly (empty `cordis.patch.yml` fails `dsh` boot).
    - Replaces an existing managed block (`# BEGIN omni-mail` .. `# END omni-mail`) in place.
    - Detects and replaces an existing unmanaged `- insert:` entry containing `id: mcp-omni-mail`.
    - Appends non-destructively when other Cordis patches are present.
    """
    managed_block = f"{DSH_MANAGED_BEGIN}\n{patch_yaml.rstrip()}\n{DSH_MANAGED_END}\n"
    if not existing_text or _is_empty_yaml_patch(existing_text):
        return managed_block

    # 1. Replace existing managed block if present
    begin_idx = existing_text.find(DSH_MANAGED_BEGIN)
    end_idx = existing_text.find(DSH_MANAGED_END)
    if begin_idx != -1 and end_idx != -1 and end_idx > begin_idx:
        after_end = end_idx + len(DSH_MANAGED_END)
        if after_end < len(existing_text) and existing_text[after_end] == "\n":
            after_end += 1
        return existing_text[:begin_idx] + managed_block + existing_text[after_end:]

    # 2. Replace an existing unmanaged top-level YAML list entry referencing id: mcp-omni-mail
    lines = existing_text.splitlines(keepends=True)
    blocks: List[List[str]] = []
    preamble: List[str] = []
    current: Optional[List[str]] = None
    for line in lines:
        if re.match(r"^-(\s|$)", line):
            if current is not None:
                blocks.append(current)
            current = [line]
        elif current is not None:
            current.append(line)
        else:
            preamble.append(line)
    if current is not None:
        blocks.append(current)

    replaced = False
    rebuilt_blocks: List[str] = []
    for blk in blocks:
        blk_text = "".join(blk)
        id_matches = re.findall(r"(?m)^\s*-?\s*id:\s*['\"]?([^'\"\s#]+)['\"]?\s*$", blk_text)
        if id_matches == ["mcp-omni-mail"]:
            if not replaced:
                rebuilt_blocks.append(managed_block)
                replaced = True
            continue
        rebuilt_blocks.append(blk_text)

    if replaced:
        out = "".join(preamble) + "".join(rebuilt_blocks)
        return out if out.endswith("\n") else out + "\n"

    # 3. Append cleanly to non-empty existing YAML list
    out = existing_text
    if not out.endswith("\n"):
        out += "\n"
    if not out.endswith("\n\n"):
        out += "\n"
    return out + managed_block


def merge_json_mcp_server(
    existing_text: str,
    server_entry: Dict[str, Any],
    server_key: str = MCP_SERVER_NAME,
    container_key: str = "mcpServers",
) -> str:
    """Merge *server_entry* into a JSON config file while preserving all existing keys."""
    if not existing_text or not existing_text.strip():
        data: Dict[str, Any] = {}
    else:
        try:
            parsed = json.loads(existing_text)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Existing JSON config is malformed: {exc}") from exc
        if not isinstance(parsed, dict):
            raise ValueError("Existing JSON config root must be a JSON object")
        data = parsed

    servers = data.get(container_key)
    if servers is None:
        servers = {}
        data[container_key] = servers
    elif not isinstance(servers, dict):
        raise ValueError(f"Existing JSON config key {container_key!r} is not an object")

    servers[server_key] = server_entry
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def _atomic_write_with_backup(target: Path, content: str) -> Optional[Path]:
    """Atomically write *content* to *target*, saving a `.bak` backup if *target* exists."""
    target.parent.mkdir(parents=True, exist_ok=True)
    backup_path: Optional[Path] = None
    existing_mode: Optional[int] = None

    if target.exists():
        existing_mode = target.stat().st_mode & 0o777
        backup_path = target.with_name(target.name + ".bak")
        shutil.copy2(target, backup_path)

    tmp_path: Optional[Path] = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=str(target.parent),
            prefix=f".{target.name}.",
            suffix=".tmp",
            delete=False,
        ) as fh:
            tmp_path = Path(fh.name)
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        if existing_mode is not None:
            os.chmod(tmp_path, existing_mode)
        os.replace(tmp_path, target)
    except Exception:
        if tmp_path is not None and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise

    return backup_path


# ---- Harness Metadata Catalog ----


def _harness_catalog(home: Path, plat: str, explicit_home: bool = False) -> List[Dict[str, Any]]:
    def _p(hid: str) -> Optional[str]:
        path = _user_config_path(hid, home, plat, explicit_home=explicit_home)
        return str(path) if path is not None else None

    return [
        {
            "id": "antigravity",
            "name": "Antigravity",
            "category": "agent-ide",
            "transport": "plugin",
            "supported_transports": ["plugin", "stdio", "cli-skill"],
            "config_path": _p("antigravity"),
            "supports_auto_install": True,
            "notes": (
                "Native Antigravity plugin at repo root (plugin.json + mcp_config.json + skills/ + rules/). "
                "Install full plugin via `agy plugin install <repo>` or merge standalone MCP into ~/.gemini/antigravity/mcp_config.json."
            ),
        },
        {
            "id": "claude-code",
            "name": "Claude Code",
            "category": "coding-cli",
            "transport": "stdio",
            "supported_transports": ["stdio", "streamable-http", "cli-skill", "plugin"],
            "config_path": _p("claude-code"),
            "supports_auto_install": True,
            "notes": (
                "User scope merges into top-level mcpServers in ~/.claude.json (preserving existing keys); "
                "project scope writes .mcp.json. Also supports `claude mcp add` and plugin template in adapters/claude-code/."
            ),
        },
        {
            "id": "codex",
            "name": "OpenAI Codex",
            "category": "coding-cli",
            "transport": "stdio",
            "supported_transports": ["stdio", "streamable-http", "cli-skill"],
            "config_path": _p("codex"),
            "supports_auto_install": True,
            "notes": (
                "Uses [mcp_servers.omni-mail] in ~/.codex/config.toml (user) or .codex/config.toml (project). "
                "Also supports `codex mcp add` and skills in ~/.codex/skills/omni-mail/SKILL.md."
            ),
        },
        {
            "id": "gemini-cli",
            "name": "Gemini CLI",
            "category": "coding-cli",
            "transport": "stdio",
            "supported_transports": ["stdio", "streamable-http", "cli-skill", "extension"],
            "config_path": _p("gemini-cli"),
            "supports_auto_install": True,
            "notes": (
                "Merges mcpServers into ~/.gemini/settings.json (user) or .gemini/settings.json (project). "
                "Streamable HTTP uses the `httpUrl` key (not `url`). Extension manifest provided in adapters/gemini-cli/."
            ),
        },
        {
            "id": "trae",
            "name": "Trae / Trae CN",
            "category": "agent-ide",
            "transport": "stdio",
            "supported_transports": ["stdio", "streamable-http", "cli-skill"],
            "config_path": _p("trae"),
            "supports_auto_install": True,
            "notes": (
                "Merges mcpServers into Trae (or auto-detected Trae CN) User/mcp.json, or project .trae/mcp.json. "
                "Auto-infers transport from command vs url (deprecated `type` field omitted)."
            ),
        },
        {
            "id": "deepseek-harness",
            "name": "DeepSeek Harness (dsh)",
            "category": "agent-ide",
            "transport": "stdio",
            "supported_transports": ["stdio", "streamable-http", "cli-skill"],
            "config_path": _p("deepseek-harness"),
            "supports_auto_install": True,
            "notes": (
                "Uses Cordis YAML overlay ($DSH_HOME/cordis.patch.yml, default ~/.dsh/cordis.patch.yml) with "
                "non-destructive `- insert:` for `@deepseek-ai/dsh-mcp-client`. Skills live in ~/.dsh/skills/omni-mail/SKILL.md."
            ),
        },
        {
            "id": "deepseek",
            "name": "DeepSeek (Web / API / Cherry Studio / Cline)",
            "category": "cloud-ai",
            "transport": "http-openapi",
            "supported_transports": ["http-openapi", "stdio", "streamable-http"],
            "config_path": None,
            "supports_auto_install": False,
            "notes": (
                "chat.deepseek.com web/mobile has NO native MCP support. Use DeepSeek Harness (`dsh`), "
                "Cherry Studio / Cline with mcpServers JSON, or DeepSeek API OpenAI-compatible function calling via OmniMail HTTP bridge."
            ),
        },
        {
            "id": "chatgpt",
            "name": "ChatGPT (Connectors & Custom GPT Actions)",
            "category": "cloud-ai",
            "transport": "streamable-http",
            "supported_transports": ["streamable-http", "http-openapi"],
            "config_path": None,
            "supports_auto_install": False,
            "notes": (
                "Cloud-hosted only (NO local stdio). Requires public HTTPS tunnel (e.g. cloudflared/ngrok) to OmniMail HTTP bridge. "
                "Use Custom GPT Actions (/openapi.json + Bearer auth) or Developer Mode MCP connector (/mcp behind OAuth/Cloudflare Access)."
            ),
        },
        {
            "id": "doubao",
            "name": "豆包 Doubao / Coze (扣子) / Volcengine Ark (火山方舟)",
            "category": "cloud-ai",
            "transport": "http-openapi",
            "supported_transports": ["http-openapi", "streamable-http", "stdio"],
            "config_path": None,
            "supports_auto_install": False,
            "notes": (
                "No public local config file exists for Doubao Desktop (UI form only under 技能·连接器 -> 新建自定义连接器). "
                "For cloud/API integration, use Volcengine Ark Responses API remote MCP (`ark-beta-mcp: true`) or Coze OpenAPI plugin (/openapi.json)."
            ),
        },
        {
            "id": "cursor",
            "name": "Cursor",
            "category": "agent-ide",
            "transport": "stdio",
            "supported_transports": ["stdio", "streamable-http"],
            "config_path": _p("cursor"),
            "supports_auto_install": True,
            "notes": "Merges mcpServers into ~/.cursor/mcp.json (global) or .cursor/mcp.json (project).",
        },
        {
            "id": "claude-desktop",
            "name": "Claude Desktop",
            "category": "desktop-app",
            "transport": "stdio",
            "supported_transports": ["stdio"],
            "config_path": _p("claude-desktop"),
            "supports_auto_install": True,
            "notes": "Merges mcpServers into Claude Desktop's claude_desktop_config.json (restart Claude Desktop after install).",
        },
        {
            "id": "windsurf",
            "name": "Windsurf",
            "category": "agent-ide",
            "transport": "stdio",
            "supported_transports": ["stdio", "streamable-http"],
            "config_path": _p("windsurf"),
            "supports_auto_install": True,
            "notes": (
                "Merges mcpServers into ~/.codeium/windsurf/mcp_config.json. "
                "Remote Streamable HTTP uses `serverUrl` (not `url`)."
            ),
        },
    ]


def list_harnesses(
    platform_name: Optional[str] = None,
    home_dir: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    """Return metadata for all 12 supported AI harnesses and platforms."""
    home = _resolve_home(home_dir)
    plat = _resolve_platform(platform_name)
    return _harness_catalog(home, plat, explicit_home=(home_dir is not None))


# ---- Config Generation ----


def _base_http_url(http_url: str) -> str:
    clean = (http_url or DEFAULT_HTTP_URL).strip().rstrip("/")
    if clean.endswith("/mcp"):
        return clean[:-4]
    return clean


def _token_placeholder(auth_token: str) -> str:
    return auth_token.strip() if auth_token and auth_token.strip() else "<OMNI_MAIL_HTTP_TOKEN>"


def generate_harness_config(
    harness_id: str,
    project_root: Path,
    data_dir: Path,
    http_url: str = DEFAULT_HTTP_URL,
    auth_token: str = "",
    *,
    transport: str = "auto",
    scope: str = "user",
    platform_name: Optional[str] = None,
    home_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Generate exact config snippets, CLI commands, and setup steps for *harness_id*."""
    hid = normalize_harness_id(harness_id)
    if scope not in ("user", "project"):
        raise ValueError(f"Invalid scope {scope!r}; expected 'user' or 'project'.")

    root = Path(project_root).expanduser().resolve()
    data = Path(data_dir).expanduser().resolve()
    home = _resolve_home(home_dir)
    plat = _resolve_platform(platform_name)
    explicit_home = home_dir is not None

    mcp_script = str(root / "src" / "omni_mail" / "mcp_server.py")
    http_script = str(root / "src" / "omni_mail" / "http_transport.py")
    stdio_args = [mcp_script, f"--data-dir={data}"]
    mcp_endpoint = (http_url or DEFAULT_HTTP_URL).strip()
    base_url = _base_http_url(mcp_endpoint)
    openapi_url = f"{base_url}/openapi.json"
    token_disp = _token_placeholder(auth_token)
    q_mcp_script = shlex.quote(mcp_script)
    q_data_arg = shlex.quote(f"--data-dir={data}")
    q_root = shlex.quote(str(root))
    q_http_script = shlex.quote(http_script)

    meta = next(m for m in _harness_catalog(home, plat, explicit_home=explicit_home) if m["id"] == hid)
    user_path = _user_config_path(hid, home, plat, explicit_home=explicit_home)
    proj_path = _project_config_path(hid, root)
    target_path = proj_path if (scope == "project" and proj_path is not None) else user_path
    effective_scope = "project" if (scope == "project" and proj_path is not None) else "user"
    skill_target = _skill_path(hid, home, root, scope=effective_scope, explicit_home=explicit_home)

    result: Dict[str, Any] = {
        "harness_id": hid,
        "name": meta["name"],
        "category": meta["category"],
        "transport": meta["transport"],
        "supported_transports": list(meta["supported_transports"]),
        "supports_auto_install": meta["supports_auto_install"],
        "scope": effective_scope,
        "config_format": "json",
        "config_path": str(target_path) if target_path is not None else None,
        "project_config_path": str(proj_path) if proj_path is not None else None,
        "skill_path": str(skill_target) if skill_target is not None else None,
        "config": None,
        "config_text": "",
        "http_config_text": None,
        "cli_commands": [],
        "steps": [],
        "caveats": [],
        "manifests": {},
    }

    if scope == "project" and proj_path is None and meta["supports_auto_install"]:
        result["caveats"].append(
            f"{meta['name']} only supports user-level MCP configuration; using {target_path}."
        )

    # ---- 1. Antigravity ----
    if hid == "antigravity":
        entry = {"command": "python3", "args": stdio_args}
        cfg = {"mcpServers": {MCP_SERVER_NAME: entry}}
        result["transport"] = "plugin" if transport == "auto" else transport
        result["config"] = cfg
        result["config_text"] = json.dumps(cfg, ensure_ascii=False, indent=2) + "\n"
        result["cli_commands"] = [
            f"agy plugin install {q_root}",
            f"agy plugin validate --strict {q_root}",
            f"bash {shlex.quote(str(root / 'scripts' / 'install.sh'))}",
        ]
        result["steps"] = [
            f"Recommended (full plugin with MCP + SKILL.md + AGENTS.md rules): run `agy plugin install {root}` (or `bash scripts/install.sh`).",
            f"Standalone MCP fallback: merge the generated JSON into {target_path}.",
            "Restart or reload Antigravity plugins and ask: 'List my configured OmniMail accounts.'",
        ]
        result["caveats"].append(
            "Keep non-Antigravity manifests strictly under adapters/ so `agy plugin validate --strict` stays warning-free."
        )
        return result

    # ---- 2. Claude Code ----
    if hid == "claude-code":
        eff_t = "streamable-http" if transport in ("http", "streamable-http") else "stdio"
        stdio_entry: Dict[str, Any] = {"type": "stdio", "command": "python3", "args": stdio_args}
        http_entry: Dict[str, Any] = {"type": "http", "url": mcp_endpoint}
        if auth_token:
            http_entry["headers"] = {"Authorization": f"Bearer {auth_token}"}
        http_doc = {
            "mcpServers": {
                MCP_SERVER_NAME: {
                    "type": "http",
                    "url": mcp_endpoint,
                    "headers": {"Authorization": f"Bearer {token_disp}"},
                }
            }
        }
        chosen_entry = http_entry if eff_t == "streamable-http" else stdio_entry
        cfg = {"mcpServers": {MCP_SERVER_NAME: chosen_entry}}
        result["transport"] = eff_t
        result["config"] = cfg
        result["config_text"] = json.dumps(cfg, ensure_ascii=False, indent=2) + "\n"
        result["http_config_text"] = json.dumps(http_doc, ensure_ascii=False, indent=2) + "\n"
        result["cli_commands"] = [
            f"claude mcp add --scope {effective_scope} --transport stdio {MCP_SERVER_NAME} -- python3 {q_mcp_script} {q_data_arg}",
            f'claude mcp add --scope {effective_scope} --transport http {MCP_SERVER_NAME} {shlex.quote(mcp_endpoint)} --header "Authorization: Bearer {token_disp}"',
        ]
        result["steps"] = [
            f"Run the `claude mcp add` CLI command OR merge into {target_path}.",
            f"Optional: copy skills/omni-mail/SKILL.md to {skill_target} to teach Claude Code OmniMail workflows.",
            "Run `claude mcp list` to confirm `omni-mail` is connected.",
        ]
        result["caveats"].append(
            "In user scope, OmniMail merges strictly into top-level `mcpServers` in ~/.claude.json without disturbing existing keys (e.g. `projects`)."
        )
        result["manifests"] = {
            "adapters/claude-code/.claude-plugin/plugin.json": json.dumps(
                {
                    "name": "omni-mail",
                    "version": __version__,
                    "description": "Universal multi-provider IMAP/SMTP + macOS Apple Mail MCP server.",
                    "author": {"name": "LLLunar", "url": "https://github.com/IIIunar"},
                    "homepage": "https://github.com/IIIunar/omni-mail",
                    "repository": "https://github.com/IIIunar/omni-mail",
                    "license": "MIT",
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            "adapters/claude-code/.mcp.json": json.dumps(
                {
                    "mcpServers": {
                        MCP_SERVER_NAME: {
                            "type": "stdio",
                            "command": "python3",
                            "args": ["${CLAUDE_PLUGIN_ROOT}/../../src/omni_mail/mcp_server.py"],
                        }
                    }
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
        }
        return result

    # ---- 3. OpenAI Codex ----
    if hid == "codex":
        eff_t = "streamable-http" if transport in ("http", "streamable-http") else "stdio"
        stdio_fields: Dict[str, Any] = {"command": "python3", "args": stdio_args}
        http_fields: Dict[str, Any] = {
            "url": mcp_endpoint,
            "bearer_token_env_var": "OMNI_MAIL_HTTP_TOKEN",
        }
        chosen_fields = http_fields if eff_t == "streamable-http" else stdio_fields
        result["transport"] = eff_t
        result["config_format"] = "toml"
        result["config"] = {"mcp_servers": {MCP_SERVER_NAME: chosen_fields}}
        result["config_text"] = render_toml_mcp_section(MCP_SERVER_NAME, chosen_fields)
        result["http_config_text"] = render_toml_mcp_section(MCP_SERVER_NAME, http_fields)
        result["cli_commands"] = [
            f"codex mcp add {MCP_SERVER_NAME} -- python3 {q_mcp_script} {q_data_arg}",
            f"codex mcp add {MCP_SERVER_NAME} --url {shlex.quote(mcp_endpoint)} --bearer-token-env-var OMNI_MAIL_HTTP_TOKEN",
        ]
        result["steps"] = [
            f"Run `codex mcp add ...` OR merge the `[mcp_servers.{MCP_SERVER_NAME}]` block into {target_path}.",
            f"Optional: install skills/omni-mail/SKILL.md to {skill_target} for Codex skill instructions.",
            "Verify with `codex mcp list`.",
        ]
        return result

    # ---- 4. Gemini CLI ----
    if hid == "gemini-cli":
        eff_t = "streamable-http" if transport in ("http", "streamable-http") else "stdio"
        stdio_entry = {"command": "python3", "args": stdio_args}
        http_auth_val = f"Bearer {auth_token}" if auth_token else "Bearer ${OMNI_MAIL_HTTP_TOKEN}"
        http_entry = {
            "httpUrl": mcp_endpoint,
            "headers": {"Authorization": http_auth_val},
        }
        chosen_entry = http_entry if eff_t == "streamable-http" else stdio_entry
        cfg = {"mcpServers": {MCP_SERVER_NAME: chosen_entry}}
        result["transport"] = eff_t
        result["config"] = cfg
        result["config_text"] = json.dumps(cfg, ensure_ascii=False, indent=2) + "\n"
        result["http_config_text"] = (
            json.dumps({"mcpServers": {MCP_SERVER_NAME: http_entry}}, ensure_ascii=False, indent=2)
            + "\n"
        )
        result["cli_commands"] = [
            f"gemini mcp add --scope {effective_scope} --transport stdio {MCP_SERVER_NAME} -- python3 {q_mcp_script} {q_data_arg}",
            f"gemini mcp add --scope {effective_scope} --transport http {MCP_SERVER_NAME} {shlex.quote(mcp_endpoint)}",
        ]
        result["steps"] = [
            f"Run `gemini mcp add ...` OR merge mcpServers into {target_path}.",
            f"Optional: install skills/omni-mail/SKILL.md to {skill_target} or use adapters/gemini-cli/gemini-extension.json.",
            "Start `gemini` and run `/mcp` to confirm `omni-mail` tools are loaded.",
        ]
        result["caveats"].append(
            "Gemini CLI uses `httpUrl` (not `url`) for Streamable HTTP MCP endpoints (`url` is reserved for legacy SSE)."
        )
        result["manifests"] = {
            "adapters/gemini-cli/gemini-extension.json": json.dumps(
                {
                    "name": "omni-mail",
                    "version": __version__,
                    "description": "Universal multi-provider IMAP/SMTP + macOS Apple Mail MCP server.",
                    "mcpServers": {
                        MCP_SERVER_NAME: {
                            "command": "python3",
                            "args": ["${extensionPath}/../../src/omni_mail/mcp_server.py"],
                        }
                    },
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
        }
        return result

    # ---- 5. Trae / Trae CN ----
    if hid == "trae":
        eff_t = "streamable-http" if transport in ("http", "streamable-http") else "stdio"
        stdio_entry = {"command": "python3", "args": stdio_args}
        http_entry = {"url": mcp_endpoint}
        if auth_token:
            http_entry["headers"] = {"Authorization": f"Bearer {auth_token}"}
        http_doc = {
            "mcpServers": {
                MCP_SERVER_NAME: {
                    "url": mcp_endpoint,
                    "headers": {"Authorization": f"Bearer {token_disp}"},
                }
            }
        }
        chosen_entry = http_entry if eff_t == "streamable-http" else stdio_entry
        cfg = {"mcpServers": {MCP_SERVER_NAME: chosen_entry}}
        result["transport"] = eff_t
        result["config"] = cfg
        result["config_text"] = json.dumps(cfg, ensure_ascii=False, indent=2) + "\n"
        result["http_config_text"] = json.dumps(http_doc, ensure_ascii=False, indent=2) + "\n"
        result["steps"] = [
            f"Merge the generated JSON into {target_path} (for Trae CN on macOS, use ~/Library/Application Support/Trae CN/User/mcp.json).",
            "Alternatively, open Trae -> AI Side Panel -> Settings -> MCP -> Add Manually and paste the JSON.",
            "Optional: place skills/omni-mail/SKILL.md into .trae/skills/omni-mail/SKILL.md for project skill rules.",
        ]
        result["caveats"].append(
            "Trae auto-infers stdio vs Streamable HTTP from `command` vs `url`; deprecated `type` key is omitted."
        )
        return result

    # ---- 6. DeepSeek Harness (dsh) ----
    if hid == "deepseek-harness":
        eff_t = "streamable-http" if transport in ("http", "streamable-http") else "stdio"
        patch_yaml = render_dsh_cordis_patch(
            mcp_script,
            str(data),
            transport=eff_t,
            http_url=mcp_endpoint,
            auth_token=auth_token,
        )
        http_yaml = render_dsh_cordis_patch(
            mcp_script,
            str(data),
            transport="streamable-http",
            http_url=mcp_endpoint,
            auth_token=auth_token or token_disp,
        )
        result["transport"] = eff_t
        result["config_format"] = "yaml"
        result["config_text"] = patch_yaml
        result["http_config_text"] = http_yaml
        result["cli_commands"] = [
            f"dsh --profile desktop --patch {shlex.quote(str(target_path))} --dump-config",
            f"dsh --profile web --patch {shlex.quote(str(root / 'adapters' / 'dsh' / 'cordis.patch.yml'))}",
        ]
        result["steps"] = [
            f"Merge the additive `- insert:` YAML block into {target_path} (applies to all profiles: desktop, web, headless, acp, sdk).",
            f"Optional: copy skills/omni-mail/SKILL.md to {skill_target} (live-reloaded by dsh).",
            "Restart DeepSeek Harness Desktop / `dsh`; OmniMail tools appear as `mcp__omni-mail__<tool>`.",
        ]
        result["caveats"].extend(
            [
                "Cordis `id:` patches replace `config` wholesale (no deep-merge); OmniMail uses `- insert:` with `@deepseek-ai/dsh-mcp-client` so existing `mcp-manager` servers are never clobbered.",
                "Never leave cordis.patch.yml empty or comments-only (an empty patch file must contain `[]` or dsh boot fails).",
                "Static `dsh-mcp-client` rows expose all `mcp__omni-mail__*` tools identically, though they do not show inside the Settings UI `mcp-manager` list.",
            ]
        )
        return result

    # ---- 7. DeepSeek (Web / API / Cherry Studio / Cline) ----
    if hid == "deepseek":
        client_mcp_json = {
            "mcpServers": {
                MCP_SERVER_NAME: {
                    "command": "python3",
                    "args": stdio_args,
                }
            }
        }
        result["transport"] = "http-openapi"
        result["config_format"] = "manual"
        result["config"] = client_mcp_json
        result["config_text"] = json.dumps(client_mcp_json, ensure_ascii=False, indent=2) + "\n"
        result["http_config_text"] = (
            json.dumps(
                {
                    "deepseek_api_base": "https://api.deepseek.com/v1/chat/completions",
                    "model": "deepseek-chat",
                    "omni_mail_tools_endpoint": f"{base_url}/api/tools",
                    "omni_mail_invoke_template": f"{base_url}/api/tools/{{tool_name}}",
                    "omni_mail_openapi": openapi_url,
                    "authorization_header": f"Bearer {token_disp}",
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n"
        )
        result["cli_commands"] = [
            f'OMNI_MAIL_HTTP_TOKEN="{token_disp}" python3 {q_http_script} {q_data_arg} --host 127.0.0.1 --port 8765',
            "omni-mail harness install deepseek-harness",
        ]
        result["steps"] = [
            "Option 1 (Recommended — Native DeepSeek MCP): use DeepSeek Harness (`dsh`) via `omni-mail harness install deepseek-harness`.",
            "Option 2 (Cherry Studio / Cline with DeepSeek API key): import the generated `mcpServers` JSON in Settings -> MCP Servers (Cherry Studio) or `cline_mcp_settings.json` (Cline).",
            f"Option 3 (DeepSeek API function calling): start OmniMail HTTP bridge, fetch OpenAI-compatible tool definitions from GET {base_url}/api/tools (`openai_tools` field), pass them as `tools` to `https://api.deepseek.com/v1/chat/completions`, and execute tool calls via POST {base_url}/api/tools/<tool_name> with `Authorization: Bearer {token_disp}`.",
        ]
        result["caveats"].append(
            "chat.deepseek.com (official DeepSeek web & mobile apps) currently has NO native custom MCP server loader or local config file."
        )
        return result

    # ---- 8. ChatGPT (Web / Desktop Connectors & Custom GPT Actions) ----
    if hid == "chatgpt":
        tunnel_base = (
            base_url
            if base_url.startswith("https://")
            else "https://<your-public-tunnel-host>"
        )
        tunnel_mcp = f"{tunnel_base}/mcp"
        tunnel_openapi = f"{tunnel_base}/openapi.json"
        chatgpt_guide = {
            "mcp_connector": {
                "transport": "streamable-http",
                "url": tunnel_mcp,
                "ui_path": "Settings -> Connectors (Apps & Connectors) -> Advanced -> Developer Mode -> Add custom MCP server",
            },
            "custom_gpt_action": {
                "openapi_schema_url": tunnel_openapi,
                "authentication_type": "API Key (Bearer)",
                "bearer_token": token_disp,
            },
        }
        result["transport"] = "streamable-http"
        result["config_format"] = "manual"
        result["config"] = chatgpt_guide
        result["config_text"] = json.dumps(chatgpt_guide, ensure_ascii=False, indent=2) + "\n"
        result["http_config_text"] = result["config_text"]
        result["cli_commands"] = [
            f'OMNI_MAIL_HTTP_TOKEN="{token_disp}" python3 {q_http_script} {q_data_arg} --host 127.0.0.1 --port 8765 --allowed-origins https://chatgpt.com',
            "cloudflared tunnel --url http://127.0.0.1:8765",
        ]
        result["steps"] = [
            "Start the OmniMail Streamable HTTP bridge locally on 127.0.0.1:8765 with a strong random `OMNI_MAIL_HTTP_TOKEN`.",
            "Expose port 8765 over public HTTPS via `cloudflared tunnel --url http://127.0.0.1:8765` or `ngrok http 8765` (ChatGPT cloud servers cannot reach 127.0.0.1 directly).",
            f"Option A (Recommended for static Bearer auth — Custom GPT Actions): import `{tunnel_openapi}` into Custom GPT -> Configure -> Actions and set Authentication = API Key (Bearer).",
            f"Option B (ChatGPT Developer Mode MCP Connector): Settings -> Connectors -> Advanced -> enable Developer Mode -> Create connector pointing to `{tunnel_mcp}`.",
        ]
        result["caveats"].extend(
            [
                "ChatGPT Web and Desktop do NOT support local `stdio` MCP servers — remote public HTTPS is mandatory.",
                "Consumer ChatGPT Developer Mode MCP connectors support OAuth 2.1 + PKCE or No Auth (not static Bearer headers). NEVER expose an unauthenticated public tunnel to your email accounts; use Custom GPT Actions (Bearer auth) or place an OAuth proxy (such as Cloudflare Access) in front of `/mcp`.",
            ]
        )
        return result

    # ---- 9. Doubao / Coze / Volcengine Ark ----
    if hid == "doubao":
        tunnel_base = (
            base_url
            if base_url.startswith("https://")
            else "https://<your-public-tunnel-host>"
        )
        ark_payload = {
            "endpoint": "https://ark.cn-beijing.volces.com/api/v3/responses",
            "headers": {
                "Authorization": "Bearer <ARK_API_KEY>",
                "ark-beta-mcp": "true",
                "Content-Type": "application/json",
            },
            "body": {
                "model": "doubao-seed-2-1-pro-260915",
                "tools": [
                    {
                        "type": "mcp",
                        "server_label": MCP_SERVER_NAME,
                        "server_url": f"{tunnel_base}/mcp",
                        "headers": {"Authorization": f"Bearer {token_disp}"},
                        "require_approval": "never",
                    }
                ],
                "input": "检查我收件箱里最新的未读邮件",
            },
        }
        doubao_bundle = {
            "doubao_desktop_ui_stdio": {
                "ui_path": "侧边栏 -> 技能·连接器 -> 新建自定义连接器 (MCP)",
                "transport": "stdio",
                "command": "python3",
                "args": stdio_args,
            },
            "volcengine_ark_responses_mcp": ark_payload,
            "coze_openapi_plugin": {
                "schema_url": f"{tunnel_base}/openapi.json",
                "auth_header": f"Authorization: Bearer {token_disp}",
            },
        }
        result["transport"] = "http-openapi"
        result["config_format"] = "manual"
        result["config"] = doubao_bundle
        result["config_text"] = json.dumps(doubao_bundle, ensure_ascii=False, indent=2) + "\n"
        result["http_config_text"] = json.dumps(ark_payload, ensure_ascii=False, indent=2) + "\n"
        result["cli_commands"] = [
            f'OMNI_MAIL_HTTP_TOKEN="{token_disp}" python3 {q_http_script} {q_data_arg} --host 127.0.0.1 --port 8765',
            "cloudflared tunnel --url http://127.0.0.1:8765",
        ]
        result["steps"] = [
            f"Option 1 (豆包桌面端 / 豆包工作，如当前版本支持连接器): 打开 侧边栏 -> 技能·连接器 -> 新建自定义连接器 (MCP)，选择 stdio，Command 填 `python3`，Args 逐项填 `{mcp_script}` 和 `--data-dir={data}`（不要把 JSON 直接粘贴进 Command）。",
            f"Option 2 (火山方舟 Volcengine Ark Responses API 调用豆包模型 + 远程 MCP): 启动 OmniMail HTTP 服务并配置公网 HTTPS 隧道，请求 `POST https://ark.cn-beijing.volces.com/api/v3/responses`（携带 `ark-beta-mcp: true`）并指向 `{tunnel_base}/mcp`。",
            f"Option 3 (扣子 Coze / 扣子空间): 在插件中导入 `{tunnel_base}/openapi.json` 并配置 `Authorization: Bearer {token_disp}`，或在 扣子空间 -> MCP 拓展 -> 自定义插件 中填入远程 MCP URL。",
        ]
        result["caveats"].extend(
            [
                "Doubao Desktop has NO stable public local MCP config file path (UI form only, build-dependent); OmniMail never fabricates a `~/.doubao/mcp.json` file.",
                "Consumer Doubao web and mobile apps do not provide a custom MCP server loader.",
            ]
        )
        return result

    # ---- 10. Cursor ----
    if hid == "cursor":
        eff_t = "streamable-http" if transport in ("http", "streamable-http") else "stdio"
        stdio_entry = {"command": "python3", "args": stdio_args}
        http_entry = {"url": mcp_endpoint}
        if auth_token:
            http_entry["headers"] = {"Authorization": f"Bearer {auth_token}"}
        http_doc = {
            "mcpServers": {
                MCP_SERVER_NAME: {
                    "url": mcp_endpoint,
                    "headers": {"Authorization": f"Bearer {token_disp}"},
                }
            }
        }
        chosen_entry = http_entry if eff_t == "streamable-http" else stdio_entry
        cfg = {"mcpServers": {MCP_SERVER_NAME: chosen_entry}}
        result["transport"] = eff_t
        result["config"] = cfg
        result["config_text"] = json.dumps(cfg, ensure_ascii=False, indent=2) + "\n"
        result["http_config_text"] = json.dumps(http_doc, ensure_ascii=False, indent=2) + "\n"
        result["steps"] = [
            f"Merge the generated JSON into {target_path}.",
            "Reload Cursor (Settings -> MCP) and verify `omni-mail` shows green status.",
        ]
        return result

    # ---- 11. Claude Desktop ----
    if hid == "claude-desktop":
        stdio_entry = {"command": "python3", "args": stdio_args}
        cfg = {"mcpServers": {MCP_SERVER_NAME: stdio_entry}}
        result["transport"] = "stdio"
        result["config"] = cfg
        result["config_text"] = json.dumps(cfg, ensure_ascii=False, indent=2) + "\n"
        result["steps"] = [
            f"Merge the generated JSON into {target_path}.",
            "Quit and reopen Claude Desktop; OmniMail tools appear under the hammer/tools menu.",
        ]
        return result

    # ---- 12. Windsurf ----
    if hid == "windsurf":
        eff_t = "streamable-http" if transport in ("http", "streamable-http") else "stdio"
        stdio_entry = {"command": "python3", "args": stdio_args}
        http_entry = {"serverUrl": mcp_endpoint}
        if auth_token:
            http_entry["headers"] = {"Authorization": f"Bearer {auth_token}"}
        http_doc = {
            "mcpServers": {
                MCP_SERVER_NAME: {
                    "serverUrl": mcp_endpoint,
                    "headers": {"Authorization": f"Bearer {token_disp}"},
                }
            }
        }
        chosen_entry = http_entry if eff_t == "streamable-http" else stdio_entry
        cfg = {"mcpServers": {MCP_SERVER_NAME: chosen_entry}}
        result["transport"] = eff_t
        result["config"] = cfg
        result["config_text"] = json.dumps(cfg, ensure_ascii=False, indent=2) + "\n"
        result["http_config_text"] = json.dumps(http_doc, ensure_ascii=False, indent=2) + "\n"
        result["steps"] = [
            f"Merge the generated JSON into {target_path}.",
            "Refresh MCP servers in Windsurf Cascade settings.",
        ]
        result["caveats"].append(
            "Windsurf uses `serverUrl` (not `url`) for remote Streamable HTTP MCP servers."
        )
        return result

    raise AssertionError(f"Unhandled harness id: {hid}")


# ---- Safe Atomic Installer ----


def install_harness(
    harness_id: str,
    project_root: Path,
    data_dir: Path,
    dry_run: bool = False,
    scope: str = "user",
    *,
    http_url: str = DEFAULT_HTTP_URL,
    auth_token: str = "",
    transport: str = "auto",
    platform_name: Optional[str] = None,
    home_dir: Optional[Path] = None,
    install_skill: bool = False,
) -> Dict[str, Any]:
    """Safely install or merge OmniMail MCP configuration for *harness_id*.

    - Auto-installable local harnesses: merges cleanly into existing JSON/TOML/YAML
      while preserving all existing user entries, creating a `.bak` backup and writing
      atomically via `os.replace`.
    - Cloud / UI-only harnesses (`chatgpt`, `doubao`, `deepseek`): never creates
      fake config files; returns `status="manual_required"` with exact setup steps.
    """
    generated = generate_harness_config(
        harness_id=harness_id,
        project_root=project_root,
        data_dir=data_dir,
        http_url=http_url,
        auth_token=auth_token,
        transport=transport,
        scope=scope,
        platform_name=platform_name,
        home_dir=home_dir,
    )
    hid = generated["harness_id"]

    if not generated["supports_auto_install"] or not generated["config_path"]:
        return {
            "harness_id": hid,
            "name": generated["name"],
            "status": "manual_required",
            "installed": False,
            "dry_run": dry_run,
            "scope": generated["scope"],
            "transport": generated["transport"],
            "config_path": None,
            "backup_path": None,
            "skill_installed_path": None,
            "cli_commands": generated["cli_commands"],
            "steps": generated["steps"],
            "caveats": generated["caveats"],
            "config_text": generated["config_text"],
            "message": (
                f"{generated['name']} does not expose a local auto-installable config file. "
                "Follow the returned `steps` and `cli_commands` to connect OmniMail."
            ),
        }

    target = Path(generated["config_path"])
    existing_text = target.read_text(encoding="utf-8") if target.exists() else ""
    fmt = generated["config_format"]

    if fmt == "json":
        server_entry = generated["config"]["mcpServers"][MCP_SERVER_NAME]
        merged_text = merge_json_mcp_server(existing_text, server_entry)
    elif fmt == "toml":
        fields = generated["config"]["mcp_servers"][MCP_SERVER_NAME]
        merged_text = merge_toml_mcp_server(existing_text, MCP_SERVER_NAME, fields)
    elif fmt == "yaml":
        merged_text = merge_dsh_cordis_patch(existing_text, generated["config_text"])
    else:
        raise ValueError(f"Unsupported config format for auto-install: {fmt}")

    # Optional skill file installation
    skill_src = Path(project_root).expanduser().resolve() / "skills" / "omni-mail" / "SKILL.md"
    skill_dest = Path(generated["skill_path"]) if generated.get("skill_path") else None
    should_install_skill = bool(
        install_skill
        and skill_dest is not None
        and skill_src.exists()
        and skill_dest.resolve() != skill_src.resolve()
    )

    if dry_run:
        return {
            "harness_id": hid,
            "name": generated["name"],
            "status": "dry_run",
            "installed": False,
            "dry_run": True,
            "scope": generated["scope"],
            "transport": generated["transport"],
            "config_path": str(target),
            "would_create": not target.exists(),
            "would_backup": target.exists(),
            "backup_path": str(target.with_name(target.name + ".bak")) if target.exists() else None,
            "skill_installed_path": str(skill_dest) if should_install_skill else None,
            "preview": merged_text,
            "cli_commands": generated["cli_commands"],
            "steps": generated["steps"],
            "caveats": generated["caveats"],
        }

    backup_path = _atomic_write_with_backup(target, merged_text)
    skill_installed_path: Optional[str] = None
    if should_install_skill and skill_dest is not None:
        _atomic_write_with_backup(skill_dest, skill_src.read_text(encoding="utf-8"))
        skill_installed_path = str(skill_dest)

    return {
        "harness_id": hid,
        "name": generated["name"],
        "status": "installed",
        "installed": True,
        "dry_run": False,
        "scope": generated["scope"],
        "transport": generated["transport"],
        "config_path": str(target),
        "backup_path": str(backup_path) if backup_path is not None else None,
        "skill_installed_path": skill_installed_path,
        "cli_commands": generated["cli_commands"],
        "steps": generated["steps"],
        "caveats": generated["caveats"],
    }
