"""刷题练习 API 测试：分类/拉题/作答判分/配额/统计/错题本/图片白名单"""

import pytest
from datetime import datetime

from tests.conftest import client  # noqa: F401


@pytest.fixture()
def seeded_questions(db_session, client):
    """建测试用户（与 client 鉴权固定的 test-user-001 一致）+ 注入 4 道测试题"""
    from app.models.practice import Question
    from app.models.user import User
    from app.core.auth import hash_password

    user = User(
        id="test-user-001",
        username="prac01",
        email="prac01@test.com",
        password_hash=hash_password("Pass1234"),
        role="user",
        is_active=True,
    )
    db_session.add(user)
    db_session.commit()

    def add(cat, stem, answer, opts=None, imgs=None):
        q = Question(
            category=cat,
            source="beisen",
            fingerprint=f"fp-{cat}-{stem[:10]}",
            stem=stem,
            options=opts or [],
            answer=answer,
            analysis="解析内容",
            images=imgs or [],
        )
        db_session.add(q)
        db_session.commit()
        return q

    q1 = add("言语理解", "题干一", "A", opts=[
        {"letter": "A", "text": "选项一"}, {"letter": "B", "text": "选项二"},
        {"letter": "C", "text": "选项三"}, {"letter": "D", "text": "选项四"},
    ])
    q2 = add("言语理解", "题干二", "D", opts=[
        {"letter": "A", "text": "甲"}, {"letter": "B", "text": "乙"},
        {"letter": "C", "text": "丙"}, {"letter": "D", "text": "丁"},
    ])
    q3 = add("图形推理", "空缺处图形?", "B", imgs=["3_5.png", "3_10.png"])
    q4 = add("图表分析", "图表题干", "C", opts=[
        {"letter": "A", "text": "x"}, {"letter": "B", "text": "y"},
        {"letter": "C", "text": "z"}, {"letter": "D", "text": "w"},
    ], imgs=["1_1.png"])
    return {"q1": q1, "q2": q2, "q3": q3, "q4": q4, "user": user}


AUTH = {"Authorization": "Bearer test-token"}


def test_categories(seeded_questions, client):
    r = client.get("/api/v1/practice/categories", headers=AUTH)
    assert r.status_code == 200
    cats = {c["category"]: c["total"] for c in r.json()["data"]["categories"]}
    assert cats["言语理解"] == 2
    assert cats["图形推理"] == 1


def test_list_questions_no_answers(seeded_questions, client):
    r = client.get("/api/v1/practice/questions?category=言语理解", headers=AUTH)
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["total"] == 2
    assert len(data["questions"]) == 2
    q = data["questions"][0]
    assert "answer" not in q and "analysis" not in q
    assert q["options"] and q["image_based"] is False


def test_image_based_question(seeded_questions, client):
    r = client.get("/api/v1/practice/questions?category=图形推理", headers=AUTH)
    q = r.json()["data"]["questions"][0]
    assert q["image_based"] is True
    assert q["images"] == ["/api/v1/practice/images/beisen/3_5.png", "/api/v1/practice/images/beisen/3_10.png"]


def test_answer_correct_and_wrong(seeded_questions, client):
    qid = seeded_questions["q1"].id
    r = client.post("/api/v1/practice/answer", headers=AUTH, json={"question_id": qid, "chosen": "A"})
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["correct"] is True and data["answer"] == "A"
    assert "解析内容" in data["analysis"]

    r2 = client.post("/api/v1/practice/answer", headers=AUTH, json={"question_id": qid, "chosen": "B"})
    assert r2.json()["data"]["correct"] is False
    assert r2.json()["data"]["wrong_times"] == 1


def test_answer_quota_free(seeded_questions, client, db_session):
    """Free 配额 20 题：第 21 题返回 40310"""
    from app.models.user import User

    user = db_session.query(User).first()
    user.plan = "free"
    user.plan_expires_at = None
    db_session.commit()

    qid = seeded_questions["q1"].id
    for i in range(20):
        r = client.post("/api/v1/practice/answer", headers=AUTH,
                        json={"question_id": qid, "chosen": "A" if i % 2 else "B"})
        assert r.status_code == 200, f"第 {i+1} 次应成功: {r.text[:120]}"
    r = client.post("/api/v1/practice/answer", headers=AUTH, json={"question_id": qid, "chosen": "A"})
    assert r.status_code == 403
    assert r.json()["code"] == 40310


def test_answer_quota_pro_high(seeded_questions, client, db_session):
    """Pro 500 上限远高于 Free，21 题可继续"""
    from app.models.user import User

    user = db_session.query(User).first()
    user.plan = "pro"
    user.plan_expires_at = datetime(2099, 1, 1)
    db_session.commit()

    qid = seeded_questions["q1"].id
    for i in range(21):
        r = client.post("/api/v1/practice/answer", headers=AUTH, json={"question_id": qid, "chosen": "A"})
        assert r.status_code == 200


def test_answer_invalid_input(seeded_questions, client):
    r = client.post("/api/v1/practice/answer", headers=AUTH, json={"question_id": "", "chosen": "A"})
    assert r.status_code == 400
    r = client.post("/api/v1/practice/answer", headers=AUTH,
                    json={"question_id": seeded_questions["q1"].id, "chosen": "X"})
    assert r.status_code == 400


def test_stats(seeded_questions, client):
    qid = seeded_questions["q1"].id
    client.post("/api/v1/practice/answer", headers=AUTH, json={"question_id": qid, "chosen": "A"})
    client.post("/api/v1/practice/answer", headers=AUTH, json={"question_id": qid, "chosen": "B"})

    r = client.get("/api/v1/practice/stats", headers=AUTH)
    data = r.json()["data"]
    assert data["total_answered"] == 2
    assert data["total_correct"] == 1
    assert data["accuracy"] == 50.0
    assert data["wrong_count"] == 1
    assert data["practice_today"] == 2
    cats = {c["category"]: c for c in data["by_category"]}
    assert cats["言语理解"]["answered"] == 2


def test_wrong_book(seeded_questions, client):
    q1, q2 = seeded_questions["q1"], seeded_questions["q2"]
    # q1 先错后对 → 最近一次正确，不应出现在错题本
    client.post("/api/v1/practice/answer", headers=AUTH, json={"question_id": q1.id, "chosen": "B"})
    client.post("/api/v1/practice/answer", headers=AUTH, json={"question_id": q1.id, "chosen": "A"})
    # q2 答错 → 进错题本
    client.post("/api/v1/practice/answer", headers=AUTH, json={"question_id": q2.id, "chosen": "A"})

    r = client.get("/api/v1/practice/wrong", headers=AUTH)
    data = r.json()["data"]
    assert data["total"] == 1
    q = data["questions"][0]
    assert q["id"] == q2.id
    assert q["answer"] == "D" and "解析内容" in q["analysis"]


def test_image_whitelist(client):
    """目录穿越与非法文件名被拒"""
    for bad in ["..%2F..%2Fdb.png", "a.exe", "x y.png"]:
        r = client.get(f"/api/v1/practice/images/beisen/{bad}", headers=AUTH)
        assert r.status_code == 404
