"""
订阅与 AI 用量核心逻辑

职责：
- 订阅档位判定（plan / plan_expires_at / ai_credits → free / pro）
- AI 用量配额检查与扣减（Free 限额 → 积分扣减 → 拒绝并引导升级）
- 兑换码核销（pro 天数 / 积分）与生成（管理端）

配额策略（P0 最小闭环）：
- Free：Agent 对话 5 次/日，简历解析 1 次/日
- Pro：Agent 对话 200 次/日（防滥用软上限），简历解析 20 次/日
- 超出当日配额后：优先扣 AI 积分（agent 1 分/次，resume 5 分/次），无积分则拒绝
- 配额不足错误统一使用业务码 40310，detail 携带 plan/用量/积分，供前端弹升级引导
"""

import logging
import secrets
import string
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.core.response import APIError
from app.core.timeutil import BEIJING_TZ
from app.models.subscription import RedemptionCode, RedemptionUse, UserUsageDaily

logger = logging.getLogger("offercabin.core.subscription")

# ============ 配额常量 ============

FREE_DAILY_AGENT = 5
FREE_DAILY_RESUME = 1
PRO_DAILY_AGENT = 200
PRO_DAILY_RESUME = 20

# 刷题配额（作答题数/日）。Free 限量引导升级，Pro 宽松防滥用。
# 刷题无 LLM 成本，超限直接拒绝，不扣积分。
FREE_DAILY_PRACTICE = 20
PRO_DAILY_PRACTICE = 500

# 积分单价（超出配额时按次扣积分）
CREDITS_COST_AGENT = 1
CREDITS_COST_RESUME = 5

# 兑换码类型
KIND_PRO_DAYS = "pro_days"
KIND_CREDITS = "credits"

_CODE_ALPHABET = string.ascii_uppercase + string.digits
_CODE_SCAN_SET = "I1O0"  # 易混淆字符，生成时剔除
_CODE_ALPHABET = "".join(c for c in _CODE_ALPHABET if c not in _CODE_SCAN_SET)


class QuotaExceeded(APIError):
    """AI 用量配额不足（业务码 40310，HTTP 403）"""

    def __init__(self, message: str, detail: dict):
        super().__init__(40310, message, detail=detail)


# ============ 订阅判定 ============

def get_plan(user) -> str:
    """判定用户当前生效档位：plan=='pro' 且未到期 → pro，否则 free"""
    if getattr(user, "plan", "free") != "pro":
        return "free"
    expires = getattr(user, "plan_expires_at", None)
    if expires is None:
        # 数据异常兜底：pro 但无到期时间，视为永久（管理员手工开通场景）
        return "pro"
    now = datetime.utcnow() if expires.tzinfo is None else datetime.now(expires.tzinfo)
    return "pro" if now < expires else "free"


def plan_info(user) -> dict:
    """返回用户订阅信息（用于设置页展示与配额预检）"""
    plan = get_plan(user)
    from app.core.timeutil import iso_utc
    return {
        "plan": plan,
        "plan_expires_at": iso_utc(user.plan_expires_at) if plan == "pro" else None,
        "ai_credits": int(getattr(user, "ai_credits", 0) or 0),
        "limits": _limits_for(plan),
    }


def _limits_for(plan: str) -> dict:
    return {
        "agent_daily": PRO_DAILY_AGENT if plan == "pro" else FREE_DAILY_AGENT,
        "resume_daily": PRO_DAILY_RESUME if plan == "pro" else FREE_DAILY_RESUME,
        "practice_daily": PRO_DAILY_PRACTICE if plan == "pro" else FREE_DAILY_PRACTICE,
        "credits_cost_agent": CREDITS_COST_AGENT,
        "credits_cost_resume": CREDITS_COST_RESUME,
    }


# ============ 用量统计 ============

def _beijing_today() -> str:
    return datetime.now(BEIJING_TZ).strftime("%Y-%m-%d")


def get_today_usage(db: Session, user_id: str, *, create: bool = False) -> UserUsageDaily:
    """获取（或创建）用户当日用量行"""
    today = _beijing_today()
    row = (
        db.query(UserUsageDaily)
        .filter(UserUsageDaily.user_id == user_id, UserUsageDaily.usage_date == today)
        .first()
    )
    if row is None and create:
        row = UserUsageDaily(user_id=user_id, usage_date=today)
        db.add(row)
        db.flush()
    return row


def usage_summary(db: Session, user) -> dict:
    """当日用量 + 配额视图（供设置页展示）"""
    info = plan_info(user)
    row = get_today_usage(db, user.id)
    return {
        **info,
        "usage_today": {
            "date": _beijing_today(),
            "agent_messages": row.agent_messages if row else 0,
            "resume_parses": row.resume_parses if row else 0,
            "practice_answers": row.practice_answers if row else 0,
        },
    }


# ============ 配额检查与扣减 ============

def check_and_consume(db: Session, user, kind: str) -> dict:
    """检查当日配额并扣减一次用量。

    kind: "agent_message" / "resume_parse" / "practice_answer"
    通过则提交计数值 +1 并返回消耗方式；不足则 raise QuotaExceeded(40310)。
    刷题（practice_answer）无积分兜底：超限直接拒绝。

    注意：调用方必须在业务成功后自行 commit；若业务失败需 rollback，
    用量计数会随 rollback 一并回退（同一 session）。
    """
    if kind not in ("agent_message", "resume_parse", "practice_answer"):
        raise ValueError(f"非法用量类型: {kind}")

    plan = get_plan(user)
    limits = _limits_for(plan)
    row = get_today_usage(db, user.id, create=True)

    if kind == "agent_message":
        used, limit = row.agent_messages, limits["agent_daily"]
        cost = CREDITS_COST_AGENT
    elif kind == "resume_parse":
        used, limit = row.resume_parses, limits["resume_daily"]
        cost = CREDITS_COST_RESUME
    else:
        used, limit = row.practice_answers, limits["practice_daily"]
        cost = 0  # 刷题无 LLM 成本，超限直接拒绝

    credits = int(getattr(user, "ai_credits", 0) or 0)

    # 1) 当日配额内 → 直接计数
    if used < limit:
        if kind == "agent_message":
            row.agent_messages += 1
        elif kind == "resume_parse":
            row.resume_parses += 1
        else:
            row.practice_answers += 1
        return {"plan": plan, "consumed": "quota", "used": used + 1, "limit": limit}

    # 2) 刷题无积分兜底：超出直接拒绝
    if kind == "practice_answer":
        raise QuotaExceeded(
            f"今日刷题次数已用完（免费版限额 {limit} 题/日），兑换 Pro 后可无限刷题",
            detail={"plan": plan, "kind": kind, "used": used, "limit": limit},
        )

    # 3) 超出配额 → 扣积分
    if credits >= cost:
        user.ai_credits = credits - cost
        if kind == "agent_message":
            row.agent_messages += 1
        else:
            row.resume_parses += 1
        return {"plan": plan, "consumed": "credits", "credits_left": user.ai_credits}

    # 4) 无积分可扣 → 拒绝
    kind_label = "AI 对话" if kind == "agent_message" else "简历解析"
    raise QuotaExceeded(
        f"今日{kind_label}次数已用完（{plan == 'pro' and 'Pro' or '免费版'}限额 {limit} 次/日），"
        "可兑换 Pro 或积分包后继续使用",
        detail={
            "plan": plan,
            "kind": kind,
            "used": used,
            "limit": limit,
            "ai_credits": credits,
        },
    )


def add_token_usage(db: Session, user_id: str, prompt_tokens: int, completion_tokens: int) -> None:
    """累计当日 token 用量（best-effort：失败仅记日志，不影响主流程）"""
    try:
        row = get_today_usage(db, user_id, create=True)
        row.prompt_tokens = (row.prompt_tokens or 0) + max(0, int(prompt_tokens or 0))
        row.completion_tokens = (row.completion_tokens or 0) + max(0, int(completion_tokens or 0))
        db.commit()
    except Exception as e:
        logger.warning(f"token 用量累计失败（忽略）: {e}")
        try:
            db.rollback()
        except Exception:
            pass


# ============ 兑换码 ============

def generate_code_string() -> str:
    """生成兑换码：OC-XXXX-XXXX-XXXX（剔除易混淆字符）"""
    def _blk() -> str:
        return "".join(secrets.choice(_CODE_ALPHABET) for _ in range(4))
    return f"OC-{_blk()}-{_blk()}-{_blk()}"


def generate_codes(
    db: Session,
    *,
    admin_id: str,
    kind: str,
    value: int,
    count: int,
    max_uses: int = 1,
    expires_days: int = 0,
    note: str = "",
) -> list[str]:
    """批量生成兑换码，返回码列表。count 上限 500 防误操作。"""
    if kind not in (KIND_PRO_DAYS, KIND_CREDITS):
        raise ValueError(f"非法兑换码类型: {kind}")
    if not (1 <= value <= 3650):
        raise ValueError("value 须在 1-3650 之间")
    if not (1 <= count <= 500):
        raise ValueError("count 须在 1-500 之间")
    if not (1 <= max_uses <= 10000):
        raise ValueError("max_uses 须在 1-10000 之间")

    expires_at = None
    if expires_days > 0:
        expires_at = datetime.utcnow().replace(tzinfo=None) + timedelta(days=expires_days)

    codes: list[str] = []
    for _ in range(count):
        code = generate_code_string()
        # 极低概率碰撞，兜底重试
        while db.query(RedemptionCode).filter(RedemptionCode.code == code).first() is not None:
            code = generate_code_string()
        db.add(RedemptionCode(
            code=code,
            kind=kind,
            value=value,
            max_uses=max_uses,
            note=note or None,
            expires_at=expires_at,
            created_by=admin_id,
        ))
        codes.append(code)
    db.commit()
    logger.info(f"管理员 {admin_id} 生成 {count} 个兑换码 kind={kind} value={value}")
    return codes


def redeem_code(db: Session, user, code_str: str) -> dict:
    """用户兑换：校验 → 生效（订阅延期或积分入账）→ 落流水。

    全程同一 session，调用方捕获 APIError 后自行处理（本函数不 commit）。
    """
    code_str = (code_str or "").strip().upper()
    if not code_str:
        raise APIError(40000, "请输入兑换码")

    code = db.query(RedemptionCode).filter(RedemptionCode.code == code_str).first()
    if code is None:
        raise APIError(40400, "兑换码不存在，请检查输入")
    if code.expires_at is not None:
        now = datetime.utcnow() if code.expires_at.tzinfo is None else datetime.now(code.expires_at.tzinfo)
        if now > code.expires_at:
            raise APIError(40302, "兑换码已过期")

    already = (
        db.query(RedemptionUse)
        .filter(RedemptionUse.code_id == code.id, RedemptionUse.user_id == user.id)
        .first()
    )
    if already is not None:
        raise APIError(40900, "您已兑换过该兑换码，不能重复使用")
    if code.used_count >= code.max_uses:
        raise APIError(40900, "兑换码已被用完")

    now = datetime.utcnow()

    if code.kind == KIND_PRO_DAYS:
        # 已有有效 Pro则在原到期时间上续期，否则从当前起算
        base = None
        if get_plan(user) == "pro" and user.plan_expires_at is not None:
            base = user.plan_expires_at if user.plan_expires_at.tzinfo is None else user.plan_expires_at.replace(tzinfo=None)
        start = max(base, now) if base else now
        user.plan = "pro"
        user.plan_expires_at = start + timedelta(days=code.value)
        effect_desc = f"Pro 会员 {code.value} 天"
    else:
        user.ai_credits = int(getattr(user, "ai_credits", 0) or 0) + code.value
        effect_desc = f"{code.value} 个 AI 积分"

    code.used_count += 1
    db.add(RedemptionUse(code_id=code.id, user_id=user.id))

    logger.info(f"用户 {user.id} 兑换成功 kind={code.kind} value={code.value}")
    return {"kind": code.kind, "value": code.value, "effect": effect_desc, **plan_info(user)}
