"""Zero-dependency Microsoft OAuth2 Device Code Flow helpers for Outlook / Microsoft 365."""

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, Optional

MICROSOFT_SCOPE_PRESETS: Dict[str, str] = {
    "imap": "offline_access https://outlook.office.com/IMAP.AccessAsUser.All https://outlook.office.com/SMTP.Send",
    "imap_readonly": "offline_access https://outlook.office.com/IMAP.AccessAsUser.All",
    "graph": "offline_access User.Read Mail.Read Mail.ReadWrite Mail.Send",
    "graph_readonly": "offline_access User.Read Mail.Read",
}


def microsoft_endpoints(tenant: str = "common") -> Dict[str, str]:
    clean_tenant = (tenant or "common").strip().strip("/")
    if not clean_tenant:
        clean_tenant = "common"
    base = f"https://login.microsoftonline.com/{urllib.parse.quote(clean_tenant, safe='')}/oauth2/v2.0"
    return {
        "tenant": clean_tenant,
        "device_code_url": f"{base}/devicecode",
        "token_url": f"{base}/token",
    }


def resolve_microsoft_scope(preset: str = "imap", custom_scope: str = "") -> str:
    if custom_scope and custom_scope.strip():
        return " ".join(custom_scope.strip().split())
    key = (preset or "imap").strip().lower()
    if key not in MICROSOFT_SCOPE_PRESETS:
        raise ValueError(
            f"Unknown OAuth2 scope preset '{preset}'. Available: {', '.join(sorted(MICROSOFT_SCOPE_PRESETS))}"
        )
    return MICROSOFT_SCOPE_PRESETS[key]


def _post_form(url: str, form: Dict[str, str], timeout: int = 20) -> Dict[str, Any]:
    body = urllib.parse.urlencode(form).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return {"ok": True, "status": resp.status, "payload": json.loads(resp.read().decode("utf-8"))}
    except urllib.error.HTTPError as exc:
        raw = ""
        try:
            raw = exc.read().decode("utf-8", errors="replace")
            payload = json.loads(raw)
        except Exception:
            payload = {"error": f"http_{exc.code}", "error_description": raw or str(exc)}
        return {"ok": False, "status": exc.code, "payload": payload}


def start_microsoft_device_flow(
    client_id: str,
    tenant: str = "common",
    preset: str = "imap",
    custom_scope: str = "",
) -> Dict[str, Any]:
    clean_client_id = client_id.strip()
    if not clean_client_id:
        raise ValueError("oauth2_client_id must not be empty.")
    endpoints = microsoft_endpoints(tenant)
    scope = resolve_microsoft_scope(preset=preset, custom_scope=custom_scope)
    res = _post_form(
        endpoints["device_code_url"],
        {"client_id": clean_client_id, "scope": scope},
    )
    payload = res["payload"]
    if not res["ok"]:
        err = payload.get("error", "device_code_error")
        desc = payload.get("error_description", "Failed to start Microsoft device code flow.")
        raise RuntimeError(f"Microsoft OAuth2 device code request failed ({err}): {desc}")

    now = int(time.time())
    expires_in = int(payload.get("expires_in", 900))
    interval = max(1, int(payload.get("interval", 5)))
    return {
        "client_id": clean_client_id,
        "tenant": endpoints["tenant"],
        "token_url": endpoints["token_url"],
        "scope": scope,
        "device_code": payload["device_code"],
        "user_code": payload["user_code"],
        "verification_uri": payload.get("verification_uri") or payload.get("verification_url") or "https://microsoft.com/devicelogin",
        "message": payload.get("message", ""),
        "interval": interval,
        "expires_in": expires_in,
        "started_at": now,
        "expires_at": now + expires_in,
    }


def poll_microsoft_device_token_once(
    client_id: str,
    device_code: str,
    token_url: str,
) -> Dict[str, Any]:
    res = _post_form(
        token_url,
        {
            "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
            "client_id": client_id,
            "device_code": device_code,
        },
    )
    payload = res["payload"]
    if res["ok"] and payload.get("access_token"):
        expires_in = int(payload.get("expires_in", 3600))
        return {
            "status": "authorized",
            "access_token": payload["access_token"],
            "refresh_token": payload.get("refresh_token", ""),
            "expires_in": expires_in,
            "expires_at": int(time.time()) + expires_in,
            "scope": payload.get("scope", ""),
            "token_type": payload.get("token_type", "Bearer"),
        }

    err = payload.get("error", "token_error")
    desc = payload.get("error_description", "Unknown Microsoft OAuth2 token error.")
    if err == "authorization_pending":
        return {"status": "pending", "error": err, "message": desc}
    if err == "slow_down":
        return {"status": "slow_down", "error": err, "message": desc}
    raise RuntimeError(f"Microsoft OAuth2 authorization failed ({err}): {desc}")


def complete_microsoft_device_flow(
    client_id: str,
    device_code: str,
    token_url: str,
    interval: int = 5,
    wait_seconds: int = 0,
) -> Dict[str, Any]:
    """Check or poll until Microsoft device code authorization completes or wait_seconds elapses."""
    deadline = time.time() + max(0, wait_seconds)
    poll_interval = max(1, int(interval))
    while True:
        res = poll_microsoft_device_token_once(
            client_id=client_id,
            device_code=device_code,
            token_url=token_url,
        )
        if res["status"] == "authorized":
            return res
        if res["status"] == "slow_down":
            poll_interval += 5
        remaining = deadline - time.time()
        if remaining <= 0:
            return res
        time.sleep(min(poll_interval, remaining))


def begin_device_login(
    store: Any,
    alias: str,
    email: str,
    client_id: str,
    tenant: str = "common",
    preset: str = "imap",
    custom_scope: str = "",
    provider: str = "outlook",
    display_name: str = "",
    username: Optional[str] = None,
    imap_host: Optional[str] = None,
    imap_port: Optional[int] = None,
    imap_security: Optional[str] = None,
    smtp_host: Optional[str] = None,
    smtp_port: Optional[int] = None,
    smtp_security: Optional[str] = None,
    readonly: bool = False,
    set_default: bool = False,
) -> Dict[str, Any]:
    clean_alias = alias.strip()
    clean_email = email.strip()
    if not clean_alias:
        raise ValueError("Account alias must not be empty.")
    if "@" not in clean_email:
        raise ValueError(f"Invalid email address: {clean_email}")

    effective_preset = preset
    if readonly and not custom_scope and preset == "imap":
        effective_preset = "imap_readonly"
    elif readonly and not custom_scope and preset == "graph":
        effective_preset = "graph_readonly"

    flow = start_microsoft_device_flow(
        client_id=client_id,
        tenant=tenant,
        preset=effective_preset,
        custom_scope=custom_scope,
    )
    pending_record = {
        "alias": clean_alias,
        "email": clean_email,
        "provider": provider or "outlook",
        "display_name": display_name,
        "username": username,
        "imap_host": imap_host,
        "imap_port": imap_port,
        "imap_security": imap_security,
        "smtp_host": smtp_host,
        "smtp_port": smtp_port,
        "smtp_security": smtp_security,
        "readonly": bool(readonly),
        "set_default": bool(set_default),
        "client_id": flow["client_id"],
        "tenant": flow["tenant"],
        "token_url": flow["token_url"],
        "scope": flow["scope"],
        "device_code": flow["device_code"],
        "interval": flow["interval"],
        "started_at": flow["started_at"],
        "expires_at": flow["expires_at"],
    }
    flow_id = store.save_pending_oauth(pending_record)
    return {
        "status": "authorization_required",
        "flow_id": flow_id,
        "alias": clean_alias,
        "email": clean_email,
        "tenant": flow["tenant"],
        "scope": flow["scope"],
        "verification_uri": flow["verification_uri"],
        "user_code": flow["user_code"],
        "expires_in": flow["expires_in"],
        "interval": flow["interval"],
        "message": flow["message"],
    }


def finish_device_login(
    store: Any,
    flow_id: str,
    wait_seconds: int = 0,
) -> Dict[str, Any]:
    pending = store.get_pending_oauth(flow_id)
    if not pending:
        raise RuntimeError(
            f"OAuth2 device flow '{flow_id}' not found or expired. Please start a new device login flow."
        )

    res = complete_microsoft_device_flow(
        client_id=pending["client_id"],
        device_code=pending["device_code"],
        token_url=pending["token_url"],
        interval=int(pending.get("interval", 5)),
        wait_seconds=wait_seconds,
    )
    if res["status"] != "authorized":
        return {
            "status": res["status"],
            "flow_id": flow_id,
            "alias": pending["alias"],
            "email": pending["email"],
            "message": res.get("message", "Authorization still pending in browser."),
        }

    redacted = store.add_account(
        alias=pending["alias"],
        email=pending["email"],
        provider=pending.get("provider") or "outlook",
        display_name=pending.get("display_name", ""),
        username=pending.get("username"),
        imap_host=pending.get("imap_host"),
        imap_port=pending.get("imap_port"),
        imap_security=pending.get("imap_security"),
        smtp_host=pending.get("smtp_host"),
        smtp_port=pending.get("smtp_port"),
        smtp_security=pending.get("smtp_security"),
        auth_type="xoauth2",
        readonly=bool(pending.get("readonly", False)),
        set_default=bool(pending.get("set_default", False)),
        oauth2_client_id=pending["client_id"],
        oauth2_refresh_token=res.get("refresh_token", ""),
        oauth2_access_token=res["access_token"],
        oauth2_access_token_expires_at=int(res.get("expires_at", 0)),
        oauth2_token_url=pending["token_url"],
        oauth2_scope=pending["scope"],
    )
    store.pop_pending_oauth(flow_id)
    return {
        "status": "authorized",
        "account": redacted,
        "granted_scope": res.get("scope", ""),
        "has_refresh_token": bool(res.get("refresh_token")),
    }
