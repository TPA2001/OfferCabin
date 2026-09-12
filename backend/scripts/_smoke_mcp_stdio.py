# -*- coding: utf-8 -*-
"""MCP stdio 传输冒烟测试：启动子进程，发送 JSON-RPC，验证握手 + 工具调用"""
import json
import subprocess
import sys
import os

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
script = os.path.join(BACKEND, "scripts", "mcp_server.py")

# 按 MCP 客户端惯例，第一行写 initialize，再发后续请求
requests = [
    {"jsonrpc": "2.0", "id": 1, "method": "initialize",
     "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                "clientInfo": {"name": "smoke", "version": "1.0"}}},
    {"jsonrpc": "2.0", "method": "notifications/initialized"},
    {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
    {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
     "params": {"name": "get_dashboard_stats", "arguments": {}}},
    {"jsonrpc": "2.0", "id": 4, "method": "ping"},
]

payload = "\n".join(json.dumps(r, ensure_ascii=False) for r in requests) + "\n"

env = dict(os.environ)
env.setdefault("MCP_USER_ID", "mcp-user")

proc = subprocess.Popen(
    [sys.executable, script, "--transport", "stdio"],
    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    text=True, env=env, cwd=BACKEND,
)
try:
    out, err = proc.communicate(payload, timeout=30)
except subprocess.TimeoutExpired:
    proc.kill()
    out, err = proc.communicate()
    print("TIMEOUT")
    print("STDERR:", err)
    sys.exit(1)

print("EXIT:", proc.returncode)
print("=" * 60)
print("STDOUT (JSON-RPC 响应行):")
for line in out.splitlines():
    if not line.strip():
        continue
    try:
        obj = json.loads(line)
        method = obj.get("method", "")
        rid = obj.get("id")
        if method == "tools/list":
            names = [t["name"] for t in obj.get("result", {}).get("tools", [])]
            print(f"[tools/list id={rid}] {len(names)} 个工具: {', '.join(names[:8])}...")
        elif rid == 3:
            r = obj.get("result")
            if isinstance(r, dict):
                content = r.get("content")
                txt = content[0].get("text", "")[:300] if content else "EMPTY"
            else:
                txt = str(r)[:300]
            print(f"[tools/call get_dashboard_stats id={rid}] {txt}")
        else:
            print(json.dumps(obj, ensure_ascii=False)[:400])
    except Exception as e:
        print("PARSE-ERR:", e, "| raw:", line[:200])

print("=" * 60)
print("STDERR (诊断日志):")
for line in err.splitlines():
    if "未配置 Agent LLM" in line or "Mock" in line:
        continue
    print(" ", line)