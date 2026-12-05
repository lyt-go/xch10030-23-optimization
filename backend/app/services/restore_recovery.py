"""修复实施中断后的工序恢复领域服务。

业务背景：
- 修复师上传前后影像时可能中断：前图已由馆外复核员实测签收，后图尚在途中。
- 重开后同一工序可能出现两份不同批次的后图（原时候相机文件续传、现场按相同工序重拍）。
- 复核员只确认影像是否满足取证要求，不指定采用哪一张；续验沿用原验收申请。

不变量（由本服务集中保证）：
1. 前图及馆外真实测量一经签收即长期有效，按原案可回查（影像引用、采集时间、读数、凭据号）。
2. 每张后图收件即登记独立收件凭据，已收件影像均可核对，但同一工序至多一张后图被采纳。
3. 采纳规则确定且可解释：优先采用「原时候相机文件」，不可用时才采用「现场重拍」。
4. 同一笔工序完成申请只能登记一次有效完工；重复提交返回原凭据，不产生第二份完工证明。
5. 未被采纳的后图保留收件记录与出处，仅作核对，不生效为完成证明。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.store import store

PROCESS_MODULE = "restore_process"

# 后图两个来源：原时候相机文件（中断前的原始采集）与现场按相同工序重新拍摄。
SOURCE_ORIGINAL = "原时候相机文件"
SOURCE_RETAKEN = "现场重拍"
BACK_SOURCES = (SOURCE_ORIGINAL, SOURCE_RETAKEN)

STATE_TRANSMITTING = "传输中"
STATE_RECEIVED = "已收件"
DELIVERY_STATES = (STATE_TRANSMITTING, STATE_RECEIVED)

REVIEW_PENDING = "待复核"
REVIEW_QUALIFIED = "满足取证要求"
REVIEW_REJECTED = "不满足"
REVIEW_STATES = (REVIEW_PENDING, REVIEW_QUALIFIED, REVIEW_REJECTED)


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class RestoreRecoveryError(Exception):
    """业务校验失败，路由层转为 ok=False 的回执。"""


class RestoreRecoveryService:
    """工序恢复凭据的登记、核对与续验，全部在 restore_process 写事务内完成。"""

    # ── 凭据号：按工序号与登记顺序生成，只增不复用，保证全系统唯一且可回查 ──

    @staticmethod
    def _application_no(entry_id: int) -> str:
        return f"ACC-{entry_id}"

    @staticmethod
    def _measurement_receipt_no(entry_id: int) -> str:
        return f"MRC-{entry_id}"

    @staticmethod
    def _completion_receipt_no(entry_id: int) -> str:
        return f"CMP-{entry_id}"

    @staticmethod
    def _back_receipt_no(entry_id: int, seq: int) -> str:
        return f"RC-{entry_id}-{seq}"

    # ── 读取 ────────────────────────────────────────────────────────

    def recovery_status(self, entry_id: int) -> dict[str, Any]:
        entry = store.find(PROCESS_MODULE, entry_id)
        if entry is None:
            raise RestoreRecoveryError(f"实施记录 {entry_id} 不存在或已归档")
        recovery = entry.get("recovery")
        if recovery is None:
            return {
                "entry_id": entry_id,
                "opened": False,
                "process_status": entry.get("status"),
                "message": "该工序尚未建立中断恢复凭据",
            }
        return self._snapshot(entry)

    def list_recoveries(self) -> list[dict[str, Any]]:
        """列出所有已建立恢复凭据的工序，供现场重开工作台逐项续办。"""
        result = []
        for entry in store.rows(PROCESS_MODULE):
            recovery = entry.get("recovery")
            if recovery is None:
                continue
            result.append(self._snapshot(entry))
        return result

    def _snapshot(self, entry: dict[str, Any]) -> dict[str, Any]:
        recovery = entry["recovery"]
        adopted_no = recovery.get("adopted_back_receipt_no")
        completion = recovery.get("completion")
        return {
            "entry_id": entry["id"],
            "opened": True,
            "process_status": entry.get("status"),
            "关联方案": entry.get("关联方案", ""),
            "操作步骤": entry.get("操作步骤", ""),
            "application_no": recovery.get("application_no"),
            "opened_at": recovery.get("opened_at"),
            "front": recovery.get("front"),
            "back_candidates": recovery.get("back_candidates", []),
            "adopted_back_receipt_no": adopted_no,
            "completion": completion,
            "completed": completion is not None,
            "events": recovery.get("events", []),
        }

    # ── 建立恢复 / 前图馆外实测签收 ─────────────────────────────────

    def open_recovery(
        self,
        entry_id: int,
        *,
        front_image: str,
        captured_at: str,
        batch: str = "",
        operator: str = "",
    ) -> dict[str, Any]:
        """中断重开：建立工序恢复凭据，登记第一次上传时已收件的前图。"""
        if not str(front_image or "").strip():
            raise RestoreRecoveryError("缺少前图影像引用，无法建立恢复凭据")
        if not str(captured_at or "").strip():
            raise RestoreRecoveryError("缺少前图采集时间，原案无法回查")
        with store.edit(PROCESS_MODULE):
            entry = self._require_entry(entry_id)
            if entry.get("recovery") is not None:
                raise RestoreRecoveryError(
                    f"工序 {entry_id} 已建立恢复凭据（{entry['recovery']['application_no']}），应继续续办而非重开"
                )
            if entry.get("status") == "已完成":
                raise RestoreRecoveryError("工序已完工，无需中断恢复")
            recovery = {
                "application_no": self._application_no(entry_id),
                "opened_at": _now(),
                "operator": operator,
                "front": {
                    "image_ref": front_image.strip(),
                    "captured_at": captured_at.strip(),
                    "batch": str(batch or "").strip(),
                    "received_at": _now(),
                    "adopted": True,
                    "measurement": None,
                    "measurement_receipt_no": None,
                    "measurement_signed_at": None,
                },
                "back_candidates": [],
                "adopted_back_receipt_no": None,
                "completion": None,
                "events": [],
            }
            entry["recovery"] = recovery
            self._event(recovery, "建立工序恢复凭据", f"前图 {front_image} 已收件，沿用原验收申请 {recovery['application_no']}")
            return self._snapshot(entry)

    def sign_front_measurement(
        self,
        entry_id: int,
        *,
        measured_by: str,
        readings: str,
    ) -> dict[str, Any]:
        """馆外复核员用前图实测并签收验收证据；签收后真实测量持续有效。"""
        if not str(measured_by or "").strip():
            raise RestoreRecoveryError("缺少馆外复核员，无法签收实测证据")
        if not str(readings or "").strip():
            raise RestoreRecoveryError("缺少实测读数，无法签收验收证据")
        with store.edit(PROCESS_MODULE):
            entry = self._require_open_entry(entry_id)
            recovery = entry["recovery"]
            front = recovery["front"]
            if front.get("measurement_receipt_no"):
                raise RestoreRecoveryError(
                    f"前图实测已签收，收件凭据 {front['measurement_receipt_no']} 持续有效，不得重复签收"
                )
            receipt_no = self._measurement_receipt_no(entry_id)
            front["measurement"] = {"measured_by": measured_by.strip(), "readings": readings.strip()}
            front["measurement_receipt_no"] = receipt_no
            front["measurement_signed_at"] = _now()
            self._event(
                recovery,
                "馆外前图实测签收",
                f"复核员 {measured_by} 依前图 {front['image_ref']}（采集于 {front['captured_at']}）签收凭据 {receipt_no}",
            )
            return self._snapshot(entry)

    # ── 后图收件 / 重试 / 复核 ──────────────────────────────────────

    def intake_back(
        self,
        entry_id: int,
        *,
        source: str,
        image_ref: str,
        captured_at: str,
        batch: str = "",
        delivery_state: str = STATE_RECEIVED,
    ) -> dict[str, Any]:
        """登记一份后图及其收件凭据；传输中与已收件均可登记，已收件即可核对。"""
        source = str(source or "").strip()
        image_ref = str(image_ref or "").strip()
        captured_at = str(captured_at or "").strip()
        if source not in BACK_SOURCES:
            raise RestoreRecoveryError(f"后图来源必须是 {BACK_SOURCES[0]} 或 {BACK_SOURCES[1]}")
        if not image_ref:
            raise RestoreRecoveryError("缺少后图影像引用，无法登记收件凭据")
        if not captured_at:
            raise RestoreRecoveryError("缺少后图采集时间，出处无法回查")
        if delivery_state not in DELIVERY_STATES:
            raise RestoreRecoveryError(f"传输状态必须是 {DELIVERY_STATES[0]} 或 {DELIVERY_STATES[1]}")
        with store.edit(PROCESS_MODULE):
            entry = self._require_open_entry(entry_id)
            recovery = entry["recovery"]
            if recovery.get("completion") is not None:
                raise RestoreRecoveryError(
                    f"本工序已凭 {recovery['completion']['receipt_no']} 完工，不再接收新的后图"
                )
            candidates = recovery["back_candidates"]
            if any(c["image_ref"] == image_ref for c in candidates):
                raise RestoreRecoveryError(f"后图 {image_ref} 已登记收件，不得重复收件")
            same_source = [c for c in candidates if c["source"] == source]
            if same_source:
                raise RestoreRecoveryError(
                    f"来源「{source}」已登记收件凭据 {same_source[0]['receipt_no']}，同一来源不得重复登记"
                )
            seq = len(candidates) + 1
            receipt_no = self._back_receipt_no(entry_id, seq)
            candidate = {
                "receipt_no": receipt_no,
                "source": source,
                "batch": str(batch or "").strip(),
                "image_ref": image_ref,
                "captured_at": captured_at,
                "received_at": _now() if delivery_state == STATE_RECEIVED else None,
                "delivery_state": delivery_state,
                "review_state": REVIEW_PENDING,
                "eligible": False,
                "effective": False,
                "adopted": False,
            }
            candidates.append(candidate)
            state_text = "已收件可核对" if delivery_state == STATE_RECEIVED else "传输中，待重试原读数请求"
            self._event(recovery, "登记后图收件凭据", f"{receipt_no}（{source}，{image_ref}）{state_text}")
            return self._snapshot(entry)

    def retry_back(self, entry_id: int, receipt_no: str) -> dict[str, Any]:
        """复核员重试原读数请求：原时候相机文件到达后，把传输中凭据转为已收件。"""
        with store.edit(PROCESS_MODULE):
            entry = self._require_open_entry(entry_id)
            recovery = entry["recovery"]
            candidate = self._require_candidate(recovery, receipt_no)
            if candidate["delivery_state"] == STATE_RECEIVED:
                raise RestoreRecoveryError(
                    f"收件方向 {receipt_no} 已收件，可直接核对，无需重试；请核对其余仍在传输的方向"
                )
            candidate["delivery_state"] = STATE_RECEIVED
            candidate["received_at"] = _now()
            self._event(recovery, "重试原读数请求成功", f"{receipt_no}（{candidate['source']}）已到达并收件")
            return self._snapshot(entry)

    def review_back(self, entry_id: int, receipt_no: str, *, eligible: bool) -> dict[str, Any]:
        """馆外复核员确认后图是否满足本次工序取证要求（不指定采用哪一张）。"""
        with store.edit(PROCESS_MODULE):
            entry = self._require_open_entry(entry_id)
            recovery = entry["recovery"]
            candidate = self._require_candidate(recovery, receipt_no)
            if candidate["delivery_state"] != STATE_RECEIVED:
                raise RestoreRecoveryError(f"后图 {receipt_no} 仍在传输中，未收件不能复核")
            candidate["review_state"] = REVIEW_QUALIFIED if eligible else REVIEW_REJECTED
            candidate["eligible"] = bool(eligible)
            self._event(
                recovery,
                "馆外复核取证结论",
                f"{receipt_no}（{candidate['source']}）{'满足' if eligible else '不满足'}本次工序取证要求",
            )
            return self._snapshot(entry)

    # ── 续验：唯一采纳 + 唯一完工 ───────────────────────────────────

    def continue_acceptance(self, entry_id: int) -> dict[str, Any]:
        """继续原验收申请：核对仍可办理的收件方向，发唯一生效凭据并登记一次完工。"""
        with store.edit(PROCESS_MODULE):
            entry = self._require_open_entry(entry_id)
            recovery = entry["recovery"]

            # 幂等：同一笔完成申请只能登记一次有效完工，重复提交回原凭据。
            existing = recovery.get("completion")
            if existing is not None:
                self._event(recovery, "续验重复提交", f"沿用唯一生效完工凭据 {existing['receipt_no']}，未重复登记")
                snapshot = self._snapshot(entry)
                snapshot["message"] = f"本工序已登记有效完工，{existing['receipt_no']} 为唯一生效凭据"
                return snapshot

            front = recovery.get("front")
            if front is None or not front.get("measurement_receipt_no"):
                raise RestoreRecoveryError("前图馆外实测尚未签收，续验缺少原验收证据")

            candidates = recovery.get("back_candidates", [])
            eligible = [
                c for c in candidates
                if c["delivery_state"] == STATE_RECEIVED
                and c["review_state"] == REVIEW_QUALIFIED
                and c["eligible"]
            ]
            if not eligible:
                pending = [c["receipt_no"] for c in candidates if c["delivery_state"] != STATE_RECEIVED]
                unreviewed = [
                    c["receipt_no"] for c in candidates
                    if c["delivery_state"] == STATE_RECEIVED and c["review_state"] == REVIEW_PENDING
                ]
                hints = []
                if pending:
                    hints.append(f"传输中方向 {'、'.join(pending)} 需重试收件")
                if unreviewed:
                    hints.append(f"已收件方向 {'、'.join(unreviewed)} 待复核取证结论")
                detail = "；".join(hints) if hints else "无满足取证要求的后图"
                raise RestoreRecoveryError(f"暂不具备续验条件：{detail}")

            # 确定且可解释的采纳规则：原时候相机文件优先，其次现场重拍；只采纳一张。
            adopted = next((c for c in eligible if c["source"] == SOURCE_ORIGINAL), None)
            if adopted is None:
                adopted = next(c for c in eligible if c["source"] == SOURCE_RETAKEN)

            for candidate in candidates:
                is_adopted = candidate["receipt_no"] == adopted["receipt_no"]
                candidate["adopted"] = is_adopted
                candidate["effective"] = is_adopted
            recovery["adopted_back_receipt_no"] = adopted["receipt_no"]

            completion_no = self._completion_receipt_no(entry_id)
            completion = {
                "receipt_no": completion_no,
                "application_no": recovery["application_no"],
                "registered_at": _now(),
                "evidence": {
                    "front_image": front["image_ref"],
                    "front_captured_at": front["captured_at"],
                    "front_measurement_receipt_no": front["measurement_receipt_no"],
                    "back_receipt_no": adopted["receipt_no"],
                    "back_source": adopted["source"],
                    "back_image": adopted["image_ref"],
                    "back_captured_at": adopted["captured_at"],
                    "back_batch": adopted["batch"],
                    "archived_not_adopted": [
                        {
                            "receipt_no": c["receipt_no"],
                            "source": c["source"],
                            "image_ref": c["image_ref"],
                            "captured_at": c["captured_at"],
                            "reason": "同一工序仅允许一张后图生效，该收件凭据留存核对",
                        }
                        for c in candidates
                        if c["receipt_no"] != adopted["receipt_no"]
                    ],
                },
            }
            recovery["completion"] = completion
            entry["status"] = "已完成"
            entry["pending"] = False
            self._event(
                recovery,
                "续验完工登记",
                f"收件凭据 {adopted['receipt_no']}（{adopted['source']}）唯一生效，"
                f"完工凭据 {completion_no} 登记一次，申请号 {recovery['application_no']}",
            )
            return self._snapshot(entry)

    # ── 内部工具 ────────────────────────────────────────────────────

    def _require_entry(self, entry_id: int) -> dict[str, Any]:
        entry = store.find(PROCESS_MODULE, entry_id)
        if entry is None:
            raise RestoreRecoveryError(f"实施记录 {entry_id} 不存在或已归档")
        return entry

    def _require_open_entry(self, entry_id: int) -> dict[str, Any]:
        entry = self._require_entry(entry_id)
        if entry.get("recovery") is None:
            raise RestoreRecoveryError(f"工序 {entry_id} 尚未建立中断恢复凭据，请先重开登记")
        return entry

    @staticmethod
    def _require_candidate(recovery: dict[str, Any], receipt_no: str) -> dict[str, Any]:
        candidate = next(
            (c for c in recovery["back_candidates"] if c["receipt_no"] == receipt_no),
            None,
        )
        if candidate is None:
            raise RestoreRecoveryError(f"后图收件凭据 {receipt_no} 不存在")
        return candidate

    @staticmethod
    def _event(recovery: dict[str, Any], action: str, detail: str) -> None:
        events = recovery.setdefault("events", [])
        events.append({
            "seq": len(events) + 1,
            "at": _now(),
            "action": action,
            "detail": detail,
        })


recovery_service = RestoreRecoveryService()
