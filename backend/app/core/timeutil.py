"""时间序列化工具

SQLite 的 CURRENT_TIMESTAMP / func.now() 恒为 UTC，但 DateTime(timezone=True)
在 SQLite 上读出的是 naive datetime（无 tzinfo）。若直接 isoformat() 输出，
前端 new Date() 会把 UTC 值误当本地时间解析，导致显示快 8 小时。
统一经过 iso_utc() 输出：naive 视为 UTC 补 +00:00，aware 原样保留。
"""

from datetime import datetime, timezone
from typing import Optional


def iso_utc(dt: Optional[datetime]) -> Optional[str]:
    """序列化 datetime 为带时区的 ISO 字符串；None 透传 None"""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()
