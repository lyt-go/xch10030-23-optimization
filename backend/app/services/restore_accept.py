"""修复验收领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

「通过验收」额外按修复实施的工序恢复凭据核对：
- 关联同一工序的实施记录若仍处于中断恢复（前后影像未交齐），不得通过验收；
- 已完工工序必须持有唯一生效的完工凭据，验收记录回填凭据号以便按原案回查；
- 同一验收申请重复通过时拒绝，保证一笔工序完成申请只登记一次有效完工。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class RestoreAcceptService(BaseModuleService):
    MODULE = "restore_accept"
    ENTITY = "验收记录"
    OPERATION_TERM = "组织验收"
    ACTION_HOLD = None
    LIST_FIELDS = ["关联方案", "验收项目", "验收标准", "验收结果", "整改意见", "验收人", "验收日期", "备注说明"]
    REQUIRED_FIELDS = ["关联方案", "验收项目", "验收标准"]
    STATUS_ORDER = ["待验收", "验收中", "通过", "需整改", "不通过"]
    ACTION_RULES = {"组织验收": "验收中", "通过验收": "通过", "提出整改": "需整改", "验收不通过": "不通过"}
    NEGATIVE_ACTIONS = []

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action == "通过验收":
            if entry.get("status") == "通过":
                return None, "该验收申请已形成有效完工，同一笔工序完成申请不得重复登记"
            error = self._verify_recovery_credentials(entry)
            if error:
                return None, error
        result, message = super()._run_action(entry_id, action)
        if action == "通过验收" and result is not None:
            self._attach_recovery_refs(result)
        return result, message

    @staticmethod
    def _related_processes(entry: dict[str, Any]) -> list[dict[str, Any]]:
        plan_ref = str(entry.get("关联方案", "") or "")
        if not plan_ref:
            return []
        rows = store.rows("restore_process")
        return [
            row for row in rows
            if plan_ref == str(row.get("关联方案", ""))
            or plan_ref in str(row.get("关联方案", ""))
            or str(row.get("关联方案", "")) in plan_ref
        ]

    def _verify_recovery_credentials(self, entry: dict[str, Any]) -> str | None:
        """返回错误信息；None 表示核对通过。仅对建立了恢复凭据的关联工序强制核对。"""
        related = self._related_processes(entry)
        # 无关联实施记录或关联工序未走中断恢复时，沿用既有验收流程，不附加凭据约束。
        for process in related:
            recovery = process.get("recovery")
            if recovery is None:
                continue
            completion = recovery.get("completion")
            if completion is None:
                return (
                    f"关联工序（实施记录 {process['id']}）仍在中断恢复，"
                    "前后影像未交齐或未形成唯一生效完工凭据，不能通过验收"
                )
        return None

    @staticmethod
    def _attach_recovery_refs(entry: dict[str, Any]) -> None:
        """把采纳的完工凭据回填到验收记录，验收与实际完成工序保持一致、可回查。"""
        plan_ref = str(entry.get("关联方案", "") or "")
        refs: list[dict[str, Any]] = []
        for process in store.rows("restore_process"):
            recovery = process.get("recovery")
            if recovery is None or recovery.get("completion") is None:
                continue
            process_ref = str(process.get("关联方案", ""))
            if plan_ref and (plan_ref == process_ref or plan_ref in process_ref or process_ref in plan_ref):
                evidence = recovery["completion"]["evidence"]
                refs.append({
                    "实施记录": process["id"],
                    "完工凭据": recovery["completion"]["receipt_no"],
                    "前图实测凭据": evidence["front_measurement_receipt_no"],
                    "采纳后图凭据": evidence["back_receipt_no"],
                    "后图出处": evidence["back_source"],
                })
        if refs:
            entry["工序恢复凭据"] = refs
