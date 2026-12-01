"""邮箱中心测试：加密、IMAP 配置解析、规则分类、自动关联、API 端点

IMAP 网络层不做真实连接（单测原则），用 mock 验证编排逻辑。
"""
import pytest

from app.core.mail_secure import encrypt_secret, decrypt_secret, mask_account
from app.core.mail_fetch import resolve_host, PROVIDERS
from app.core.mail_classifier import rule_classify, _guess_company
from app.core.mail_service import (
    match_application,
    plan_limits,
    associate_and_persist,
    STATUS_TRANSITIONS,
)
from app.models.mail import EmailAccount, EmailMessage
from app.models.application import Application
from app.models.user import User


# ============ 加密 ============

class TestMailSecure:
    def test_encrypt_decrypt_roundtrip(self):
        token = encrypt_secret("abcd1234EFGH")
        assert token != "abcd1234EFGH"
        assert decrypt_secret(token) == "abcd1234EFGH"

    def test_decrypt_bad_token_returns_empty(self):
        assert decrypt_secret("not-a-valid-token") == ""

    def test_encrypt_empty_raises(self):
        with pytest.raises(ValueError):
            encrypt_secret("")

    def test_mask_account(self):
        assert mask_account("ab1234567@qq.com") == "a****7@qq.com"
        assert mask_account("hi@163.com") == "h****@163.com"


# ============ 服务商解析 ============

class TestProviders:
    def test_resolve_host_known(self):
        assert resolve_host("qq") == "imap.qq.com"
        assert resolve_host("163") == "imap.163.com"
        assert resolve_host("126") == "imap.126.com"
        assert resolve_host("qqex") == "imap.exmail.qq.com"

    def test_resolve_host_unknown(self):
        with pytest.raises(ValueError):
            resolve_host("gmail")


# ============ 规则分类 ============

class TestRuleClassify:
    def test_interview(self):
        r = rule_classify("面试邀请：腾讯一面通知", "腾讯招聘", "您好，恭喜进入面试环节，时间为周四14:00")
        assert r["category"] == "面试邀请"

    def test_offer(self):
        r = rule_classify("恭喜您！录用意向书", "字节跳动HR", "我们很高兴向您发放offer")
        assert r["category"] == "Offer录用"

    def test_rejection(self):
        r = rule_classify("感谢您的关注", "XX招聘", "很遗憾，您未能通过本轮筛选")
        assert r["category"] == "拒信"

    def test_assessment(self):
        r = rule_classify("笔试邀请", "美团招聘", "请完成在线测评 assessment")
        assert r["category"] == "测评笔试"

    def test_noise(self):
        r = rule_classify("【退订】每周招聘广告", "某某招聘订阅", "unsubscribe")
        assert r["category"] == "其他"

    def test_guess_company(self):
        assert _guess_company("腾讯招聘") == "腾讯"
        assert _guess_company("noreply@noreply") == ""


# ============ 匹配与套餐限制 ============

class TestMatch:
    def test_bidirectional_substring(self, db_session):
        app = Application(user_id="u1", company="腾讯科技（深圳）有限公司", position="后端开发")
        db_session.add(app)
        db_session.commit()
        assert match_application("腾讯", "", [app]) is app
        assert match_application("腾讯科技（深圳）有限公司", "", [app]) is app
        assert match_application("阿里巴巴", "", [app]) is None
        assert match_application("", "", [app]) is None

    def test_plan_limits(self):
        assert plan_limits("free")["max_accounts"] == 1
        assert plan_limits("pro")["max_accounts"] == 3
        assert plan_limits("unknown")["max_accounts"] == 1

    def test_status_transitions_shape(self):
        for cat, t in STATUS_TRANSITIONS.items():
            assert "to" in t and "from" in t


# ============ 关联落库 ============

class TestAssociate:
    def _account(self, db, user_id):
        acc = EmailAccount(user_id=user_id, email="t@qq.com", provider="qq",
                           password_enc=encrypt_secret("x"))
        db.add(acc)
        db.commit()
        return acc

    def _mail(self, mid="m1", subject="面试邀请", company="腾讯", body="面试时间周四"):
        return {
            "message_id": mid, "subject": subject,
            "from_name": "腾讯招聘", "from_addr": "hr@tencent.com",
            "date": None, "body": body,
        }

    def test_new_and_link_and_status_change(self, db_session, test_user_id):
        acc = self._account(db_session, test_user_id)
        app = Application(user_id=test_user_id, company="腾讯", position="后端", status="applied")
        db_session.add(app)
        db_session.commit()

        mails = [self._mail("m1")]
        classified = [{"category": "面试邀请", "company": "腾讯", "position": "后端",
                       "interview_at": "周四 14:00", "summary": "一面邀请", "action_hint": "确认时间"}]
        stats = associate_and_persist(db_session, test_user_id, acc, mails, classified)
        assert stats["new"] == 1 and stats["linked"] == 1 and stats["status_changed"] == 1

        msg = db_session.query(EmailMessage).filter_by(user_id=test_user_id).one()
        assert msg.category == "面试邀请"
        assert msg.related_application_id == app.id
        assert "面试邀请" in (msg.related_note or "")
        assert "interview" in (msg.related_note or "")

        db_session.refresh(app)
        assert app.status == "interview"
        assert app.status_history and app.status_history[-1]["note"].startswith("邮件识别")

    def test_dedup(self, db_session, test_user_id):
        acc = self._account(db_session, test_user_id)
        mails = [self._mail("m1")]
        cls = [{"category": "其他", "company": "", "position": "", "interview_at": "", "summary": ""}]
        s1 = associate_and_persist(db_session, test_user_id, acc, mails, cls)
        s2 = associate_and_persist(db_session, test_user_id, acc, mails, cls)
        assert s1["new"] == 1 and s2["new"] == 0 and s2["duplicates"] == 1

    def test_offer_sets_offer_status(self, db_session, test_user_id):
        acc = self._account(db_session, test_user_id)
        app = Application(user_id=test_user_id, company="字节跳动", position="前端", status="interview")
        db_session.add(app)
        db_session.commit()
        mails = [self._mail("m2", "录用意向书", "字节跳动")]
        cls = [{"category": "Offer录用", "company": "字节跳动", "position": "前端",
                "interview_at": "", "summary": "offer", "action_hint": ""}]
        stats = associate_and_persist(db_session, test_user_id, acc, mails, cls)
        db_session.refresh(app)
        assert app.status == "offer"
        assert app.offer_status == "received"
        assert stats["status_changed"] == 1

    def test_rejection_does_not_override_offer(self, db_session, test_user_id):
        acc = self._account(db_session, test_user_id)
        app = Application(user_id=test_user_id, company="美团", position="测试", status="offer")
        db_session.add(app)
        db_session.commit()
        mails = [self._mail("m3", "感谢信", "美团")]
        cls = [{"category": "拒信", "company": "美团", "position": "测试",
                "interview_at": "", "summary": "很遗憾", "action_hint": ""}]
        associate_and_persist(db_session, test_user_id, acc, mails, cls)
        db_session.refresh(app)
        assert app.status == "offer"  # offer 状态不被拒信覆盖


# ============ API 端点 ============

class TestEndpoints:
    def test_accounts_list_empty(self, client, test_user_id):
        resp = client.get("/api/v1/mail/accounts")
        assert resp.status_code == 200
        body = resp.json()
        assert body["code"] == 0
        assert body["data"]["accounts"] == []
        assert body["data"]["limits"]["max_accounts"] >= 1

    def test_bind_rejects_bad_provider(self, client, test_user_id):
        resp = client.post("/api/v1/mail/accounts", json={
            "email": "a@gmail.com", "auth_code": "xxxx", "provider": "gmail"})
        assert resp.status_code == 400

    def test_bind_rejects_bad_email(self, client, test_user_id):
        resp = client.post("/api/v1/mail/accounts", json={
            "email": "not-an-email", "auth_code": "xxxx", "provider": "qq"})
        assert resp.status_code == 400

    def test_bind_wrong_credentials_rejected(self, client, test_user_id, monkeypatch):
        # 模拟登录失败 → 40301
        from app.core import mail_fetch

        def fake_test(email_addr, code, provider):
            raise PermissionError("邮箱登录失败")

        monkeypatch.setattr(mail_fetch, "test_connection", fake_test)
        resp = client.post("/api/v1/mail/accounts", json={
            "email": "test@qq.com", "auth_code": "wrong", "provider": "qq"})
        assert resp.status_code == 403

    def test_sync_missing_account_404(self, client, test_user_id):
        resp = client.post("/api/v1/mail/accounts/no-such-id/sync")
        assert resp.status_code == 404

    def test_messages_list(self, client, db_session, test_user_id):
        acc = EmailAccount(user_id=test_user_id, email="t@qq.com", provider="qq",
                           password_enc=encrypt_secret("x"))
        db_session.add(acc)
        db_session.commit()
        db_session.add(EmailMessage(
            user_id=test_user_id, account_id=acc.id, message_id="mid-1",
            subject="面试邀请", category="面试邀请", company="腾讯", body_text="hello"))
        db_session.commit()

        resp = client.get("/api/v1/mail/messages")
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert data["total"] == 1
        assert data["messages"][0]["category"] == "面试邀请"

        resp = client.get("/api/v1/mail/messages?category=拒信")
        assert resp.json()["data"]["total"] == 0

        resp = client.get("/api/v1/mail/messages?only_unlinked=true")
        assert resp.json()["data"]["total"] == 1

    def test_link_message(self, client, db_session, test_user_id):
        acc = EmailAccount(user_id=test_user_id, email="t2@qq.com", provider="qq",
                           password_enc=encrypt_secret("x"))
        app = Application(user_id=test_user_id, company="网易", position="运营", status="applied")
        db_session.add_all([acc, app])
        db_session.commit()
        msg = EmailMessage(user_id=test_user_id, account_id=acc.id, message_id="mid-2",
                           subject="HR回复", category="HR回复", company="网易")
        db_session.add(msg)
        db_session.commit()

        resp = client.post(f"/api/v1/mail/messages/{msg.id}/link",
                           json={"application_id": app.id})
        assert resp.status_code == 200, resp.text
        db_session.refresh(msg)
        assert msg.related_application_id == app.id

        db_session.refresh(app)
        assert app.status_history and app.status_history[-1]["note"].startswith("邮件关联")

    def test_link_missing_app_404(self, client, db_session, test_user_id):
        acc = EmailAccount(user_id=test_user_id, email="t3@qq.com", provider="qq",
                           password_enc=encrypt_secret("x"))
        db_session.add(acc)
        db_session.commit()
        msg = EmailMessage(user_id=test_user_id, account_id=acc.id, message_id="mid-3",
                           subject="x", category="其他")
        db_session.add(msg)
        db_session.commit()
        resp = client.post(f"/api/v1/mail/messages/{msg.id}/link",
                           json={"application_id": "no-such"})
        assert resp.status_code == 404
