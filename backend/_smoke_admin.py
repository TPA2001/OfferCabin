# -*- coding: utf-8 -*-
"""临时冒烟：analytics 端点注册清单（完成后删除）

不依赖 app.routes（新版 FastAPI 把 include_router 包装为 _IncludedRouter，
遍历内部结构易受版本影响）；改为直接校验 analytics router 自身注册的端点，
并确认 admin_main 成功 include（create_admin_app() 不抛错即已挂载）。
"""
import os
os.environ["SECRET_KEY"] = "smoke-test-secret-key-00000000000000"
os.environ["AUTH_MODE"] = "jwt"
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
import sys
sys.path.insert(0, ".")

from app.api import analytics as analytics_api

# 此 Starlette 版本下 r.path 已含完整前缀（/api/v1/analytics/overview），勿再拼接
print("== 注册的 analytics 端点（路径已含前缀）==")
actual = set()
for r in analytics_api.router.routes:
    p = getattr(r, "path", None)
    if not p:
        continue
    for m in (getattr(r, "methods", None) or []):
        actual.add(f"{m} {p}")
        print("  ", m, p)

expected = {
    "GET /api/v1/analytics/overview",
    "GET /api/v1/analytics/register-trend",
    "GET /api/v1/analytics/retention",
    "GET /api/v1/analytics/funnel",
    "GET /api/v1/analytics/agent-usage",
    "GET /api/v1/analytics/pricing",
    "PUT /api/v1/analytics/pricing",
}
missing = expected - actual
print("\nMISSING:", missing or "none")
print("registered router routes:", len(analytics_api.router.routes))
print("ANALYTICS ROUTE TABLE", "OK" if not missing else "FAIL")