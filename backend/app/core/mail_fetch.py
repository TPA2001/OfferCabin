"""IMAP 邮件拉取（QQ / QQ企业邮 / 163 / 126）

- 标准 IMAP over SSL(993)，凭据为用户生成的授权码（非邮箱密码）
- 同步函数实现，由调用方用 asyncio.to_thread 包装，避免阻塞事件循环
- 增量拉取：按 IMAP SINCE 日期过滤 + Message-ID 去重（上层做）
"""
import email
import email.header
import imaplib
import logging
import re
from datetime import date, timedelta
from email.utils import parseaddr, parsedate_to_datetime

logger = logging.getLogger(__name__)

# ============ 服务商预设 ============

PROVIDERS = {
    "qq":   {"host": "imap.qq.com",   "label": "QQ邮箱"},
    "qqex": {"host": "imap.exmail.qq.com", "label": "腾讯企业邮箱"},
    "163":  {"host": "imap.163.com",  "label": "网易163邮箱"},
    "126":  {"host": "imap.126.com",  "label": "网易126邮箱"},
}

PORT = 993
FETCH_LIMIT_DEFAULT = 50
BODY_MAX_CHARS = 6000  # 单封正文截断上限


def resolve_host(provider: str) -> str:
    p = PROVIDERS.get((provider or "").lower())
    if not p:
        raise ValueError(f"暂不支持该邮箱类型: {provider}（当前支持 QQ/QQ企业邮/163/126）")
    return p["host"]


# ============ 编码解析 ============

def _decode_header_value(raw) -> str:
    """RFC2047 编码头解码（=?gbk?B?...?= 等），多段拼接"""
    if raw is None:
        return ""
    try:
        parts = email.header.decode_header(str(raw))
        out = []
        for data, charset in parts:
            if isinstance(data, bytes):
                out.append(data.decode(charset or "utf-8", errors="replace"))
            else:
                out.append(data)
        return "".join(out).strip()
    except Exception:
        return str(raw).strip()


_TAG_RE = re.compile(r"<[^>]+>")
_BLOCK_RE = re.compile(r"</(?:p|div|tr|br|h[1-6]|li)>", re.IGNORECASE)
_WS_RE = re.compile(r"[ \t\r\f\v]+")


def _html_to_text(html: str) -> str:
    """轻量 HTML→文本（邮件正文场景，无需完整解析器）"""
    text = re.sub(r"(?i)<br\s*/?>", "\n", html)
    text = _BLOCK_RE.sub("\n", text)
    text = _TAG_RE.sub("", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return _WS_RE.sub(" ", text).strip()


def _extract_body(msg) -> str:
    """优先 text/plain，回退 text/html；处理常见中文编码"""
    body_plain, body_html = "", ""

    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            disp = str(part.get("Content-Disposition") or "")
            if "attachment" in disp:
                continue
            payload = part.get_payload(decode=True)
            if payload is None:
                continue
            charset = part.get_content_charset() or "utf-8"
            try:
                text = payload.decode(charset, errors="replace")
            except (LookupError, UnicodeDecodeError):
                text = payload.decode("utf-8", errors="replace")
            if ctype == "text/plain" and not body_plain:
                body_plain = text
            elif ctype == "text/html" and not body_html:
                body_html = text
    else:
        payload = msg.get_payload(decode=True)
        if payload is not None:
            charset = msg.get_content_charset() or "utf-8"
            try:
                text = payload.decode(charset, errors="replace")
            except (LookupError, UnicodeDecodeError):
                text = payload.decode("utf-8", errors="replace")
            if msg.get_content_type() == "text/html":
                body_html = text
            else:
                body_plain = text

    body = body_plain or _html_to_text(body_html)
    # 压缩空白行，截断
    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    return body[:BODY_MAX_CHARS]


def _parse_mail_date(msg):
    raw = msg.get("Date")
    if not raw:
        return None
    try:
        return parsedate_to_datetime(raw)
    except (TypeError, ValueError):
        return None


# ============ 拉取主流程 ============

def fetch_recent(email_addr: str, auth_code: str, provider: str,
                 since_days: int = 7, limit: int = FETCH_LIMIT_DEFAULT) -> list:
    """拉取最近 N 天的邮件（按日期倒序，最多 limit 封）

    Raises:
        PermissionError: 登录失败（授权码错误/未开启 IMAP）
        ConnectionError: 连接失败
        ValueError: provider 不支持
    """
    host = resolve_host(provider)

    conn = imaplib.IMAP4_SSL(host, PORT, timeout=30)
    try:
        try:
            conn.login(email_addr, auth_code)
        except imaplib.IMAP4.error as e:
            logger.info("IMAP 登录失败 %s: %s", email_addr, e)
            raise PermissionError(
                "邮箱登录失败：请确认已在邮箱设置中开启 IMAP 服务，并使用「授权码」而非登录密码"
            ) from e

        conn.select("INBOX", readonly=True)

        since = (date.today() - timedelta(days=since_days)).strftime("%d-%b-%Y")
        status, data = conn.search(None, f'(SINCE "{since}")')
        if status != "OK":
            raise ConnectionError("邮件搜索失败")

        ids = (data[0] or b"").split()
        # 最近的在后，倒序取最新 limit 封
        ids = ids[-limit:] if len(ids) > limit else ids
        ids = list(reversed(ids))

        mails = []
        for mid in ids:
            status, msg_data = conn.fetch(mid, "(RFC822)")
            if status != "OK" or not msg_data or msg_data[0] is None:
                continue
            raw_bytes = msg_data[0][1]
            try:
                msg = email.message_from_bytes(raw_bytes)
            except Exception:
                continue

            from_name_raw, from_addr = parseaddr(_decode_header_value(msg.get("From")))
            subject = _decode_header_value(msg.get("Subject"))
            message_id = (msg.get("Message-ID") or "").strip() or f"gen-{mid.decode(errors='replace')}-{hash(raw_bytes)}"

            mails.append({
                "message_id": message_id[:500],
                "subject": subject[:1000],
                "from_name": (from_name_raw or from_addr)[:200],
                "from_addr": (from_addr or "")[:200],
                "date": _parse_mail_date(msg),
                "body": _extract_body(msg),
            })
        return mails
    finally:
        try:
            conn.logout()
        except Exception:
            pass


def test_connection(email_addr: str, auth_code: str, provider: str) -> bool:
    """绑定前验证连通性（只登录不拉信）"""
    host = resolve_host(provider)
    conn = imaplib.IMAP4_SSL(host, PORT, timeout=20)
    try:
        try:
            conn.login(email_addr, auth_code)
            return True
        except imaplib.IMAP4.error as e:
            raise PermissionError(
                "邮箱登录失败：请确认已开启 IMAP 服务并使用「授权码」（QQ邮箱：设置-账户-开启IMAP-生成授权码）"
            ) from e
    finally:
        try:
            conn.logout()
        except Exception:
            pass
