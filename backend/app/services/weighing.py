"""称重与领用核算的共享小工具。

重量统一换算成千克后再参与业务比较，避免公斤、克、吨混用造成差额。
"""
from __future__ import annotations

import re
from typing import Any

DEFAULT_TOLERANCE_RATIO = 0.02  # 默认按进料净重的 2% 作为本次适用量差
DEFAULT_TOLERANCE_KG = 2.0
_KG_PATTERN = re.compile(
    r"(?P<number>[+-]?\d+(?:\.\d+)?)\s*(?P<unit>[A-Za-z%]+|千克|公斤|克|吨)?"
)
_UNIT_TO_KG = {
    "kg": 1.0, "kgs": 1.0, "千克": 1.0, "公斤": 1.0,
    "g": 0.001, "克": 0.001,
    "t": 1000.0, "吨": 1000.0,
}
_UNIT_GROUP = {
    "kg": "kg", "kgs": "kg", "千克": "kg", "公斤": "kg",
    "g": "g", "克": "g",
    "t": "t", "吨": "t",
}
_CANONICAL_UNIT = "kg"


def parse_weight(
    value: Any, *, field: str = "重量", hint: str | None = None,
) -> tuple[float | None, str | None]:
    """把“100kg”“100 千克”“0.079吨”等写法统一换算为千克。

    hint 用于没有写单位的裸数值：例如整张单子统一按“克”登记时，100 就是 0.1kg。
    返回值 (千克数, 原始单位)。空值返回 (None, None)。
    无法识别或单位不认识时抛 ValueError，由调用方转成业务提示。
    """
    if value is None or isinstance(value, bool):
        return None, None
    if isinstance(value, (int, float)):
        factor = _UNIT_TO_KG.get(_UNIT_GROUP.get((hint or "kg").casefold(), "kg"), 1.0)
        return round(float(value) * factor, 6), hint

    text = str(value).strip().replace("，", ",")
    if not text:
        return None, None
    text = text.replace(",", "")
    match = _KG_PATTERN.search(text)
    if match is None:
        raise ValueError(f"{field}「{value}」无法识别为重量")
    unit = match.group("unit")
    unit_key = unit.casefold() if unit else None
    if unit_key is not None and unit_key not in _UNIT_TO_KG:
        raise ValueError(f"{field}「{value}」的单位「{unit}」不受支持，请使用千克、克或吨")
    number = float(match.group("number"))
    if unit_key is None and hint:
        unit_key = hint.casefold()
        unit = hint
    if unit_key is not None and unit_key not in _UNIT_TO_KG:
        raise ValueError(f"{field}「{value}」的单位「{unit}」不受支持，请使用千克、克或吨")
    factor = _UNIT_TO_KG.get(unit_key or "kg", 1.0)
    return round(number * factor, 6), unit


def unit_group(unit: str | None) -> str | None:
    if unit is None:
        return None
    return _UNIT_GROUP.get(unit.casefold())


def parse_tolerance(value: Any, feed_weight: float | None = None) -> float:
    """量差阈值支持绝对重量（kg）或按进料净重的百分比。"""
    if value is None or str(value).strip() == "":
        if feed_weight is None:
            return DEFAULT_TOLERANCE_KG
        return round(max(feed_weight * DEFAULT_TOLERANCE_RATIO, 1e-6), 6)
    if isinstance(value, (int, float)):
        return round(float(value), 6)
    text = str(value).strip()
    if text.endswith("%"):
        base = feed_weight or 0.0
        return round(base * float(text[:-1]) / 100.0, 6)
    weight, _ = parse_weight(text, field="量差阈值")
    return float(weight if weight is not None else DEFAULT_TOLERANCE_KG)


def normalize_unit(value: Any) -> str:
    """把单填的计量单位归一到 kg/g/t 组，供三项重量对照。"""
    if value is None or not str(value).strip():
        return _CANONICAL_UNIT
    text = str(value).strip()
    if text.casefold() not in _UNIT_TO_KG:
        raise ValueError(f"计量单位「{text}」不受支持，请使用千克、克或吨")
    return _UNIT_GROUP[text.casefold()]


def same_unit(units: list[str | None], explicit: str | None = None) -> tuple[bool, str]:
    """核对三项重量是否使用同一单位。

    units 为各项重量自带的单位；explicit 为单独填写的计量单位。
    没有写单位的项视为沿用 explicit（若也没有则默认千克）。
    """
    explicit_group = unit_group(explicit)
    unit_groups = {unit_group(u) for u in units if u is not None}
    if explicit_group is not None and unit_groups - {explicit_group}:
        labels = "、".join(sorted(g or "?" for g in unit_groups | {explicit_group}))
        return False, (
            f"各项重量的单位与填写的计量单位不一致（{labels}），"
            f"进料、出罐和蒸发量须用同一单位核对")
    if len(unit_groups) > 1:
        labels = "、".join(sorted(g or "?" for g in unit_groups))
        return False, f"各项重量的单位不一致（{labels}），进料、出罐和蒸发量须用同一单位核对"
    return True, ""


def kg_or_none(value: Any, *, field: str = "重量", hint: str | None = None) -> float | None:
    parsed, _ = parse_weight(value, field=field, hint=hint)
    return parsed


def number_text(value: float, unit: str = "kg") -> str:
    """数值字段保持紧凑的千克写法，同时保留可读单位。"""
    if abs(value - round(value)) < 1e-9:
        return f"{int(round(value))}{unit}"
    text = f"{value:.3f}".rstrip("0").rstrip(".")
    return f"{text}{unit}"


def pick(values: dict[str, Any], *names: str, default: Any = None) -> Any:
    """按别名顺序取第一个非空字段值。"""
    for name in names:
        if name not in values:
            continue
        value = values[name]
        if value is None:
            continue
        if isinstance(value, str) and value.strip() == "":
            continue
        return value
    return default


def text_or_none(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


_PENDING_EVIDENCE_MARKERS = ("待核", "待补", "未核", "核对中", "暂无", "无凭据", "缺失")


def evidence_verified(value: Any) -> bool:
    """凭据只有真正登记了内容才算数；“待核”“核对中”等占位写法视为尚未核验。"""
    text = text_or_none(value)
    if text is None:
        return False
    return not any(marker in text for marker in _PENDING_EVIDENCE_MARKERS)


_EVIDENCE_KEYWORDS = ("凭据", "复秤", "磅单", "皮重", "校秤", "过磅", "复磅")


def evidence_implied(value: Any) -> bool:
    """处理说明里提到复秤、皮重、磅单等依据时，也视为有凭据支撑。"""
    text = text_or_none(value)
    if text is None:
        return False
    return any(keyword in text for keyword in _EVIDENCE_KEYWORDS)
