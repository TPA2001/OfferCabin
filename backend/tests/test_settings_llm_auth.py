"""LLM 全局配置接口的权限校验

LLM 配置为全局生效项，必须仅管理员可读写；
普通登录用户（即便持有合法令牌）也应被 403 拒绝。
"""
from app.core.auth import create_access_token


def _admin_headers(admin_user):
    token = create_access_token(admin_user.id, admin_user.token_version)
    return {"Authorization": f"Bearer {token}"}


class TestLlmConfigRequiresAdmin:
    def test_plain_user_forbidden(self, client_auth, plain_headers):
        assert client_auth.get("/api/v1/settings/llm", headers=plain_headers).status_code == 403
        assert (
            client_auth.put(
                "/api/v1/settings/llm",
                json={"agent": {"model": "gpt-4o-mini"}},
                headers=plain_headers,
            ).status_code
            == 403
        )
        assert client_auth.post("/api/v1/settings/llm/test", headers=plain_headers).status_code == 403
        assert client_auth.get("/api/v1/settings/llm/templates", headers=plain_headers).status_code == 403

    def test_anonymous_unauthorized(self, client_auth):
        assert client_auth.get("/api/v1/settings/llm").status_code == 401
        assert client_auth.put("/api/v1/settings/llm", json={"agent": {}}).status_code == 401

    def test_admin_allowed(self, client_auth, admin_user):
        resp = client_auth.get("/api/v1/settings/llm", headers=_admin_headers(admin_user))
        assert resp.status_code == 200
        body = resp.json()
        assert body["code"] == 0
        # 脱敏：不得返回明文密钥
        assert "api_key" not in body["data"].get("agent", {})