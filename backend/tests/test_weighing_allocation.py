"""浓缩称重核定与调配领用的现场流程测试。

对应一罐蜂蜜的完整核对：
进料净重 100 千克、出罐秤单 79 千克、蒸发登记 19 千克，先前已领 60 千克；
两张不同班的待领配方分别申请 19 千克和 20 千克，皮重凭据先待核、后核定为 81 千克。
"""
from __future__ import annotations

import pytest

from app.seed import SEED_ROWS
from app.services import service_for
from app.store import store


@pytest.fixture(autouse=True)
def reset_store():
    store._tables = {name: [dict(row) for row in rows] for name, rows in SEED_ROWS.items()}
    yield


TANK = 3  # 种子数据里的 ZK-500L-07
FORMULA_A = 3  # 早班 19 千克
FORMULA_B = 4  # 夜班 20 千克


def concentrate():
    return service_for("concentrate")


def blending():
    return service_for("blending_honey")


def test_same_unit_required_for_three_weighings():
    svc = concentrate()
    entry, missing = svc.create_entry({
        "真空度设定": "-0.095MPa", "浓缩温度": "47°C",
        "蒸发水量": "19kg", "关联过滤记录": 2,
        "进料净重": "100 千克", "出罐重量": "79000 克", "蒸发量": "19 千克",
    })
    assert entry is None
    assert "同一单位" in missing[0] or "单位" in missing[0]


def test_difference_within_tolerance_needs_no_evidence():
    svc = concentrate()
    entry, missing = svc.create_entry({
        "真空度设定": "-0.095MPa", "浓缩温度": "47°C",
        "蒸发水量": "19kg", "关联过滤记录": 2,
        "进料净重": "100 千克", "出罐重量": "79 千克", "蒸发量": "20 千克",
        "适用量差": "2 千克",
    })
    assert entry is not None, missing
    assert entry["量差"] == "1kg"
    assert entry["可调配重量"] == "79kg"
    assert entry["_量差复核_pass"] is True


def test_difference_over_tolerance_needs_evidence_and_reason():
    svc = concentrate()
    entry, missing = svc.create_entry({
        "真空度设定": "-0.095MPa", "浓缩温度": "47°C",
        "蒸发水量": "19kg", "关联过滤记录": 2,
        "进料净重": "100 千克", "出罐重量": "79 千克", "蒸发量": "19 千克",
        "适用量差": "1 千克",
    })
    assert entry is not None, missing
    ok, message = svc.run_action(entry["id"], "记录浓缩")
    assert ok is None
    assert "超出本次适用量差" in message


def test_seed_tank_difference_is_over_applicable_tolerance():
    entry = store.find("concentrate", TANK)
    assert entry["进料净重"] == "100 千克"
    assert entry["出罐重量"] == "79 千克"
    assert entry["蒸发量"] == "19 千克"
    assert entry["已领用重量"] == "60 千克"
    total, message = concentrate().allocatable_weight(TANK)
    assert total == 79.0
    assert "超出本次适用量差" in message
    assert concentrate().remaining_weight(TANK) == 19.0


def test_existing_issuance_is_kept_in_claim_history():
    history = concentrate().claim_history(TANK)
    assert history[0]["重量_kg"] == 60.0
    assert history[0]["可调配上限_kg"] == 79.0


def test_first_timepoint_only_one_formula_can_start():
    a = blending().check_eligibility(FORMULA_A)
    b = blending().check_eligibility(FORMULA_B)
    assert a["ok"] is True
    assert b["ok"] is False
    assert b["待领量_kg"] == 20.0
    assert b["可调配余量_kg"] == 19.0

    entry, message = blending().run_action(FORMULA_A, "确认调配")
    assert entry is not None, message
    assert entry["已扣量"] == "19kg"
    assert entry["待领重量"] == "0kg"
    assert concentrate().remaining_weight(TANK) == 0.0

    entry, message = blending().run_action(FORMULA_B, "确认调配")
    assert entry is None
    assert "领不够" in message


def test_second_timepoint_after_tare_evidence_opens_room():
    # 值班员按皮重凭据把出罐更正到 81 千克，处理结果一并留下；
    # 先前只领了 60 千克，所以补核后余量 21 千克足够受理 20 千克的配方。
    ok, message = concentrate().run_action(TANK, "核定出罐", {
        "皮重凭据": "PT-2026-11-28-03（复秤单，皮重 2kg）",
        "核定出罐重量": "81 千克",
        "量差处理": "复秤确认原秤单未扣皮重，出罐更正为 81 千克",
    })
    assert ok is not None, message
    assert ok["出罐重量"] == "81kg"
    assert ok["可调配重量"] == "81kg"
    assert ok["原出罐重量"] == "79kg"

    total, _ = concentrate().allocatable_weight(TANK)
    assert total == 81.0
    assert concentrate().issued_weight(TANK) == 60.0
    assert concentrate().remaining_weight(TANK) == 21.0
    assert concentrate().claimable_gap(TANK) == 2.0

    b = blending().check_eligibility(FORMULA_B)
    assert b["ok"] is True
    assert b["可调配余量_kg"] == 21.0

    entry, message = blending().run_action(FORMULA_B, "确认调配")
    assert entry is not None, message
    assert entry["已扣量"] == "20kg"

    # 同罐交给调配的累计重量不得超过已有凭据支持的 81 千克。
    assert concentrate().issued_weight(TANK) == 80.0
    assert concentrate().remaining_weight(TANK) == 1.0
    assert concentrate().can_claim(TANK, 2.0)[0] is False
    assert blending().check_eligibility(FORMULA_A)["ok"] is False


def test_second_timepoint_after_earlier_formula_still_limited():
    """若皮重待核时先开的是 19 千克那张，补核到 81 千克后余量只剩 2 千克。"""
    entry, message = blending().run_action(FORMULA_A, "确认调配")
    assert entry is not None, message

    ok, message = concentrate().run_action(TANK, "核定出罐", {
        "皮重凭据": "PT-2026-11-28-04（复秤单）",
        "核定出罐重量": "81 千克",
        "量差处理": "复秤确认原秤单未扣皮重",
    })
    assert ok is not None, message
    assert concentrate().remaining_weight(TANK) == 2.0

    b = blending().check_eligibility(FORMULA_B)
    assert b["ok"] is False
    assert b["缺口_kg"] == 18.0
    assert blending().run_action(FORMULA_B, "确认调配")[0] is None


def test_both_timepoints_without_evidence_before_correction():
    """皮重还待核时先开一张；核定 81 千克只多出 2 千克，另一张仍照实判为无法受理。"""
    before = {
        "a": blending().check_eligibility(FORMULA_A),
        "b": blending().check_eligibility(FORMULA_B),
    }
    assert before["a"]["ok"] and not before["b"]["ok"]

    entry, message = blending().run_action(FORMULA_A, "确认调配")
    assert entry is not None, message

    concentrate().run_action(TANK, "核定出罐", {
        "皮重凭据": "PT-2026-11-28-03（复秤单）",
        "核定出罐重量": "81 千克",
        "量差处理": "复秤确认原秤单未扣皮重",
    })
    after_b = blending().check_eligibility(FORMULA_B)
    after_a = blending().check_eligibility(FORMULA_A)
    # 已领 60 + 19 = 79，补核后的上限 81 只剩 2 千克，20 千克的配方仍不能确认。
    assert after_b["ok"] is False
    assert after_b["可调配余量_kg"] == 2.0
    assert "领不够" in blending().run_action(FORMULA_B, "确认调配")[1]
    assert after_a["ok"] is True
    assert after_a["待领量_kg"] == 0.0

    query = blending().formula_query(FORMULA_A)
    assert query["已扣量_kg"] == 19.0
    assert query["待领量_kg"] == 0.0

    query_b = blending().formula_query(FORMULA_B)
    assert query_b["已扣量_kg"] == 0.0
    assert query_b["待领量_kg"] == 20.0


def test_formula_over_allocatable_is_not_created():
    entry, missing = blending().create_entry({
        "蜜源配比": "超量配方", "调配日期": "2026-11-28", "色泽评分": "9",
        "关联浓缩记录": TANK, "配方员": "配方员-丙", "申请领料量": "85 千克",
    })
    assert entry is None
    assert "超过本罐可调配重量" in missing[0]


def test_partial_issue_reduces_pending_and_can_continue():
    entry, message = blending().create_entry({
        "蜜源配比": "分批领用配方", "调配日期": "2026-11-28", "色泽评分": "9",
        "关联浓缩记录": TANK, "配方员": "配方员-丁", "申请领料量": "30 千克",
    })
    assert entry is not None, message

    ok, message = blending().issue(entry["id"], 10.0)
    assert ok, message
    assert blending().formula_query(entry["id"])["待领量_kg"] == 20.0
    assert concentrate().remaining_weight(TANK) == 9.0

    ok, message = blending().issue(entry["id"], 10.0)
    assert not ok
    assert "余量" in message

    entry2, message = blending().run_action(entry["id"], "确认调配")
    assert entry2 is None
    assert "领不够" in message


def test_withdraw_restores_tank_balance():
    entry, message = blending().run_action(FORMULA_A, "确认调配")
    assert entry is not None, message
    assert concentrate().remaining_weight(TANK) == 0.0

    withdrawn, message = blending().run_action(FORMULA_A, "撤回记录")
    assert withdrawn is not None, message
    assert withdrawn["status"] == "已撤回"
    assert concentrate().remaining_weight(TANK) == 19.0
    assert blending().check_eligibility(FORMULA_B)["ok"] is False


def test_legacy_row_without_internal_fields_still_checks():
    """直接写入仓库的旧记录没有内部规范字段，也要按同一口径核对。"""
    store.rows("concentrate").append({
        "id": 99, "status": "已确认", "pending": False, "abnormal": False,
        "真空度设定": "-0.095MPa", "浓缩温度": "47°C", "蒸发水量": "19kg",
        "关联过滤记录": 2,
        "进料净重": "100 千克", "出罐重量": "79 千克", "蒸发量": "19 千克",
        "适用量差": "2%", "已领用重量": "60 千克", "皮重凭据": "待核",
    })
    total, _ = concentrate().allocatable_weight(99)
    assert total == 79.0
    assert concentrate().remaining_weight(99) == 19.0
    assert concentrate().claim_history(99)[0]["重量_kg"] == 60.0


def test_correction_below_issued_weight_is_refused():
    """更正后的出罐重量不能低于已经交给调配的累计重量。"""
    blending().run_action(FORMULA_A, "确认调配")  # 已领 60 + 19 = 79
    ok, message = concentrate().run_action(TANK, "核定出罐", {
        "皮重凭据": "PT-2026-11-28-05（复秤单）",
        "核定出罐重量": "78 千克",
        "量差处理": "复秤记录",
    })
    assert ok is None
    assert "已交给调配的累计重量" in message


def test_flat_action_payload_supports_values():
    """动作载荷平铺提交也能受理。"""
    service = concentrate()
    entry = store.find("concentrate", TANK)
    ok, msg = service.prepare_action_values(entry, {"皮重凭据": "PT-06", "核定出罐重量": "81 千克"})
    assert ok, msg
    assert entry["_复核出罐重量_kg"] == 81.0
