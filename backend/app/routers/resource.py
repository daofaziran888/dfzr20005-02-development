"""统一资源接口：查询、导出、登记和动作按模块 key 分派到领域服务。"""
from __future__ import annotations

import csv
import io
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from app.schemas import ActionPayload, ActionResult, EntryPayload, PageResult
from app.services import service_for
from app.services.blending_honey import BlendingHoneyService
from app.services.concentrate import ConcentrateService

router = APIRouter(prefix="/api", tags=["业务资源"])


def require_service(module: str):
    service = service_for(module)
    if service is None:
        raise HTTPException(status_code=404, detail=f"未知业务模块：{module}")
    return service


@router.get("/{module}", response_model=PageResult[dict])
def list_entries(
    module: str,
    request: Request,
    keyword: str | None = Query(default=None),
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=200),
) -> PageResult[dict]:
    service = require_service(module)
    filters = {
        key: value.strip()
        for key, value in request.query_params.items()
        if key in service.LIST_FIELDS and value.strip()
    }
    items, total = service.list_entries(
        filters=filters, keyword=keyword, status=status, page=page, size=size)
    return PageResult(items=items, total=total, page=page, size=size)


@router.get("/{module}/export")
def export_entries(
    module: str,
    request: Request,
    keyword: str | None = Query(default=None),
    status: str | None = Query(default=None),
) -> StreamingResponse:
    service = require_service(module)
    filters = {
        key: value.strip()
        for key, value in request.query_params.items()
        if key in service.LIST_FIELDS and value.strip()
    }
    items, _ = service.list_entries(
        filters=filters, keyword=keyword, status=status, page=1, size=1_000_000)
    output = io.StringIO()
    output.write("\ufeff")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["id", *service.LIST_FIELDS, "status"])
    for item in items:
        values = [item.get("id"), *(item.get(field, "") for field in service.LIST_FIELDS),
                  item.get("status", "")]
        writer.writerow([
            "'" + str(value) if str(value or "").startswith(("=", "+", "-", "@")) else value
            for value in values
        ])
    return StreamingResponse(
        iter([output.getvalue()]), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{module}.csv"'},
    )


@router.get("/concentrate/{entry_id}/allocation")
def concentrate_allocation(entry_id: int) -> dict[str, Any]:
    """本罐交给调配的累计上限、已领用量与当前余量。"""
    service = require_service("concentrate")
    if not isinstance(service, ConcentrateService):
        raise HTTPException(status_code=500, detail="浓缩工序服务不可用")
    entry = service.get_entry(entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"浓缩记录 {entry_id} 不存在或已归档")
    total, message = service.allocatable_weight(entry_id)
    return {
        "ok": total is not None,
        "message": message or "本罐可调配重量已核定",
        "entry_id": entry_id,
        "可调配上限_kg": total,
        "已领用_kg": service.issued_weight(entry_id),
        "可调配余量_kg": service.remaining_weight(entry_id),
        "领用凭据": service.claim_history(entry_id),
        "补核新增可领空间_kg": service.claimable_gap(entry_id),
        "皮重凭据": entry.get("皮重凭据"),
        "量差": entry.get("量差"),
        "适用量差": entry.get("适用量差"),
        "量差处理": entry.get("量差处理"),
        "可调配重量": entry.get("可调配重量"),
        "已领用重量": entry.get("已领用重量"),
    }


@router.get("/blending_honey/{entry_id}/eligibility")
def blending_eligibility(entry_id: int) -> dict[str, Any]:
    """查询一张配方此刻的真实领用资格，不产生扣减。"""
    service = require_service("blending_honey")
    if not isinstance(service, BlendingHoneyService):
        raise HTTPException(status_code=500, detail="蜂蜜调配服务不可用")
    if service.get_entry(entry_id) is None:
        raise HTTPException(status_code=404, detail=f"调配批次 {entry_id} 不存在或已归档")
    return service.check_eligibility(entry_id)


@router.get("/blending_honey/{entry_id}/formula")
def blending_formula(entry_id: int) -> dict[str, Any]:
    """回查配方：已扣量、待领量、登记时的可调配上限。"""
    service = require_service("blending_honey")
    if not isinstance(service, BlendingHoneyService):
        raise HTTPException(status_code=500, detail="蜂蜜调配服务不可用")
    if service.get_entry(entry_id) is None:
        raise HTTPException(status_code=404, detail=f"调配批次 {entry_id} 不存在或已归档")
    return service.formula_query(entry_id)


@router.get("/{module}/{entry_id}", response_model=dict)
def get_entry(module: str, entry_id: int) -> dict[str, Any]:
    service = require_service(module)
    entry = service.get_entry(entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"{service.ENTITY} {entry_id} 不存在或已归档")
    return entry


@router.post("/{module}", response_model=ActionResult)
def create_entry(module: str, payload: EntryPayload) -> ActionResult:
    service = require_service(module)
    entry, missing = service.create_entry(payload.values)
    if missing:
        return ActionResult(ok=False, message=f"缺少必填字段：{'、'.join(missing)}")
    return ActionResult(ok=True, message=f"{service.ENTITY}已登记", entry=entry)


@router.post("/{module}/{entry_id}/actions", response_model=ActionResult)
def run_action(module: str, entry_id: int, payload: ActionPayload) -> ActionResult:
    service = require_service(module)
    entry, message = service.run_action(
        entry_id, payload.action.strip(), payload.merged_values() or None)
    return ActionResult(ok=entry is not None, message=message, entry=entry)
