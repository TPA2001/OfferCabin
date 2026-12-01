"""邮箱中心 API：账户绑定、手动同步、邮件列表、手动关联投递

前缀 /api/v1/mail，全部需登录。
"""
import logging
from typing import Optional

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.auth import get_current_user
from app.core.database import get_db
from app.core.mail_fetch import PROVIDERS, test_connection
from app.core.mail_secure import encrypt_secret, mask_account
from app.core.mail_service import (
    plan_limits,
    provider_label,
    sync_account,
)
from app.core.response import ok, BadRequestError, APIError, NotFoundError
from app.core.subscription import get_plan
from app.models.application import Application
from app.models.mail import EmailAccount, EmailMessage
from app.models.user import User

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/mail", tags=["mail"])

CATEGORY_ORDER = ["面试邀请", "Offer录用", "HR回复", "测评笔试", "拒信", "其他"]


# ============ 账户绑定 ============

@router.get("/accounts")
async def list_accounts(
    user_id: str = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    accounts = db.query(EmailAccount).filter(EmailAccount.user_id == user_id).all()
    user = db.get(User, user_id)
    limits = plan_limits(get_plan(user) if user else "free")
    return ok({
        "accounts": [
            {
                "id": a.id,
                "email": mask_account(a.email),
                "provider": a.provider,
                "provider_label": provider_label(a.provider),
                "enabled": a.enabled,
                "last_sync_at": a.last_sync_at.isoformat() if a.last_sync_at else None,
                "last_sync_status": a.last_sync_status,
                "last_sync_msg": a.last_sync_msg,
            } for a in accounts
        ],
        "providers": [{"key": k, "label": v["label"], "host": v["host"]} for k, v in PROVIDERS.items()],
        "limits": limits,
        "max_accounts": limits["max_accounts"],
    }, message="获取邮箱账户成功")


@router.post("/accounts")
async def bind_account(
    body: dict,
    user_id: str = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    email_addr = (body.get("email") or "").strip().lower()
    auth_code = (body.get("auth_code") or "").strip()
    provider = (body.get("provider") or "").strip().lower()

    if not email_addr or "@" not in email_addr:
        raise BadRequestError("请输入有效的邮箱地址")
    if not auth_code:
        raise BadRequestError("请输入授权码（在邮箱设置-账户中生成，非登录密码）")
    if provider not in PROVIDERS:
        raise BadRequestError("请选择支持的邮箱类型：QQ/QQ企业邮/163/126")

    user = db.get(User, user_id)
    limits = plan_limits(get_plan(user) if user else "free")
    count = db.query(EmailAccount).filter(EmailAccount.user_id == user_id).count()
    if count >= limits["max_accounts"]:
        raise APIError(40300, f"当前套餐最多绑定 {limits['max_accounts']} 个邮箱（升级 Pro 可绑定更多）")

    if db.query(EmailAccount).filter(
            EmailAccount.user_id == user_id, EmailAccount.email == email_addr).first():
        raise APIError(40900, "该邮箱已绑定过")

    # 绑定前验证连通性（不通过则拒绝保存）
    try:
        test_connection(email_addr, auth_code, provider)
    except PermissionError as e:
        raise APIError(40301, str(e))
    except (ConnectionError, TimeoutError, OSError) as e:
        raise APIError(50300, f"无法连接邮箱服务器: {e}")

    account = EmailAccount(
        user_id=user_id,
        email=email_addr,
        provider=provider,
        password_enc=encrypt_secret(auth_code),
    )
    db.add(account)
    db.commit()
    logger.info("用户 %s 绑定邮箱 %s（%s）", user_id, mask_account(email_addr), provider)
    return ok({"id": account.id, "email": mask_account(email_addr)}, message="邮箱绑定成功")


@router.delete("/accounts/{account_id}")
async def unbind_account(
    account_id: str,
    user_id: str = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    account = db.query(EmailAccount).filter(
        EmailAccount.id == account_id, EmailAccount.user_id == user_id).first()
    if not account:
        raise NotFoundError("邮箱账户不存在")
    # 级联清理该账户拉取的邮件
    db.query(EmailMessage).filter(
        EmailMessage.account_id == account_id, EmailMessage.user_id == user_id).delete()
    db.delete(account)
    db.commit()
    return ok(message="已解绑并清除相关邮件数据")


# ============ 同步 ============

@router.post("/accounts/{account_id}/sync")
async def sync_mailbox(
    account_id: str,
    user_id: str = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    account = db.query(EmailAccount).filter(
        EmailAccount.id == account_id, EmailAccount.user_id == user_id).first()
    if not account:
        raise NotFoundError("邮箱账户不存在")

    user = db.get(User, user_id)
    limits = plan_limits(get_plan(user) if user else "free")
    try:
        stats = await sync_account(db, user_id, account, limits["fetch_limit"], limits["since_days"])
    except PermissionError as e:
        raise APIError(40301, str(e))
    except (ConnectionError, TimeoutError, OSError) as e:
        raise APIError(50300, str(e))
    return ok(stats, message="同步完成")


# ============ 邮件列表 ============

@router.get("/messages")
async def list_messages(
    category: Optional[str] = None,
    only_unlinked: bool = False,
    page: int = 1,
    page_size: int = 20,
    user_id: str = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(EmailMessage).filter(EmailMessage.user_id == user_id)
    if category and category in CATEGORY_ORDER:
        q = q.filter(EmailMessage.category == category)
    if only_unlinked:
        q = q.filter(EmailMessage.related_application_id.is_(None))

    total = q.count()
    rows = (q.order_by(EmailMessage.mail_date.desc().nullslast(), EmailMessage.created_at.desc())
            .offset((max(1, page) - 1) * page_size).limit(page_size).all())

    # 关联投递名称映射
    app_ids = {r.related_application_id for r in rows if r.related_application_id}
    app_map = {}
    if app_ids:
        for a in db.query(Application).filter(Application.id.in_(app_ids)).all():
            app_map[a.id] = {"company": a.company, "position": a.position, "status": a.status}

    # 未读计数（各分类）
    cat_counts = dict(db.query(EmailMessage.category, func.count(EmailMessage.id))
                      .filter(EmailMessage.user_id == user_id).group_by(EmailMessage.category).all())

    return ok({
        "total": total,
        "page": page,
        "page_size": page_size,
        "categories": CATEGORY_ORDER,
        "category_counts": cat_counts,
        "messages": [
            {
                "id": r.id,
                "subject": r.subject,
                "from_name": r.from_name,
                "from_addr": r.from_addr,
                "mail_date": r.mail_date.isoformat() if r.mail_date else None,
                "category": r.category,
                "company": r.company,
                "position": r.position,
                "interview_at": r.interview_at,
                "summary": r.summary,
                "action_hint": r.action_hint,
                "body_text": r.body_text,
                "related_application_id": r.related_application_id,
                "related_note": r.related_note,
                "related_application": app_map.get(r.related_application_id),
            } for r in rows
        ],
    }, message="获取邮件列表成功")


@router.post("/messages/{message_id}/link")
async def link_message(
    message_id: str,
    body: dict,
    user_id: str = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """手动关联到投递记录"""
    from app.core.mail_service import _append_history

    msg = db.query(EmailMessage).filter(
        EmailMessage.id == message_id, EmailMessage.user_id == user_id).first()
    if not msg:
        raise NotFoundError("邮件不存在")
    app = db.query(Application).filter(
        Application.id == (body.get("application_id") or ""),
        Application.user_id == user_id).first()
    if not app:
        raise NotFoundError("投递记录不存在")

    msg.related_application_id = app.id
    msg.related_note = f"手动关联到 {app.company}·{app.position}"
    _append_history(app, f"邮件关联: {msg.category}（{(msg.summary or msg.subject)[:60]}）",
                    app.status, app.status)
    db.commit()
    return ok(message="关联成功")
