"""
订阅与计费体系测试

覆盖：
- 订阅档位判定（free / pro / 到期回退）
- 配额检查与扣减（配额内 / 扣积分 / 拒绝 40310）
- 兑换码生成约束
- 兑换流程（pro 天数 / 积分 / 过期 / 重复兑换 / 用完）
- 用户端点（/settings/plan、/settings/redeem）
- 管理端点（/admin/codes 生成与列表，普通用户 403）
"""

import pytest
from datetime import datetime, timedelta

from app.core.auth import hash_password
from app.models.user import User
from app.core.subscription import (
    get_plan,
    check_and_consume,
    generate_codes,
    redeem_code,
    QuotaExceeded,
    KIND_PRO_DAYS,
    KIND_CREDITS,
    FREE_DAILY_AGENT,
    CREDITS_COST_RESUME,
)
from app.models.subscription import RedemptionCode, RedemptionUse, UserUsageDaily


# ============ fixtures ============

@pytest.fixture
def client_user(db_session):
    """与 client fixture 覆盖的 user_id（test-user-001）对应的真实用户行"""
    u = User(
        id="test-user-001",
        username="clientuser",
        email="clientuser@test.com",
        password_hash=hash_password("Pass1234"),
    )
    db_session.add(u)
    db_session.commit()
    return u

@pytest.fixture
def free_user(db_session):
    from tests.conftest import _make_user
    return _make_user(db_session, "subuser01")


@pytest.fixture
def pro_user(db_session):
    from tests.conftest import _make_user
    u = _make_user(db_session, "subpro01")
    u.plan = "pro"
    u.plan_expires_at = datetime.utcnow() + timedelta(days=30)
    db_session.commit()
    return u


@pytest.fixture
def expired_pro_user(db_session):
    from tests.conftest import _make_user
    u = _make_user(db_session, "subexp01")
    u.plan = "pro"
    u.plan_expires_at = datetime.utcnow() - timedelta(days=1)
    db_session.commit()
    return u


@pytest.fixture
def admin(db_session):
    from tests.conftest import _make_user
    return _make_user(db_session, "subadmin", role="admin")


# ============ 档位判定 ============

class TestPlanDetection:
    def test_free_default(self, free_user):
        assert get_plan(free_user) == "free"

    def test_pro_active(self, pro_user):
        assert get_plan(pro_user) == "pro"

    def test_pro_expired_falls_back_to_free(self, expired_pro_user):
        assert get_plan(expired_pro_user) == "free"


# ============ 配额检查 ============

class TestQuota:
    def test_free_agent_within_limit(self, db_session, free_user):
        for _ in range(FREE_DAILY_AGENT):
            r = check_and_consume(db_session, free_user, "agent_message")
            assert r["consumed"] == "quota"
        db_session.commit()

    def test_free_agent_over_limit_raises_40310(self, db_session, free_user):
        for _ in range(FREE_DAILY_AGENT):
            check_and_consume(db_session, free_user, "agent_message")
        with pytest.raises(QuotaExceeded) as ei:
            check_and_consume(db_session, free_user, "agent_message")
        assert ei.value.code == 40310
        assert ei.value.detail["plan"] == "free"

    def test_fallback_to_credits(self, db_session, free_user):
        for _ in range(FREE_DAILY_AGENT):
            check_and_consume(db_session, free_user, "agent_message")
        free_user.ai_credits = 3
        db_session.commit()
        # 超限后扣积分，连续 3 次成功，第 4 次拒绝
        for i in range(3):
            r = check_and_consume(db_session, free_user, "agent_message")
            assert r["consumed"] == "credits"
        assert free_user.ai_credits == 0
        with pytest.raises(QuotaExceeded):
            check_and_consume(db_session, free_user, "agent_message")

    def test_resume_parse_credit_cost(self, db_session, free_user):
        r = check_and_consume(db_session, free_user, "resume_parse")
        assert r["consumed"] == "quota"
        free_user.ai_credits = CREDITS_COST_RESUME
        db_session.commit()
        r = check_and_consume(db_session, free_user, "resume_parse")
        assert r["consumed"] == "credits"
        assert free_user.ai_credits == 0

    def test_pro_higher_limit(self, db_session, pro_user):
        r = check_and_consume(db_session, pro_user, "agent_message")
        assert r["plan"] == "pro"
        assert r["limit"] > FREE_DAILY_AGENT

    def test_usage_row_created(self, db_session, free_user):
        check_and_consume(db_session, free_user, "agent_message")
        row = (
            db_session.query(UserUsageDaily)
            .filter(UserUsageDaily.user_id == free_user.id)
            .first()
        )
        assert row is not None and row.agent_messages == 1


# ============ 兑换码生成 ============

class TestGenerateCodes:
    def test_generate_and_uniqueness(self, db_session, admin):
        codes = generate_codes(db_session, admin_id=admin.id, kind=KIND_PRO_DAYS,
                               value=90, count=5)
        assert len(codes) == 5 and len(set(codes)) == 5
        assert all(c.startswith("OC-") for c in codes)
        rows = db_session.query(RedemptionCode).all()
        assert len(rows) == 5

    def test_invalid_kind(self, db_session, admin):
        with pytest.raises(ValueError):
            generate_codes(db_session, admin_id=admin.id, kind="vip", value=1, count=1)

    def test_count_capped(self, db_session, admin):
        with pytest.raises(ValueError):
            generate_codes(db_session, admin_id=admin.id, kind=KIND_CREDITS,
                           value=10, count=501)


# ============ 兑换流程 ============

class TestRedeem:
    def _make_code(self, db_session, kind=KIND_PRO_DAYS, value=30, max_uses=1, expires_at=None):
        c = RedemptionCode(code=f"OC-TEST-TEST-{value:04d}{max_uses}", kind=kind,
                           value=value, max_uses=max_uses, expires_at=expires_at)
        db_session.add(c)
        db_session.commit()
        return c

    def test_redeem_pro_days(self, db_session, free_user):
        code = self._make_code(db_session, KIND_PRO_DAYS, 90)
        r = redeem_code(db_session, free_user, code.code)
        db_session.commit()
        assert r["kind"] == KIND_PRO_DAYS
        assert get_plan(free_user) == "pro"
        assert free_user.plan_expires_at > datetime.utcnow() + timedelta(days=89)
        assert code.used_count == 1

    def test_redeem_credits(self, db_session, free_user):
        code = self._make_code(db_session, KIND_CREDITS, 100)
        r = redeem_code(db_session, free_user, code.code)
        db_session.commit()
        assert r["kind"] == KIND_CREDITS
        assert free_user.ai_credits == 100

    def test_pro_renew_extends_from_expiry(self, db_session, pro_user):
        before = pro_user.plan_expires_at
        code = self._make_code(db_session, KIND_PRO_DAYS, 30)
        redeem_code(db_session, pro_user, code.code)
        db_session.commit()
        delta = pro_user.plan_expires_at - before
        assert 29 <= delta.days <= 31

    def test_wrong_code_404(self, db_session, free_user):
        with pytest.raises(Exception):
            redeem_code(db_session, free_user, "OC-XXXX-XXXX-XXXX")

    def test_expired_code_rejected(self, db_session, free_user):
        code = self._make_code(db_session, KIND_CREDITS, 10,
                               expires_at=datetime.utcnow() - timedelta(days=1))
        with pytest.raises(Exception):
            redeem_code(db_session, free_user, code.code)

    def test_duplicate_redeem_rejected(self, db_session, free_user):
        code = self._make_code(db_session, KIND_CREDITS, 10)
        redeem_code(db_session, free_user, code.code)
        db_session.commit()
        with pytest.raises(Exception):
            redeem_code(db_session, free_user, code.code)

    def test_multi_use_code_exhausted(self, db_session, free_user, pro_user):
        code = self._make_code(db_session, KIND_CREDITS, 10, max_uses=2)
        redeem_code(db_session, free_user, code.code)
        redeem_code(db_session, pro_user, code.code)
        db_session.commit()
        assert code.used_count == 2
        from tests.conftest import _make_user
        u3 = _make_user(db_session, "subuser03")
        with pytest.raises(Exception):
            redeem_code(db_session, u3, code.code)


# ============ API 端点 ============

class TestEndpoints:
    def test_get_plan_endpoint(self, client, client_user):
        resp = client.get("/api/v1/settings/plan")
        assert resp.status_code == 200
        body = resp.json()
        assert body["code"] == 0
        assert body["data"]["plan"] == "free"
        assert "ai_credits" in body["data"]
        assert "usage_today" in body["data"]

    def test_redeem_endpoint(self, client, client_user, db_session):
        code = RedemptionCode(code="OC-APII-TEST-0001", kind=KIND_CREDITS, value=50)
        db_session.add(code)
        db_session.commit()
        resp = client.post("/api/v1/settings/redeem", json={"code": code.code})
        assert resp.status_code == 200
        body = resp.json()
        assert body["code"] == 0
        assert body["data"]["ai_credits"] == 50

    def test_admin_generate_and_list(self, admin_client, admin_headers):
        resp = admin_client.post(
            "/api/v1/admin/codes",
            json={"kind": "pro_days", "value": 90, "count": 3, "max_uses": 1},
            headers=admin_headers,
        )
        assert resp.status_code == 200
        codes = resp.json()["data"]["codes"]
        assert len(codes) == 3

        resp = admin_client.get("/api/v1/admin/codes", headers=admin_headers)
        assert resp.status_code == 200
        assert len(resp.json()["data"]) >= 3

    def test_admin_codes_require_admin(self, admin_client, plain_headers):
        resp = admin_client.post(
            "/api/v1/admin/codes",
            json={"kind": "credits", "value": 10},
            headers=plain_headers,
        )
        assert resp.status_code == 403
