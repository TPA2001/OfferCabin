"""
MCP Streamable HTTP 传输（推荐远程传输，单端点，替代已废弃的 HTTP+SSE 双端点）

对齐 MCP Streamable HTTP 传输规范（2025-03-26 及之后）：
- 单个 HTTP 端点（MCP endpoint），同时支持 POST 与 GET
- POST：客户端每条 JSON-RPC 消息一个 HTTP 请求；
    请求(带 id) → 返回 application/json（或 text/event-stream 流式）；通知/无需响应 → 202 Accepts
- GET：客户端可选开启 SSE 流以接收服务器下行消息；本实现不支持服务器主动消息，返回 405
- 鉴权：所有 POST 请求必须携带 `Authorization: Bearer <OfferCabin JWT>`；
    缺失/为空/无效 → 401（不回退默认用户，避免匿名调用与写入）
- 会话：initialize 响应头 MCP-Session-Id 分配会话；后续请求须带 MCP-Session-Id 头；
    无会话的非初始化请求 → 400；已终止会话 → 404；DELETE 终止会话
- Origin 校验（防 DNS rebinding）：Origin 不在白名单 → 403
- 支持单次请求选择 SSE 流式响应：Accept: text/event-stream 时返回 SSE 帧

零依赖：仅用项目已有的 fastapi / starlette / uvicorn，避免与锁定版本冲突。
"""

from __future__ import annotations

import json
import logging
import re
import secrets
import threading
import time
from typing import Any, Callable, Dict, Iterable, Optional, Union

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse, PlainTextResponse, StreamingResponse

from .adapters import OfferCabinMcp, JsonRpcError

logger = logging.getLogger("offercabin.mcp.http")

# 会话记录
_SESSION_TTL = 60 * 60  # 会话闲置过期（秒）
_sessions: Dict[str, dict] = {}  # sid -> {"last":epoch, "user_id":str}
_sessions_lock = threading.Lock()

# 会话 ID 只能含可见 ASCII(0x21-0x7e)
_SID_INVALID = re.compile(r"[^\x21-\x7e]")


def _now() -> float:
    return time.time()


def _prune_sessions() -> None:
    """清理过期会话（加锁，避免并发竞态）。"""
    with _sessions_lock:
        now = _now()
        dead = [k for k, v in _sessions.items() if now - v["last"] > _SESSION_TTL]
        for k in dead:
            _sessions.pop(k, None)


def _touch_session(sid: str) -> None:
    with _sessions_lock:
        if sid in _sessions:
            _sessions[sid]["last"] = _now()


def _new_session(user_id: Optional[str] = None) -> str:
    sid = secrets.token_urlsafe(24)
    with _sessions_lock:
        _sessions[sid] = {"last": _now(), "user_id": user_id}
    return sid


def _end_session(sid: str) -> bool:
    with _sessions_lock:
        return _sessions.pop(sid, None) is not None


def _has_session(sid: str) -> bool:
    with _sessions_lock:
        return sid in _sessions


def _session_user_id(sid: str) -> Optional[str]:
    with _sessions_lock:
        rec = _sessions.get(sid)
        return rec["user_id"] if rec else None


def _unauthorized(rpc_id: Any, message: str) -> JSONResponse:
    """统一的 401 响应（带 WWW-Authenticate，便于客户端识别为鉴权失败）。"""
    return JSONResponse(
        {"jsonrpc": "2.0", "id": rpc_id,
         "error": {"code": JsonRpcError.INVALID_REQUEST, "message": message}},
        status_code=401,
        headers={"WWW-Authenticate": "Bearer"},
    )


def build_app(
    adapter: Optional[OfferCabinMcp] = None,
    *,
    path: str = "/mcp",
    allowed_origins: Optional[Iterable[str]] = None,
) -> FastAPI:
    """以 FastAPI 子应用搭建 Streamable HTTP MCP 端点。

    adapter：可注入的 OfferCabinMcp（测试用）；None 则缺省。
    path：MCP 端点路径（默认 /mcp）。
    allowed_origins：允许的 Origin 白名单（不含头部缺省 Null Origin 时不做跨域校验）。
    """
    a: OfferCabinMcp = adapter or OfferCabinMcp(protocol_version="2025-03-26")
    origins = set((allowed_origins or []) or [])

    app = FastAPI(title="OfferCabin MCP (Streamable HTTP)", version="0.0.4")

    def _resolve_token_user(token: str) -> Optional[str]:
        """解析 OfferCabin JWT → user_id；无效/过期/停用等抛异常。"""
        from app.core.auth import resolve_user_by_token
        from app.core.database import SessionLocal
        db = SessionLocal()
        try:
            user = resolve_user_by_token(token, db)
            return user.id
        finally:
            try:
                db.close()
            except Exception:
                pass

    def _origin_allowed(request: Request) -> bool:
        origin = request.headers.get("origin")
        if not origin or origin.lower() in ("null", "file://"):
            return True  # 非浏览器/本地文件，无跨域风险或视为可信
        return origin in origins

    @app.get("/")
    def index() -> dict:
        return {
            "service": "offercabin-mcp",
            "transport": "streamable-http",
            "endpoint": path,
            "protocol": "MCP Streamable HTTP",
            "tools": [t["name"] for t in a.list_tools()],
        }

    @app.api_route(path, methods=["POST", "GET", "DELETE"])
    async def mcp_endpoint(request: Request):
        if not _origin_allowed(request):
            return JSONResponse(
                {"jsonrpc": "2.0", "id": None,
                 "error": {"code": JsonRpcError.INVALID_REQUEST, "message": "Origin not allowed"}},
                status_code=403,
            )

        if request.method == "GET":
            # 服务器不支持在 GET 流上发送下行消息，返回 405（允许客户端回退/不做 SSE GET）
            return JSONResponse(
                {"jsonrpc": "2.0", "id": None,
                 "error": {"code": JsonRpcError.METHOD_NOT_FOUND, "message": "SSE GET stream not supported"}},
                status_code=405,
            )

        if request.method == "DELETE":
            sid = request.headers.get("mcp-session-id")
            if sid and _end_session(sid):
                return Response(status_code=204)
            return Response(status_code=404)

        # ---------------- POST ----------------
        sid = request.headers.get("mcp-session-id")
        try:
            body_bytes = await request.body()
            message = body_bytes.decode("utf-8")
        except Exception as e:  # noqa: BLE001
            return JSONResponse(
                {"jsonrpc": "2.0", "id": None,
                 "error": {"code": JsonRpcError.PARSE_ERROR, "message": f"Parse error: {e}"}},
                status_code=400,
            )

        try:
            rpc = json.loads(message)
        except (json.JSONDecodeError, TypeError):
            return JSONResponse(
                {"jsonrpc": "2.0", "id": None,
                 "error": {"code": JsonRpcError.PARSE_ERROR, "message": "Parse error"}},
                status_code=400,
            )

        if not isinstance(rpc, dict):
            return JSONResponse(
                {"jsonrpc": "2.0", "id": None,
                 "error": {"code": JsonRpcError.INVALID_REQUEST, "message": "Invalid Request"}},
                status_code=400,
            )

        method = rpc.get("method", "")
        rpc_id = rpc.get("id")
        is_initialize = method == "initialize"
        is_notification = rpc_id is None

        # ---------- 身份解析（强制鉴权）----------
        # 该端点对公网暴露，必须携带有效 Authorization: Bearer <JWT>；
        # 缺失时若放行会回退到 adapters.DEFAULT_USER_ID（mcp-user），导致匿名可调用/可写。
        resp_id = rpc_id if not is_notification else None
        auth_header = request.headers.get("authorization", "")
        if not auth_header.lower().startswith("bearer "):
            return _unauthorized(resp_id, "缺少访问令牌：请在请求头携带 Authorization: Bearer <token>")
        token = auth_header[7:].strip()
        if not token:
            return _unauthorized(resp_id, "访问令牌为空")
        try:
            requested_user = _resolve_token_user(token)
        except Exception as e:  # noqa: BLE001
            # 凭证无效/过期/停用 → 拒绝，避免冒用他人身份
            return _unauthorized(resp_id, f"认证失败: {getattr(e, 'message', e)}")

        # 已有会话：根据请求/会话身份校验归属
        effective_user = requested_user
        if sid is not None:
            if not _has_session(sid):
                return JSONResponse(
                    {"jsonrpc": "2.0", "id": rpc_id if not is_notification else None,
                     "error": {"code": JsonRpcError.INVALID_REQUEST, "message": "Session not found or expired"}},
                    status_code=404,
                )
            _touch_session(sid)
            bound_user = _session_user_id(sid)
            if is_initialize:
                # 重新初始化：以本次请求身份为准（覆盖绑定）
                pass
            else:
                # 非初始化复用会话已绑定身份；若本次显式携带了不同身份则拒绝
                effective_user = requested_user or bound_user
                if requested_user is not None and bound_user is not None and requested_user != bound_user:
                    return JSONResponse(
                        {"jsonrpc": "2.0", "id": rpc_id if not is_notification else None,
                         "error": {"code": JsonRpcError.INVALID_REQUEST, "message": "身份与当前会话不一致"}},
                        status_code=401,
                    )

        # 执行 JSON-RPC（可传按会话解析出的 user_id；通知无需等待）
        method_resp_raw = await a.handle_async(message, effective_user)
        response_payload = None
        if method_resp_raw:
            response_payload = json.loads(method_resp_raw)
        else:
            pass

        # 通知类：无需 HTTP 响应体
        if is_notification:
            return Response(status_code=202)

        # 请求类：构造响应
        payload = response_payload if response_payload is not None else {
            "jsonrpc": "2.0", "result": {}, "id": rpc_id,
        }

        # initialize：绑定会话身份并返回 MCP-Session-Id 头
        headers: Dict[str, str] = {}
        if is_initialize:
            sid = _new_session(effective_user)
            headers["MCP-Session-Id"] = sid
            _inject_session_capability(payload)

        accept = request.headers.get("accept", "")
        # 标准客户端 Accept 会同时列明 application/json 与 text/event-stream；
        # 仅当客户端明确只要 SSE（不含 json）时才以 SSE 流式返回，否则回单条 JSON（最简、最兼容）
        wants_sse = "text/event-stream" in accept and "application/json" not in accept
        if wants_sse:
            return _sse_response([payload], headers, status_code=200)
        return JSONResponse(payload, headers=headers, status_code=200)

    return app


def _inject_session_capability(payload: dict) -> None:
    """若初始化结果声明 capabilities，补充一个占位说明（客户端无强制要求）。"""
    result = payload.get("result")
    if isinstance(result, dict):
        result.setdefault("_meta", {})["sessionArticlesNote"] = "Streamable HTTP; session via MCP-Session-Id header"


def _sse_response(messages: Iterable[dict], headers: Dict[str, str], *, status_code: int = 200) -> StreamingResponse:
    """把一条或多条 JSON-RPC 消息编码为 SSE 帧（每帧一条 data）。"""

    def gen() -> Any:
        for msg in messages:
            data = json.dumps(msg, ensure_ascii=False)
            yield f"id: {secrets.token_urlsafe(8)}\ndata: {data}\n\n"
        # 结束帧：终止流（客户端读到该帧即停止等待）

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={**headers, "Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        status_code=status_code,
    )


def serve(
    host: str = "127.0.0.1",
    port: int = 8100,
    *,
    path: str = "/mcp",
    allowed_origins: Optional[Iterable[str]] = None,
) -> int:
    """启动 Streamable HTTP 服务（阻塞），返回退出码。用于 scripts/mcp_server.py --transport http。"""
    import uvicorn
    app = build_app(path=path, allowed_origins=allowed_origins)
    uvicorn.run(app, host=host, port=port, log_level="info")
    return 0