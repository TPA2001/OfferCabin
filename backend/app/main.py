"""
OfferCabin Backend Application
求职投递看板（多用户账号版）：投递管理 + 画像 + 日志 + Agent
"""

import os
import logging
from datetime import datetime, timezone

# 加载 .env 文件中的环境变量（本地开发用；生产环境由进程环境注入）
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from fastapi import FastAPI, Request, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.core.database import engine, Base, SessionLocal
from app.core.response import (
    APIError, business_code_for_http, ok as ok_response,
)
from app.core.security_middleware import SecurityHeadersMiddleware
from app.core.config import settings as app_settings
from app.api import auth, profile, agent, applications, journal, settings, community, analytics, mcp
from app.api import mail as mail_api
from app.api import practice as practice_api

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S"
)
logger = logging.getLogger("offercabin")

# === 启动时校验鉴权配置（jwt 多用户 / open 本地单用户）===
from app.core.auth import validate_auth_config, AUTH_MODE
_auth_warnings = validate_auth_config()
for w in _auth_warnings:
    logger.warning(f"[安全警告] {w}")

# Create database tables
from app.models.profile import Profile           # noqa: F401
from app.models.application import Application, AgentSession  # noqa: F401
from app.models.user import User                  # noqa: F401
from app.models.memory import UserMemory, ProfileSnapshot  # noqa: F401
from app.models.community import (                # noqa: F401
    CommunityPost,
    PostComment,
    CommunityJobShare,
    UserReaction,
    ContentReport,
)
from app.models.analytics import UserEvent, WeeklyMetric  # noqa: F401 (运营分析双表)
from app.models.subscription import (            # noqa: F401 (订阅与计费)
    RedemptionCode,
    RedemptionUse,
    UserUsageDaily,
)
from app.models.mail import EmailAccount, EmailMessage  # noqa: F401 (邮箱中心双表)
from app.models.practice import Question, PracticeRecord  # noqa: F401 (刷题练习双表)
Base.metadata.create_all(bind=engine)
logger.info("Database tables created")

# === 泛化自动迁移：比对 models 与 DB schema，自动补齐缺失列 ===
# 用户更新版本后直接重启即可，旧数据库自动升级（迁移前自动 JSON 备份，绝不丢数据）
from app.core.migrations import auto_migrate
auto_migrate(engine, Base.metadata)


# Create FastAPI app
# 生产环境默认关闭 API 文档（/docs、/redoc、/openapi.json），避免接口结构外泄；
# 本地调试可用 ENABLE_API_DOCS=1 打开。
_docs_enabled = os.getenv("ENABLE_API_DOCS", "").strip().lower() in ("1", "true", "yes")
app = FastAPI(
    title="OfferCabin",
    description="Job Application Management System",
    version="0.0.2",
    docs_url="/docs" if _docs_enabled else None,
    redoc_url="/redoc" if _docs_enabled else None,
    openapi_url="/openapi.json" if _docs_enabled else None,
)

# CORS middleware
# 通过环境变量 CORS_ORIGINS 配置允许的来源（逗号分隔），默认放开常见本地开发端口
_default_origins = "http://localhost:3000,http://127.0.0.1:3000,http://localhost:5173,http://127.0.0.1:5173,http://localhost:8000,http://127.0.0.1:8000"
_cors_env = os.getenv("CORS_ORIGINS", _default_origins)
allow_origins = [o.strip() for o in _cors_env.split(",") if o.strip()]
# 允许在开发环境用通配符，此时必须关闭 credentials
allow_credentials = "*" not in allow_origins

# 生产环境安全检查：内测模式 + 通配 CORS = 完全公开
if "*" in allow_origins:
    logger.warning(
        "[安全警告] 内测模式 + CORS=* 意味着 API 完全无鉴权且允许任意来源访问，"
        "仅适用于本地/内测环境。正式发布请配置具体的 CORS_ORIGINS。"
    )

app.add_middleware(
    CORSMiddleware,
    allow_origins=allow_origins,
    allow_credentials=allow_credentials,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 安全响应头（nosniff / 防点击劫持 / Referrer / HSTS）
app.add_middleware(SecurityHeadersMiddleware)

# Register routers
app.include_router(auth.router)            # 账号：注册/登录/改密/找回密码（公开）
app.include_router(profile.router)
app.include_router(agent.router)
app.include_router(applications.router)
app.include_router(journal.router)
app.include_router(settings.router)
app.include_router(community.router)   # 社区 + 岗位分享（全站共享 UGC）
app.include_router(mcp.router)         # MCP 远程接入配置导出
app.include_router(mail_api.router)    # 邮箱中心：绑定/同步/邮件智能识别
app.include_router(practice_api.router)  # 刷题练习：北森题库/作答判分/错题本


# === 邮箱每日定时同步（北京时间 08:10）===
import asyncio  # noqa: E402

_mail_scheduler_task: asyncio.Task = None  # type: ignore[assignment]


async def _mail_daily_loop() -> None:
    from datetime import timedelta as _td
    from app.core.mail_service import sync_all_due, PLAN_LIMITS

    bj_tz = timezone(_td(hours=8))
    while True:
        try:
            now = datetime.now(bj_tz)
            target = now.replace(hour=8, minute=10, second=0, microsecond=0)
            if target <= now:
                target += _td(days=1)
            await asyncio.sleep((target - now).total_seconds())
        except asyncio.CancelledError:
            raise
        try:
            db = SessionLocal()
            try:
                stats = await sync_all_due(db, PLAN_LIMITS["pro"]["fetch_limit"],
                                           PLAN_LIMITS["pro"]["since_days"])
                logger.info("邮箱每日同步完成: %s 个账户, 结果=%s",
                            len(stats), [(r.get("email"), r.get("new")) for r in stats])
            finally:
                db.close()
        except Exception as e:
            logger.warning("邮箱每日同步异常: %s", e)


@app.on_event("startup")
async def _start_mail_scheduler() -> None:
    global _mail_scheduler_task
    _mail_scheduler_task = asyncio.create_task(_mail_daily_loop())


@app.on_event("shutdown")
async def _stop_mail_scheduler() -> None:
    if _mail_scheduler_task:
        _mail_scheduler_task.cancel()


# === 全局异常处理器：统一错误响应信封 ===
# 所有错误响应都遵循 {"code": <非0>, "message": "...", "detail": ...} 格式
# 业务码与 HTTP 状态码对齐（业务码 = HTTP × 100）

@app.exception_handler(APIError)
async def api_error_handler(request: Request, exc: APIError):
    """业务 APIError → 统一信封"""
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "code": exc.code,
            "message": exc.message,
            "detail": exc.detail,
        },
        headers=getattr(exc, "headers", None),
    )


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    """普通 HTTPException（含未走 APIError 的旧代码）→ 统一信封

    将 detail 字符串映射为 message，业务码由 HTTP 状态码反推。
    """
    code = business_code_for_http(exc.status_code)
    # exc.detail 可能是字符串，也可能是 dict（FastAPI 内部用法）
    if isinstance(exc.detail, dict):
        message = exc.detail.get("message") or exc.detail.get("detail") or "请求错误"
        detail = exc.detail
    else:
        message = str(exc.detail) if exc.detail else "请求错误"
        detail = None
    return JSONResponse(
        status_code=exc.status_code,
        content={"code": code, "message": message, "detail": detail},
        headers=getattr(exc, "headers", None),
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    """请求参数校验失败 → 42200 + 字段错误列表"""
    return JSONResponse(
        status_code=422,
        content={
            "code": 42200,
            "message": "请求参数校验失败",
            "detail": exc.errors(),
        },
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    """未捕获异常 → 50000，避免向前端暴露内部堆栈"""
    logger.exception(f"未捕获异常 [{request.method} {request.url.path}]: {exc}")
    return JSONResponse(
        status_code=500,
        content={
            "code": 50000,
            "message": "服务器内部错误，请稍后重试或联系管理员",
            "detail": None,  # 不向客户端暴露异常详情
        },
    )


# 根路由 / 由文件末尾 StaticFiles 挂载接管（返回前端 index.html），不再返回 API 欢迎页


@app.get("/health")
async def health():
    """真实健康检查：探测数据库连接可用性"""
    from sqlalchemy import text
    db_status = "connected"
    db_error = None
    try:
        db = SessionLocal()
        try:
            db.execute(text("SELECT 1"))
        finally:
            db.close()
    except Exception as e:
        db_status = "disconnected"
        db_error = str(e)

    # LLM provider 可用性（不实际调用，只检查配置）
    llm_status = "unknown"
    llm_configured = False
    mock_mode = False
    model_info = {}
    try:
        from app.core.llm import get_default_provider
        from app.core.config_store import get_masked_config
        provider = get_default_provider()
        llm_status = provider.name
        cfg = get_masked_config()
        agent = cfg.get("agent", {}) or {}
        llm_configured = bool(agent.get("configured"))
        mock_mode = llm_status == "mock" or cfg.get("mock_fallback", False)
        model_info = {
            "provider": agent.get("provider", ""),
            "model": agent.get("model", ""),
            "type": agent.get("provider", ""),
        }
    except Exception as e:
        llm_status = f"error: {type(e).__name__}"

    healthy = db_status == "connected"
    return {
        "status": "healthy" if healthy else "unhealthy",
        "version": f"v{app_settings.app_version}",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "llm_configured": llm_configured,
        "llm_ready": llm_configured,
        "mock_mode": mock_mode,
        "model_info": model_info,
        "services": {
            "database": db_status,
            "database_error": db_error,
            "llm_provider": llm_status,
            "auth_mode": AUTH_MODE,
        },
    }


# === 前端静态文件挂载（必须在所有 API 路由之后注册，最后匹配）===
# 开发模式：服务项目根 frontend/web/；打包模式：服务 _MEIPASS/frontend/web/
from pathlib import Path as _Path
from fastapi.staticfiles import StaticFiles as _StaticFiles
from app.core.paths import static_dir as _static_dir

_static_path = str(_static_dir())
if _Path(_static_path).exists():
    app.mount("/", _StaticFiles(directory=_static_path, html=True), name="frontend")
    logger.info(f"前端静态文件已挂载：{_static_path}")
else:
    logger.warning(f"前端静态目录不存在，跳过挂载：{_static_path}")