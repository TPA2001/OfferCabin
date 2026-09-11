"""模型单价表（运营后台 · 成本估算）

PRD 决策：模型单价表在「设置页」可视化配置，改价即时生效，无需重启服务。

- 持久化到本地 JSON（backend/data/model_pricing.json，gitignore）
- 单价单位为「每 1M token」，货币为 CNY
- 未配置的模型回退到默认估算价（与 Agent 实际调用模型逐条匹配）
- estimate_cost(model, prompt_tokens, completion_tokens) 供成本估算复用
"""

import json
import logging
from pathlib import Path
from typing import Optional

logger = logging.getLogger("offercabin.pricing")

_DATA_DIR = Path(__file__).resolve().parents[2] / "data"
PRICING_PATH = _DATA_DIR / "model_pricing.json"

# 默认单价（每 1M token，CNY）。范围宽松：仅用于估算，运营可在设置页调整。
# 结构：{"model": {"prompt": 0, "completion": 0}}
DEFAULT_PRICES: dict = {
    "glm-4.5":      {"prompt": 5.0, "completion": 8.0},
    "glm-4.5-air":  {"prompt": 1.5, "completion": 2.5},
    "glm-4-flash":  {"prompt": 0.0, "completion": 0.0},   # 免费
    "gpt-4o-mini":  {"prompt": 1.1, "completion": 4.4},
    "gpt-4o":       {"prompt": 18.0, "completion": 72.0},
    "deepseek-chat": {"prompt": 2.0, "completion": 8.0},
    "deepseek-reasoner": {"prompt": 6.0, "completion": 26.0},
}

# 未知模型的兜底单价（CNY / 1M token）
_FALLBACK_PRICE = 5.0

_CURRENCY = "CNY"

# 单价范围校验（避免误填导致异常金额）
_MIN_PRICE = 0.0
_MAX_PRICE = 100000.0


def _default_data() -> dict:
    """构造默认单价表（含 _currency 元信息）"""
    return {"currency": _CURRENCY, "prices": {**DEFAULT_PRICES}}


def load_pricing() -> dict:
    """读取完整单价表；文件缺失/损坏时回退默认值"""
    if not PRICING_PATH.exists():
        return _default_data()
    try:
        data = json.loads(PRICING_PATH.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("prices"), dict):
            return _default_data()
        # 保证 currency 一定存在
        data.setdefault("currency", _CURRENCY)
        return data
    except Exception as e:
        logger.warning(f"读取模型单价表失败，使用默认值: {e}")
        return _default_data()


def save_pricing(pricing: dict) -> None:
    """整体写入单价表并持久化"""
    _DATA_DIR.mkdir(parents=True, exist_ok=True)
    PRICING_PATH.write_text(
        json.dumps(pricing, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    logger.info("模型单价表已更新并持久化")


def get_pricing_for_api() -> dict:
    """获取对外 API 的单价表视图（含浏览器可读条目列表）"""
    data = load_pricing()
    prices = data.get("prices", {})
    items = [
        {"model": model, **value}
        for model, value in sorted(prices.items(), key=lambda kv: kv[0].lower())
    ]
    return {
        "currency": data.get("currency", _CURRENCY),
        "unit": "每 1M tokens",
        "items": items,
        "fallback": _FALLBACK_PRICE,
    }


def update_pricing(items: list[dict], currency: Optional[str] = None) -> dict:
    """批量更新单价表（items: [{model, prompt, completion}]），校验后持久化"""
    if not isinstance(items, list):
        raise ValueError("单价表格式错误：items 必须是数组")

    prices = {}
    for it in items:
        model = str((it.get("model") or "")).strip()
        if not model:
            continue
        try:
            prompt = float(it.get("prompt", 0))
            completion = float(it.get("completion", 0))
        except (TypeError, ValueError):
            raise ValueError(f"模型 {model} 的单价必须为数字")
        if not (_MIN_PRICE <= prompt <= _MAX_PRICE and _MIN_PRICE <= completion <= _MAX_PRICE):
            raise ValueError(f"模型 {model} 的单价超出合理范围")
        prices[model] = {"prompt": prompt, "completion": completion}

    data = {"currency": (currency or _CURRENCY).strip() or _CURRENCY, "prices": prices}
    save_pricing(data)
    return get_pricing_for_api()


def lookup_price(model: Optional[str]) -> dict:
    """查询某模型的单价（不存在时回退到一个合理的估算价）"""
    model = (model or "").strip()
    data = load_pricing()
    prices = data.get("prices", {})
    cfg = prices.get(model)
    if cfg is None:
        return {"prompt": _FALLBACK_PRICE, "completion": _FALLBACK_PRICE, "fallback": True}
    return {
        "prompt": float(cfg.get("prompt", 0)),
        "completion": float(cfg.get("completion", 0)),
        "fallback": False,
    }


def estimate_cost(model: Optional[str], prompt_tokens: int, completion_tokens: int) -> dict:
    """估算一次调用的成本（CNY）。

    Returns:
        {"model", "cost", "currency", "fallback"}，cost 单位为元（保留 6 位）
    """
    price = lookup_price(model)
    cost = (
        (prompt_tokens or 0) / 1_000_000 * price["prompt"]
        + (completion_tokens or 0) / 1_000_000 * price["completion"]
    )
    return {
        "model": (model or "").strip() or "unknown",
        "cost": round(cost, 6),
        "currency": load_pricing().get("currency", _CURRENCY),
        "fallback": price["fallback"],
    }