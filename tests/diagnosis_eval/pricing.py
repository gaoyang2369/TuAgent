"""Frozen benchmark prices in USD per million tokens."""

import math


def validate_price(prices, model):
    if model not in prices:
        raise ValueError(f"未配置模型单价 {model}，请提供 --pricing JSON 表")
    for key in ("input", "output"):
        value = prices[model].get(key)
        if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
            raise ValueError(f"{model} 的 {key} 单价必须为非负有限数")
    return prices[model]


def usage_cost(usage, price):
    if usage is None:
        return dict(
            input_tokens=None, output_tokens=None, total_tokens=None, estimated_cost_usd=None
        )
    inputs, outputs = usage["prompt_tokens"], usage["completion_tokens"]
    return dict(
        input_tokens=inputs,
        output_tokens=outputs,
        total_tokens=usage["total_tokens"],
        estimated_cost_usd=(inputs * price["input"] + outputs * price["output"]) / 1_000_000,
    )
