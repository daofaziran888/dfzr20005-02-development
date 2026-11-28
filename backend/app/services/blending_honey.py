"""蜂蜜调配领域服务：承接浓缩后的蜂蜜进行风味调配。

配方登记时关联本罐的可调配重量：配方先记下申请领料量、当时余量和待领量，
实际领料时从本罐扣减。余量不足的配方仍可保留，但无法确认；
等本罐因皮重凭据补核而增加可调配重量后，可以接着办。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.concentrate import ConcentrateService
from app.services.weighing import kg_or_none, number_text, pick, text_or_none
from app.store import store

REQUEST_ALIASES = (
    "申请领料量", "申请领用重量", "申请重量", "领料量", "申请量", "待领量",
    "申请领用量", "配方申请量")
FORMULA_ALIASES = ("配方员", "配方人", "申请人", "配方申请人")
ISSUE_ALIASES = (
    "本次领料量", "实际领料量", "本次领用重量", "实领重量", "实际领用量",
    "领用量", "实领量")
CONCENTRATE_ALIASES = ("关联浓缩记录", "关联浓缩", "浓缩记录", "本罐浓缩记录")
TANK_ALIASES = ("罐号", "本罐", "浓缩罐号")

ACTION_ALIASES = {
    "开配方": "确认调配",
    "开工": "确认调配",
    "受理配方": "确认调配",
    "开办配方": "确认调配",
    "领料": "登记领料",
    "实际领料": "登记领料",
    "登记实际领料": "登记领料",
    "退回领料": "撤回记录",
}

_concentrate = ConcentrateService()


def _fmt(value: float | None) -> str:
    return "—" if value is None else number_text(value, "kg")


class BlendingHoneyService(BaseModuleService):
    MODULE = "blending_honey"
    ENTITY = "调配批次"
    OPERATION_TERM = "确认调配"
    LIST_FIELDS = [
        "蜜源配比", "调配日期", "色泽评分", "风味描述",
        "关联浓缩记录", "配方员", "申请领料量", "最后领料", "已扣量",
        "待领重量", "可调配余量", "登记编号", "负责人", "生效版本", "备注说明",
    ]
    REQUIRED_FIELDS = ["蜜源配比", "调配日期", "色泽评分", "关联浓缩记录"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {
        "确认调配": "已确认",
        "开配方": "已确认",
        "开工": "已确认",
        "受理配方": "已确认",
        "提交确认": "待确认",
        "撤回记录": "已撤回",
        "登记领料": "待确认",
        "领料": "待确认",
        "实际领料": "待确认",
    }
    NEGATIVE_ACTIONS = ["撤回记录"]

    # ------------------------------------------------------------------
    # 登记配方
    # ------------------------------------------------------------------
    def validate_create(self, values: dict[str, Any]) -> tuple[bool, str]:
        conc_id = pick(values, *CONCENTRATE_ALIASES)
        if conc_id is not None:
            try:
                cid = int(conc_id)
            except (ValueError, TypeError):
                return False, f"关联浓缩记录 ID 无效：{conc_id}"
            if not store.exists("concentrate", cid):
                return False, f"关联浓缩记录 {cid} 不存在或已被撤回"

        request_raw = pick(values, *REQUEST_ALIASES)
        if request_raw is not None:
            try:
                requested = kg_or_none(request_raw, field="申请领料量")
            except ValueError as exc:
                return False, str(exc)
            if requested is not None and requested <= 0:
                return False, "申请领料量须大于 0"
            if requested is not None and conc_id is not None:
                total, msg = _concentrate.allocatable_weight(int(conc_id))
                if total is not None and requested > total + 1e-9:
                    return False, (
                        f"配方申请 {requested:g} 千克超过本罐可调配重量 {total:g} 千克，"
                        f"请核对关联浓缩记录")
        return True, ""

    def _canonical(self, action: str) -> str:
        return ACTION_ALIASES.get(action, action)

    def _ensure(self, entry: dict[str, Any]) -> None:
        """兼容旧数据或直接写入仓库的记录：缺内部字段时按公开字段补齐。"""
        if "_申请领料量_kg" in entry:
            self._backfill_snapshot(entry)
            return
        request_raw = pick(entry, *REQUEST_ALIASES)
        if request_raw is not None:
            try:
                entry["_申请领料量_kg"] = float(
                    kg_or_none(request_raw, field="申请领料量") or 0.0)
            except ValueError:
                entry["_申请领料量_kg"] = None
        else:
            entry["_申请领料量_kg"] = None

        issued_raw = pick(entry, "已扣量", "已扣重量", "实领重量", "实际领料量")
        issued = 0.0
        if issued_raw is not None:
            try:
                issued = float(kg_or_none(issued_raw, field="已扣量") or 0.0)
            except ValueError:
                issued = 0.0
        entry["_已扣重量_kg"] = issued
        entry["_实领重量_kg"] = issued
        entry["_最后领料_kg"] = float(issued) if issued else None
        entry["_配方员"] = text_or_none(pick(entry, *FORMULA_ALIASES))
        entry["_罐号"] = text_or_none(pick(entry, *TANK_ALIASES))
        entry["_登记时可调配上限_kg"] = None
        entry["_登记时余量_kg"] = None
        entry["_登记时可领"] = None
        self._backfill_snapshot(entry)
        self._sync_display(entry)

    def _backfill_snapshot(self, entry: dict[str, Any]) -> None:
        """直接写入仓库的配方缺登记快照时，按当前本罐可调配重量补一次。"""
        if entry.get("_登记时可调配上限_kg") is not None:
            return
        conc_id = entry.get("关联浓缩记录")
        if conc_id is None:
            return
        try:
            cid = int(conc_id)
        except (ValueError, TypeError):
            return
        total, _ = _concentrate.allocatable_weight(cid)
        if total is None:
            return
        entry["_登记时可调配上限_kg"] = round(total, 6)
        entry["_登记时余量_kg"] = _concentrate.remaining_weight(cid)

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry, missing = super().create_entry(values)
        if entry is None:
            return entry, missing

        request_raw = pick(values, *REQUEST_ALIASES)
        requested = 0.0
        entry["_申请领料量_kg"] = None
        if request_raw is not None:
            try:
                requested = float(kg_or_none(request_raw, field="申请领料量") or 0.0)
                entry["_申请领料量_kg"] = round(requested, 6)
            except ValueError:
                entry["_申请领料量_kg"] = None

        entry["_已扣重量_kg"] = 0.0
        entry["_实领重量_kg"] = 0.0
        entry["_最后领料_kg"] = None
        entry["_配方员"] = text_or_none(pick(values, *FORMULA_ALIASES))
        entry["配方员"] = entry["_配方员"] or "—"
        entry["_罐号"] = text_or_none(pick(values, *TANK_ALIASES))

        conc_id = entry.get("关联浓缩记录")
        self._snapshot_allocation(entry, conc_id)
        self._sync_display(entry)
        return entry, []

    def _snapshot_allocation(self, entry: dict[str, Any], conc_id: Any) -> None:
        """登记配方时关联本罐的可调配重量，记下当时余量与待领量。"""
        entry["_登记时可调配上限_kg"] = None
        entry["_登记时余量_kg"] = None
        entry["_登记时可领"] = None
        if conc_id is None:
            return
        try:
            cid = int(conc_id)
        except (ValueError, TypeError):
            return
        total, _ = _concentrate.allocatable_weight(cid)
        if total is None:
            entry["_登记时可领"] = False
            return
        remaining = _concentrate.remaining_weight(cid)
        entry["_登记时可调配上限_kg"] = round(total, 6)
        entry["_登记时余量_kg"] = round(remaining, 6)
        requested = entry.get("_申请领料量_kg") or 0.0
        entry["_登记时可领"] = requested <= remaining + 1e-9

    def _sync_display(self, entry: dict[str, Any]) -> None:
        requested = entry.get("_申请领料量_kg")
        issued = entry.get("_已扣重量_kg", 0.0) or 0.0
        pending = 0.0 if requested is None else max(round(requested - issued, 6), 0.0)

        if issued <= 0 and not entry.get("_最后领料_kg"):
            entry["最后领料"] = "—"
        else:
            entry["最后领料"] = _fmt(entry.get("_最后领料_kg"))

        entry["申请领料量"] = _fmt(requested)
        entry["申请领用重量"] = entry["申请领料量"]
        entry["实领重量"] = _fmt(issued if requested is not None else None)
        entry["已扣量"] = _fmt(issued if requested is not None else None)
        entry["已领用量"] = entry["已扣量"]
        entry["待领重量"] = _fmt(pending if requested is not None else None)
        entry["待领量"] = entry["待领重量"]

        conc_id = entry.get("关联浓缩记录")
        total: float | None = None
        if conc_id is not None:
            try:
                total, _ = _concentrate.allocatable_weight(int(conc_id))
            except (ValueError, TypeError):
                total = None
        if total is None:
            entry["可调配余量"] = "—"
            entry["_可调配余量_kg"] = None
            entry["_当前可领"] = False
            entry["_缺口_kg"] = None
            return

        remaining = _concentrate.remaining_weight(int(conc_id))
        entry["_可调配余量_kg"] = remaining
        entry["_可调配上限_kg"] = total
        entry["可调配余量"] = _fmt(remaining)
        entry["_缺口_kg"] = max(round(pending - remaining, 6), 0.0)
        entry["_当前可领"] = entry["_缺口_kg"] <= 1e-9

    def prepare_action_values(
        self, entry: dict[str, Any], values: dict[str, Any],
    ) -> tuple[bool, str]:
        amount_raw = pick(values, *ISSUE_ALIASES)
        if amount_raw is not None:
            entry["_本次领料_raw"] = amount_raw
        evidence = pick(values, "配方凭据", "受理凭据")
        if evidence is not None:
            entry["_配方凭据"] = text_or_none(evidence)
        return True, ""

    # ------------------------------------------------------------------
    # 动作
    # ------------------------------------------------------------------
    def validate_action(self, entry: dict[str, Any], action: str) -> tuple[bool, str]:
        action = self._canonical(action)
        self._ensure(entry)
        if action in ("确认调配", "提交确认", "登记领料", "领料", "实际领料"):
            conc_id = entry.get("关联浓缩记录")
            if conc_id is None:
                if action == "确认调配":
                    return False, "尚未关联浓缩记录，无法确认调配"
            else:
                try:
                    cid = int(conc_id)
                except (ValueError, TypeError):
                    return False, f"关联浓缩记录 ID 无效：{conc_id}"
                if action == "确认调配" and not store.exists_confirmed("concentrate", cid):
                    return False, f"关联浓缩记录 {cid} 未确认，请先确认浓缩记录后再调配"

            self._sync_display(entry)
            if entry.get("_申请领料量_kg") is not None and action == "确认调配":
                if not entry.get("_当前可领"):
                    return False, (
                        f"配方 {entry.get('id')} 的待领量 {_fmt(entry.get('_申请领料量_kg'))} "
                        f"超过本罐可调配余量 {_fmt(entry.get('_可调配余量_kg'))}，"
                        f"领不够暂时无法确认；待本罐余量增加后可接着办")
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

        if action == "确认调配" and entry.get("_申请领料量_kg") is not None:
            conc_id = entry.get("关联浓缩记录")
            cid = int(conc_id)
            requested = float(entry["_申请领料量_kg"])
            issued = float(entry.get("_已扣重量_kg", 0.0) or 0.0)
            pending = max(round(requested - issued, 6), 0.0)
            if pending > 0:
                ok, claim_msg = _concentrate.claim(cid, pending)
                if not ok:
                    return None, f"领不够，配方暂时无法确认：{claim_msg}；待本罐余量增加后可接着办"
                entry["_已扣重量_kg"] = round(issued + pending, 6)
                entry["_实领重量_kg"] = entry["_已扣重量_kg"]
                entry["_最后领料_kg"] = pending
            msg = (
                f"配方已确认，实际领料 {_fmt(entry.get('_已扣重量_kg'))}，"
                f"本罐余量 {_fmt(_concentrate.remaining_weight(cid))}")
        elif action == "撤回记录":
            conc_id = entry.get("关联浓缩记录")
            issued = float(entry.get("_已扣重量_kg", 0.0) or 0.0)
            if conc_id is not None and issued > 0:
                _concentrate.release(int(conc_id), issued)
                entry["_已扣重量_kg"] = 0.0
                entry["_实领重量_kg"] = 0.0
                msg = f"调配记录已撤回，退回本罐领料 {_fmt(issued)}"
            else:
                msg = f"{self.ENTITY}已{action}"
        elif action in ("登记领料", "领料", "实际领料"):
            conc_id = entry.get("关联浓缩记录")
            amount_raw = entry.get("_本次领料_raw")
            amount = kg_or_none(amount_raw, field="本次领料量") if amount_raw else None
            if amount is None:
                return None, "登记领料须填写本次实际领料量"
            requested = entry.get("_申请领料量_kg")
            if requested is None:
                return None, "该配方未登记申请领料量，请先补登申请量"
            issued = float(entry.get("_已扣重量_kg", 0.0) or 0.0)
            pending = max(round(float(requested) - issued, 6), 0.0)
            if amount > pending + 1e-9:
                return None, f"本次领料 {amount:g} 千克超过配方待领量 {pending:g} 千克"
            ok, claim_msg = _concentrate.claim(int(conc_id), amount)
            if not ok:
                return None, f"领不够，本次领料无法受理：{claim_msg}"
            entry["_已扣重量_kg"] = round(issued + amount, 6)
            entry["_实领重量_kg"] = entry["_已扣重量_kg"]
            entry["_最后领料_kg"] = amount
            msg = f"已登记实际领料 {amount:g} 千克，待领 {_fmt(max(pending - amount, 0))}"
        else:
            msg = f"{self.ENTITY}已{action}"

        self._sync_display(entry)
        entry["status"] = target
        entry["pending"] = target != self.STATUS_ORDER[-1]
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return entry, msg

    # ------------------------------------------------------------------
    # 领用资格查询
    # ------------------------------------------------------------------
    def check_eligibility(self, entry_id: int) -> dict[str, Any]:
        """查询一张配方在此刻的真实领用资格，不产生任何扣减。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return {"ok": False, "message": f"调配批次 {entry_id} 不存在或已归档"}
        if entry.get("status") == "已撤回":
            return {"ok": False, "message": f"调配批次 {entry_id} 已撤回"}
        self._ensure(entry)
        if entry.get("_申请领料量_kg") is None:
            return {
                "ok": False,
                "message": "该配方未登记申请领料量，无法核定领用资格",
                "entry_id": entry_id,
            }
        self._sync_display(entry)
        conc_id = int(entry.get("关联浓缩记录"))
        requested = float(entry["_申请领料量_kg"])
        issued = float(entry.get("_已扣重量_kg", 0.0) or 0.0)
        pending = max(round(requested - issued, 6), 0.0)
        total, total_msg = _concentrate.allocatable_weight(conc_id)
        remaining = _concentrate.remaining_weight(conc_id)
        eligible = total is not None and pending <= remaining + 1e-9
        return {
            "ok": eligible,
            "entry_id": entry_id,
            "浓缩记录": conc_id,
            "配方员": entry.get("配方员"),
            "申请领料量_kg": requested,
            "已扣量_kg": issued,
            "待领量_kg": pending,
            "可调配上限_kg": total,
            "可调配余量_kg": remaining,
            "缺口_kg": max(round(pending - remaining, 6), 0.0) if total is not None else None,
            "登记时可调配上限_kg": entry.get("_登记时可调配上限_kg"),
            "登记时余量_kg": entry.get("_登记时余量_kg"),
            "message": (
                f"可受理：待领 {pending:g} 千克，本罐余量 {remaining:g} 千克"
                if eligible else
                f"无法受理：待领 {pending:g} 千克，本罐余量 {remaining:g} 千克"
                + (f"；{total_msg}" if total is None else "")
            ),
        }

    def check_claim_eligibility(
        self, conc_id: int, amount_kg: float, *, exclude_entry_id: int | None = None,
    ) -> dict[str, Any]:
        """按本罐当前余量核定一个申请量能否受理，不产生扣减。"""
        total, msg = _concentrate.allocatable_weight(conc_id)
        remaining = _concentrate.remaining_weight(conc_id)
        amount = round(float(amount_kg), 6)
        eligible = total is not None and amount <= remaining + 1e-9
        return {
            "ok": eligible,
            "浓缩记录": conc_id,
            "申请领料量_kg": amount,
            "可调配上限_kg": total,
            "已领用_kg": _concentrate.issued_weight(conc_id),
            "可调配余量_kg": remaining,
            "缺口_kg": max(round(amount - remaining, 6), 0.0) if total is not None else None,
            "message": (
                f"可受理：申请 {amount:g} 千克，本罐余量 {remaining:g} 千克"
                if eligible else
                f"无法受理：申请 {amount:g} 千克超出本罐余量 {remaining:g} 千克"
                + (f"；{msg}" if total is None else "")
            ),
        }

    def issue(self, entry_id: int, amount_kg: float) -> tuple[bool, str]:
        """按实际领料量给配方领料；可分批领，待领量随之减少。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return False, f"{self.ENTITY} {entry_id} 不存在或已归档"
        self._ensure(entry)
        ok, msg = self.validate_action(entry, "登记领料")
        if not ok:
            return False, msg
        requested = entry.get("_申请领料量_kg")
        if requested is None:
            return False, "该配方未登记申请领料量"
        conc_id_raw = entry.get("关联浓缩记录")
        if conc_id_raw is None:
            return False, "该配方未关联浓缩记录，无法领料"
        conc_id = int(conc_id_raw)
        issued = float(entry.get("_已扣重量_kg", 0.0) or 0.0)
        pending = max(round(float(requested) - issued, 6), 0.0)
        amount = round(float(amount_kg), 6)
        if amount <= 0:
            return False, "领料量须大于 0"
        if amount > pending + 1e-9:
            return False, f"本次领料 {amount:g} 千克超过配方待领量 {pending:g} 千克"
        ok, claim_msg = _concentrate.claim(conc_id, amount)
        if not ok:
            return False, claim_msg
        entry["_已扣重量_kg"] = round(issued + amount, 6)
        entry["_实领重量_kg"] = entry["_已扣重量_kg"]
        entry["_最后领料_kg"] = amount
        self._sync_display(entry)
        return True, f"已领料 {amount:g} 千克，待领 {_fmt(max(pending - amount, 0))}"

    def formula_query(self, entry_id: int) -> dict[str, Any]:
        """回查单张配方：已扣量、待领量、登记时的上限与当前余量。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return {"ok": False, "message": f"调配批次 {entry_id} 不存在或已归档"}
        self._ensure(entry)
        self._sync_display(entry)
        return {
            "ok": True,
            "entry_id": entry_id,
            "配方员": entry.get("配方员"),
            "关联浓缩记录": entry.get("关联浓缩记录"),
            "申请领料量_kg": entry.get("_申请领料量_kg"),
            "已扣量_kg": entry.get("_已扣重量_kg"),
            "待领量_kg": (
                max(round(float(entry["_申请领料量_kg"]) - float(entry.get("_已扣重量_kg", 0.0) or 0.0), 6), 0.0)
                if entry.get("_申请领料量_kg") is not None else None),
            "可调配上限_kg": entry.get("_可调配上限_kg"),
            "可调配余量_kg": entry.get("_可调配余量_kg"),
            "登记时可调配上限_kg": entry.get("_登记时可调配上限_kg"),
            "登记时余量_kg": entry.get("_登记时余量_kg"),
            "当前可领": entry.get("_当前可领"),
            "status": entry.get("status"),
            "message": "配方领用记录已核对",
        }
