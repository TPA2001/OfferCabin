# -*- coding: utf-8 -*-
"""方案A（JWT 多用户隔离）测试：真实 DB 造两个用户，验证会话级隔离 + 认证拒绝"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tempfile
tmp_db = os.path.join(tempfile.gettempdir(), "oc_test_mcp_auth.db")
if os.path.exists(tmp_db):
    os.remove(tmp_db)
os.environ.setdefault("AUTH_MODE", "jwt")
os.environ["DATABASE_URL"] = f"sqlite:///{tmp_db}"

import asyncio, json
from app.core.database import Base, engine, SessionLocal
import app.models  # noqa: F401
from app.models.user import User  # 导入 user 使 users 表注册到 metadata
Base.metadata.create_all(bind=engine)
from sqlalchemy import inspect
print("Engine DB:", engine.url, "| tables:", sorted(inspect(engine).get_table_names()))
from fastapi.testclient import TestClient

from app.mcp.http import build_app
from app.core.auth import create_access_token
from app.models.user import User

# 造两个用户
db = SessionLocal()
u_a = User(id="test-user-a", username="alice", email="a@x.com", password_hash="x", token_version=0, is_active=True)
u_b = User(id="test-user-b", username="bob", email="b@x.com", password_hash="x", token_version=0, is_active=True)
db.add_all([u_a, u_b]); db.commit()
token_a = create_access_token("test-user-a", 0)
token_b = create_access_token("test-user-b", 0)
db.close()

H = {"Accept": "application/json, text/event-stream"}
client = TestClient(build_app())
res = []
def check(name, cond, extra=""):
    res.append((name, cond)); print(("PASS" if cond else "FAIL"), "-", name, ("" if cond else extra))

def init(headers):
    r = client.post("/mcp", headers={**H, **headers},
        json={"jsonrpc":"2.0","id":1,"method":"initialize",
              "params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"t","version":"1"}}})
    return r, r.headers.get("mcp-session-id")

# 1. 带 token A 初始化 -> 绑定 A
r, sid_a = init({"Authorization": f"Bearer {token_a}"})
check("token A init 200+SID", r.status_code == 200 and bool(sid_a), f"{r.status_code}")

# 2. 用 A 会话查 dashboard（返回 A 的 0 投递）
r = client.post("/mcp", headers={**H, "MCP-Session-Id": sid_a},
    json={"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"get_dashboard_stats","arguments":{}}})
txt = (r.json().get("result") or {}).get("content",[{}])[0].get("text","") if isinstance(r.json().get("result"),dict) else ""
check("A session get_dashboard_stats 200", r.status_code==200 and "total" in json.dumps(r.json()).lower(), json.dumps(r.json())[:120])

# 3. 带 token B 初始化 -> 绑定 B
r, sid_b = init({"Authorization": f"Bearer {token_b}"})
check("token B init 200+SID", r.status_code == 200 and bool(sid_b))

# 4. A 会话不能用 B 的 token（身份不一致 -> 401）
r = client.post("/mcp", headers={**H, "MCP-Session-Id": sid_a, "Authorization": f"Bearer {token_b}"},
    json={"jsonrpc":"2.0","id":3,"method":"ping"})
check("A session + B token rejected 401", r.status_code == 401, f"{r.status_code} {r.text[:120]}")

# 5. 无效 token 初始化 -> 401
r = client.post("/mcp", headers={**H, "Authorization": "Bearer not.a.real.token"},
    json={"jsonrpc":"2.0","id":4,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"t","version":"1"}}})
check("invalid token init rejected 401", r.status_code == 401, f"{r.status_code} {r.text[:120]}")

# 6. 匿名(无token)仍可初始化（宽松模式）
r, sid_anon = init({})
check("anonymous init 200 (loose mode)", r.status_code == 200 and bool(sid_anon), f"{r.status_code}")

# 7. 匿名会话调用不受身份冲突影响
r = client.post("/mcp", headers={**H, "MCP-Session-Id": sid_anon},
    json={"jsonrpc":"2.0","id":5,"method":"tools/call","params":{"name":"get_dashboard_stats","arguments":{}}})
check("anon session call ok", r.status_code == 200, f"{r.status_code}")

# 8. A 会话的 user_id 被正确注入（A 与 anon dashboard 不同用户，验证用户级隔离路径不报错）
r_a = client.post("/mcp", headers={**H, "MCP-Session-Id": sid_a},
    json={"jsonrpc":"2.0","id":6,"method":"tools/call","params":{"name":"get_dashboard_stats","arguments":{}}})
r_anon = client.post("/mcp", headers={**H, "MCP-Session-Id": sid_anon},
    json={"jsonrpc":"2.0","id":7,"method":"tools/call","params":{"name":"get_dashboard_stats","arguments":{}}})
check("A vs anon isolated calls both 200", r_a.status_code==200 and r_anon.status_code==200, f"{r_a.status_code}/{r_anon.status_code}")

fails = [n for n, ok in res if not ok]
print("="*50); print(f"TOTAL {len(res)} FAIL {len(fails)}", "ALL PASS" if not fails else fails)