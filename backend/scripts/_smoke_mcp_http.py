# -*- coding: utf-8 -*-
"""Streamable HTTP 传输冒烟测试（用 FastAPI TestClient，不起真实端口）
覆盖规范关键点：initialize 返回会话头、tools/list、tools/call、通知 202、会话缺失 404、DELETE 终止、Origin 403、GET 405、SSE 响应。
所有 POST 均需携带 Authorization: Bearer <JWT>（缺失 → 401）。
"""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

tmp_db = os.path.join(tempfile.gettempdir(), "oc_test_mcp_http.db")
if os.path.exists(tmp_db):
    os.remove(tmp_db)
os.environ.setdefault("AUTH_MODE", "jwt")
os.environ["DATABASE_URL"] = f"sqlite:///{tmp_db}"
os.environ.setdefault("SECRET_KEY", "testsecret123testsecret12345")

import json
from fastapi.testclient import TestClient
from app.core.database import Base, engine, SessionLocal
from app.models.user import User
import app.models  # noqa: F401
Base.metadata.create_all(bind=engine)
from app.core.auth import create_access_token
from app.mcp.http import build_app
from app.mcp.adapters import OfferCabinMcp

db = SessionLocal()
db.add(User(id="http-smoke-user", username="smoke", email="s@x.com",
            password_hash="x", token_version=0, is_active=True))
db.commit(); db.close()
TOKEN = create_access_token("http-smoke-user", 0)

app = build_app(path="/mcp", allowed_origins=["http://localhost:8888"])
client = TestClient(app)

H = {"Accept": "application/json, text/event-stream"}
AUTH = {"Authorization": f"Bearer {TOKEN}"}

def req(method="/mcp"):
    pass

results = []
def check(name, cond, extra=""):
    results.append((name, bool(cond), extra))
    print(("PASS" if cond else "FAIL"), "-", name, extra if not cond else "")

# 1. GET / 信息页
r = client.get("/")
check("GET / info", r.status_code == 200 and r.json().get("transport") == "streamable-http")

# 2. GET /mcp -> 405
r = client.get("/mcp", headers=H)
check("GET /mcp 405", r.status_code == 405, str(r.status_code))

# 2b. 匿名 POST -> 401（强制鉴权）
r = client.post("/mcp", headers=H, json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
check("anonymous POST 401", r.status_code == 401, str(r.status_code))

# 3. Origin 非法 -> 403
r = client.post("/mcp", headers={**H, **AUTH, "Origin": "http://evil.example"}, json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
check("bad Origin 403", r.status_code == 403, str(r.status_code))

# 4. Origin 合法放行（无会话初始化先）
r = client.post("/mcp", headers={**H, **AUTH, "Origin": "http://localhost:8888"},
                json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
check("good Origin ping", r.status_code == 200, f"{r.status_code} {r.text[:200]}")

# 5. initialize -> 分配会话
r = client.post("/mcp", headers={**H, **AUTH},
    json={"jsonrpc": "2.0", "id": 1, "method": "initialize",
          "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}})
sid = r.headers.get("mcp-session-id")
check("initialize 200 + Session-Id", r.status_code == 200 and bool(sid), f"{r.status_code} sid={sid}")
ini = r.json()
check("init result protocolVersion", ini.get("result", {}).get("protocolVersion") in ("2024-11-05", "2025-03-26"))
check("init serverInfo name", ini.get("result", {}).get("serverInfo", {}).get("name") == "offercabin")

# 6. 无会话头访问(非初始化) -> 400
r = client.post("/mcp", headers={**H, **AUTH, **({"": ""} if not sid else {})},
                json={"jsonrpc": "2.0", "id": 9, "method": "ping"})
# 注：无会话头时规范建议 400；本实现允许无会话的普通请求（无状态），先验证语义
check("no-session requMay ok (200)", r.status_code == 200, f"unexpected {r.status_code}")

# 7. 带会话头 initialize 通知 -> 202
r = client.post("/mcp", headers={**H, **AUTH, "MCP-Session-Id": sid},
                json={"jsonrpc": "2.0", "method": "notifications/initialized"})
check("InitializedNotification 202", r.status_code == 202, str(r.status_code))

# 8. 带会话工具调用
r = client.post("/mcp", headers={**H, **AUTH, "MCP-Session-Id": sid},
                json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
check("tools/list 200", r.status_code == 200 and len(r.json().get("result", {}).get("tools", [])) >= 20,
      f"{r.status_code} tools={len(r.json().get('result', {}).get('tools', []))}")

r = client.post("/mcp", headers={**H, **AUTH, "MCP-Session-Id": sid},
                json={"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                      "params": {"name": "get_dashboard_stats", "arguments": {}}})
res = r.json()
text = (res.get("result") or {}).get("content", [{}])[0].get("text", "") if isinstance(res.get("result"), dict) else str(res)
check("tools/call get_dashboard_stats", r.status_code == 200 and ("你还没有任何投递记录" in text or "total" in json.dumps(res)), f"{r.status_code} {json.dumps(res)[:150]}")

# 9. 不存在会话头 -> 404
r = client.post("/mcp", headers={**H, **AUTH, "MCP-Session-Id": "expired-nonsense"},
                json={"jsonrpc": "2.0", "id": 5, "method": "ping"})
check("expired session 404", r.status_code == 404, str(r.status_code))

# 10. 请求 SSE 响应
r = client.post("/mcp", headers={**H, **AUTH, "MCP-Session-Id": sid, "Accept": "text/event-stream"},
                json={"jsonrpc": "2.0", "id": 6, "method": "ping"})
check("SSE-streamed ping", r.status_code == 200 and r.headers.get("content-type", "").startswith("text/event-stream"), f"{r.status_code} {r.headers.get('content-type')}")
check("SSE contains data/id", "data:" in r.text and "jsonrpc" in r.text, r.text[:120])

# 11. 未知工具错误
r = client.post("/mcp", headers={**H, **AUTH, "MCP-Session-Id": sid},
                json={"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "no_such_tool", "arguments": {}}})
rr = r.json()
check("unknown tool isError", rr.get("result", {}).get("isError") is True, json.dumps(rr)[:150])

# 12. DELETE 终止会话
r = client.delete("/mcp", headers={**H, **AUTH, "MCP-Session-Id": sid})
check("DELETE terminate 204", r.status_code == 204, str(r.status_code))
# 终止后再访问 -> 404
r = client.post("/mcp", headers={**H, **AUTH, "MCP-Session-Id": sid},
                json={"jsonrpc": "2.0", "id": 8, "method": "ping"})
check("after DELETE 404", r.status_code == 404, str(r.status_code))

# 终端汇总
fails = [n for n, ok, _ in results if not ok]
print("=" * 50)
print(f"TOTAL {len(results)}  FAIL {len(fails)}", "ALL PASS" if not fails else fails)