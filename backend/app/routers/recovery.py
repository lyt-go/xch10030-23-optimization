"""修复实施中断恢复路由：围绕工序恢复凭据的收件、复核与续验。

仅做请求解析与结果包装，所有业务判断与状态流转都在 restore_recovery 服务内完成。
"""
from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from app.schemas import ActionResult
from app.services.restore_recovery import RestoreRecoveryError, recovery_service

router = APIRouter(prefix="/api/restore", tags=["工序恢复凭据"])


class RecoveryOpenPayload(BaseModel):
    front_image: str
    captured_at: str
    batch: str = ""
    operator: str = ""


class FrontMeasurementPayload(BaseModel):
    measured_by: str
    readings: str


class BackIntakePayload(BaseModel):
    source: str
    image_ref: str
    captured_at: str
    batch: str = ""
    delivery_state: str = "已收件"


class ReceiptPayload(BaseModel):
    receipt_no: str


class BackReviewPayload(BaseModel):
    receipt_no: str
    eligible: bool


def _ok(snapshot: dict[str, Any], message: str) -> ActionResult:
    return ActionResult(ok=True, message=message, entry=snapshot)


def _fail(message: str) -> ActionResult:
    return ActionResult(ok=False, message=message)


@router.get("/recoveries", response_model=dict)
def list_recoveries() -> dict[str, Any]:
    """列出所有中断恢复中的工序及其凭据核对状态。"""
    items = recovery_service.list_recoveries()
    return {"items": items, "total": len(items)}


@router.get("/recoveries/{entry_id}", response_model=dict)
def get_recovery(entry_id: int) -> dict[str, Any]:
    """按原案回查单个工序的全部恢复凭据（含已采纳原影像与采集时间）。"""
    try:
        return recovery_service.recovery_status(entry_id)
    except RestoreRecoveryError as exc:
        return {"ok": False, "message": str(exc)}


@router.post("/recoveries/{entry_id}/open", response_model=ActionResult)
def open_recovery(entry_id: int, payload: RecoveryOpenPayload) -> ActionResult:
    """中断重开：建立工序恢复凭据，登记第一次上传时已收件的前图。"""
    try:
        snapshot = recovery_service.open_recovery(
            entry_id,
            front_image=payload.front_image,
            captured_at=payload.captured_at,
            batch=payload.batch,
            operator=payload.operator,
        )
    except RestoreRecoveryError as exc:
        return _fail(str(exc))
    return _ok(snapshot, f"工序 {entry_id} 已重开，前图已收件，可继续补齐后图")


@router.post("/recoveries/{entry_id}/front-measurement", response_model=ActionResult)
def sign_front_measurement(entry_id: int, payload: FrontMeasurementPayload) -> ActionResult:
    """馆外复核员用前图实测并签收验收证据，签收后长期有效。"""
    try:
        snapshot = recovery_service.sign_front_measurement(
            entry_id, measured_by=payload.measured_by, readings=payload.readings,
        )
    except RestoreRecoveryError as exc:
        return _fail(str(exc))
    return _ok(snapshot, f"前图实测凭据 {snapshot['front']['measurement_receipt_no']} 已签收，续验持续有效")


@router.post("/recoveries/{entry_id}/back-intake", response_model=ActionResult)
def intake_back(entry_id: int, payload: BackIntakePayload) -> ActionResult:
    """登记后图收件凭据（原时候相机文件或现场重拍；可先登记为传输中）。"""
    try:
        snapshot = recovery_service.intake_back(
            entry_id,
            source=payload.source,
            image_ref=payload.image_ref,
            captured_at=payload.captured_at,
            batch=payload.batch,
            delivery_state=payload.delivery_state,
        )
    except RestoreRecoveryError as exc:
        return _fail(str(exc))
    candidate = snapshot["back_candidates"][-1]
    return _ok(snapshot, f"后图收件凭据 {candidate['receipt_no']} 已登记（{candidate['delivery_state']}）")


@router.post("/recoveries/{entry_id}/back-retry", response_model=ActionResult)
def retry_back(entry_id: int, payload: ReceiptPayload) -> ActionResult:
    """复核员重试原读数请求，传输中的原时候相机文件到达后转为已收件。"""
    try:
        snapshot = recovery_service.retry_back(entry_id, payload.receipt_no)
    except RestoreRecoveryError as exc:
        return _fail(str(exc))
    return _ok(snapshot, f"{payload.receipt_no} 重试成功，影像已收件可核对")


@router.post("/recoveries/{entry_id}/back-review", response_model=ActionResult)
def review_back(entry_id: int, payload: BackReviewPayload) -> ActionResult:
    """复核员确认后图是否满足取证要求（仅结论，不指定采用哪一张）。"""
    try:
        snapshot = recovery_service.review_back(
            entry_id, payload.receipt_no, eligible=payload.eligible,
        )
    except RestoreRecoveryError as exc:
        return _fail(str(exc))
    verdict = "满足" if payload.eligible else "不满足"
    return _ok(snapshot, f"{payload.receipt_no} 复核结论：{verdict}本次工序取证要求")


@router.post("/recoveries/{entry_id}/continue-acceptance", response_model=ActionResult)
def continue_acceptance(entry_id: int) -> ActionResult:
    """继续原验收申请：唯一生效收件凭据 + 唯一一次有效完工登记。"""
    try:
        snapshot = recovery_service.continue_acceptance(entry_id)
    except RestoreRecoveryError as exc:
        return _fail(str(exc))
    completion = snapshot.get("completion")
    if snapshot.get("message"):
        message = snapshot["message"]
    elif completion:
        message = (
            f"续验完成：采纳 {snapshot['adopted_back_receipt_no']}，"
            f"完工凭据 {completion['receipt_no']} 唯一生效"
        )
    else:
        message = "续验已受理"
    return _ok(snapshot, message)
