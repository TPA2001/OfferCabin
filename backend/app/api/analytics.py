"""
运营分析 API（数据运营后台）
- 仅供管理员访问（get_current_admin）
- 提供总览、用户增长、留存 Cohort、Agent 用量与成本等只读报表
- 从事件表 + 业务表实时聚合，不做额外埋点或缓存
"""
from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.auth import get_current_admin
from app.core.database import get_db
from app.core.pricing import get_pricing_for_api, update_pricing
from app.core.response import ok, BadRequestError
from app.features import ops_analytics as svc

logger = logging.getLogger("offercabin.api.analytics")

router = APIRouter(prefix="/api/v1/analytics", tags=["analytics"])


# ============ Schemas：模型单价表（运营后台设置页）============

class PricingItemUpdate(BaseModel):
    """单条模型单价：每 1M tokens 的价格（CNY）"""
    model: str = Field(..., description="模型名称")
    prompt: float = Field(..., ge=0, description="输入单价（每 1M token）")
    completion: float = Field(..., ge=0, description="输出单价（每 1M token）")


class PricingUpdate(BaseModel):
    """模型单价表更新请求（全量替换语义）"""
    items: list[PricingItemUpdate]
    currency: Optional[str] = Field(default=None, description="货币单位（默认 CNY）")


def _clamp_days(days: int) -> int:
    """校验统计窗口：7 / 30 / 90，非法值回退 30"""
    if days in (7, 30, 90):
        return days
    return 30


@router.get("/overview")
async def analytics_overview(
    days: int = Query(default=30, description="统计窗口：7/30/90"),
    db: Session = Depends(get_db),
    admin_id: str = Depends(get_current_admin),
):
    """运营总览：核心 KPI + 活跃趋势（首页）"""
    return ok(data=svc.get_overview(db, _clamp_days(days)), message="运营总览")


@router.get("/register-trend")
async def register_trend(
    days: int = Query(default=30, description="统计窗口"),
    db: Session = Depends(get_db),
    admin_id: str = Depends(get_current_admin),
):
    """注册趋势（按日）"""
    return ok(data={"window_days": _clamp_days(days), "points": svc.get_register_trend(db, _clamp_days(days))}, message="注册趋势")


@router.get("/retention")
async def retention_cohort(
    weeks: int = Query(default=12, ge=2, le=24),
    max_offset: int = Query(default=6, ge=0, le=12),
    db: Session = Depends(get_db),
    admin_id: str = Depends(get_current_admin),
):
    """留存 Cohort（行=每周新用户，列=后续各周活跃率）"""
    return ok(data=svc.get_retention_cohorts(db, weeks=weeks, max_offset=max_offset), message="留存 Cohort")


@router.get("/funnel")
async def user_funnel(
    days: int = Query(default=30),
    db: Session = Depends(get_db),
    admin_id: str = Depends(get_current_admin),
):
    """用户漏斗：注册 → 建画像 → 首条投递 → 使用Agent → 7日仍活跃"""
    return ok(data=svc.get_user_funnel(db, _clamp_days(days)), message="用户漏斗")


@router.get("/agent-usage")
async def agent_usage(
    days: int = Query(default=30, description="统计窗口"),
    top_n: int = Query(default=10, ge=1, le=50),
    db: Session = Depends(get_db),
    admin_id: str = Depends(get_current_admin),
):
    """Agent 用量与成本：调用趋势 + 按模型成本分布 + Top 用户消耗"""
    return ok(data=svc.get_agent_usage(db, _clamp_days(days), top_n=top_n), message="Agent 用量与成本")


@router.get("/pricing")
async def get_pricing(admin_id: str = Depends(get_current_admin)):
    """获取模型单价表（成本估算标定，只读）"""
    return ok(data=get_pricing_for_api(), message="模型单价表")


@router.put("/pricing")
async def update_pricing_table(
    body: PricingUpdate,
    admin_id: str = Depends(get_current_admin),
):
    """更新模型单价表（每 1M token，CNY）。改价即时生效，用于 Agent 成本估算。

    items 为全量替换语义：调用方需传入完整的新表（含从 GET 拿到的既有行）。
    """
    try:
        data = update_pricing(
            [it.model_dump() for it in body.items],
            currency=body.currency,
        )
        logger.info(f"管理员 {admin_id} 更新了模型单价表（{len(body.items)} 条）")
        return ok(data=data, message="模型单价表已保存并即时生效")
    except ValueError as e:
        raise BadRequestError(str(e))