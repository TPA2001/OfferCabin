# -*- coding: utf-8 -*-
"""临时冒烟：运营报表口径 + 单价配置（完成后删除）"""
import os
os.environ["SECRET_KEY"] = "smoke-test-secret-key-00000000000000"
os.environ["AUTH_MODE"] = "jwt"
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["ANALYTICS_RETENTION_DAYS"] = "30"
import sys, datetime as dt
sys.path.insert(0, ".")

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, engine, SessionLocal
from app.models.analytics import UserEvent, WeeklyMetric
from app.models.user import User
from app.models.profile import Profile
from app.models.application import Application, AgentSession
from app.features import ops_analytics as svc
from app.core import pricing

# 用临时单价文件，避免污染真实 data/model_pricing.json（PRICING_PATH 为模块常量，测试改写）
import tempfile, pathlib
_tmp = pathlib.Path(tempfile.gettempdir()) / "smoke_model_pricing.json"
if _tmp.exists():
    _tmp.unlink()
pricing.PRICING_PATH = _tmp

# 建表
Base.metadata.create_all(bind=engine)
db = SessionLocal()

now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)

def mk_user(i, days_ago):
    u = User(id=f"u{i}", username=f"user{i}", email=f"u{i}@x.com",
             password_hash="x", token_version=0, is_active=True,
             created_at=now - dt.timedelta(days=days_ago))
    db.add(u); db.flush(); return u

def ev(user_id, event_type, days_ago, model=None, pt=0, ct=0):
    db.add(UserEvent(id=f"ev{user_id}{event_type}{days_ago}", event_type=event_type,
        user_id=user_id, agent_model=model, prompt_tokens=pt, completion_tokens=ct,
        occurred_at=now - dt.timedelta(days=days_ago, hours=2)))
    db.flush()

# 种子：5 个用户，跨 3 周；含画像/投递/Agent/活跃
for i in range(5):
    mk_user(i, 40 - i)   # 注册时间错开
# 画像
for i in range(4):
    db.add(Profile(id=f"p{i}", user_id=f"u{i}"))
# 投递
for i in range(3):
    db.add(Application(id=f"a{i}", user_id=f"u{i}", company=f"co{i}", position="SWE"))
# Agent 会话
for i in range(2):
    db.add(AgentSession(id=f"s{i}", user_id=f"u{i}", messages="[]"))
# 活跃事件（近 30 天日粒度 + 3+ 天前各周）+ agent_call
for i in range(5):
    ev(f"u{i}", "active", 0)   # 今天活跃 → 计入 DAU（24h 窗口）
    ev(f"u{i}", "active", 8)
for i in range(2):
    ev(f"u{i}", "agent_call", 2, model="glm-4.5", pt=1000, ct=2000)
    ev(f"u{i}", "agent_call", 3, model="mock-gpt", pt=500, ct=500)
# 周汇总（长期保留表）— 支撑周粒度活跃趋势 + 留存 Cohort
for wk, users in [(dt.date(2026, 8, 31), [f"u{i}" for i in range(5)]),
                  (dt.date(2026, 9, 7), [f"u{i}" for i in range(5)])]:
    for uid in users:
        db.add(WeeklyMetric(week_start=wk, user_id=uid,
                            active_dates=[wk.isoformat()], agent_calls=0, agent_tokens=0))
db.commit()

# ===== 运行全部报表 =====
print("== overview ==")
ov = svc.get_overview(db, 30)
assert ov["granularity"] == "daily", ov["granularity"]
print("  DAU/WAU/new/7d-ret:", ov["kpi"])
assert ov["kpi"]["dau"] == 5, ov["kpi"]["dau"]
assert ov["kpi"]["new_users"] <= 5

print("== overview(90d, weekly granularity) ==")
ovw = svc.get_overview(db, 90)
print("  granularity:", ovw["granularity"], "points:", len(ovw["active_trend"]))
assert ovw["granularity"] == "weekly"
assert ovw["active_trend"] and len(ovw["active_trend"]) >= 1, ovw["active_trend"]

print("== register trend ==")
rt = svc.get_register_trend(db, 30)
print("  points:", len(rt), "sample:", rt[:2])

print("== retention cohorts ==")
rc = svc.get_retention_cohorts(db, weeks=12, max_offset=6)
print("  cohorts:", len(rc["cohorts"]))
some_nonzero = False
for c in rc["cohorts"]:
    print("   ", c["week_start"], "users", c["users"], "rates", [r["rate"] for r in c["rates"]])
    some_nonzero = some_nonzero or any((r["rate"] or 0) > 0 for r in c["rates"])
assert len(rc["cohorts"]) == 2
assert some_nonzero, "留存应命中周汇总活跃数据"

print("== funnel ==")
fn = svc.get_user_funnel(db, 30)
for st in fn["funnel"]:
    print("   ", st["label"], st["count"], "prev_rate", st.get("prev_rate"))
# 冷启动回退全量口径 → 各阶段须一致递减（5 注册 / 4 画像 / 3 投递 / 2 Agent）
assert [s["count"] for s in fn["funnel"][:4]] == [5, 4, 3, 2], [s["count"] for s in fn["funnel"][:4]]
assert fn["funnel"][1]["prev_rate"] == 80.0
assert fn["funnel"][3]["prev_rate"] == 66.7

print("== agent usage ==")
au = svc.get_agent_usage(db, 30, top_n=5)
print("   total_calls:", au["total_calls"], "tokens:", au["total_tokens"], "cost:", au["total_cost"])
for m in au["by_model"]:
    print("     model", m["model"], "calls", m["calls"], "cost", m["cost"])
assert au["total_calls"] == 4
assert au["cost_is_estimate"] is True
# mock 模型计零成本：总成本仅来自 glm-4.5
assert au["total_cost"] > 0

print("== pricing ==")
p = pricing.get_pricing_for_api()
print("   currency:", p["currency"], "items:", len(p["items"]), "fallback:", p["fallback"])
assert "glm-4.5" in [it["model"] for it in p["items"]]
est = pricing.estimate_cost("glm-4.5", 1_000_000, 1_000_000)
print("   estimate 1M+1M glm-4.5:", est["cost"])
assert est["cost"] == 13.0, est["cost"]
out = pricing.update_pricing([{"model": "x-model", "prompt": 1.0, "completion": 2.0}], currency="CNY")
assert "x-model" in [it["model"] for it in out["items"]]
print("   update_pricing full-replace OK, items:", len(out["items"]))

print("\nALL OPS SMOKE OK")