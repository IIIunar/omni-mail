"""Secure local storage for accounts, incremental monitor state, and 2-step confirmation tokens."""

import datetime
import hashlib
import json
import os
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .providers import PROVIDERS, detect_provider

DEFAULT_DATA_DIR = Path(os.environ.get("OMNI_MAIL_DATA_DIR", Path.home() / ".config" / "omni-mail"))
CONFIRM_TTL_SECONDS = 600


class DataStore:
    def __init__(self, data_dir: Optional[Path] = None) -> None:
        self.data_dir = Path(data_dir).expanduser().resolve() if data_dir else DEFAULT_DATA_DIR.expanduser().resolve()
        self.accounts_path = self.data_dir / "accounts.json"
        self.state_path = self.data_dir / "state.json"
        self.tokens_path = self.data_dir / "confirm_tokens.json"
        self.pending_oauth_path = self.data_dir / "oauth_pending.json"
        self.logs_dir = self.data_dir / "logs"

    def ensure_dir(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.data_dir, 0o700)
        except OSError:
            pass

    def _write_json_secure(self, path: Path, data: Any, mode: int = 0o600) -> None:
        self.ensure_dir()
        tmp = path.with_suffix(path.suffix + ".tmp")
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(data, fh, ensure_ascii=False, indent=2)
                fh.write("\n")
        except Exception:
            try:
                tmp.unlink()
            except OSError:
                pass
            raise
        try:
            os.chmod(tmp, mode)
        except OSError:
            pass
        tmp.replace(path)

    def _read_json(self, path: Path, default: Any) -> Any:
        if not path.exists():
            return default
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return default

    # ------------------------------------------------------------------
    # Accounts
    # ------------------------------------------------------------------

    def load_accounts_raw(self) -> Dict[str, Any]:
        data = self._read_json(self.accounts_path, {"default": None, "accounts": {}})
        if not isinstance(data, dict):
            return {"default": None, "accounts": {}}
        data.setdefault("default", None)
        data.setdefault("accounts", {})
        return data

    def save_accounts_raw(self, data: Dict[str, Any]) -> None:
        self._write_json_secure(self.accounts_path, data, mode=0o600)

    def list_accounts_public(self) -> List[Dict[str, Any]]:
        raw = self.load_accounts_raw()
        default_alias = raw.get("default")
        result: List[Dict[str, Any]] = []
        for alias, cfg in raw.get("accounts", {}).items():
            result.append(self.redact_account(alias, cfg, is_default=(alias == default_alias)))
        return result

    @staticmethod
    def redact_account(alias: str, cfg: Dict[str, Any], is_default: bool = False) -> Dict[str, Any]:
        return {
            "alias": alias,
            "is_default": is_default,
            "email": cfg.get("email", ""),
            "display_name": cfg.get("display_name", ""),
            "provider": cfg.get("provider", "custom"),
            "imap_host": cfg.get("imap_host", ""),
            "imap_port": cfg.get("imap_port", 993),
            "imap_security": cfg.get("imap_security", "ssl"),
            "smtp_host": cfg.get("smtp_host", ""),
            "smtp_port": cfg.get("smtp_port", 465),
            "smtp_security": cfg.get("smtp_security", "ssl"),
            "auth_type": cfg.get("auth_type", "password"),
            "oauth2_scope": cfg.get("oauth2_scope", ""),
            "has_secret": bool(cfg.get("password") or cfg.get("access_token") or cfg.get("oauth2_refresh_token") or cfg.get("refresh_token")),
            "has_refresh_token": bool(cfg.get("oauth2_refresh_token") or cfg.get("refresh_token")),
            "send_imap_id": bool(cfg.get("send_imap_id", False)),
            "readonly": bool(cfg.get("readonly", False)),
            "allow_insecure_loopback": bool(cfg.get("allow_insecure_loopback", False)),
        }

    def add_account(
        self,
        alias: str,
        email: str,
        password: str = "",
        provider: Optional[str] = None,
        display_name: str = "",
        username: Optional[str] = None,
        imap_host: Optional[str] = None,
        imap_port: Optional[int] = None,
        imap_security: Optional[str] = None,
        smtp_host: Optional[str] = None,
        smtp_port: Optional[int] = None,
        smtp_security: Optional[str] = None,
        auth_type: Optional[str] = None,
        send_imap_id: Optional[bool] = None,
        readonly: bool = False,
        set_default: bool = False,
        oauth2_client_id: str = "",
        oauth2_client_secret: str = "",
        oauth2_refresh_token: str = "",
        oauth2_access_token: str = "",
        oauth2_access_token_expires_at: int = 0,
        oauth2_token_url: str = "",
        oauth2_scope: str = "",
        allow_insecure_loopback: Optional[bool] = None,
    ) -> Dict[str, Any]:
        clean_alias = alias.strip()
        clean_email = email.strip()
        if not clean_alias:
            raise ValueError("Account alias must not be empty.")
        if "@" not in clean_email:
            raise ValueError(f"Invalid email address: {clean_email}")

        preset = detect_provider(clean_email, explicit_provider=provider)

        resolved_imap_host = (imap_host or preset.imap_host).strip()
        resolved_smtp_host = (smtp_host or preset.smtp_host).strip()
        if not resolved_imap_host:
            raise ValueError(
                f"Could not auto-detect IMAP host for '{clean_email}'. Please specify imap_host and smtp_host (or a provider id)."
            )

        resolved_auth_type = (auth_type or ("xoauth2" if preset.auth_mode == "xoauth2" else "password")).strip().lower()
        if resolved_auth_type not in ("password", "xoauth2"):
            raise ValueError("auth_type must be 'password' or 'xoauth2'")

        if resolved_auth_type == "password" and not password:
            raise ValueError(
                f"Missing password / authorization code for '{clean_email}'. Hint: {preset.setup_hint}"
            )
        if resolved_auth_type == "xoauth2" and not (oauth2_access_token or (oauth2_refresh_token and oauth2_client_id)):
            raise ValueError(
                "XOAUTH2 requires either oauth2_access_token or (oauth2_client_id + oauth2_refresh_token)."
            )

        entry: Dict[str, Any] = {
            "email": clean_email,
            "username": (username or clean_email).strip(),
            "display_name": display_name.strip(),
            "provider": preset.id,
            "imap_host": resolved_imap_host,
            "imap_port": int(imap_port if imap_port is not None else preset.imap_port),
            "imap_security": (imap_security or preset.imap_security).lower(),
            "smtp_host": resolved_smtp_host,
            "smtp_port": int(smtp_port if smtp_port is not None else preset.smtp_port),
            "smtp_security": (smtp_security or preset.smtp_security).lower(),
            "auth_type": resolved_auth_type,
            "password": password,
            "oauth2_client_id": oauth2_client_id,
            "oauth2_client_secret": oauth2_client_secret,
            "oauth2_refresh_token": oauth2_refresh_token,
            "access_token": oauth2_access_token,
            "access_token_expires_at": int(oauth2_access_token_expires_at or 0),
            "oauth2_token_url": oauth2_token_url or preset.oauth2_token_url,
            "oauth2_scope": oauth2_scope.strip(),
            "send_imap_id": preset.send_imap_id if send_imap_id is None else bool(send_imap_id),
            "allow_insecure_loopback": (
                preset.allow_insecure_loopback
                if allow_insecure_loopback is None
                else bool(allow_insecure_loopback)
            ),
            "readonly": bool(readonly),
            "updated_at": datetime.datetime.now().astimezone().isoformat(),
        }

        raw = self.load_accounts_raw()
        raw["accounts"][clean_alias] = entry
        if set_default or not raw.get("default") or len(raw["accounts"]) == 1:
            raw["default"] = clean_alias
        self.save_accounts_raw(raw)
        return self.redact_account(clean_alias, entry, is_default=(raw["default"] == clean_alias))

    def remove_account(self, alias: str) -> bool:
        raw = self.load_accounts_raw()
        if alias not in raw["accounts"]:
            return False
        del raw["accounts"][alias]
        if raw.get("default") == alias:
            remaining = list(raw["accounts"].keys())
            raw["default"] = remaining[0] if remaining else None
        self.save_accounts_raw(raw)
        return True

    def get_account(self, alias: Optional[str] = None) -> Tuple[str, Dict[str, Any]]:
        raw = self.load_accounts_raw()
        accounts = raw.get("accounts", {})
        if not accounts:
            raise RuntimeError(
                f"No email accounts configured yet in {self.accounts_path}. Call add_account first."
            )
        target = alias.strip() if alias else raw.get("default")
        if not target or target not in accounts:
            # Allow lookup by email address as fallback
            if alias:
                for k, v in accounts.items():
                    if v.get("email", "").lower() == alias.strip().lower():
                        return k, v
            raise KeyError(
                f"Account '{alias}' not found. Configured accounts: {', '.join(sorted(accounts))}"
            )
        return target, accounts[target]

    def resolve_access_token(self, alias: str, account: Dict[str, Any]) -> str:
        """Return a valid XOAUTH2 access token, refreshing via refresh_token if needed."""
        now = time.time()
        token = account.get("access_token", "")
        expires_at = float(account.get("access_token_expires_at", 0) or 0)
        if token and (expires_at == 0 or now < expires_at - 60):
            return token

        refresh_token = account.get("oauth2_refresh_token", "")
        client_id = account.get("oauth2_client_id", "")
        token_url = account.get("oauth2_token_url", "")
        if not token_url:
            preset = PROVIDERS.get(account.get("provider", "custom"))
            token_url = preset.oauth2_token_url if preset else ""

        if not (refresh_token and client_id and token_url):
            if token:
                return token
            raise RuntimeError(
                f"XOAUTH2 token expired or missing for '{alias}', and refresh credentials are incomplete."
            )

        form: Dict[str, str] = {
            "client_id": client_id,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        }
        if account.get("oauth2_client_secret"):
            form["client_secret"] = account["oauth2_client_secret"]
        if account.get("oauth2_scope"):
            form["scope"] = account["oauth2_scope"]

        body = urllib.parse.urlencode(form).encode("utf-8")
        req = urllib.request.Request(
            token_url,
            data=body,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            err_detail = str(exc)
            try:
                err_payload = json.loads(exc.read().decode("utf-8", errors="replace"))
                err_code = err_payload.get("error", f"http_{exc.code}")
                err_desc = err_payload.get("error_description", err_detail)
                err_detail = f"{err_code}: {err_desc}"
            except Exception:
                pass
            raise RuntimeError(f"OAuth2 token refresh failed for '{alias}': {err_detail}") from exc

        new_token = payload.get("access_token")
        if not new_token:
            raise RuntimeError(f"OAuth2 token refresh failed for '{alias}': no access_token in response.")

        expires_in = int(payload.get("expires_in", 3600))
        raw = self.load_accounts_raw()
        if alias in raw["accounts"]:
            raw["accounts"][alias]["access_token"] = new_token
            raw["accounts"][alias]["access_token_expires_at"] = int(now + expires_in)
            if payload.get("refresh_token"):
                raw["accounts"][alias]["oauth2_refresh_token"] = payload["refresh_token"]
            self.save_accounts_raw(raw)
        account["access_token"] = new_token
        account["access_token_expires_at"] = int(now + expires_in)
        return new_token

    # ------------------------------------------------------------------
    # Incremental monitor state & daily logs
    # ------------------------------------------------------------------

    def get_monitor_cursor(self, alias: str, folder: str) -> Dict[str, Any]:
        state = self._read_json(self.state_path, {})
        return state.get(f"{alias}::{folder}", {})

    def set_monitor_cursor(self, alias: str, folder: str, cursor: Dict[str, Any]) -> None:
        state = self._read_json(self.state_path, {})
        state[f"{alias}::{folder}"] = cursor
        self._write_json_secure(self.state_path, state, mode=0o600)

    def append_check_log(self, payload: Dict[str, Any]) -> Path:
        self.ensure_dir()
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        day_file = self.logs_dir / f"{datetime.date.today().isoformat()}.jsonl"
        with day_file.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, ensure_ascii=False) + "\n")
        return day_file

    # ------------------------------------------------------------------
    # Two-phase confirmation tokens for send / destructive actions
    # ------------------------------------------------------------------

    @staticmethod
    def _action_fingerprint(action: str, payload: Dict[str, Any]) -> str:
        serialized = json.dumps({"action": action, "payload": payload}, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    def issue_confirm_token(self, action: str, payload: Dict[str, Any]) -> str:
        now = time.time()
        tokens = self._read_json(self.tokens_path, {})
        tokens = {k: v for k, v in tokens.items() if float(v.get("expires_at", 0)) > now}
        token = secrets.token_urlsafe(12)
        tokens[token] = {
            "action": action,
            "fingerprint": self._action_fingerprint(action, payload),
            "expires_at": now + CONFIRM_TTL_SECONDS,
        }
        self._write_json_secure(self.tokens_path, tokens, mode=0o600)
        return token

    def consume_confirm_token(self, token: str, action: str, payload: Dict[str, Any]) -> bool:
        if not token:
            return False
        now = time.time()
        tokens = self._read_json(self.tokens_path, {})
        entry = tokens.get(token)
        if not entry:
            return False
        if float(entry.get("expires_at", 0)) <= now:
            tokens.pop(token, None)
            self._write_json_secure(self.tokens_path, tokens, mode=0o600)
            return False
        expected = self._action_fingerprint(action, payload)
        if entry.get("action") != action or entry.get("fingerprint") != expected:
            return False
        tokens.pop(token, None)
        self._write_json_secure(self.tokens_path, tokens, mode=0o600)
        return True

    # ------------------------------------------------------------------
    # Pending OAuth2 Device Code flows (mode 0600, never exposed in logs)
    # ------------------------------------------------------------------

    def save_pending_oauth(self, data: Dict[str, Any]) -> str:
        now = time.time()
        flows = self._read_json(self.pending_oauth_path, {})
        flows = {k: v for k, v in flows.items() if float(v.get("expires_at", 0)) > now}
        flow_id = secrets.token_urlsafe(12)
        flows[flow_id] = data
        self._write_json_secure(self.pending_oauth_path, flows, mode=0o600)
        return flow_id

    def get_pending_oauth(self, flow_id: str) -> Optional[Dict[str, Any]]:
        now = time.time()
        flows = self._read_json(self.pending_oauth_path, {})
        entry = flows.get(flow_id)
        if not entry:
            return None
        if float(entry.get("expires_at", 0)) <= now:
            flows.pop(flow_id, None)
            self._write_json_secure(self.pending_oauth_path, flows, mode=0o600)
            return None
        return entry

    def pop_pending_oauth(self, flow_id: str) -> Optional[Dict[str, Any]]:
        flows = self._read_json(self.pending_oauth_path, {})
        entry = flows.pop(flow_id, None)
        self._write_json_secure(self.pending_oauth_path, flows, mode=0o600)
        return entry
