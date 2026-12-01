"""
订阅与商业化数据模型

- User 上的订阅字段（plan / plan_expires_at / ai_credits）在 models/user.py
- 本文件定义商业化专属表：
  - RedemptionCode    兑换码（pro 天数 / AI 积分两种类型）
  - RedemptionUse     兑换记录（防同一用户重复兑换同一码）
  - UserUsageDaily    用户每日 AI 用量（Agent 对话 / 简历解析 / token 累计）
"""

from sqlalchemy import Column, String, DateTime, Integer, UniqueConstraint
from sqlalchemy.sql import func
import uuid

from app.core.database import Base


def _uuid_str() -> str:
    return str(uuid.uuid4())


class RedemptionCode(Base):
    """兑换码：批量生成，可一码多用（max_uses），每用户每码限用一次"""
    __tablename__ = "redemption_codes"

    id = Column(String(36), primary_key=True, default=_uuid_str)
    code = Column(String(32), unique=True, nullable=False, index=True)

    # pro_days=兑换 Pro 天数 / credits=兑换 AI 积分
    kind = Column(String(16), nullable=False)
    # 兑换值：pro_days 时为天数，credits 时为积分数
    value = Column(Integer, nullable=False)

    # 可用次数与已用次数（一码多用用于批量发码场景）
    max_uses = Column(Integer, nullable=False, default=1)
    used_count = Column(Integer, nullable=False, default=0)

    # 备注（发放渠道等）
    note = Column(String(200), nullable=True)

    # 码本身的有效期（过期后不可兑换）
    expires_at = Column(DateTime(timezone=True), nullable=True)

    created_by = Column(String(36), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class RedemptionUse(Base):
    """兑换流水：哪个用户在何时用了哪个码"""
    __tablename__ = "redemption_uses"

    id = Column(String(36), primary_key=True, default=_uuid_str)
    code_id = Column(String(36), nullable=False, index=True)
    user_id = Column(String(36), nullable=False, index=True)
    used_at = Column(DateTime(timezone=True), server_default=func.now())


class UserUsageDaily(Base):
    """用户每日 AI 用量（按北京时间日期聚合），配额判断与成本核算的数据源"""
    __tablename__ = "user_usage_daily"
    __table_args__ = (
        UniqueConstraint("user_id", "usage_date", name="uq_user_usage_daily"),
    )

    id = Column(String(36), primary_key=True, default=_uuid_str)
    user_id = Column(String(36), nullable=False, index=True)
    # 北京时间日期字符串 YYYY-MM-DD（与产品"按北京时间展示"的时间规范一致）
    usage_date = Column(String(10), nullable=False, index=True)

    agent_messages = Column(Integer, nullable=False, default=0)
    resume_parses = Column(Integer, nullable=False, default=0)
    # 刷题作答次数（Free 20/日，Pro 无限；超限直接拒绝不扣积分）
    practice_answers = Column(Integer, nullable=False, default=0)
    prompt_tokens = Column(Integer, nullable=False, default=0)
    completion_tokens = Column(Integer, nullable=False, default=0)

    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
