"""
运营分析事件模型（数据运营后台 · PRD 章 3）

双表设计，天然实现「明细 30 天 + 周汇总长期保留」：
- UserEvent：事件明细，仅服务近 30 天的高频查询，过期由采集服务懒清理
- WeeklyMetric：按 (周, 用户) 汇总，长期保留，支撑留存 Cohort 与长周期趋势

事件类型：
- active：一次有效活跃（鉴权 API 请求，同人当天去重为一条）
- agent_call：一次 Agent 调用（记录模型与 token 用量，驱动成本估算）
"""

import uuid

from sqlalchemy import (
    Column, String, Date, DateTime, Integer, JSON, UniqueConstraint,
)
from sqlalchemy.sql import func

from app.core.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


class UserEvent(Base):
    """事件明细表"""
    __tablename__ = "user_events"

    id = Column(String(36), primary_key=True, default=_uuid)
    event_type = Column(String(20), nullable=False, index=True)  # active / agent_call
    user_id = Column(String(64), nullable=False, index=True)

    # agent_call 专用字段
    agent_model = Column(String(100), nullable=True)
    prompt_tokens = Column(Integer, default=0)
    completion_tokens = Column(Integer, default=0)
    latency_ms = Column(Integer, nullable=True)

    occurred_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)


class WeeklyMetric(Base):
    """周粒度汇总表（长期保留）"""
    __tablename__ = "weekly_metrics"
    __table_args__ = (UniqueConstraint("week_start", "user_id", name="uq_weekly_user"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    week_start = Column(Date, nullable=False, index=True)  # 该周周一
    user_id = Column(String(64), nullable=False, index=True)
    active_dates = Column(JSON, nullable=False, default=list)  # 本周有活跃的日期集合 ["2026-09-07", ...]
    agent_calls = Column(Integer, default=0)
    agent_tokens = Column(Integer, default=0)
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())