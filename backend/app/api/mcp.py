"""MCP 远程接入导出 API

为用户生成一份【已内置本人 Authorization 令牌】的 MCP 配置 JSON，
方便在 Trae / Claude Desktop 等支持 MCP 的客户端中直接粘贴使用。

设计要点：
- 仅登录用户可调用（get_current_user），且只为自己签发令牌，不做跨用户操作；
- 令牌与主站共用同一 SECRET_KEY 与 token_version 校验，MCP 服务端可直接验签识别用户；
- 每次导出都新签一个专用令牌（默认 30 天），过期或改密后旧令牌失效，需重新导出。
"""

import logging
import os
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.auth import create_access_token, get_current_user
from app.core.database import get_db
from app.core.response import ok, NotFoundError

logger = logging.getLogger("offercabin.api.mcp")

router = APIRouter(prefix="/api/v1/mcp", tags=["mcp"])

# 兼容既有部署：优先环境变量，回退默认值，避免改动 config.py 破坏镜像基线
_MCP_PUBLIC_URL = os.getenv("MCP_PUBLIC_URL", "http://8.159.128.153:8100/mcp")
try:
    _MCP_TOKEN_TTL_HOURS = int(os.getenv("MCP_TOKEN_TTL_HOURS", "720"))
except ValueError:
    _MCP_TOKEN_TTL_HOURS = 720


@router.get("/config")
async def get_mcp_config(
    user_id: str = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """导出当前用户的 MCP 配置（含 Authorization 令牌）"""
    from app.models.user import User

    user = db.get(User, user_id)
    if user is None:
        raise NotFoundError("账号不存在")

    token = create_access_token(user.id, user.token_version, ttl_hours=_MCP_TOKEN_TTL_HOURS)
    url = _MCP_PUBLIC_URL
    expires = datetime.now(timezone.utc) + timedelta(hours=_MCP_TOKEN_TTL_HOURS)

    config = {
        "mcpServers": {
            "offercabin": {
                "url": url,
                "headers": {"Authorization": f"Bearer {token}"},
            }
        }
    }

    return ok(
        {
            "server": "offercabin",
            "url": url,
            "token": token,
            "config": config,
            "token_ttl_hours": _MCP_TOKEN_TTL_HOURS,
            "expires_at": expires.isoformat(),
        },
        message="获取 MCP 配置成功",
    )