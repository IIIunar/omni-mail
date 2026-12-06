"""Email provider presets, auto-detection, and IMAP Modified UTF-7 utilities."""

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple


@dataclass(frozen=True)
class ProviderPreset:
    id: str
    name: str
    domains: Tuple[str, ...]
    imap_host: str
    imap_port: int
    imap_security: str  # "ssl" | "starttls" | "plain"
    smtp_host: str
    smtp_port: int
    smtp_security: str  # "ssl" | "starttls" | "plain"
    auth_mode: str  # "password" | "app_password" | "auth_code" | "xoauth2"
    send_imap_id: bool = False
    allow_insecure_loopback: bool = False
    drafts_candidates: Tuple[str, ...] = ("Drafts", "草稿箱", "[Gmail]/Drafts")
    sent_candidates: Tuple[str, ...] = ("Sent", "Sent Messages", "已发送", "[Gmail]/Sent Mail")
    trash_candidates: Tuple[str, ...] = ("Trash", "Deleted Messages", "已删除", "[Gmail]/Trash")
    junk_candidates: Tuple[str, ...] = ("Junk", "Spam", "垃圾邮件", "[Gmail]/Spam")
    setup_hint: str = ""
    oauth2_token_url: str = ""

    def to_dict(self) -> Dict[str, object]:
        return {
            "id": self.id,
            "name": self.name,
            "domains": list(self.domains),
            "imap_host": self.imap_host,
            "imap_port": self.imap_port,
            "imap_security": self.imap_security,
            "smtp_host": self.smtp_host,
            "smtp_port": self.smtp_port,
            "smtp_security": self.smtp_security,
            "auth_mode": self.auth_mode,
            "send_imap_id": self.send_imap_id,
            "setup_hint": self.setup_hint,
        }


PROVIDERS: Dict[str, ProviderPreset] = {
    p.id: p
    for p in [
        ProviderPreset(
            id="netease_163",
            name="网易 163 邮箱 (163.com)",
            domains=("163.com",),
            imap_host="imap.163.com",
            imap_port=993,
            imap_security="ssl",
            smtp_host="smtp.163.com",
            smtp_port=465,
            smtp_security="ssl",
            auth_mode="auth_code",
            send_imap_id=True,
            drafts_candidates=("草稿箱", "Drafts"),
            sent_candidates=("已发送", "Sent Messages", "Sent"),
            trash_candidates=("已删除", "Deleted Messages", "Trash"),
            junk_candidates=("垃圾邮件", "Junk"),
            setup_hint="网页版 设置 -> POP3/SMTP/IMAP -> 开启 IMAP/SMTP 服务并获取客户端授权码（自动发送 IMAP ID）。",
        ),
        ProviderPreset(
            id="netease_126",
            name="网易 126 邮箱 (126.com)",
            domains=("126.com",),
            imap_host="imap.126.com",
            imap_port=993,
            imap_security="ssl",
            smtp_host="smtp.126.com",
            smtp_port=465,
            smtp_security="ssl",
            auth_mode="auth_code",
            send_imap_id=True,
            drafts_candidates=("草稿箱", "Drafts"),
            sent_candidates=("已发送", "Sent Messages", "Sent"),
            trash_candidates=("已删除", "Deleted Messages", "Trash"),
            junk_candidates=("垃圾邮件", "Junk"),
            setup_hint="网页版 设置 -> POP3/SMTP/IMAP -> 开启 IMAP/SMTP 服务并获取客户端授权码（自动发送 IMAP ID）。",
        ),
        ProviderPreset(
            id="netease_yeah",
            name="网易 Yeah 邮箱 (yeah.net)",
            domains=("yeah.net",),
            imap_host="imap.yeah.net",
            imap_port=993,
            imap_security="ssl",
            smtp_host="smtp.yeah.net",
            smtp_port=465,
            smtp_security="ssl",
            auth_mode="auth_code",
            send_imap_id=True,
            drafts_candidates=("草稿箱", "Drafts"),
            sent_candidates=("已发送", "Sent Messages", "Sent"),
            trash_candidates=("已删除", "Deleted Messages", "Trash"),
            junk_candidates=("垃圾邮件", "Junk"),
            setup_hint="网页版 设置 -> POP3/SMTP/IMAP -> 开启 IMAP/SMTP 服务并获取客户端授权码。",
        ),
        ProviderPreset(
            id="netease_qiye",
            name="网易企业邮箱 (qiye.163.com)",
            domains=("qiye.163.com",),
            imap_host="imaphz.qiye.163.com",
            imap_port=993,
            imap_security="ssl",
            smtp_host="smtphz.qiye.163.com",
            smtp_port=465,
            smtp_security="ssl",
            auth_mode="auth_code",
            send_imap_id=True,
            drafts_candidates=("草稿箱", "Drafts"),
            sent_candidates=("已发送", "Sent"),
            trash_candidates=("已删除", "Trash"),
            junk_candidates=("垃圾邮件", "Junk"),
            setup_hint="使用企业邮箱客户端授权密码；若非华东节点可自定义覆盖 imap.qiye.163.com / smtp.qiye.163.com。",
        ),
        ProviderPreset(
            id="qq",
            name="QQ 邮箱 / Foxmail",
            domains=("qq.com", "foxmail.com", "vip.qq.com"),
            imap_host="imap.qq.com",
            imap_port=993,
            imap_security="ssl",
            smtp_host="smtp.qq.com",
            smtp_port=465,
            smtp_security="ssl",
            auth_mode="auth_code",
            drafts_candidates=("Drafts", "草稿箱"),
            sent_candidates=("Sent Messages", "Sent", "已发送"),
            trash_candidates=("Deleted Messages", "Trash", "已删除"),
            junk_candidates=("Junk", "垃圾邮件"),
            setup_hint="网页版 设置 -> 账号 -> POP3/IMAP/SMTP服务 -> 开启 IMAP/SMTP 并生成 16 位授权码。",
        ),
        ProviderPreset(
            id="tencent_exmail",
            name="腾讯企业邮箱 / 企业微信邮箱",
            domains=("exmail.qq.com",),
            imap_host="imap.exmail.qq.com",
            imap_port=993,
            imap_security="ssl",
            smtp_host="smtp.exmail.qq.com",
            smtp_port=465,
            smtp_security="ssl",
            auth_mode="auth_code",
            drafts_candidates=("Drafts", "草稿箱"),
            sent_candidates=("Sent Messages", "Sent", "已发送"),
            trash_candidates=("Deleted Messages", "Trash", "已删除"),
            setup_hint="在企业微信邮箱 设置 -> 邮箱绑定/客户端专用密码 中生成专用密码。",
        ),
        ProviderPreset(
            id="aliyun",
            name="阿里云个人邮箱 (aliyun.com)",
            domains=("aliyun.com",),
            imap_host="imap.aliyun.com",
            imap_port=993,
            imap_security="ssl",
            smtp_host="smtp.aliyun.com",
            smtp_port=465,
            smtp_security="ssl",
            auth_mode="password",
            drafts_candidates=("Drafts", "草稿箱"),
            sent_candidates=("Sent", "已发送"),
            trash_candidates=("Trash", "已删除"),
            setup_hint="使用邮箱密码或客户端安全密码登录。",
        ),
        ProviderPreset(
            id="aliyun_qiye",
            name="阿里企业邮箱 / 钉钉邮箱",
            domains=("mxhichina.com",),
            imap_host="imap.qiye.aliyun.com",
            imap_port=993,
            imap_security="ssl",
            smtp_host="smtp.qiye.aliyun.com",
            smtp_port=465,
            smtp_security="ssl",
            auth_mode="auth_code",
            drafts_candidates=("Drafts", "草稿箱"),
            sent_candidates=("Sent", "已发送"),
            trash_candidates=("Trash", "已删除"),
            setup_hint="在阿里企业邮/钉钉邮箱 账号与安全 -> 三方客户端安全密码 中开启并生成密码。",
        ),
        ProviderPreset(
            id="feishu",
            name="飞书邮箱 (Feishu / Lark Mail)",
            domains=("feishu.cn", "larksuite.com"),
            imap_host="imap.feishu.cn",
            imap_port=993,
            imap_security="ssl",
            smtp_host="smtp.feishu.cn",
            smtp_port=465,
            smtp_security="ssl",
            auth_mode="auth_code",
            setup_hint="在飞书邮箱设置 -> 三方邮箱客户端登录 中开启 IMAP/SMTP 并生成专用密码（海外版 Lark 可覆盖 imap.larksuite.com）。",
        ),
        ProviderPreset(
            id="sina",
            name="新浪邮箱 (sina.com / sina.cn)",
            domains=("sina.com", "sina.cn", "vip.sina.com"),
            imap_host="imap.sina.com",
            imap_port=993,
            imap_security="ssl",
            smtp_host="smtp.sina.com",
            smtp_port=465,
            smtp_security="ssl",
            auth_mode="auth_code",
            setup_hint="在网页版 设置 -> 客户端 POP/IMAP/SMTP 中开启服务并获取授权码。",
        ),
        ProviderPreset(
            id="sohu",
            name="搜狐邮箱 (sohu.com)",
            domains=("sohu.com",),
            imap_host="imap.sohu.com",
            imap_port=993,
            imap_security="ssl",
            smtp_host="smtp.sohu.com",
            smtp_port=465,
            smtp_security="ssl",
            auth_mode="auth_code",
            setup_hint="在网页版 设置 -> 常规设置 -> POP3/SMTP/IMAP 中开启服务并生成独立密码。",
        ),
        ProviderPreset(
            id="china_139",
            name="中国移动 139 邮箱",
            domains=("139.com",),
            imap_host="imap.139.com",
            imap_port=993,
            imap_security="ssl",
            smtp_host="smtp.139.com",
            smtp_port=465,
            smtp_security="ssl",
            auth_mode="auth_code",
            setup_hint="在 139 邮箱设置 -> 客户端设置中开启 IMAP/SMTP 并生成授权码。",
        ),
        ProviderPreset(
            id="china_189",
            name="中国电信 189 邮箱",
            domains=("189.cn",),
            imap_host="imap.189.cn",
            imap_port=993,
            imap_security="ssl",
            smtp_host="smtp.189.cn",
            smtp_port=465,
            smtp_security="ssl",
            auth_mode="auth_code",
            setup_hint="在 189 邮箱设置 -> 客户端授权码中开启 IMAP/SMTP 并生成授权码。",
        ),
        ProviderPreset(
            id="gmail",
            name="Gmail / Google Workspace",
            domains=("gmail.com", "googlemail.com"),
            imap_host="imap.gmail.com",
            imap_port=993,
            imap_security="ssl",
            smtp_host="smtp.gmail.com",
            smtp_port=465,
            smtp_security="ssl",
            auth_mode="app_password",
            drafts_candidates=("[Gmail]/Drafts", "Drafts"),
            sent_candidates=("[Gmail]/Sent Mail", "Sent"),
            trash_candidates=("[Gmail]/Trash", "Trash"),
            junk_candidates=("[Gmail]/Spam", "Spam"),
            setup_hint="在 Google 账号开启两步验证后生成 16 位应用专用密码（App Password），或使用 auth_type=xoauth2。",
            oauth2_token_url="https://oauth2.googleapis.com/token",
        ),
        ProviderPreset(
            id="outlook",
            name="Outlook / Hotmail / Microsoft 365",
            domains=("outlook.com", "hotmail.com", "live.com", "msn.com", "outlook.cn"),
            imap_host="outlook.office365.com",
            imap_port=993,
            imap_security="ssl",
            smtp_host="smtp.office365.com",
            smtp_port=587,
            smtp_security="starttls",
            auth_mode="xoauth2",
            drafts_candidates=("Drafts",),
            sent_candidates=("Sent", "Sent Items"),
            trash_candidates=("Deleted", "Deleted Items", "Trash"),
            junk_candidates=("Junk", "Junk Email"),
            setup_hint="微软已停用基础密码登录 IMAP，请配置 auth_type=xoauth2（提供 client_id、refresh_token 或 access_token）。",
            oauth2_token_url="https://login.microsoftonline.com/common/oauth2/v2.0/token",
        ),
        ProviderPreset(
            id="icloud",
            name="Apple iCloud Mail",
            domains=("icloud.com", "me.com", "mac.com"),
            imap_host="imap.mail.me.com",
            imap_port=993,
            imap_security="ssl",
            smtp_host="smtp.mail.me.com",
            smtp_port=587,
            smtp_security="starttls",
            auth_mode="app_password",
            drafts_candidates=("Drafts",),
            sent_candidates=("Sent Messages", "Sent"),
            trash_candidates=("Deleted Messages", "Trash"),
            junk_candidates=("Junk",),
            setup_hint="前往 account.apple.com -> 登录与安全 -> App 专用密码，生成一个专用密码。",
        ),
        ProviderPreset(
            id="yahoo",
            name="Yahoo Mail",
            domains=("yahoo.com", "ymail.com", "rocketmail.com", "yahoo.co.jp"),
            imap_host="imap.mail.yahoo.com",
            imap_port=993,
            imap_security="ssl",
            smtp_host="smtp.mail.yahoo.com",
            smtp_port=465,
            smtp_security="ssl",
            auth_mode="app_password",
            drafts_candidates=("Draft", "Drafts"),
            sent_candidates=("Sent",),
            trash_candidates=("Trash",),
            junk_candidates=("Bulk Mail", "Spam", "Junk"),
            setup_hint="在 Yahoo 账号安全设置中开启两步验证并生成 App Password。",
        ),
        ProviderPreset(
            id="fastmail",
            name="Fastmail",
            domains=("fastmail.com", "fastmail.fm", "fastmail.org"),
            imap_host="imap.fastmail.com",
            imap_port=993,
            imap_security="ssl",
            smtp_host="smtp.fastmail.com",
            smtp_port=465,
            smtp_security="ssl",
            auth_mode="app_password",
            setup_hint="Settings -> Privacy & Security -> Integrations -> New App Password (勾选 IMAP + SMTP)。",
        ),
        ProviderPreset(
            id="zoho",
            name="Zoho Mail (Global)",
            domains=("zoho.com", "zohomail.com"),
            imap_host="imap.zoho.com",
            imap_port=993,
            imap_security="ssl",
            smtp_host="smtp.zoho.com",
            smtp_port=465,
            smtp_security="ssl",
            auth_mode="app_password",
            setup_hint="Zoho Mail Settings -> Mail Accounts -> 开启 IMAP 访问，若启用 MFA 请使用 App Password。",
        ),
        ProviderPreset(
            id="zoho_cn",
            name="Zoho Mail 中国区 (zoho.com.cn)",
            domains=("zoho.com.cn", "zohomail.cn"),
            imap_host="imap.zoho.com.cn",
            imap_port=993,
            imap_security="ssl",
            smtp_host="smtp.zoho.com.cn",
            smtp_port=465,
            smtp_security="ssl",
            auth_mode="app_password",
            setup_hint="Zoho 中国区账户设置中开启 IMAP 访问并使用应用专用密码。",
        ),
        ProviderPreset(
            id="yandex",
            name="Yandex Mail",
            domains=("yandex.com", "yandex.ru", "ya.ru"),
            imap_host="imap.yandex.com",
            imap_port=993,
            imap_security="ssl",
            smtp_host="smtp.yandex.com",
            smtp_port=465,
            smtp_security="ssl",
            auth_mode="app_password",
            setup_hint="Yandex Mail 设置 -> 邮件客户端中启用 IMAP，并在账号安全中心生成 App Password。",
        ),
        ProviderPreset(
            id="gmx",
            name="GMX Mail",
            domains=("gmx.com", "gmx.de", "gmx.net"),
            imap_host="imap.gmx.com",
            imap_port=993,
            imap_security="ssl",
            smtp_host="mail.gmx.com",
            smtp_port=587,
            smtp_security="starttls",
            auth_mode="password",
            setup_hint="GMX Settings -> POP3 & IMAP -> 勾选启用第三方客户端访问。",
        ),
        ProviderPreset(
            id="proton_bridge",
            name="Proton Mail (via Proton Mail Bridge)",
            domains=("proton.me", "protonmail.com", "pm.me", "protonmail.ch"),
            imap_host="127.0.0.1",
            imap_port=1143,
            imap_security="starttls",
            smtp_host="127.0.0.1",
            smtp_port=1025,
            smtp_security="starttls",
            auth_mode="password",
            allow_insecure_loopback=True,
            setup_hint="需在本地运行 Proton Mail Bridge，并使用 Bridge 提供的本地邮箱密码与端口（默认 IMAP 1143 / SMTP 1025）。",
        ),
        ProviderPreset(
            id="custom",
            name="自定义 IMAP/SMTP 邮箱（自建邮局 / 任意企业域名）",
            domains=(),
            imap_host="",
            imap_port=993,
            imap_security="ssl",
            smtp_host="",
            smtp_port=465,
            smtp_security="ssl",
            auth_mode="password",
            setup_hint="手动指定 imap_host、imap_port、smtp_host、smtp_port 及安全协议（ssl/starttls/plain）。",
        ),
    ]
}

DOMAIN_INDEX: Dict[str, str] = {}
for _pid, _preset in PROVIDERS.items():
    for _domain in _preset.domains:
        DOMAIN_INDEX[_domain.lower()] = _pid


def detect_provider(email_address: str, explicit_provider: Optional[str] = None) -> ProviderPreset:
    if explicit_provider:
        key = explicit_provider.strip().lower()
        if key in PROVIDERS:
            return PROVIDERS[key]
        raise ValueError(
            f"Unknown provider '{explicit_provider}'. Available: {', '.join(sorted(PROVIDERS))}"
        )
    if "@" in email_address:
        domain = email_address.rsplit("@", 1)[1].strip().lower()
        if domain in DOMAIN_INDEX:
            return PROVIDERS[DOMAIN_INDEX[domain]]
    return PROVIDERS["custom"]


def list_all_providers() -> List[Dict[str, object]]:
    return [p.to_dict() for p in PROVIDERS.values()]


# ---------------------------------------------------------------------------
# IMAP Modified UTF-7 (RFC 3501 Section 5.1.3) for international folder names
# ---------------------------------------------------------------------------

def _encode_mutf7_chunk(text: str) -> str:
    import base64

    b64 = base64.b64encode(text.encode("utf-16-be")).decode("ascii")
    b64 = b64.rstrip("=").replace("/", ",")
    return f"&{b64}-"


def encode_imap_utf7(text: str) -> str:
    """Encode a Unicode IMAP mailbox name to RFC 3501 Modified UTF-7."""
    result: List[str] = []
    non_ascii_buf: List[str] = []

    def flush() -> None:
        if non_ascii_buf:
            result.append(_encode_mutf7_chunk("".join(non_ascii_buf)))
            non_ascii_buf.clear()

    for ch in text:
        code = ord(ch)
        if 0x20 <= code <= 0x7E:
            flush()
            if ch == "&":
                result.append("&-")
            else:
                result.append(ch)
        else:
            non_ascii_buf.append(ch)
    flush()
    return "".join(result)


def decode_imap_utf7(raw: str) -> str:
    """Decode an RFC 3501 Modified UTF-7 IMAP mailbox name to Unicode."""
    import base64

    result: List[str] = []
    i = 0
    n = len(raw)
    while i < n:
        ch = raw[i]
        if ch != "&":
            result.append(ch)
            i += 1
            continue
        end = raw.find("-", i + 1)
        if end == -1:
            result.append(raw[i:])
            break
        if end == i + 1:
            result.append("&")
        else:
            b64 = raw[i + 1 : end].replace(",", "/")
            pad = (-len(b64)) % 4
            b64_padded = b64 + ("=" * pad)
            try:
                decoded = base64.b64decode(b64_padded).decode("utf-16-be")
                result.append(decoded)
            except Exception:
                result.append(raw[i : end + 1])
        i = end + 1
    return "".join(result)
