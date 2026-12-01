"""邮箱绑定与邮件识别模型

- EmailAccount：用户绑定的 IMAP 邮箱（授权码加密存储）
- EmailMessage：拉取并分类后的邮件（面试邀请/HR回复/Offer/拒信等）
"""
import uuid

from sqlalchemy import Column, String, DateTime, Text, Boolean, UniqueConstraint, func

# 必须复用全局 Base，否则 create_all/auto_migrate/测试建表都看不到这两张表
from app.core.database import Base


def _uuid_str() -> str:
    return str(uuid.uuid4())


class EmailAccount(Base):
    """用户绑定的邮箱账户（IMAP + 授权码）"""
    __tablename__ = "email_accounts"

    id = Column(String(36), primary_key=True, default=_uuid_str)
    user_id = Column(String(64), nullable=False, index=True)
    email = Column(String(200), nullable=False)                  # 邮箱地址（即 IMAP 登录名）
    provider = Column(String(20), nullable=False, default="qq")  # qq/qqex/163/126
    password_enc = Column(Text, nullable=False)                  # Fernet 加密的授权码
    enabled = Column(Boolean, nullable=False, default=True)
    last_sync_at = Column(DateTime(timezone=True), nullable=True)
    last_sync_status = Column(String(20), nullable=True)         # ok/auth_failed/fetch_failed/none
    last_sync_msg = Column(String(300), nullable=True)           # 最近一次同步结果说明
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint("user_id", "email", name="uq_user_email"),
    )


class EmailMessage(Base):
    """拉取并智能分类后的邮件"""
    __tablename__ = "email_messages"

    id = Column(String(36), primary_key=True, default=_uuid_str)
    user_id = Column(String(64), nullable=False, index=True)
    account_id = Column(String(36), nullable=False, index=True)
    message_id = Column(String(500), nullable=False)             # RFC Message-ID（去重键）

    subject = Column(String(1000), nullable=False, default="")
    from_name = Column(String(200), nullable=True)
    from_addr = Column(String(200), nullable=True)
    mail_date = Column(DateTime(timezone=True), nullable=True)

    # LLM 分类结果
    category = Column(String(20), nullable=False, default="其他", index=True)
    # 面试邀请 / HR回复 / Offer录用 / 拒信 / 测评笔试 / 其他
    company = Column(String(200), nullable=True)
    position = Column(String(200), nullable=True)
    interview_at = Column(String(100), nullable=True)            # 面试时间（原文表述，如"本周四 14:00"）
    summary = Column(String(500), nullable=True)                 # 一句话摘要
    action_hint = Column(String(300), nullable=True)             # 建议动作（如"记得确认面试时间"）

    # 自动关联投递
    related_application_id = Column(String(36), nullable=True, index=True)
    related_note = Column(String(300), nullable=True)            # 关联动作说明（如"状态 已投递→面试中"）

    body_text = Column(Text, nullable=True)                      # 正文（截断存储，供展开查看）
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint("user_id", "message_id", name="uq_user_message"),
    )
