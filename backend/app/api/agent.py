"""
Agent API
- POST /api/v1/agent/chat: SSE 流式对话
- POST /api/v1/agent/confirm: 确认敏感操作
- GET  /api/v1/agent/sessions: 列出会话
- GET  /api/v1/agent/sessions/{id}: 获取会话详情
- DELETE /api/v1/agent/sessions/{id}: 删除会话
"""

import json
import logging
import uuid
from typing import Optional

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.auth import get_current_user
from app.core.database import get_db, SessionLocal
from app.core.llm import get_default_provider
from app.core.rate_limit import agent_rate_limit
from app.core.response import ok, BadRequestError, NotFoundError
from app.core.timeutil import iso_utc
from app.agent.apps import create_job_agent
from app.agent.runtime.events import (
    ContentDelta, ToolCallStart, ToolResultEvent,
    DoneEvent, ConfirmRequiredEvent, ErrorEvent,
)
from app.models.application import AgentSession
from app.models.user import User
from app.core.log_utils import sanitize_for_log
from app.core.tracing import trace_agent_generator

logger = logging.getLogger("offercabin.api.agent")

router = APIRouter(prefix="/api/v1/agent", tags=["agent"])


# ============ Schemas ============

class ChatRequest(BaseModel):
    message: str
    session_id: Optional[str] = None


class ConfirmRequest(BaseModel):
    action_id: str
    approved: bool
    session_id: str


class RenameSessionRequest(BaseModel):
    title: str


# ============ SSE 辅助 ============

def _event_to_sse(event) -> str:
    """把 AgentEvent 序列化为 SSE 数据行"""
    data = event.model_dump(mode="json")
    return f"data: {json.dumps(data, ensure_ascii=False)}\n\n"


def _friendly_llm_error(e: Exception) -> str:
    """把异常转换为面向用户的友好提示。

    后台完整异常留在日志中，前端只展示分类化的可操作信息：
    - 鉴权失败 → 引导检查 API Key
    - 限流     → 引导稍后重试
    - 网络     → 引导检查网络与 Base URL
    - 未知     → 通用兜底
    """
    from app.core.llm import (
        LLMError, AuthenticationError, RateLimitError, NetworkError,
        InvalidRequestError, ContentFilterError,
    )
    if isinstance(e, AuthenticationError):
        return "LLM 鉴权失败：API Key 无效或已过期，请到「设置 → LLM 配置」检查。"
    if isinstance(e, RateLimitError):
        return "LLM 服务限流或繁忙，请稍后再试。"
    if isinstance(e, NetworkError):
        return "LLM 网络连接失败，请检查网络或 Base URL 是否正确。"
    if isinstance(e, ContentFilterError):
        return "本次内容的回复触发了内容审核，请换个说法重试。"
    if isinstance(e, InvalidRequestError):
        return f"LLM 请求不被接受（{getattr(e, 'message', '参数有误')}），请检查模型名称是否正确。"
    if isinstance(e, LLMError):
        return f"LLM 调用失败（{type(e).__name__}），可到「设置 → LLM 配置」测试连通性排查。"
    return "对话生成失败：请稍后重试，或检查 LLM 配置。"


def _agent_stream(agent, user_id: str, session_id: str, user_input: str):
    """组装 Agent 事件流：挂载 Tracer + 运营分析采集。

    注意：纯同步组合函数，返回 async generator；调用方直接 `async for` 消费。
    （此前误标为 async def，导致 `async for` 消费 coroutine 报 TypeError）
    """
    return _capture_agent_calls(
        trace_agent_generator(
            agent.run_stream(user_input),
            user_id=user_id,
            session_id=session_id,
            user_input=user_input,
        ),
        user_id=user_id,
    )


async def _capture_agent_calls(agen, user_id: str):
    """在事件流上采集 Agent 调用：每次完成（DoneEvent 含用量）记一条 agent_call 事件"""
    import time as _time
    from app.core.analytics_collector import record_agent_call
    from app.core.config import settings as _cfg

    start = _time.monotonic()
    async for event in agen:
        if isinstance(event, DoneEvent) and event.usage is not None:
            record_agent_call(
                user_id=user_id,
                model=_cfg.effective_agent_model,
                prompt_tokens=event.usage.prompt_tokens,
                completion_tokens=event.usage.completion_tokens,
                latency_ms=int((_time.monotonic() - start) * 1000),
            )
            # 商业化：累计到用户每日 token 用量表（独立 session，best-effort）
            try:
                from app.core.database import SessionLocal as _SL
                from app.core.subscription import add_token_usage as _atu
                _db = _SL()
                try:
                    _atu(_db, user_id, event.usage.prompt_tokens, event.usage.completion_tokens)
                finally:
                    _db.close()
            except Exception:
                pass
        yield event


# ============ 路由 ============

@router.post("/chat", dependencies=[Depends(agent_rate_limit)])
async def agent_chat(
    req: ChatRequest,
    user_id: str = Depends(get_current_user),
):
    """
    Agent 对话接口（SSE 流式响应）

    事件类型：
    - content_delta: 文本增量 {"type":"content_delta","delta":"..."}
    - tool_call_start: 工具调用开始
    - tool_result: 工具执行结果
    - confirm_required: 需要用户确认
    - done: 完成
    - error: 错误

    Session 生命周期策略：
    - 不使用 Depends(get_db)（会在 SSE 长连接期间独占 session）
    - 在流内部为每次 agent 运行创建独立短 session，结束后立即关闭
    - 工具调用内部按需另开 session，避免长连接独占
    """
    logger.info(f"用户 {user_id} 发起对话，消息长度={len(req.message)}，session_id={req.session_id or 'new'}")
    logger.debug(f"对话内容预览: {sanitize_for_log(req.message[:80])}")

    # 配额检查与用量扣减（独立短 session，提交后立即关闭；拒绝时返回统一信封 40310）
    from app.core.subscription import check_and_consume
    quota_db = SessionLocal()
    try:
        quota_user = quota_db.get(User, user_id)
        quota = check_and_consume(quota_db, quota_user, "agent_message")
        quota_db.commit()
    finally:
        quota_db.close()
    logger.info(f"配额通过: {quota}")

    async def event_stream():
        # 为本次 agent 运行创建独立 session，流结束后立即关闭
        db = SessionLocal()
        try:
            llm = get_default_provider()
            agent = create_job_agent(
                llm=llm,
                db=db,
                user_id=user_id,
                session_id=req.session_id,
            )
            try:
                async for event in _agent_stream(agent, user_id, req.session_id or "", req.message):
                    yield _event_to_sse(event)
            except Exception as e:
                logger.exception(f"Agent 流式异常: {e}")
                # 向用户返回分类友好提示，避免暴露底层错误细节（含 base_url / key 片段）
                yield _event_to_sse(ErrorEvent(message=_friendly_llm_error(e)))
        finally:
            db.close()

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",  # nginx 不缓冲
        },
    )


@router.post("/confirm")
async def confirm_action(
    req: ConfirmRequest,
    user_id: str = Depends(get_current_user),
):
    """
    确认敏感操作后恢复执行（SSE 流式）

    用户在前端点击"确认/取消"后调用此接口，agent 会恢复运行
    """
    logger.info(f"用户 {user_id} 确认操作 action_id={req.action_id} approved={req.approved}")

    # 恢复执行同样产生 LLM 调用，扣减一次对话配额
    from app.core.subscription import check_and_consume
    quota_db = SessionLocal()
    try:
        quota_user = quota_db.get(User, user_id)
        check_and_consume(quota_db, quota_user, "agent_message")
        quota_db.commit()
    finally:
        quota_db.close()

    async def event_stream():
        db = SessionLocal()
        try:
            llm = get_default_provider()
            agent = create_job_agent(
                llm=llm,
                db=db,
                user_id=user_id,
                session_id=req.session_id,
            )
            try:
                async for event in _capture_agent_calls(
                    agent.resume_after_confirm(req.action_id, req.approved),
                    user_id=user_id,
                ):
                    yield _event_to_sse(event)
            except Exception as e:
                logger.exception(f"Agent 恢复异常: {e}")
                yield _event_to_sse(ErrorEvent(message=_friendly_llm_error(e)))
        finally:
            db.close()

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )


def _content_to_text(content) -> str:
    """消息 content 兼容处理：字符串原样；多段结构拼接 text 段"""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            seg.get("text", "") for seg in content
            if isinstance(seg, dict) and isinstance(seg.get("text"), str)
        )
    return ""


def _build_timeline(messages: list) -> list:
    """内部 LLM 消息数组 → 用户视角的时间线（与直播态渲染一致）。

    输出项：
      {"role": "user", "content": str}
      {"role": "assistant", "segments": [
          {"type": "text",  "content": str},
          {"type": "tools", "calls": [{"id","name","arguments","success","result"}]},
      ]}
    规则：system/压缩摘要剔除；assistant 中间轮（空文本+工具调用）合并进同一轮次；
    tool 结果按 tool_call_id 回填 success 与结果预览。
    """
    turns: list = []
    cur: dict | None = None
    calls_by_id: dict = {}

    def flush() -> None:
        nonlocal cur
        if cur is None:
            return
        # 合并相邻的 tools 片段（并行工具调用渲染为一个面板）
        merged: list = []
        for seg in cur["segments"]:
            if seg["type"] == "tools" and merged and merged[-1]["type"] == "tools":
                merged[-1]["calls"].extend(seg["calls"])
            else:
                merged.append(seg)
        if merged:
            turns.append({"role": "assistant", "segments": merged})
        cur = None

    for m in messages:
        role = m.get("role") if isinstance(m, dict) else None
        if role == "system":
            continue
        if role == "user":
            flush()
            turns.append({"role": "user", "content": _content_to_text(m.get("content"))})
        elif role == "assistant":
            if cur is None:
                cur = {"role": "assistant", "segments": []}
            text = _content_to_text(m.get("content"))
            if text:
                cur["segments"].append({"type": "text", "content": text})
            for tc in (m.get("tool_calls") or []):
                call = {
                    "id": tc.get("id") or "",
                    "name": tc.get("name") or "unknown_tool",
                    "arguments": tc.get("arguments") or {},
                    "success": True,
                    "result": None,
                }
                calls_by_id[call["id"]] = call
                cur["segments"].append({"type": "tools", "calls": [call]})
        elif role == "tool":
            call = calls_by_id.get(m.get("tool_call_id") or "")
            if not call:
                continue
            content = _content_to_text(m.get("content"))
            call["success"] = not content.startswith("工具执行失败")
            call["result"] = content[:600]
    flush()
    return turns


@router.get("/sessions")
async def list_sessions(
    user_id: str = Depends(get_current_user),
    db: Session = Depends(get_db),
    limit: int = 20,
):
    """列出用户的所有会话（含消息数与最后一条消息预览，便于区分会话）"""
    sessions = db.query(AgentSession).filter(
        AgentSession.user_id == user_id
    ).order_by(AgentSession.updated_at.desc().nullslast()).limit(limit).all()

    data = []
    for s in sessions:
        messages = []
        try:
            messages = json.loads(s.messages or "[]")
        except (json.JSONDecodeError, TypeError) as e:
            logger.warning(f"会话 {s.id} 消息解析失败: {e}")
            messages = []

        # 取最后一条"用户可见"消息的文本作为预览（跳过 system/tool/空 assistant）
        preview = ""
        for msg in reversed(messages):
            role = msg.get("role")
            if role in ("system", "tool"):
                continue
            content = _content_to_text(msg.get("content"))
            if content:
                preview = content[:60]
                break

        data.append({
            "id": str(s.id),
            "title": s.title or "未命名会话",
            "message_count": len(messages),
            "preview": preview,
            "created_at": iso_utc(s.created_at),
            "updated_at": iso_utc(s.updated_at),
        })

    return ok(data, message="获取会话列表成功")


@router.patch("/sessions/{session_id}")
async def rename_session(
    session_id: str,
    body: RenameSessionRequest,
    user_id: str = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """重命名会话标题"""
    title = body.title.strip()
    if not title:
        raise BadRequestError("标题不能为空")
    if len(title) > 100:
        raise BadRequestError("标题过长（最多 100 字符）")

    sess = db.query(AgentSession).filter(
        AgentSession.id == session_id,
        AgentSession.user_id == user_id,
    ).first()
    if not sess:
        raise NotFoundError("会话不存在")

    sess.title = title
    db.commit()
    return ok({"id": str(sess.id), "title": sess.title}, message="重命名成功")

@router.get("/sessions/{session_id}")
async def get_session(
    session_id: str,
    user_id: str = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """获取会话详情（含完整消息历史）"""
    sess = db.query(AgentSession).filter(
        AgentSession.id == session_id,
        AgentSession.user_id == user_id,
    ).first()
    if not sess:
        raise NotFoundError("会话不存在")

    try:
        messages = json.loads(sess.messages or "[]")
    except (json.JSONDecodeError, TypeError) as e:
        logger.warning(f"会话 {session_id} 消息解析失败: {e}")
        messages = []
    return ok({
        "id": str(sess.id),
        "title": sess.title,
        "messages": messages,      # 原始内部消息（MCP/调试兼容）
        "timeline": _build_timeline(messages),   # 用户视角时间线（前端渲染用）
        "created_at": iso_utc(sess.created_at),
        "updated_at": iso_utc(sess.updated_at),
    }, message="获取会话详情成功")


@router.delete("/sessions/{session_id}")
async def delete_session(
    session_id: str,
    user_id: str = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """删除会话"""
    sess = db.query(AgentSession).filter(
        AgentSession.id == session_id,
        AgentSession.user_id == user_id,
    ).first()
    if not sess:
        raise NotFoundError("会话不存在")

    db.delete(sess)
    db.commit()
    return ok(None, message="会话已删除")
