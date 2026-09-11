"""运营分析事件采集（PRD 章 3）

采集策略：
- record_active(user_id)：一次有效活跃（鉴权 API 请求），按「人 + 天」去重
- record_agent_call(...)：一次 Agent 调用，记录模型与 token 用量（驱动成本估算）
- 采用「后台线程 + 有界队列」：写库完全移出请求路径，数据库慢/不可用不影响主流程
- 每次落库同步更新 UserEvent 明细 与 WeeklyMetric 周汇总（明细 30 天 + 周汇总长期）
- 惰性保留清理：写库时顺带删除超过保留期的事件明细（周汇总不受影响）

线程安全：本模块的方法是幂等入队，可在同步（鉴权）与异步（Agent SSE）上下文安全调用。
"""
from __future__ import annotations

import datetime as dt
import logging
import queue
import threading

from sqlalchemy import exists

from app.core.config import settings
from app.core.database import SessionLocal
from app.models.analytics import UserEvent, WeeklyMetric

logger = logging.getLogger("offercabin.analytics")

_EVENT_ACTIVE = "active"
_EVENT_AGENT_CALL = "agent_call"

# 有界队列：满载时丢弃新事件（罕见），避免阻塞请求线程
_QUEUE_MAXSIZE = 10000
_queue: "queue.Queue[dict]" = queue.Queue(maxsize=_QUEUE_MAXSIZE)

# 单例守卫：确保只启动一个后台线程
_start_lock = threading.Lock()
_started = False

# 惰性保留清理节流：最多每小时清一次
_cleanup_lock = threading.Lock()
_last_cleanup: dt.datetime | None = None


# ============ 对外采集入口 ============

def record_active(user_id: str) -> None:
    """记录一次有效活跃（当日去重）。调用方无需处理异常，入队即返回。"""
    if not settings.analytics_enabled:
        return
    _enqueue({"type": _EVENT_ACTIVE, "user_id": _safe(user_id)})


def record_agent_call(
    user_id: str,
    model: str | None,
    prompt_tokens: int,
    completion_tokens: int,
    latency_ms: int | None = None,
) -> None:
    """记录一次 Agent 调用（token 用量驱动成本估算）。"""
    if not settings.analytics_enabled:
        return
    _enqueue({
        "type": _EVENT_AGENT_CALL,
        "user_id": _safe(user_id),
        "agent_model": model,
        "prompt_tokens": int(prompt_tokens or 0),
        "completion_tokens": int(completion_tokens or 0),
        "latency_ms": latency_ms,
    })


# ============ 内部实现 ============

def _safe(value: str) -> str:
    """截断异常输入，保证写入不超过列宽"""
    value = (value or "").strip()
    return value[:64] or "unknown"


def _enqueue(event: dict) -> None:
    _ensure_started()
    try:
        _queue.put_nowait(event)
    except queue.Full:
        logger.warning("分析事件队列已满，丢弃 1 条事件（type=%s）", event.get("type"))


def _ensure_started() -> None:
    global _started
    if _started:
        return
    with _start_lock:
        if _started:
            return
        _started = True
        t = threading.Thread(target=_writer_loop, name="analytics-writer", daemon=True)
        t.start()


def _writer_loop() -> None:
    """后台写库循环：逐条消费事件，批量提交。"""
    while True:
        try:
            event = _queue.get()
        except Exception:
            continue
        try:
            _write_event(event)
        except Exception:
            # 采集不得影响主流程：记录日志后继续消费后续事件
            logger.exception("分析事件落库失败: %s", event.get("type"))
        finally:
            _queue.task_done()


def _write_event(event: dict) -> None:
    now = _utcnow()
    db = SessionLocal()
    try:
        event_type = event["type"]
        user_id = event["user_id"]
        if event_type == _EVENT_ACTIVE:
            _upsert_active(db, user_id, now)
        elif event_type == _EVENT_AGENT_CALL:
            _insert_agent_call(db, event, now)
        _lazy_cleanup(db, now)
    finally:
        db.close()


def _upsert_active(db, user_id: str, now: dt.datetime) -> None:
    """活跃事件：明细按「人 + 天」去重，周汇总 active_dates 去重为集合。"""
    day = now.date()

    # 当天已有活跃明细 → 不再重复插入
    exists_today = db.query(
        exists().where(
            UserEvent.event_type == _EVENT_ACTIVE,
            UserEvent.user_id == user_id,
            UserEvent.occurred_at >= _day_start(day),
            UserEvent.occurred_at < _next_day_start(day),
        )
    ).scalar()
    if not exists_today:
        db.add(UserEvent(
            event_type=_EVENT_ACTIVE,
            user_id=user_id,
            occurred_at=now,
        ))

    _upsert_weekly(db, user_id, day, "active")

    db.commit()


def _insert_agent_call(db, event: dict, now: dt.datetime) -> None:
    db.add(UserEvent(
        event_type=_EVENT_AGENT_CALL,
        user_id=event["user_id"],
        agent_model=event.get("agent_model"),
        prompt_tokens=event.get("prompt_tokens", 0),
        completion_tokens=event.get("completion_tokens", 0),
        latency_ms=event.get("latency_ms"),
        occurred_at=now,
    ))
    _upsert_weekly(
        db, event["user_id"], now.date(), "agent_call",
        tokens=event.get("prompt_tokens", 0) + event.get("completion_tokens", 0),
    )
    db.commit()


def _upsert_weekly(db, user_id: str, day: dt.date, kind: str, tokens: int = 0) -> None:
    """周汇总 upsert：不存在则插入，存在则累加（agent）或并入活跃日期（active）。"""
    week_start = day - dt.timedelta(days=day.weekday())
    metric = db.query(WeeklyMetric).filter(
        WeeklyMetric.week_start == week_start,
        WeeklyMetric.user_id == user_id,
    ).first()

    if metric is None:
        metric = WeeklyMetric(week_start=week_start, user_id=user_id)
        db.add(metric)

    if kind == "active":
        dates = set(metric.active_dates or [])
        dates.add(day.isoformat())
        metric.active_dates = sorted(dates)
    else:  # agent_call
        metric.agent_calls = (metric.agent_calls or 0) + 1
        metric.agent_tokens = (metric.agent_tokens or 0) + tokens


def _lazy_cleanup(db, now: dt.datetime) -> None:
    """惰性清理：超过保留期的事件明细删除（周汇总长期保留）。至少每小时一次。"""
    global _last_cleanup
    if _last_cleanup and (now - _last_cleanup).total_seconds() < 3600:
        return
    with _cleanup_lock:
        if _last_cleanup and (now - _last_cleanup).total_seconds() < 3600:
            return
        _last_cleanup = now

    cutoff = now - dt.timedelta(days=settings.analytics_retention_days)
    deleted = db.query(UserEvent).filter(UserEvent.occurred_at < cutoff).delete()
    if deleted:
        logger.info("分析事件清理：删除 %d 条超过 %d 天的明细", deleted, settings.analytics_retention_days)
    db.commit()


def _utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _day_start(day: dt.date) -> dt.datetime:
    return dt.datetime.combine(day, dt.time.min, tzinfo=dt.timezone.utc)


def _next_day_start(day: dt.date) -> dt.datetime:
    return _day_start(day + dt.timedelta(days=1))