# -*- coding: utf-8 -*-
"""MCP 导出功能冒烟测试：
1) /api/v1/mcp/config 登录后可拿到含 Authorization 的配置
2) 导出的令牌能直接在 MCP (Streamable HTTP) 上完成 initialize 并调用工具
3) 未登录访问 config -> 401
"""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

tmp_db = os.path.join(tempfile.gettempdir(), "oc_test_mcp_export.db")
if os.path.exists(tmp_db):
    os.remove(tmp_db)
os.environ.setdefault("AUTH_MODE", "jwt")
os.environ["DATABASE_URL"] = f"sqlite:///{tmp_db}"
os.environ["SECRET_KEY"] = "testsecret123testsecret12345"  # 主站与 MCP 必须同一把密钥
os.environ["ANALYTICS_ENABLED"] = "false"

import json
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.database import Base, engine, SessionLocal
from app.models.user import User  # 导入 user 使 users 表注册到 metadata
import app.models  # noqa: F401
Base.metadata.create_all(bind=engine)

from app.core.auth import create_access_token
from app.api import mcp as mcp_api
from app.mcp.http import build_app

# 造一个用户
db = SessionLocal()
u = User(id="export-user-1", username="exporter", email="e@x.com", password_hash="x", token_version=0, is_active=True)
db.add(u); db.commit()
login_token = create_access_token(u.id, 0)
db.close()

# 配置导出 app（仅挂 mcp 路由）+ 真实 MCP http app
conf_app = FastAPI()
conf_app.include_router(mcp_api.router)
cc = TestClient(conf_app)
mc = TestClient(build_app())

check_res = []
def check(name, cond, extra=""):
    check_res.append(cond)
    print(("PASS" if cond else "FAIL"), "-", name, ("" if cond else extra))

# 1. 未登录 -> 401
r = cc.get("/api/v1/mcp/config")
check("config without token -> 401/403", r.status_code in (401, 403), f"{r.status_code} {r.text[:120]}")

# 2. 登录获取配置
H = {"Accept": "application/json, text/event-stream"}
r = cc.get("/api/v1/mcp/config", headers={"Authorization": f"Bearer {login_token}"})
body = r.json()
data = body.get("data") or {}
cfg = data.get("config") or {}
server_cfg = (cfg.get("mcpServers") or {}).get("offercabin") or {}
auth_hdr = (server_cfg.get("headers") or {}).get("Authorization", "")
exported_token = auth_hdr.replace("Bearer ", "") if auth_hdr.startswith("Bearer ") else ""
check("config with token -> 200 + config", r.status_code == 200 and bool(server_cfg.get("url")), f"{r.status_code}")
check("config has Authorization Bearer", bool(auth_hdr.startswith("Bearer ")), f"{auth_hdr[:24]}...")
check("url points to /mcp", str(server_cfg.get("url", "")).endswith("/mcp"), server_cfg.get("url", ""))
check("exported token is real jwt", len(exported_token.split(".")) == 3)

# 3. 导出的令牌用于 MCP initialize -> 200 + SID
r = mc.post("/mcp", headers={**H, "Authorization": f"Bearer {exported_token}"},
    json={"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"t","version":"1"}}})
sid = r.headers.get("mcp-session-id")
check("exported token MCP initialize 200+SID", r.status_code == 200 and bool(sid), f"{r.status_code}")

# 4. 用该会话调用工具
r = mc.post("/mcp", headers={**H, "MCP-Session-Id": sid},
    json={"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"get_dashboard_stats","arguments":{}}})
txt = json.dumps(r.json()).lower()
check("exported token session call tool", r.status_code == 200 and "total" in txt, f"{r.status_code} {json.dumps(r.json())[:120]}")

print("\n结果:", ("全部通过" if all(check_res) else "存在失败项"))