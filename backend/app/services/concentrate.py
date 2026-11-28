"""浓缩工序领域服务：承接过滤后的蜂蜜进行真空浓缩。

一罐蜂蜜从过滤进料到出罐，进料净重、出罐重量和蒸发量必须用同一单位核对；
差额是浓缩损耗，超出本次适用量差时需要留下有依据的处理结果（皮重凭据与处理说明）。
核对通过后，本罐已有凭据支持的出罐重量就是可交给蜂蜜调配领用的上限；
调配按实际领料量扣减，累计领用不得超过该上限。

重量一律换算为千克参与计算；展示时沿用登记时的统一单位。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.weighing import (
    DEFAULT_TOLERANCE_KG,
    evidence_implied,
    evidence_verified,
    kg_or_none,
    number_text,
    parse_tolerance,
    parse_weight,
    pick,
    same_unit,
    text_or_none,
    unit_group,
)
from app.store import store

TOLERANCE_ALIASES = ("适用量差", "量差阈值", "允许量差", "核定阈值", "量差允许值")
FEED_ALIASES = ("进料净重", "进料重量", "投料净重", "投料重量", "进料", "进料量")
OUT_ALIASES = ("出罐重量", "出罐净重", "出罐秤单", "出罐", "出罐量")
EVAP_ALIASES = ("蒸发量", "蒸发水量", "蒸发登记", "蒸发")
UNIT_ALIASES = ("计量单位", "重量单位", "单位")
EVIDENCE_ALIASES = (
    "皮重凭据", "称重凭据", "复秤凭据", "复秤记录", "磅单", "磅差凭据",
    "皮重单", "皮重单号", "皮重凭据编号", "复秤单号", "皮重")
EVIDENCE_STATUS_ALIASES = ("皮重凭据状态", "凭据状态", "皮重核验状态", "核验状态")
HANDLING_ALIASES = ("量差处理", "量差处理结果", "处理结果", "复核结论", "处理说明", "量差说明")
TANK_ALIASES = ("罐号", "储罐编号", "浓缩罐号")
CORRECTED_ALIASES = (
    "核定出罐重量", "复核出罐重量", "复秤出罐重量", "更正出罐重量",
    "更正后出罐重量", "核定出罐", "复秤出罐")
USED_ALIASES = (
    "已领用重量", "已领重量", "已领用量", "已领量", "已领用", "累计领用", "累计领用量")

ACTION_ALIASES = {
    "核定浓缩损耗": "复核量差",
    "核算损耗": "复核量差",
    "核对损耗": "复核量差",
    "复核损耗": "复核量差",
    "更正出罐": "核定出罐",
    "更正出罐重量": "核定出罐",
    "补登凭据": "补登皮重凭据",
    "登记量差处理": "补登皮重凭据",
    "登记皮重凭据": "补登皮重凭据",
}


def _unit_label(group: str) -> str:
    return {"kg": "千克", "g": "克", "t": "吨"}.get(group, "千克")


def _unit_hint(group: str) -> str:
    return {"kg": "kg", "g": "g", "t": "t"}.get(group, "kg")


class ConcentrateService(BaseModuleService):
    MODULE = "concentrate"
    ENTITY = "浓缩记录"
    OPERATION_TERM = "记录浓缩"
    LIST_FIELDS = [
        "真空度设定", "浓缩温度", "蒸发水量", "终含水量",
        "罐号", "进料净重", "出罐重量", "原出罐重量", "蒸发量", "适用量差", "计量单位",
        "复核出罐重量", "皮重凭据", "量差处理", "可调配重量", "已领用重量",
        "关联过滤记录", "登记编号", "负责人", "生效版本", "备注说明",
    ]
    REQUIRED_FIELDS = ["真空度设定", "浓缩温度", "蒸发水量", "关联过滤记录"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {
        "记录浓缩": "已确认",
        "提交确认": "待确认",
        "复核量差": "已确认",
        "核定浓缩损耗": "已确认",
        "核算损耗": "已确认",
        "核对损耗": "已确认",
        "核定出罐": "已确认",
        "更正出罐": "已确认",
        "补登皮重凭据": "待确认",
        "补登凭据": "待确认",
        "登记量差处理": "待确认",
        "撤回记录": "已撤回",
    }
    NEGATIVE_ACTIONS = ["撤回记录"]

    # ------------------------------------------------------------------
    # 登记
    # ------------------------------------------------------------------
    def validate_create(self, values: dict[str, Any]) -> tuple[bool, str]:
        filter_id = values.get("关联过滤记录")
        if filter_id is not None:
            try:
                fid = int(filter_id)
            except (ValueError, TypeError):
                return False, f"关联过滤记录 ID 无效：{filter_id}"
            if not store.exists("filter_station", fid):
                return False, f"关联过滤记录 {fid} 不存在或已被撤回"

        ok, msg = self._validate_weighing_fields(values)
        if not ok:
            return False, msg
        return True, ""

    def _weighing_raw(self, values: dict[str, Any]) -> dict[str, Any]:
        return {
            "feed": pick(values, *FEED_ALIASES),
            "out": pick(values, *OUT_ALIASES),
            "evap": pick(values, *EVAP_ALIASES),
            "unit": pick(values, *UNIT_ALIASES),
            "corrected": pick(values, *CORRECTED_ALIASES),
            "tolerance": pick(values, *TOLERANCE_ALIASES),
            "evidence": pick(values, *EVIDENCE_ALIASES),
            "evidence_status": pick(values, *EVIDENCE_STATUS_ALIASES),
            "handling": pick(values, *HANDLING_ALIASES),
            "tank": pick(values, *TANK_ALIASES),
            "used": pick(values, *USED_ALIASES),
        }

    def _validate_weighing_fields(self, values: dict[str, Any]) -> tuple[bool, str]:
        raw = self._weighing_raw(values)
        parsed: dict[str, float | None] = {}
        units: list[str | None] = []
        for key, label in (("feed", "进料净重"), ("out", "出罐重量"),
                           ("evap", "蒸发量"), ("corrected", "核定出罐重量")):
            try:
                weight, unit = parse_weight(
                    raw[key], field=label,
                    hint=str(raw["unit"]) if raw["unit"] is not None else None)
            except ValueError as exc:
                return False, str(exc)
            parsed[key] = weight
            units.append(unit)

        ok, msg = same_unit(units, str(raw["unit"]) if raw["unit"] is not None else None)
        if not ok:
            return False, msg

        try:
            tolerance = parse_tolerance(
                raw["tolerance"], parsed["feed"] if parsed["feed"] is not None else None)
        except (ValueError, TypeError) as exc:
            return False, str(exc)
        if tolerance < 0:
            return False, "适用量差不能为负数"

        if raw["used"] is not None:
            try:
                used = kg_or_none(raw["used"], field="已领用重量")
            except ValueError as exc:
                return False, str(exc)
            if used is not None and used < 0:
                return False, "已领用重量不能为负数"
            if parsed["out"] is not None and used is not None and used > parsed["out"] + 1e-9:
                return False, f"已领用重量 {used:g} 千克超过出罐重量，请核对领用凭据"
        return True, ""

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry, missing = super().create_entry(values)
        if entry is None:
            return entry, missing

        raw = self._weighing_raw(values)
        explicit_unit = str(raw["unit"]) if raw["unit"] is not None else None
        entry["_进料净重_kg"] = self._parsed(raw["feed"], "进料净重", explicit_unit)
        entry["_出罐重量_kg"] = self._parsed(raw["out"], "出罐重量", explicit_unit)
        entry["_蒸发量_kg"] = self._parsed(raw["evap"], "蒸发量", explicit_unit)
        entry["_复核出罐重量_kg"] = self._parsed(
            raw["corrected"], "核定出罐重量", explicit_unit)
        entry["_已领用重量_kg"] = self._parsed(
            raw["used"], "已领用重量", explicit_unit) or 0.0

        try:
            entry["_计量单位"] = self._first_unit(raw, explicit_unit)
        except ValueError:
            entry["_计量单位"] = "kg"

        entry["_罐号"] = text_or_none(raw["tank"])
        entry["_量差阈值_raw"] = raw["tolerance"]
        entry["_皮重凭据"] = text_or_none(raw["evidence"])
        entry["_皮重凭据状态"] = text_or_none(raw["evidence_status"])
        entry["_量差处理"] = text_or_none(raw["handling"])
        entry["皮重凭据"] = entry["_皮重凭据"] or (
            entry["_皮重凭据状态"] or "待核")
        entry["量差处理"] = entry["_量差处理"] or "—"
        entry["计量单位"] = _unit_label(entry["_计量单位"])
        if raw["tank"] is not None:
            entry["罐号"] = entry["_罐号"] or "—"
        entry["复核出罐重量"] = (
            self._fmt(entry["_复核出罐重量_kg"], entry)
            if entry["_复核出罐重量_kg"] is not None else "—")

        entry["已领用重量"] = self._fmt(entry["_已领用重量_kg"], entry)
        entry["_已领用记录"] = []

        self._sync_tolerance(entry)
        self._recalc(entry)

        if entry["_已领用重量_kg"]:
            # 领用时的数据要留在凭据里；之后更正出罐重量不覆盖当时的上限。
            entry["_已领用记录"] = [{
                "重量_kg": round(entry["_已领用重量_kg"], 6),
                "可调配上限_kg": round(float(entry.get("_可调配重量_kg") or 0.0), 6),
                "说明": "登记时已领用",
            }]
        return entry, []

    def _parsed(self, raw: Any, label: str, unit: str | None = None) -> float | None:
        try:
            return kg_or_none(raw, field=label, hint=unit)
        except ValueError:
            return None

    def _first_unit(self, raw: dict[str, Any], explicit: str | None) -> str:
        explicit_group = unit_group(explicit)
        if explicit_group is not None:
            return explicit_group
        for key, label in (("feed", "进料净重"), ("out", "出罐重量"), ("evap", "蒸发量")):
            try:
                _, unit = parse_weight(raw[key], field=label, hint=explicit)
            except ValueError:
                continue
            group = unit_group(unit)
            if group is not None:
                return group
        return "kg"

    def _sync_tolerance(self, entry: dict[str, Any]) -> None:
        try:
            entry["_适用量差_kg"] = parse_tolerance(
                entry.get("_量差阈值_raw"), entry.get("_进料净重_kg"))
        except (ValueError, TypeError):
            entry["_适用量差_kg"] = DEFAULT_TOLERANCE_KG
        entry["适用量差"] = self._fmt(entry["_适用量差_kg"], entry)

    # ------------------------------------------------------------------
    # 动作
    # ------------------------------------------------------------------
    def _canonical(self, action: str) -> str:
        return ACTION_ALIASES.get(action, action)

    def _evidence_verified(self, entry: dict[str, Any]) -> bool:
        status = text_or_none(entry.get("_皮重凭据状态"))
        if status is not None:
            if any(k in status for k in ("待核", "待补", "未核", "核对中", "未通过", "缺失")):
                return False
            if any(k in status for k in ("已核", "已验", "已通过", "通过", "已补", "已登记")):
                return True
        return evidence_verified(entry.get("_皮重凭据"))

    def _has_evidence(self, entry: dict[str, Any]) -> bool:
        """已有凭据支撑：结构化凭据已核验，或处理说明里写明了复秤/皮重依据。"""
        return (
            self._evidence_verified(entry)
            or evidence_implied(entry.get("_量差处理"))
        )

    def prepare_action_values(
        self, entry: dict[str, Any], values: dict[str, Any],
    ) -> tuple[bool, str]:
        """动作载荷可以补登皮重凭据、处理结果、核定出罐重量或调整阈值。"""
        evidence = pick(values, *EVIDENCE_ALIASES)
        if evidence is not None:
            entry["_皮重凭据"] = text_or_none(evidence)
            entry["皮重凭据"] = entry["_皮重凭据"] or "待核"
            if entry["_皮重凭据"]:
                entry["_皮重凭据状态"] = "已登记"

        handling = pick(values, *HANDLING_ALIASES)
        if handling is not None:
            entry["_量差处理"] = text_or_none(handling)
            entry["量差处理"] = entry["_量差处理"] or "—"

        status = pick(values, *EVIDENCE_STATUS_ALIASES)
        if status is not None:
            entry["_皮重凭据状态"] = text_or_none(status)

        tank = pick(values, *TANK_ALIASES)
        if tank is not None:
            entry["_罐号"] = text_or_none(tank)

        unit = entry.get("_计量单位", "kg")
        corrected = pick(values, *CORRECTED_ALIASES)
        if corrected is not None:
            parsed = self._parsed(corrected, "核定出罐重量", _unit_hint(unit))
            if parsed is None:
                return False, f"核定出罐重量「{corrected}」无法识别为重量"
            entry["_复核出罐重量_kg"] = parsed
            entry["复核出罐重量"] = self._fmt(parsed, entry)

        tolerance = pick(values, *TOLERANCE_ALIASES)
        if tolerance is not None:
            entry["_量差阈值_raw"] = tolerance

        return True, ""

    def validate_action(self, entry: dict[str, Any], action: str) -> tuple[bool, str]:
        action = self._canonical(action)
        if action == "记录浓缩":
            filter_id = entry.get("关联过滤记录")
            if filter_id is not None:
                try:
                    fid = int(filter_id)
                except (ValueError, TypeError):
                    return False, f"关联过滤记录 ID 无效：{filter_id}"
                if not store.exists_confirmed("filter_station", fid):
                    return False, f"关联过滤记录 {fid} 未确认，请先确认过滤记录后再浓缩"
            return self._check_close(entry)

        if action == "提交确认":
            return self._check_close(entry)

        if action == "复核量差":
            return self._check_review(entry)

        if action in ("核定出罐", "补登皮重凭据"):
            if not self._has_evidence(entry):
                return False, "皮重凭据尚未核验；请先补登凭据编号或复秤记录，再按凭据更正出罐重量"
            corrected = entry.get("_复核出罐重量_kg")
            if corrected is None:
                return False, "缺少核定出罐重量，无法按凭据更正出罐重量"
            issued = self.issued_weight(int(entry.get("id", 0)))
            if corrected + 1e-9 < issued:
                return False, (
                    f"核定出罐重量 {corrected:g} 千克低于本罐已交给调配的累计重量 "
                    f"{issued:g} 千克；交给调配的重量不能超过已有凭据支持的重量")
            if action == "核定出罐":
                return self._check_close(entry)

        return True, ""

    def run_action(
        self, entry_id: int, action: str, values: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        action = self._canonical(action)
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

        if values:
            ok, msg = self.prepare_action_values(entry, values)
            if not ok:
                return None, msg

        ok, msg = self.validate_action(entry, action)
        if not ok:
            return None, msg

        if action == "复核量差":
            self._sync_tolerance(entry)
            self._recalc(entry)
            if entry.get("_量差复核_pass"):
                entry["_量差复核"] = "已复核"
                message = (
                    f"量差复核通过：进料、出罐与蒸发量同为{entry.get('计量单位')}，"
                    f"差额 {entry.get('量差')} 在本次适用量差 {entry.get('适用量差')} 内"
                )
            else:
                message = f"量差复核完成但尚不足以确认：{entry.get('_量差说明')}"
        elif action == "核定出罐":
            self._sync_tolerance(entry)
            self._recalc(entry)
            entry["_量差复核"] = "已核定"
            entry["_量差处理"] = entry["_量差处理"] or "已按皮重凭据更正出罐重量"
            entry["量差处理"] = entry["_量差处理"]
            message = (
                f"出罐重量已按皮重凭据核定为 {entry.get('出罐重量')}，"
                f"可调配重量 {entry.get('可调配重量')}")
        elif action == "补登皮重凭据":
            self._sync_tolerance(entry)
            self._recalc(entry)
            entry["_量差处理"] = entry["_量差处理"] or "已补登皮重凭据"
            entry["量差处理"] = entry["_量差处理"]
            message = (
                f"皮重凭据已补登，按凭据核定的出罐重量 {entry.get('出罐重量')}，"
                f"可调配重量 {entry.get('可调配重量')}")
        else:
            message = f"{self.ENTITY}已{action}"

        entry["status"] = target
        entry["pending"] = target != self.STATUS_ORDER[-1]
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return entry, message

    # ------------------------------------------------------------------
    # 核算
    # ------------------------------------------------------------------
    def _ensure(self, entry: dict[str, Any]) -> None:
        """兼容直接写入仓库或旧版本的数据：缺内部规范字段时按公开字段补齐。

        公开字段后来被改动过（例如值班员把复核出罐重量直接改成 81kg）时同步到内部字段，
        保证核算与展示始终取自同一份数据。
        """
        raw = {
            "feed": pick(entry, *FEED_ALIASES),
            "out": pick(entry, *OUT_ALIASES),
            "evap": pick(entry, *EVAP_ALIASES),
            "unit": pick(entry, *UNIT_ALIASES),
            "corrected": pick(entry, *CORRECTED_ALIASES),
            "tolerance": pick(entry, *TOLERANCE_ALIASES),
            "evidence": pick(entry, *EVIDENCE_ALIASES),
            "evidence_status": pick(entry, *EVIDENCE_STATUS_ALIASES),
            "handling": pick(entry, *HANDLING_ALIASES),
            "used": pick(entry, *USED_ALIASES),
            "tank": pick(entry, *TANK_ALIASES),
        }
        explicit = str(raw["unit"]) if raw["unit"] is not None else None
        if explicit is None and entry.get("_计量单位") is not None:
            explicit = _unit_hint(entry["_计量单位"])

        def sync(internal_key: str, public_alias: tuple[str, ...], label: str, *,
                 override_nonempty: bool = True) -> None:
            value = pick(entry, *public_alias)
            if value is None:
                return
            parsed = self._parsed(value, label, explicit)
            if parsed is None:
                return
            if internal_key not in entry or entry.get(internal_key) != parsed:
                if override_nonempty or entry.get(internal_key) is None:
                    entry[internal_key] = parsed

        sync("_进料净重_kg", FEED_ALIASES, "进料净重")
        if entry.get("_复核出罐重量_kg") is None:
            sync("_出罐重量_kg", OUT_ALIASES, "出罐重量")
        else:
            original = text_or_none(pick(entry, "原出罐重量", "原始出罐重量", "出罐秤单"))
            if original is not None:
                parsed = self._parsed(original, "原出罐重量", explicit)
                if parsed is not None:
                    entry["_出罐重量_kg"] = parsed
        sync("_蒸发量_kg", EVAP_ALIASES, "蒸发量")
        sync("_复核出罐重量_kg", CORRECTED_ALIASES, "核定出罐重量")

        if raw["used"] is not None:
            used = self._parsed(raw["used"], "已领用重量", explicit)
            if used is not None:
                entry["_已领用重量_kg"] = used
        entry.setdefault("_已领用重量_kg", 0.0)

        if "_计量单位" not in entry:
            try:
                entry["_计量单位"] = self._first_unit(raw, explicit)
            except ValueError:
                entry["_计量单位"] = "kg"

        for key, alias, label in (
            ("_皮重凭据", EVIDENCE_ALIASES, "皮重凭据"),
            ("_皮重凭据状态", EVIDENCE_STATUS_ALIASES, "皮重凭据状态"),
            ("_量差处理", HANDLING_ALIASES, "量差处理"),
            ("_罐号", TANK_ALIASES, "罐号"),
        ):
            text = text_or_none(pick(entry, *alias))
            if text is not None and text not in ("—", "待核"):
                entry[key] = text
            elif key not in entry:
                entry[key] = None

        if "_量差阈值_raw" not in entry:
            entry["_量差阈值_raw"] = raw["tolerance"]

        self._sync_tolerance(entry)
        ledger = entry.get("_已领用记录")
        if not isinstance(ledger, list):
            entry["_已领用记录"] = []
            if entry["_已领用重量_kg"]:
                entry["_已领用记录"].append({
                    "重量_kg": round(entry["_已领用重量_kg"], 6),
                    "可调配上限_kg": round(
                        float(entry.get("_可调配重量_kg") or entry["_出罐重量_kg"] or 0.0), 6),
                    "说明": "既有领用凭据",
                })
        self._recalc(entry)

    def _recalc(self, entry: dict[str, Any]) -> dict[str, Any]:
        """重算差额、损耗判定与可调配上限，结果写回 entry。"""
        feed = entry.get("_进料净重_kg")
        out = self._effective_out(entry)
        evap = entry.get("_蒸发量_kg")
        tol = float(entry.get("_适用量差_kg", DEFAULT_TOLERANCE_KG))

        if feed is not None:
            entry["进料净重"] = self._fmt(feed, entry)
        if entry.get("_出罐重量_kg") is not None:
            entry["原出罐重量"] = self._fmt(entry["_出罐重量_kg"], entry)
        if out is not None:
            entry["出罐重量"] = self._fmt(out, entry)
            if entry.get("_复核出罐重量_kg") is not None:
                entry["复核出罐重量"] = self._fmt(out, entry)
        if evap is not None:
            entry["蒸发量"] = self._fmt(evap, entry)
        issued = float(entry.get("_已领用重量_kg") or 0.0)
        entry["已领用重量"] = self._fmt(issued, entry)
        entry["累计领用重量"] = entry["已领用重量"]
        if entry.get("_可调配重量_kg") is not None:
            entry["可调配余量"] = self._fmt(
                max(round(float(entry["_可调配重量_kg"]) - issued, 6), 0.0), entry)

        # 可调配上限只能取已有出罐凭据支持的重量；没有出罐秤单时不推算可领用量。
        if feed is None:
            entry["_可调配重量_kg"] = None
            entry.pop("可调配重量", None)
            entry["_量差复核_pass"] = False
            entry["_量差说明"] = "尚未登记进料净重，无法核定浓缩损耗"
            return entry

        if out is None:
            entry["_可调配重量_kg"] = None
            entry.pop("可调配重量", None)
            entry["_量差复核_pass"] = False
            entry["_量差说明"] = "尚未登记出罐重量，无法与进料净重核对"
            return entry

        entry["_可调配重量_kg"] = round(out, 6)
        entry["可调配重量"] = self._fmt(out, entry)
        entry["可调配上限"] = entry["可调配重量"]
        entry["可调配重量上限"] = entry["可调配重量"]

        if evap is None:
            entry["_量差复核_pass"] = False
            entry["_量差说明"] = "尚未登记蒸发量，无法核对进料、出罐与蒸发量的差额"
            entry.pop("量差", None)
            entry["_量差超限"] = False
            return entry

        diff = round(feed - out - evap, 6)
        entry["_量差_kg"] = diff
        entry["量差"] = self._fmt(diff, entry)
        entry["浓缩损耗"] = entry["量差"]
        entry["_量差超限"] = abs(diff) > tol + 1e-9

        handled = self._has_evidence(entry) and (
            bool(entry.get("_量差处理"))
            or entry.get("_复核出罐重量_kg") is not None
            or self._evidence_verified(entry))
        entry["_量差复核_pass"] = (not entry["_量差超限"]) or handled
        pending_evidence = (
            entry.get("_复核出罐重量_kg") is not None
            and not self._has_evidence(entry))
        if pending_evidence and not entry["_量差复核_pass"]:
            entry["_量差说明"] = (
                f"皮重凭据尚未核验，核定出罐重量暂不作为可调配依据；"
                f"现有凭据支持的出罐重量为 {self._fmt(entry.get('_出罐重量_kg'), entry)}")
        elif pending_evidence:
            entry["_量差说明"] = (
                f"差额 {entry['量差']} 在本次适用量差 {entry['适用量差']} 内；"
                f"皮重凭据待核，核定出罐重量暂不作为可调配依据")
        elif entry["_量差超限"] and not handled:
            entry["_量差说明"] = (
                f"进料净重减出罐重量与蒸发量的差额 {entry['量差']}，"
                f"超出本次适用量差 {entry['适用量差']}，须留下皮重凭据和量差处理结果")
        elif entry["_量差超限"]:
            entry["_量差说明"] = (
                f"差额 {entry['量差']} 超出本次适用量差 {entry['适用量差']}，"
                f"已留皮重凭据和处理结果")
        else:
            entry["_量差说明"] = (
                f"差额 {entry['量差']} 在本次适用量差 {entry['适用量差']} 内")
        return entry

    def _effective_out(self, entry: dict[str, Any]) -> float | None:
        """只有存在皮重凭据时，核定出罐重量才能替代原秤单。

        累计交给调配的重量不能超过已有凭据支持的重量，所以缺凭据时仍按原出罐秤单。
        """
        if entry.get("_复核出罐重量_kg") is not None and self._has_evidence(entry):
            return entry.get("_复核出罐重量_kg")
        return entry.get("_出罐重量_kg")

    def _fmt(self, value_kg: float | None, entry: dict[str, Any]) -> str:
        return "—" if value_kg is None else number_text(value_kg, "kg")

    def _check_close(self, entry: dict[str, Any]) -> tuple[bool, str]:
        """确认浓缩前的量差闭环检查；没有登记称重数据的旧记录不受影响。"""
        self._ensure(entry)
        if entry.get("_进料净重_kg") is None:
            return True, ""
        if entry.get("_出罐重量_kg") is None:
            return False, f"{self.ENTITY} {entry.get('id')} 缺少出罐重量，无法核定浓缩损耗"
        if entry.get("_蒸发量_kg") is None:
            return False, f"{self.ENTITY} {entry.get('id')} 缺少蒸发量，无法核定浓缩损耗"
        self._sync_tolerance(entry)
        self._recalc(entry)
        if not entry.get("_量差复核_pass"):
            return False, entry.get("_量差说明", "量差核对未通过")
        return True, ""

    def _check_review(self, entry: dict[str, Any]) -> tuple[bool, str]:
        self._ensure(entry)
        if entry.get("_进料净重_kg") is None or entry.get("_出罐重量_kg") is None:
            return False, "复核量差须同时有进料净重和出罐秤单"
        if entry.get("_蒸发量_kg") is None:
            return False, "复核量差须有蒸发登记"
        return True, ""

    # ------------------------------------------------------------------
    # 对调配模块的读数接口
    # ------------------------------------------------------------------
    def allocatable_weight(self, entry_id: int) -> tuple[float | None, str]:
        """本罐可交给调配的累计重量上限，等于已有凭据支持的出罐重量。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if entry.get("status") == "已撤回":
            return None, f"{self.ENTITY} {entry_id} 已撤回，不能交给调配领用"
        self._ensure(entry)
        total = entry.get("_可调配重量_kg")
        if total is None:
            return None, entry.get("_量差说明") or "尚无可调配重量"
        if not entry.get("_量差复核_pass"):
            return float(total), entry.get("_量差说明") or "浓缩损耗尚未闭环，可调配量按现有凭据支持"
        return float(total), ""

    def issued_weight(self, entry_id: int) -> float:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return 0.0
        self._ensure(entry)
        return float(entry.get("_已领用重量_kg") or 0.0)

    def remaining_weight(self, entry_id: int) -> float:
        total, _ = self.allocatable_weight(entry_id)
        if total is None:
            return 0.0
        return max(round(total - self.issued_weight(entry_id), 6), 0.0)

    def can_claim(self, entry_id: int, amount_kg: float) -> tuple[bool, str, float]:
        """只读检查：申请量是否不超过当前余量。返回 (ok, message, 当前余量)。"""
        total, msg = self.allocatable_weight(entry_id)
        if total is None:
            return False, msg, 0.0
        remaining = self.remaining_weight(entry_id)
        amount = round(float(amount_kg), 6)
        if amount < 0:
            return False, "领料量不能为负数", remaining
        if amount > remaining + 1e-9:
            return (
                False,
                f"申请 {amount:g} 千克超出本罐当前可调配余量 {remaining:g} 千克"
                f"（可调配上限 {total:g} 千克，已领 {self.issued_weight(entry_id):g} 千克）",
                remaining,
            )
        return True, f"可领 {amount:g} 千克，余量 {remaining:g} 千克", remaining

    def claim(self, entry_id: int, amount_kg: float) -> tuple[bool, str]:
        """调配领用：按实际领料量扣减本罐余量，并保留领用时的上限快照。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return False, f"{self.ENTITY} {entry_id} 不存在或已归档"
        self._ensure(entry)
        ok, msg, _ = self.can_claim(entry_id, amount_kg)
        if not ok:
            return False, msg

        total, _ = self.allocatable_weight(entry_id)
        amount = round(float(amount_kg), 6)
        entry["_已领用重量_kg"] = round(self.issued_weight(entry_id) + amount, 6)
        entry["已领用重量"] = self._fmt(entry["_已领用重量_kg"], entry)
        entry.setdefault("_已领用记录", []).append({
            "重量_kg": amount,
            "可调配上限_kg": round(float(total or 0.0), 6),
        })
        return True, f"已领用 {amount:g} 千克，累计 {self.issued_weight(entry_id):g} 千克"

    def release(self, entry_id: int, amount_kg: float) -> None:
        """调配记录撤回时把领料量退回本罐，便于余量恢复后接着办。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return
        self._ensure(entry)
        amount = round(float(amount_kg), 6)
        issued = max(round(self.issued_weight(entry_id) - amount, 6), 0.0)
        entry["_已领用重量_kg"] = issued
        entry["已领用重量"] = self._fmt(issued, entry)

        # 按最近一次领用逐条冲回，保留更早的凭据快照。
        ledger = entry.get("_已领用记录", [])
        to_release = amount
        for record in reversed(ledger):
            if to_release <= 0:
                break
            take = min(float(record.get("重量_kg", 0.0)), to_release)
            record["重量_kg"] = round(float(record.get("重量_kg", 0.0)) - take, 6)
            to_release = round(to_release - take, 6)
        entry["_已领用记录"] = [r for r in ledger if r.get("重量_kg", 0) > 0]

    def claim_history(self, entry_id: int) -> list[dict[str, Any]]:
        """回查领用凭据：每条保留领用时的可调配上限。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return []
        self._ensure(entry)
        return [dict(record) for record in entry.get("_已领用记录", [])]

    def claimable_gap(self, entry_id: int) -> float:
        """凭据补核后新增的差额空间：当前上限减最近一次领用时上限。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return 0.0
        total, _ = self.allocatable_weight(entry_id)
        records = entry.get("_已领用记录", [])
        if total is None or not records:
            return 0.0
        baseline = float(records[0].get("可调配上限_kg", total))
        return max(round(float(total) - baseline, 6), 0.0)

    # ------------------------------------------------------------------
    # 汇总
    # ------------------------------------------------------------------
    def domain_snapshot(self) -> dict[str, Any]:
        snapshot = super().domain_snapshot()
        snapshot["weighing_pending"] = sum(
            1 for row in store.rows(self.MODULE)
            if row.get("_进料净重_kg") is not None and not row.get("_量差复核_pass")
        )
        return snapshot
