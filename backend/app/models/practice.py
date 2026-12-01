"""刷题练习数据模型（北森测评题库为主）

- Question         题目（题干/选项/答案/解析/配图，支持图片型题目）
- PracticeRecord   用户答题记录（判分依据 + 错题本 + 用量统计源）

复用 app.core.database 共享 Base（create_all / auto_migrate 必需）。
"""

from sqlalchemy import (
    Column, String, Integer, Boolean, Text, DateTime, JSON, Index,
)
from sqlalchemy.sql import func
import uuid

from app.core.database import Base


def _uuid_str() -> str:
    return str(uuid.uuid4())


class Question(Base):
    """题目。options 为空 + images 非空 → 图片型题目（图形推理：最后一张长图含竖排选项 A-E）"""
    __tablename__ = "practice_questions"

    id = Column(String(36), primary_key=True, default=_uuid_str)
    # 题型分类：言语理解 / 图形推理 / 图表分析 / 数字推理 ...（按题库模块划分）
    category = Column(String(32), nullable=False, index=True)
    # 题库来源：beisen（北森）/ ai_generated（后续 LLM 生成）
    source = Column(String(24), nullable=False, default="beisen")
    # 内容指纹（题干+选项+答案），导入去重用
    fingerprint = Column(String(64), nullable=False, index=True)

    stem = Column(Text, nullable=False)
    # 文本选项 [{"letter": "A", "text": "..."}]；图片题（图形推理）为空数组
    options = Column(JSON, nullable=False, default=list)
    # 正确答案字母 A-E
    answer = Column(String(1), nullable=False)
    analysis = Column(Text, nullable=False, default="")

    # 题目配图（相对 /api/v1/practice/images/ 的文件名列表，按原题顺序）
    images = Column(JSON, nullable=False, default=list)

    enabled = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class PracticeRecord(Base):
    """答题记录：一次作答一条（含重做）"""
    __tablename__ = "practice_records"
    __table_args__ = (
        Index("ix_practice_user_time", "user_id", "created_at"),
    )

    id = Column(String(36), primary_key=True, default=_uuid_str)
    user_id = Column(String(36), nullable=False, index=True)
    question_id = Column(String(36), nullable=False, index=True)
    # 用户作答的字母；超时/跳过记 ""
    chosen = Column(String(1), nullable=False, default="")
    correct = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
