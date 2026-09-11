"""运营分析报表查询（数据运营后台 · PRD 章 4/5/7）

从三处数据源聚合运营指标：
- 事件表（user_events / weekly_metrics）：活跃、留存、Agent 用量与成本
- 业务表（users）：注册趋势、新用户
- 业务表（profiles / applications / agent_sessions）：用户漏斗环节

约定：
- 所有日期按 UTC 处理；SQLite 内 server_default 落库即为 UTC（naive）
- 明细保留 N 天（默认 30）内的日粒度只从 user_events 读取；
  超出保留期的窗口回退为周粒度（weekly_metrics 长期保留）
- 指标均通过管理员鉴权的接口暴露
"""
from __future__ import annotations

import datetime as dt

from sqlalchemy import func, select

from app.core.database import SessionLocal
from app.core.config import settings
from app.models.analytics import UserEvent, WeeklyMetric
from app.models.user import User
from app.models.profile import Profile
from app.models.application import Application, AgentSession

_WEEK = dt.timedelta(days=7)
_MOCK_MODEL_HINT = "mock"  # mock provider 统一记零成本


def _now_utc() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


def _window_start(days: int) -> dt.datetime:
    return _now_utc() - dt.timedelta(days=days)


def _week_start(d: dt.date) -> dt.date:
    return d - dt.timedelta(days=d.weekday())


def _retention_days() -> int:
    return max(1, settings.analytics_retention_days)


def _model_cost(model: str, prompt: int, completion: int) -> float:
    """按当前单价表估算一次调用成本；mock 模型计零成本"""
    if _MOCK_MODEL_HINT in (model or "").lower():
        return 0.0
    from app.core.pricing import estimate_cost
    return estimate_cost(model, prompt, completion)["cost"]


# ============ 章 4 · 运营总览 ============

def get_overview(db, days: int) -> dict:
    """首页快照：核心 KPI + 活跃趋势"""
    trend = get_active_trend(db, days)
    return {
        "window_days": days,
        "kpi": _overview_kpi(db, days),
        "active_trend": trend["points"],
        "granularity": trend["granularity"],
        "retention_days": _retention_days(),
    }


def _overview_kpi(db, days: int) -> dict:
    now = _now_utc()
    kpi: dict = {"dau": None, "wau": None, "new_users": None, "agent_cost_today": None}
    try:
        kpi["dau"] = _count_active(db, now - dt.timedelta(days=1), now)
        kpi["wau"] = _count_active(db, now - dt.timedelta(days=7), now)
        kpi["new_users"] = _count_new_users(db, now - dt.timedelta(days=days), now)
        kpi["agent_cost_today"] = _agent_cost_range(db, now - dt.timedelta(days=1), now)
        kpi["retention_7d"] = _seven_day_retention(db)
    finally:
        pass
    return kpi


def _count_active(db, start: dt.datetime, end: dt.datetime) -> int:
    return db.scalar(
        select(func.count(func.distinct(UserEvent.user_id))).where(
            UserEvent.event_type == "active",
            UserEvent.occurred_at >= start,
            UserEvent.occurred_at < end,
        )
    ) or 0


def _count_new_users(db, start: dt.datetime, end: dt.datetime) -> int:
    return db.scalar(
        select(func.count(User.id)).where(User.created_at >= start, User.created_at < end)
    ) or 0


def _agent_cost_range(db, start: dt.datetime, end: dt.datetime) -> float:
    rows = db.execute(
        select(
            UserEvent.agent_model,
            UserEvent.prompt_tokens,
            UserEvent.completion_tokens,
        ).where(
            UserEvent.event_type == "agent_call",
            UserEvent.occurred_at >= start,
            UserEvent.occurred_at < end,
        )
    ).all()
    return round(sum(
        _model_cost(r[0], r[1] or 0, r[2] or 0) for r in rows
    ), 4)


def _seven_day_retention(db) -> float | None:
    """7 日留存：最近一个已完整观测到「注册后次周」的新用户群的次周活跃率"""
    now = _now_utc()
    # 目标 cohort 周：其「下一周」（观测窗口）必须已结束 → now - 14 天以上
    cohort_week = _week_start((now - dt.timedelta(days=14)).date())
    ws = dt.datetime.combine(cohort_week, dt.time.min).replace(tzinfo=None)
    we = ws + _WEEK

    cohort_ids = _new_user_ids_in(db, ws, we)
    if not cohort_ids:
        return None
    cohort_set = set(cohort_ids)
    next_active = _active_user_ids_in(db, we, we + _WEEK)
    return round(len(cohort_set & next_active) / len(cohort_set) * 100, 1)


def _new_user_ids_in(db, start: dt.datetime, end: dt.datetime) -> list:
    rows = db.execute(select(User.id).where(User.created_at >= start, User.created_at < end)).all()
    return [r[0] for r in rows]


def _active_user_ids_in(db, start: dt.datetime, end: dt.datetime) -> set:
    rows = db.execute(
        select(func.distinct(UserEvent.user_id)).where(
            UserEvent.event_type == "active",
            UserEvent.occurred_at >= start,
            UserEvent.occurred_at < end,
        )
    ).all()
    return {r[0] for r in rows}


# ============ 活跃趋势（日 / 周粒度自适应） ============

def get_active_trend(db, days: int):
    """活跃趋势。days <= 保留期 → 按天；否则读周汇总按周。"""
    now = _now_utc()
    if days <= _retention_days():
        rows = db.execute(
            select(func.date(UserEvent.occurred_at).label("d"), func.count(func.distinct(UserEvent.user_id)))
            .where(UserEvent.event_type == "active", UserEvent.occurred_at >= _window_start(days))
            .group_by(func.date(UserEvent.occurred_at))
        ).all()
        return {
            "granularity": "daily",
            "points": [{"date": r[0], "value": r[1]} for r in rows],
        }
    # 周粒度：从长期保留的周汇总表读取
    start_date = _window_start(days).date()
    start_week = _week_start(start_date)
    rows = db.execute(
        select(WeeklyMetric.week_start, func.count(func.distinct(WeeklyMetric.user_id)))
        .where(WeeklyMetric.week_start >= start_week)
        .group_by(WeeklyMetric.week_start)
        .order_by(WeeklyMetric.week_start)
    ).all()
    return {
        "granularity": "weekly",
        "points": [{"date": r[0].isoformat(), "value": r[1]} for r in rows],
    }


# ============ 章 5 · 用户增长 ============

def get_register_trend(db, days: int):
    """注册趋势：按日 from users.created_at"""
    rows = db.execute(
        select(func.date(User.created_at).label("d"), func.count(User.id))
        .where(User.created_at >= _window_start(days))
        .group_by(func.date(User.created_at))
        .order_by(func.date(User.created_at))
    ).all()
    return [{"date": r[0], "value": r[1]} for r in rows]


def get_retention_cohorts(db, weeks: int = 12, max_offset: int = 6) -> dict:
    """留存 Cohort：行=每周新用户，列=后续各周活跃率（不归一，如实低值可辨）"""
    now = _now_utc()
    end = now
    start = (now - dt.timedelta(days=weeks * 7)).date()

    # 各周新用户 id 集合（按注册周）
    users = db.execute(
        select(User.id, func.date(User.created_at).label("d")).where(User.created_at < end)
    ).all()
    cohort_ids: dict[dt.date, set] = {}
    for uid, d in users:
        if not d:
            continue
        try:
            day = dt.date.fromisoformat(d)
        except ValueError:
            continue
        ws = _week_start(day)
        if start <= ws <= end.date():
            cohort_ids.setdefault(ws, set()).add(uid)

    # 各周活跃用户 id 集合（周汇总长期保留）
    active_weeks: dict[dt.date, set] = {}
    weekly = db.execute(
        select(WeeklyMetric.week_start, WeeklyMetric.user_id).where(WeeklyMetric.week_start >= start)
    ).all()
    for ws, uid in weekly:
        active_weeks.setdefault(ws, set()).add(uid)

    cohort_rows = []
    for cohort_week in sorted(cohort_ids.keys()):
        cohort = cohort_ids[cohort_week]
        base = len(cohort)
        row = {"week_start": cohort_week.isoformat(), "users": base, "rates": []}
        for offset in range(max_offset + 1):
            target = cohort_week + dt.timedelta(days=7 * offset)
            active = active_weeks.get(target, set())
            rate = round(len(cohort & active) / base * 100, 1) if base else None
            row["rates"].append({"week_offset": offset, "active_users": len(cohort & active), "rate": rate})
        cohort_rows.append(row)

    return {"weeks": weeks, "cohorts": cohort_rows}


def get_user_funnel(db, days: int = 30) -> dict:
    """用户漏斗：注册 → 建画像 → 首条投递 → 使用 Agent → 7 日后活跃

    口径一致性：窗口内注册为 0（冷启动）时回退到全量口径，保证各阶段统计基数相同，
    否则会出现「注册 N → 建画像 0」这类矛盾漏斗。
    """
    now = _now_utc()
    start = _window_start(days)

    window_new = _count_new_users(db, start, now)
    use_total = window_new == 0

    # 在窗口 / 全量口径下统计「cohort 用户中有该业务行为」的去重用户数
    def scoped_count(column) -> int:
        q = select(func.count(func.distinct(column))).join(User, column == User.id)
        if not use_total:
            q = q.where(User.created_at >= start, User.created_at < now)
        return db.scalar(q) or 0

    registered = db.scalar(select(func.count(User.id))) if use_total else _count_new_users(db, start, now)
    funnel = [
        {"stage": "registered", "label": "注册", "count": registered},
        {"stage": "profile_created", "label": "建立画像", "count": scoped_count(Profile.user_id)},
        {"stage": "first_application", "label": "首次投递", "count": scoped_count(Application.user_id)},
        {"stage": "used_agent", "label": "使用Agent", "count": scoped_count(AgentSession.user_id)},
    ]

    # 7 日仍活跃：仅统计 cohort 用户（避免把全量活跃混入窗口漏斗）
    active_after = _count_active(db, start + dt.timedelta(days=7), now)
    if not use_total:
        win_ids = set(_new_user_ids_in(db, start, now))
        active_ids = _active_user_ids_in(db, start + dt.timedelta(days=7), now)
        active_after = len(win_ids & active_ids)
    funnel.append({"stage": "active_after_7d", "label": "7日仍活跃", "count": active_after})

    # 逐级转化率（相对前一级）
    for i in range(1, len(funnel)):
        base = funnel[i - 1]["count"]
        cur = funnel[i]["count"]
        funnel[i]["prev_rate"] = round(cur / base * 100, 1) if base else 0.0
    return {"window_days": days, "funnel": funnel}


# ============ 章 7 · Agent 用量与成本 ============

def get_agent_usage(db, days: int = 30, top_n: int = 10) -> dict:
    """Agent 调用趋势 + 按模型成本分布 + Top 用户消耗"""
    now = _now_utc()
    start = _window_start(days)

    rows = db.execute(
        select(
            func.date(UserEvent.occurred_at).label("d"),
            func.count(UserEvent.id).label("calls"),
            func.coalesce(func.sum(UserEvent.prompt_tokens + UserEvent.completion_tokens), 0).label("tokens"),
        ).where(
            UserEvent.event_type == "agent_call",
            UserEvent.occurred_at >= start,
            UserEvent.occurred_at < now,
        ).group_by(func.date(UserEvent.occurred_at)).order_by(func.date(UserEvent.occurred_at))
    ).all()
    trend = [{"date": r[0], "calls": r[1], "tokens": r[2]} for r in rows]

    # 明细行：按模型 与 按用户 聚合（成本需逐行按单价，故拉明细在内存聚合）
    detail = db.execute(
        select(
            UserEvent.user_id,
            UserEvent.agent_model,
            UserEvent.prompt_tokens,
            UserEvent.completion_tokens,
        ).where(
            UserEvent.event_type == "agent_call",
            UserEvent.occurred_at >= start,
            UserEvent.occurred_at < now,
        )
    ).all()

    by_model: dict[str, dict] = {}
    by_user: dict[str, dict] = {}
    for uid, model, pt, ct in detail:
        model = (model or "unknown")
        cost = _model_cost(model, pt or 0, ct or 0)
        m = by_model.setdefault(model, {"model": model, "calls": 0, "tokens": 0, "cost": 0.0})
        m["calls"] += 1
        m["tokens"] += (pt or 0) + (ct or 0)
        m["cost"] += cost
        u = by_user.setdefault(uid, {"user_id": uid, "calls": 0, "tokens": 0, "cost": 0.0})
        u["calls"] += 1
        u["tokens"] += (pt or 0) + (ct or 0)
        u["cost"] += cost

    model_dist = [
        {"model": k, **v} for k, v in sorted(by_model.items(), key=lambda kv: kv[1]["cost"], reverse=True)
    ]
    top_users = sorted(by_user.values(), key=lambda u: u["cost"], reverse=True)[:top_n]
    for u in top_users:
        u["cost"] = round(u["cost"], 4)

    total_cost = sum(m["cost"] for m in model_dist)
    return {
        "window_days": days,
        "trend": trend,
        "total_calls": len(detail),
        "total_tokens": sum(r[2] for r in rows),
        "total_cost": round(total_cost, 4),
        "cost_is_estimate": True,
        "by_model": model_dist,
        "top_users": top_users,
    }