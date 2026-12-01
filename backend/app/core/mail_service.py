"""邮件同步编排：拉取 → 去重 → 分类 → 自动关联投递

自动关联规则（保守策略，不覆盖用户手动状态）：
- 按公司名双向子串匹配用户看板中的活跃投递
- 面试邀请：applied/assessment → interview；Offer录用：offer_status=received + status→offer；
  拒信：进行中状态 → rejected；其余类别仅追加时间线事件
"""
import logging
from datetime import datetime, timezone
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from app.core.mail_classifier import classify_mails
from app.core.mail_fetch import fetch_recent, PROVIDERS
from app.core.mail_secure import decrypt_secret
from app.models.application import Application
from app.models.mail import EmailAccount, EmailMessage

logger = logging.getLogger(__name__)

# 套餐限制
PLAN_LIMITS = {
    "free": {"max_accounts": 1, "fetch_limit": 30, "since_days": 7},
    "pro": {"max_accounts": 3, "fetch_limit": 100, "since_days": 14},
}

# 分类 → 状态迁移（仅当当前状态在 from_statuses 中才迁移）
STATUS_TRANSITIONS = {
    "面试邀请": {"to": "interview", "from": {"applied", "assessment"}},
    "Offer录用": {"to": "offer", "from": {"applied", "assessment", "interview"}},
    "拒信": {"to": "rejected", "from": {"applied", "assessment", "interview"}},
    "测评笔试": {"to": "assessment", "from": {"applied"}},
}

VALID_STATUSES = {"applied", "assessment", "interview", "offer", "rejected", "withdrawn"}


def plan_limits(plan: str) -> Dict:
    return PLAN_LIMITS.get("pro" if plan == "pro" else "free", PLAN_LIMITS["free"])


def _norm(s: Optional[str]) -> str:
    return (s or "").strip().lower()


def match_application(company: str, position: str, apps: List[Application]) -> Optional[Application]:
    """公司名双向子串匹配；投递侧排除已撤回"""
    c = _norm(company)
    if not c:
        return None
    for app in apps:
        a = _norm(app.company)
        if not a:
            continue
        if a in c or c in a:
            return app
    return None


def _append_history(app: Application, note: str, old: str, new: str) -> None:
    history = list(app.status_history or [])
    history.append({
        "at": datetime.now(timezone.utc).isoformat(),
        "from": old if old in VALID_STATUSES else None,
        "to": new if new in VALID_STATUSES else None,
        "note": note,
    })
    app.status_history = history  # SQLAlchemy JSON 需重新赋值才标记变更


def associate_and_persist(db: Session, user_id: str, account: EmailAccount,
                          mails: List[Dict], classified: List[Dict]) -> Dict:
    """去重、落库并自动关联投递。返回同步摘要"""
    existing_ids = {
        r[0] for r in db.query(EmailMessage.message_id)
        .filter(EmailMessage.user_id == user_id).all()
    }

    # 用户活跃投递（排除撤回）
    apps = db.query(Application).filter(
        Application.user_id == user_id,
        Application.status != "withdrawn",
    ).all()

    stats = {"fetched": len(mails), "new": 0, "duplicates": 0, "linked": 0, "status_changed": 0}
    new_msgs: List[EmailMessage] = []
    status_updates: List[Application] = []

    for mail, cls in zip(mails, classified):
        mid = mail.get("message_id") or ""
        if not mid or mid in existing_ids:
            stats["duplicates"] += 1
            continue
        existing_ids.add(mid)

        related, note = None, ""
        app = match_application(cls.get("company"), cls.get("position"), apps)
        cat = cls.get("category") or "其他"
        if app:
            related = app.id
            old_status = app.status
            trans = STATUS_TRANSITIONS.get(cat)
            if trans and old_status in trans["from"]:
                new_status = trans["to"]
                app.status = new_status
                if cat == "Offer录用" and not app.offer_status:
                    app.offer_status = "received"
                note = f"{cat} → 状态 {old_status}→{new_status}"
                _append_history(app, f"邮件识别: {cat}（{cls.get('company') or '未知公司'}）",
                                old_status, new_status)
                stats["status_changed"] += 1
                status_updates.append(app)
            elif cat in ("HR回复", "其他") or not trans:
                # 仅追加时间线事件，不迁移状态
                _append_history(app, f"邮件识别: {cat}（{(cls.get('summary') or '')[:60]}）",
                                old_status, old_status)
            stats["linked"] += 1

        new_msgs.append(EmailMessage(
            user_id=user_id,
            account_id=account.id,
            message_id=mid,
            subject=mail.get("subject") or "",
            from_name=mail.get("from_name"),
            from_addr=mail.get("from_addr"),
            mail_date=mail.get("date"),
            category=cat,
            company=cls.get("company"),
            position=cls.get("position"),
            interview_at=cls.get("interview_at"),
            summary=cls.get("summary"),
            action_hint=cls.get("action_hint"),
            related_application_id=related,
            related_note=note,
            body_text=(mail.get("body") or "")[:4000],
        ))

    for m in new_msgs:
        db.add(m)
        stats["new"] += 1
    db.commit()
    return stats


async def sync_account(db: Session, user_id: str, account: EmailAccount,
                       fetch_limit: int, since_days: int) -> Dict:
    """同步单个邮箱账户；失败时记录状态并抛出，由上层决定提示方式"""
    import asyncio

    password = decrypt_secret(account.password_enc)
    if not password:
        account.last_sync_status = "auth_failed"
        account.last_sync_msg = "授权码解密失败，请重新绑定邮箱"
        db.commit()
        raise PermissionError("授权码解密失败，请删除后重新绑定邮箱")

    try:
        mails = await asyncio.to_thread(
            fetch_recent, account.email, password, account.provider, since_days, fetch_limit
        )
    except PermissionError as e:
        account.last_sync_status = "auth_failed"
        account.last_sync_msg = str(e)[:300]
        db.commit()
        raise
    except (ConnectionError, TimeoutError, OSError, ValueError) as e:
        account.last_sync_status = "fetch_failed"
        account.last_sync_msg = f"连接失败: {e}"[:300]
        db.commit()
        raise ConnectionError(f"邮箱连接失败: {e}") from e

    classified = await classify_mails(mails)
    stats = associate_and_persist(db, user_id, account, mails, classified)

    account.last_sync_at = datetime.now(timezone.utc)
    account.last_sync_status = "ok"
    account.last_sync_msg = f"新增 {stats['new']} 封，关联 {stats['linked']} 条"
    db.commit()
    return stats


async def sync_all_due(db: Session, fetch_limit: int, since_days: int) -> List[Dict]:
    """每日定时任务入口：同步所有启用的账户（跨用户）"""
    accounts = db.query(EmailAccount).filter(EmailAccount.enabled == True).all()  # noqa: E712
    results = []
    for acc in accounts:
        try:
            stats = await sync_account(db, acc.user_id, acc, fetch_limit, since_days)
            results.append({"email": acc.email, "user_id": acc.user_id, **stats})
        except Exception as e:
            logger.warning("定时同步失败 %s: %s", acc.email, e)
            results.append({"email": acc.email, "user_id": acc.user_id, "error": str(e)[:200]})
    return results


def provider_label(provider: str) -> str:
    return PROVIDERS.get(provider, {}).get("label", provider)
