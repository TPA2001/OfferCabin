"""刷题练习 API：分类拉题、作答判分、统计、错题本、题目图片

前缀 /api/v1/practice，全部需登录。
计费：Free 20 题/日，Pro 500 题/日（软上限）；超限业务码 40310。
图片存储：容器挂载卷 /data/practice_images/<slug>/<file>，经本路由白名单校验后下发。
"""
import logging
import re
import os
from pathlib import Path

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse
from sqlalchemy import case, func
from sqlalchemy.orm import Session

from app.core.auth import get_current_user
from app.core.database import get_db
from app.core.paths import data_dir
from app.core.response import ok, BadRequestError, NotFoundError
from app.core.subscription import check_and_consume, get_plan, usage_summary
from app.models.practice import Question, PracticeRecord
from app.models.user import User

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/practice", tags=["practice"])

CATEGORIES = ["言语理解", "图形推理", "图表分析", "数字推理", "逻辑推理", "常识判断", "资料分析"]

_IMG_NAME_RE = re.compile(r"^[A-Za-z0-9_\-]+\.(png|jpg|jpeg|gif|webp)$")
_SLUG_RE = re.compile(r"^[a-z0-9_\-]+$")

PAGE_SIZE = 5


def _practice_img_dir() -> Path:
    """题目图片目录。优先级：环境变量 > DATABASE_URL 所在目录（Docker 挂载卷 /data）> 默认 data_dir。
    生产容器 DATABASE_URL=sqlite:////data/offercabin.db → 图片随之落在挂载卷，容器重建不丢。"""
    env = os.getenv("OFFERCABIN_PRACTICE_IMG_DIR", "").strip()
    if env:
        return Path(env)
    url = os.getenv("DATABASE_URL", "").strip()
    if url.startswith("sqlite:///") and ":memory:" not in url:
        return Path(url[len("sqlite:///"):]).parent / "practice_images"
    return data_dir() / "practice_images"


# ============ 图片下发 ============

@router.get("/images/{slug}/{filename}")
async def get_question_image(slug: str, filename: str, user_id: str = Depends(get_current_user)):
    """题目配图（需登录）。白名单校验防目录穿越。"""
    if not _SLUG_RE.match(slug) or not _IMG_NAME_RE.match(filename):
        raise NotFoundError("图片不存在")
    path = _practice_img_dir() / slug / filename
    if not path.is_file():
        raise NotFoundError("图片不存在")
    media = "image/png" if filename.endswith(".png") else "image/jpeg"
    return FileResponse(path, media_type=media)


# ============ 分类与拉题 ============

@router.get("/categories")
async def list_categories(
    user_id: str = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows = (
        db.query(Question.category, func.count(Question.id))
        .filter(Question.enabled.is_(True))
        .group_by(Question.category)
        .all()
    )
    return ok({
        "categories": [{"category": c, "total": n} for c, n in rows if n > 0],
    }, message="获取题库分类成功")


@router.get("/questions")
async def list_questions(
    category: str = "",
    offset: int = 0,
    limit: int = PAGE_SIZE,
    user_id: str = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """顺序拉题（含累计 offset 支持续刷）。不含答案与解析（作答后由 /answer 返回）。"""
    limit = max(1, min(int(limit), 20))
    q = db.query(Question).filter(Question.enabled.is_(True))
    if category:
        q = q.filter(Question.category == category)
    total = q.count()
    items = q.order_by(Question.id).offset(max(0, offset)).limit(limit).all()
    return ok({
        "total": total,
        "offset": offset,
        "has_more": offset + len(items) < total,
        "questions": [_question_brief(x) for x in items],
    }, message="获取题目成功")


def _question_brief(x: Question) -> dict:
    return {
        "id": x.id,
        "category": x.category,
        "stem": x.stem,
        "options": x.options or [],
        "images": [f"/api/v1/practice/images/{x.source}/{f}" for f in (x.images or [])],
        # 图片型题目（图形推理）：无文本选项，选项按图片最后一张长图从上往下 A-E 对应
        "image_based": not (x.options or []),
    }


# ============ 作答判分 ============

@router.post("/answer")
async def answer_question(
    body: dict,
    user_id: str = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    question_id = (body.get("question_id") or "").strip()
    chosen = (body.get("chosen") or "").strip().upper()
    if not question_id:
        raise BadRequestError("缺少题目 ID")
    if chosen not in ("A", "B", "C", "D", "E"):
        raise BadRequestError("无效的作答选项")

    question = db.get(Question, question_id)
    if question is None or not question.enabled:
        raise NotFoundError("题目不存在")

    # 计费：每日作答配额（业务成功前扣减，随本请求 commit 生效；失败回滚）
    consume = check_and_consume(db, db.get(User, user_id), "practice_answer")

    correct = chosen == question.answer
    db.add(PracticeRecord(user_id=user_id, question_id=question_id, chosen=chosen, correct=correct))
    db.commit()

    # 该题累计答错次数（用于前端"曾经答错"提示）
    wrong_times = (
        db.query(func.count(PracticeRecord.id))
        .filter(
            PracticeRecord.user_id == user_id,
            PracticeRecord.question_id == question_id,
            PracticeRecord.correct.is_(False),
        )
        .scalar()
    )

    return ok({
        "correct": correct,
        "answer": question.answer,
        "analysis": question.analysis,
        "consumed": consume,
        "wrong_times": wrong_times or 0,
    }, message="回答正确" if correct else "回答错误")


# ============ 统计 ============

@router.get("/stats")
async def practice_stats(
    user_id: str = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    base = db.query(
        func.count(PracticeRecord.id),
        func.sum(case((PracticeRecord.correct.is_(True), 1), else_=0)),
    ).filter(PracticeRecord.user_id == user_id).first()

    total = int(base[0] or 0)
    correct_n = int(base[1] or 0)

    by_cat = (
        db.query(
            Question.category,
            func.count(PracticeRecord.id),
            func.sum(case((PracticeRecord.correct.is_(True), 1), else_=0)),
        )
        .join(PracticeRecord, PracticeRecord.question_id == Question.id)
        .filter(PracticeRecord.user_id == user_id)
        .group_by(Question.category)
        .all()
    )

    wrong_n = _wrong_question_ids(db, user_id, count_only=True)

    usage = usage_summary(db, db.get(User, user_id))
    return ok({
        "total_answered": total,
        "total_correct": correct_n,
        "accuracy": round(correct_n / total * 100, 1) if total else 0.0,
        "wrong_count": wrong_n,
        "by_category": [
            {"category": c, "answered": int(n or 0), "correct": int(m or 0)}
            for c, n, m in by_cat
        ],
        "plan": usage["plan"],
        "practice_today": usage["usage_today"]["practice_answers"],
        "practice_limit": usage["limits"]["practice_daily"],
    }, message="获取刷题统计成功")


# ============ 错题本 ============

def _wrong_question_ids(db: Session, user_id: str, count_only: bool = False):
    """每题取最近一次作答（created_at DESC + rowid 打破同秒平局），
    最近一次答错 → 进错题本；答对过最近一次 → 移出错题本"""
    from sqlalchemy import text as sa_text

    rows = (
        db.query(PracticeRecord.question_id, PracticeRecord.correct)
        .filter(PracticeRecord.user_id == user_id)
        .order_by(
            PracticeRecord.created_at.desc(),
            sa_text("rowid DESC"),
        )
        .all()
    )
    latest: dict[str, bool] = {}
    for qid, correct in rows:
        if qid not in latest:
            latest[qid] = bool(correct)
    wrong_ids = [qid for qid, ok in latest.items() if not ok]
    if count_only:
        return len(wrong_ids)
    # 按最近答错时间倒序：沿用遍历顺序（created_at DESC），过滤出错题
    wrong_set = set(wrong_ids)
    ordered = [qid for qid, _ in rows if qid in wrong_set]
    seen: set[str] = set()
    result: list[str] = []
    for qid in ordered:
        if qid not in seen:
            seen.add(qid)
            result.append(qid)
    return result


@router.get("/wrong")
async def wrong_book(
    offset: int = 0,
    limit: int = PAGE_SIZE,
    user_id: str = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """错题本：最近一次作答答错的题目（含答案与解析，便于复盘）"""
    limit = max(1, min(int(limit), 20))
    wrong_ids = _wrong_question_ids(db, user_id)
    total = len(wrong_ids)
    page_ids = wrong_ids[offset: offset + limit]
    if not page_ids:
        return ok({"total": total, "offset": offset, "has_more": False, "questions": []},
                  message="获取错题本成功")

    items = (
        db.query(Question)
        .filter(Question.id.in_(page_ids))
        .order_by(Question.id)
        .all()
    )
    # 保持错题时间倒序
    order = {qid: i for i, qid in enumerate(page_ids)}
    items.sort(key=lambda x: order.get(x.id, 999))
    return ok({
        "total": total,
        "offset": offset,
        "has_more": offset + len(page_ids) < total,
        "questions": [_question_full(x) for x in items],
    }, message="获取错题本成功")


def _question_full(x: Question) -> dict:
    d = _question_brief(x)
    d.update({
        "answer": x.answer,
        "analysis": x.analysis,
    })
    return d
