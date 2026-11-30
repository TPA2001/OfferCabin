"""会话历史时间线转换测试（_build_timeline / 会话接口）"""
import json
import pytest

from app.api.agent import _build_timeline


def msg(role, content=None, tool_calls=None, tool_call_id=None, name=None):
    m = {"role": role}
    if content is not None:
        m["content"] = content
    if tool_calls:
        m["tool_calls"] = tool_calls
    if tool_call_id:
        m["tool_call_id"] = tool_call_id
    if name:
        m["name"] = name
    return m


class TestBuildTimeline:
    def test_pure_text_conversation(self):
        msgs = [
            msg("system", "系统提示词"),
            msg("user", "你好"),
            msg("assistant", "你好！有什么可以帮你？"),
            msg("user", "看看进展"),
            msg("assistant", "你的进展如下…"),
        ]
        tl = _build_timeline(msgs)
        assert len(tl) == 4
        assert tl[0] == {"role": "user", "content": "你好"}
        assert tl[1]["role"] == "assistant"
        assert tl[1]["segments"] == [{"type": "text", "content": "你好！有什么可以帮你？"}]
        assert tl[2] == {"role": "user", "content": "看看进展"}
        assert tl[3]["segments"] == [{"type": "text", "content": "你的进展如下…"}]

    def test_tool_round_merges_into_one_turn(self):
        """user → assistant(tool_calls 无文本) → tool → assistant(正文)
        应合并为一个 assistant 轮次，segments 顺序为 [tools, text]"""
        msgs = [
            msg("system", "sys"),
            msg("user", "今天有什么要关注的"),
            msg("assistant", None, tool_calls=[{"id": "c1", "name": "get_followups", "arguments": {}}]),
            msg("tool", '{"total": 0}', tool_call_id="c1", name="get_followups"),
            msg("assistant", "目前没有需要跟进的事项。"),
        ]
        tl = _build_timeline(msgs)
        assert len(tl) == 2
        assert tl[0]["role"] == "user"
        turn = tl[1]
        assert turn["role"] == "assistant"
        types = [s["type"] for s in turn["segments"]]
        assert types == ["tools", "text"]
        call = turn["segments"][0]["calls"][0]
        assert call["name"] == "get_followups"
        assert call["success"] is True
        assert call["result"] == '{"total": 0}'
        assert turn["segments"][1]["content"] == "目前没有需要跟进的事项。"

    def test_text_then_tool_then_text(self):
        """assistant 先说一段话 → 调工具 → 再补正文：segments 顺序完整保留"""
        msgs = [
            msg("user", "帮我查"),
            msg("assistant", "好的，我先查一下。", tool_calls=[{"id": "c1", "name": "query_applications", "arguments": {}}]),
            msg("tool", "工具执行失败: 数据库异常", tool_call_id="c1", name="query_applications"),
            msg("assistant", "抱歉，查询出了问题。"),
        ]
        tl = _build_timeline(msgs)
        turn = tl[1]
        assert [s["type"] for s in turn["segments"]] == ["text", "tools", "text"]
        assert turn["segments"][1]["calls"][0]["success"] is False

    def test_parallel_tool_calls_merged(self):
        """同一轮的多个并行工具调用合并为一个 tools 片段"""
        msgs = [
            msg("user", "查统计"),
            msg("assistant", None, tool_calls=[
                {"id": "c1", "name": "get_dashboard_stats", "arguments": {}},
                {"id": "c2", "name": "get_company_stats", "arguments": {"company": "ACME"}},
            ]),
            msg("tool", '{"total": 1}', tool_call_id="c1", name="get_dashboard_stats"),
            msg("tool", '{"count": 2}', tool_call_id="c2", name="get_company_stats"),
            msg("assistant", "统计结果…"),
        ]
        tl = _build_timeline(msgs)
        turn = tl[1]
        assert [s["type"] for s in turn["segments"]] == ["tools", "text"]
        assert len(turn["segments"][0]["calls"]) == 2
        assert turn["segments"][0]["calls"][1]["name"] == "get_company_stats"

    def test_compressed_summary_system_message_dropped(self):
        """压缩摘要以 system 消息插入历史中段，应被剔除"""
        msgs = [
            msg("system", "sys"),
            msg("user", "第一轮"),
            msg("assistant", "回答一"),
            msg("system", "（历史摘要）早期对话概述…"),
            msg("user", "第二轮"),
            msg("assistant", "回答二"),
        ]
        tl = _build_timeline(msgs)
        assert len(tl) == 4
        assert all(t["role"] != "system" for t in tl)

    def test_long_tool_result_truncated(self):
        msgs = [
            msg("user", "查"),
            msg("assistant", None, tool_calls=[{"id": "c1", "name": "t", "arguments": {}}]),
            msg("tool", "x" * 2000, tool_call_id="c1", name="t"),
        ]
        tl = _build_timeline(msgs)
        assert len(tl[1]["segments"][0]["calls"][0]["result"]) == 600

    def test_empty_input(self):
        assert _build_timeline([]) == []

    def test_multimodal_content_list(self):
        msgs = [
            {"role": "user", "content": [{"type": "text", "text": "多段"}, {"type": "image"}]},
        ]
        tl = _build_timeline(msgs)
        assert tl[0]["content"] == "多段"


class TestSessionEndpoints:
    def test_get_session_returns_timeline(self, client, db_session, test_user_id):
        """会话详情接口同时返回 messages（兼容）与 timeline"""
        from app.models.application import AgentSession
        sess = AgentSession(
            user_id=test_user_id,
            title="t",
            messages=json.dumps([
                msg("system", "sys"),
                msg("user", "hi"),
                msg("assistant", None, tool_calls=[{"id": "c1", "name": "get_profile", "arguments": {}}]),
                msg("tool", '{"name": "张三"}', tool_call_id="c1", name="get_profile"),
                msg("assistant", "你的画像已就绪"),
            ]),
        )
        db_session.add(sess)
        db_session.commit()

        resp = client.get(f"/api/v1/agent/sessions/{sess.id}")
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert "messages" in data and "timeline" in data
        assert len(data["timeline"]) == 2
        turn = data["timeline"][1]
        assert [s["type"] for s in turn["segments"]] == ["tools", "text"]
