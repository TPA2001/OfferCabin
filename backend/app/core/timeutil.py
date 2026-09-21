"""时间序列化与解析工具

时区约定（全项目统一）：
- 数据库始终以 UTC 存储（SQLite 的 CURRENT_TIMESTAMP / func.now() 恒为 UTC，
  存储为 naive datetime，即"无 tzinfo"）。
- 所有面向用户的输入（前端 datetime-local、API 传入、Agent 工具传入）默认
  视为【北京时间 UTC+8】。无时区偏移的字符串按北京时间解析，再换算为 UTC。
- 所有输出统一为带时区的 ISO 字符串，保证前端 new Date() 能正确按本地时区
  还原时刻，不出现偏移。

说明：北京时间 = UTC + 8 小时。
"""

from datetime import datetime, timedelta, timezone
from typing import Optional

# 北京时间时区对象（UTC+8，无 DST）
BEIJING_TZ = timezone(timedelta(hours=8), name="Asia/Shanghai")


def iso_utc(dt: Optional[datetime]) -> Optional[str]:
    """序列化 datetime 为带时区的 ISO 字符串；None 透传 None

    读出口径：数据库中的 naive datetime 一律视为 UTC，补 +00:00 输出。
    aware datetime 按自身时区 isoformat 输出。
    """
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def parse_dt_cn(val: Optional[str], as_utc_naive: bool = True) -> Optional[datetime]:
    """解析用户传入的时间字符串，统一为 UTC。

    - 无时区偏移（naive，如 "2026-09-20T10:00"）：视为【北京时间】，转 UTC。
      入库存 UTC naive（as_utc_naive=True）时返回后者；否则返回带 UTC tz 的 aware。
    - 带偏移（含 Z / +08:00 / -05:00）：按偏移换算为 UTC。
    - 非法/空值：返回 None。

    入库前请以 as_utc_naive=True 调用，得到与 iso_utc() 读出口径配对的 UTC naive，
    避免 SQLite 绑定 DateTime(timezone=True) 时丢失 tzinfo 导致的重复换算偏差。
    """
    if not val:
        return None
    if isinstance(val, datetime):
        dt = val
    else:
        try:
            s = str(val).strip()
            if s.endswith("Z") or s.endswith("z"):
                s = s[:-1] + "+00:00"
            dt = datetime.fromisoformat(s)
        except ValueError:
            return None
        if dt.tzinfo is None:
            # 无时区 → 视为北京时间
            dt = dt.replace(tzinfo=BEIJING_TZ)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=BEIJING_TZ)
    dt_utc = dt.astimezone(timezone.utc)
    if as_utc_naive:
        return dt_utc.replace(tzinfo=None)
    return dt_utc