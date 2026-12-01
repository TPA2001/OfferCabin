"""邮件智能分类：面试邀请 / HR回复 / Offer录用 / 拒信 / 测评笔试 / 其他

LLM 可用时批量结构化提取（公司/岗位/面试时间/摘要），失败降级为关键词规则，
保证无 Key 或接口抖动时功能仍可用。
"""
import json
import logging
import re
from typing import Any, Dict, List

logger = logging.getLogger(__name__)

CATEGORIES = ["面试邀请", "HR回复", "Offer录用", "拒信", "测评笔试", "其他"]

_CLASSIFY_PROMPT = """你是求职邮件分类助手。对以下求职相关邮件逐封分类并提取信息。

分类枚举（category 只能取其中一个）：
- 面试邀请：约面/面试时间确认/视频面试链接
- HR回复：HR/招聘负责人的一般性回复（初筛通过、进度告知、待定等）
- Offer录用：录用意向书/offer 通知
- 拒信：感谢信/未通过通知/岗位关闭
- 测评笔试：测评链接、笔试邀请、性格测试
- 其他：无关邮件（广告、订阅、通知类）

每封输出 JSON 对象：
{{"index": 序号, "category": "...", "company": "公司名(从发件人或正文推断,未知填空串)",
"position": "岗位名(未知填空串)", "interview_at": "面试时间原文表述(无则空串)",
"summary": "一句话摘要(<=40字)", "action_hint": "给求职者的建议动作(<=30字,无则空串)"}}

只输出 JSON 数组，不要其他文字。

邮件列表：
{mails}"""

# ============ 规则降级分类 ============

_RULES = [
    ("Offer录用", re.compile(r"offer|录用|录用意向|入职邀请|欢迎加入", re.I)),
    ("面试邀请", re.compile(r"面试|约面|video interview|interview invitation|面试时间", re.I)),
    ("测评笔试", re.compile(r"测评|笔试|性格测试|行测|assessment|online test", re.I)),
    ("拒信", re.compile(r"很遗憾|未能通过|感谢您的关注|未通过|抱歉| regrets |position has been filled", re.I)),
    ("HR回复", re.compile(r"初筛|筛选通过|简历通过|进展|进度|recruitment|hr\s*[·@]|人才招聘", re.I)),
]

_NOISE_RE = re.compile(
    r"退订|订阅|推广|广告|验证码|账单|通知:|系统通知|快递|物流|招聘广告|unsubscribe|newsletter|no-?reply",
    re.I,
)


def rule_classify(subject: str, from_name: str, body: str) -> Dict[str, Any]:
    """关键词规则分类（降级路径）"""
    text = f"{subject} {from_name} {body[:500]}"
    category = "其他"
    if _NOISE_RE.search(subject) and not any(p.search(f"{subject} {body[:200]}") for _, p in _RULES[:3]):
        return _result(category, "", "", "", "无关邮件，可在列表忽略")
    for cat, pattern in _RULES:
        if pattern.search(text):
            category = cat
            break
    return _result(category, _guess_company(from_name), "", "", "")


def _guess_company(from_name: str) -> str:
    """从发件人名称粗提公司名（如「腾讯招聘」「字节跳动-HR」）"""
    name = re.sub(r"招聘|HR|人力|校招|社招|人才|邮箱|邮箱中心|noreply|no-reply", "", from_name or "")
    name = name.strip(" -_—·[]（）()|")
    return name[:50] if name and 2 <= len(name) <= 50 else ""


def _result(category: str, company: str, position: str,
            interview_at: str, summary: str) -> Dict[str, Any]:
    return {
        "category": category if category in CATEGORIES else "其他",
        "company": company[:200],
        "position": position[:200],
        "interview_at": interview_at[:100],
        "summary": summary[:500],
        "action_hint": "",
    }


# ============ LLM 批量分类 ============

async def classify_mails(mails: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """批量分类；LLM 不可用/失败时逐封走规则降级

    mails: [{subject, from_name, body, ...}]
    返回与输入等长的分类结果列表
    """
    if not mails:
        return []

    try:
        from app.core.llm import get_gen_provider, Message

        provider = get_gen_provider()
        lines = []
        for i, m in enumerate(mails):
            snippet = (m.get("body") or "")[:600]
            lines.append(
                f"[{i}] 发件人: {m.get('from_name', '')} <{m.get('from_addr', '')}>\n"
                f"主题: {m.get('subject', '')}\n正文片段: {snippet}"
            )
        prompt = _CLASSIFY_PROMPT.format(mails="\n\n".join(lines))
        resp = await provider.chat(messages=[Message(role="user", content=prompt)],
                                   temperature=0.1, max_tokens=4000)
        content = (resp.content or "").strip()
        if content.startswith("```"):
            content = re.sub(r"^```(?:json)?\s*", "", content)
            content = re.sub(r"\s*```$", "", content).strip()

        data = json.loads(content)
        results: List[Dict[str, Any]] = []
        for i, m in enumerate(mails):
            item = data[i] if isinstance(data, list) and i < len(data) and isinstance(data[i], dict) else {}
            cat = str(item.get("category") or "").strip()
            base = _result(
                cat if cat in CATEGORIES else rule_classify(
                    m.get("subject", ""), m.get("from_name", ""), m.get("body", ""))["category"],
                str(item.get("company") or "").strip(),
                str(item.get("position") or "").strip(),
                str(item.get("interview_at") or "").strip(),
                str(item.get("summary") or "").strip(),
            )
            base["action_hint"] = str(item.get("action_hint") or "").strip()[:300]
            # LLM 未给出公司名时用发件人兜底
            if not base["company"]:
                base["company"] = _guess_company(m.get("from_name", ""))
            results.append(base)
        return results

    except Exception as e:
        logger.warning("邮件 LLM 分类失败，降级规则分类: %s", e)
        return [rule_classify(m.get("subject", ""), m.get("from_name", ""), m.get("body", ""))
                for m in mails]
