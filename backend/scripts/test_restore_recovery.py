"""工序恢复凭据全流程测试（stdlib unittest，使用独立临时数据库）。

覆盖用户描述的中断恢复场景：
- 前图第一次上传即由馆外复核员实测签收，后图中断在途；
- 重开后两份不同批次后图（原时候相机文件续传 / 现场按相同工序重拍）；
- 复核员只确认取证是否合格、不指定采用哪张；
- 继续原验收申请，唯一生效收件凭据、唯一一次有效完工；
- 修复验收按恢复凭据核对，前图测量原案可回查，重复完工被拒绝。
"""
from __future__ import annotations

import os
import tempfile
import unittest

_tmpdir = tempfile.mkdtemp(prefix="restore-recovery-test-")
os.environ["WORKBENCH_DB"] = os.path.join(_tmpdir, "test.sqlite3")
# 让脚本在仓库外目录直接运行时也能找到 app 包。
import sys  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.restore_accept import RestoreAcceptService  # noqa: E402
from app.services.restore_recovery import (  # noqa: E402
    SOURCE_ORIGINAL,
    SOURCE_RETAKEN,
    STATE_RECEIVED,
    STATE_TRANSMITTING,
    RestoreRecoveryError,
    recovery_service,
)
from app.store import store  # noqa: E402


def make_process(plan: str, step: str = "中断工序") -> int:
    with store.edit("restore_process"):
        rows = store.rows("restore_process")
        entry_id = max((int(r["id"]) for r in rows), default=0) + 1
        rows.append({
            "id": entry_id, "status": "实施中", "pending": True, "abnormal": False,
            "关联方案": plan, "操作步骤": step, "使用材料": "测试材料",
            "操作效果": "", "前后影像": "", "操作人": "测试修复师",
            "操作日期": "2026-12-05", "备注说明": "测试用工序",
        })
    return entry_id


class RecoveryFlowTest(unittest.TestCase):
    def setUp(self):
        # 每条用例独立工序，互不影响；store 为文件库，测试结束由临时目录承载。
        self.entry_id = make_process(f"恢复测试方案-{id(self)}")
        self.accept_id = self._make_accept(f"恢复测试方案-{id(self)}")

    def _make_accept(self, plan: str) -> int:
        with store.edit("restore_accept"):
            rows = store.rows("restore_accept")
            accept_id = max((int(r["id"]) for r in rows), default=0) + 1
            rows.append({
                "id": accept_id, "status": "验收中", "pending": True, "abnormal": False,
                "关联方案": plan, "验收项目": "续验", "验收标准": "GB/T 30686-2014",
                "验收结果": "续验中", "整改意见": "", "验收人": "馆外复核组",
                "验收日期": "2026-12-05", "备注说明": "继续原验收申请",
            })
        return accept_id

    # ── 1. 重开与前图实测 ───────────────────────────────────────────

    def test_01_open_and_front_measurement_persist(self):
        snap = recovery_service.open_recovery(
            self.entry_id, front_image="BEFORE-001.dng",
            captured_at="2026-12-02T14:05:00", batch="B1",
        )
        self.assertTrue(snap["opened"])
        self.assertEqual(snap["front"]["image_ref"], "BEFORE-001.dng")
        self.assertIsNone(snap["front"]["measurement_receipt_no"])

        snap = recovery_service.sign_front_measurement(
            self.entry_id, measured_by="馆外复核员周工", readings="附着力2.1MPa 色差ΔE=1.4",
        )
        self.assertEqual(snap["front"]["measurement_receipt_no"], f"MRC-{self.entry_id}")
        self.assertEqual(snap["front"]["measurement"]["readings"], "附着力2.1MPa 色差ΔE=1.4")

        # 原案回查：重新读取库内记录，采集时间与读数仍在。
        again = recovery_service.recovery_status(self.entry_id)
        self.assertEqual(again["front"]["captured_at"], "2026-12-02T14:05:00")
        self.assertEqual(again["front"]["measurement"]["measured_by"], "馆外复核员周工")

    def test_02_cannot_reopen_twice(self):
        recovery_service.open_recovery(
            self.entry_id, front_image="BEFORE-001.dng", captured_at="2026-12-02T14:05:00",
        )
        with self.assertRaises(RestoreRecoveryError):
            recovery_service.open_recovery(
                self.entry_id, front_image="BEFORE-002.dng", captured_at="2026-12-02T14:06:00",
            )

    def test_03_front_measurement_signed_once(self):
        recovery_service.open_recovery(
            self.entry_id, front_image="BEFORE-001.dng", captured_at="2026-12-02T14:05:00",
        )
        recovery_service.sign_front_measurement(self.entry_id, measured_by="周工", readings="读数A")
        with self.assertRaises(RestoreRecoveryError):
            recovery_service.sign_front_measurement(self.entry_id, measured_by="周工", readings="读数B")

    # ── 2. 两份后图、收件凭据与复核 ─────────────────────────────────

    def _prepare_two_backs(self):
        recovery_service.open_recovery(
            self.entry_id, front_image="BEFORE-001.dng", captured_at="2026-12-02T14:05:00", batch="B1",
        )
        recovery_service.sign_front_measurement(self.entry_id, measured_by="周工", readings="读数A")
        # 原时候相机文件仍在传输（断开）。
        recovery_service.intake_back(
            self.entry_id, source=SOURCE_ORIGINAL, image_ref="AFTER-CAM-001.dng",
            captured_at="2026-12-02T14:26:00", batch="B1",
            delivery_state=STATE_TRANSMITTING,
        )
        # 现场按相同工序重新拍摄，已收件。
        recovery_service.intake_back(
            self.entry_id, source=SOURCE_RETAKEN, image_ref="AFTER-RETAKE-002.dng",
            captured_at="2026-12-03T10:20:00", batch="B2",
        )

    def test_04_two_backs_get_distinct_receipts_and_remain_verifiable(self):
        self._prepare_two_backs()
        snap = recovery_service.recovery_status(self.entry_id)
        receipts = [c["receipt_no"] for c in snap["back_candidates"]]
        self.assertEqual(receipts, [f"RC-{self.entry_id}-1", f"RC-{self.entry_id}-2"])
        states = {c["receipt_no"]: c["delivery_state"] for c in snap["back_candidates"]}
        self.assertEqual(states[f"RC-{self.entry_id}-1"], STATE_TRANSMITTING)
        self.assertEqual(states[f"RC-{self.entry_id}-2"], STATE_RECEIVED)

        # 传输中不能复核。
        with self.assertRaises(RestoreRecoveryError):
            recovery_service.review_back(self.entry_id, f"RC-{self.entry_id}-1", eligible=True)

    def test_05_duplicate_intake_rejected(self):
        self._prepare_two_backs()
        # 同一张图片重复收件被拒。
        with self.assertRaises(RestoreRecoveryError):
            recovery_service.intake_back(
                self.entry_id, source=SOURCE_RETAKEN, image_ref="AFTER-RETAKE-002.dng",
                captured_at="2026-12-03T10:20:00", batch="B2",
            )
        # 同一来源第二份也被拒：一个来源只登记一条收件方向。
        with self.assertRaises(RestoreRecoveryError):
            recovery_service.intake_back(
                self.entry_id, source=SOURCE_RETAKEN, image_ref="AFTER-RETAKE-003.dng",
                captured_at="2026-12-03T11:00:00", batch="B3",
            )

    def test_06_review_does_not_designate_adoption(self):
        self._prepare_two_backs()
        # 复核员只确认两张均满足取证要求，不指定采用哪张。
        recovery_service.review_back(self.entry_id, f"RC-{self.entry_id}-2", eligible=True)
        snap = recovery_service.recovery_status(self.entry_id)
        self.assertTrue(all(not c["adopted"] for c in snap["back_candidates"]))
        self.assertIsNone(snap["adopted_back_receipt_no"])

    # ── 3. 续验前置条件与重试 ───────────────────────────────────────

    def test_07_continue_blocked_until_evidence_complete(self):
        self._prepare_two_backs()
        with self.assertRaises(RestoreRecoveryError):
            recovery_service.continue_acceptance(self.entry_id)

        recovery_service.review_back(self.entry_id, f"RC-{self.entry_id}-2", eligible=True)
        # 此时仅现场重拍可办理，仍应提示原时候方向在途，但已有合格方向可续验。
        snap = recovery_service.continue_acceptance(self.entry_id)
        self.assertEqual(snap["completion"]["receipt_no"], f"CMP-{self.entry_id}")

    def test_08_retry_original_then_original_takes_precedence(self):
        self._prepare_two_backs()
        # 复核员重试原读数请求，原时候相机文件到达。
        recovery_service.retry_back(self.entry_id, f"RC-{self.entry_id}-1")
        snap = recovery_service.recovery_status(self.entry_id)
        self.assertEqual(snap["back_candidates"][0]["delivery_state"], STATE_RECEIVED)
        # 已收件方向再重试应被拒绝，提示核对其他方向。
        with self.assertRaises(RestoreRecoveryError):
            recovery_service.retry_back(self.entry_id, f"RC-{self.entry_id}-1")

        # 两张均满足取证要求（复核员不指定采用）。
        recovery_service.review_back(self.entry_id, f"RC-{self.entry_id}-1", eligible=True)
        recovery_service.review_back(self.entry_id, f"RC-{self.entry_id}-2", eligible=True)

        snap = recovery_service.continue_acceptance(self.entry_id)
        # 确定规则：原时候相机文件优先，唯一生效。
        self.assertEqual(snap["adopted_back_receipt_no"], f"RC-{self.entry_id}-1")
        adopted = next(c for c in snap["back_candidates"] if c["receipt_no"] == f"RC-{self.entry_id}-1")
        archived = next(c for c in snap["back_candidates"] if c["receipt_no"] == f"RC-{self.entry_id}-2")
        self.assertTrue(adopted["effective"] and adopted["adopted"])
        self.assertFalse(archived["effective"] and archived["adopted"])
        # 未采纳方向的收件凭据、出处与采集时间仍可核对。
        self.assertEqual(archived["image_ref"], "AFTER-RETAKE-002.dng")
        self.assertEqual(archived["captured_at"], "2026-12-03T10:20:00")

    def test_09_rejected_back_cannot_be_adopted(self):
        self._prepare_two_backs()
        recovery_service.retry_back(self.entry_id, f"RC-{self.entry_id}-1")
        # 原时候文件被判定不满足，现场重拍满足 → 采用现场重拍。
        recovery_service.review_back(self.entry_id, f"RC-{self.entry_id}-1", eligible=False)
        recovery_service.review_back(self.entry_id, f"RC-{self.entry_id}-2", eligible=True)
        snap = recovery_service.continue_acceptance(self.entry_id)
        self.assertEqual(snap["adopted_back_receipt_no"], f"RC-{self.entry_id}-2")

    # ── 4. 唯一完工 + 验收核对 + 回查 ───────────────────────────────

    def test_10_completion_registered_once_and_idempotent(self):
        self._prepare_two_backs()
        recovery_service.review_back(self.entry_id, f"RC-{self.entry_id}-2", eligible=True)
        first = recovery_service.continue_acceptance(self.entry_id)
        self.assertEqual(first["completion"]["receipt_no"], f"CMP-{self.entry_id}")

        # 重复提交不再登记第二份完工证明，返回同一凭据号。
        second = recovery_service.continue_acceptance(self.entry_id)
        self.assertEqual(second["completion"]["receipt_no"], f"CMP-{self.entry_id}")
        self.assertEqual(second["message"], f"本工序已登记有效完工，CMP-{self.entry_id} 为唯一生效凭据")
        # 完工后不再接收新后图。
        with self.assertRaises(RestoreRecoveryError):
            recovery_service.intake_back(
                self.entry_id, source=SOURCE_ORIGINAL, image_ref="AFTER-LATE.dng",
                captured_at="2026-12-04T09:00:00", batch="B9",
            )

    def test_11_acceptance_verifies_recovery_credentials(self):
        accept = RestoreAcceptService()
        # 凭据未齐：通过验收被拒。
        self._prepare_two_backs()
        entry, message = accept.run_action(self.accept_id, "通过验收")
        self.assertIsNone(entry)
        self.assertIn("中断恢复", message)

        recovery_service.review_back(self.entry_id, f"RC-{self.entry_id}-2", eligible=True)
        recovery_service.continue_acceptance(self.entry_id)

        # 凭据齐全：通过验收并回填恢复凭据引用。
        entry, message = accept.run_action(self.accept_id, "通过验收")
        self.assertIsNotNone(entry)
        self.assertEqual(entry["status"], "通过")
        refs = entry["工序恢复凭据"]
        self.assertEqual(len(refs), 1)
        self.assertEqual(refs[0]["完工凭据"], f"CMP-{self.entry_id}")
        self.assertEqual(refs[0]["前图实测凭据"], f"MRC-{self.entry_id}")

        # 同一笔申请再次通过被拒，保证一次有效完工。
        again, again_message = accept.run_action(self.accept_id, "通过验收")
        self.assertIsNone(again)
        self.assertIn("不得重复登记", again_message)

    def test_12_adoption_provenance_and_front_measurement_traceable(self):
        self._prepare_two_backs()
        recovery_service.review_back(self.entry_id, f"RC-{self.entry_id}-2", eligible=True)
        snap = recovery_service.continue_acceptance(self.entry_id)
        evidence = snap["completion"]["evidence"]
        # 实际采用出处可查：来源、批次、影像、采集时间齐全。
        self.assertEqual(evidence["back_source"], SOURCE_RETAKEN)
        self.assertEqual(evidence["back_image"], "AFTER-RETAKE-002.dng")
        self.assertEqual(evidence["back_batch"], "B2")
        self.assertEqual(evidence["front_captured_at"], "2026-12-02T14:05:00")
        self.assertEqual(evidence["front_measurement_receipt_no"], f"MRC-{self.entry_id}")
        # 另一来源只入档核对，不会被同时签作完成证明。
        self.assertEqual(len(evidence["archived_not_adopted"]), 1)
        self.assertEqual(evidence["archived_not_adopted"][0]["receipt_no"], f"RC-{self.entry_id}-1")

        # 事件链完整可审计。
        actions = [e["action"] for e in snap["events"]]
        self.assertIn("建立工序恢复凭据", actions)
        self.assertIn("馆外前图实测签收", actions)
        self.assertIn("续验完工登记", actions)

    def test_13_seed_scenario_continues_from_interruption(self):
        """种子数据中的 ACC-6：前图已签收、原时候后图在途，重开后应可续办至唯一完工。"""
        snap = recovery_service.recovery_status(6)
        self.assertTrue(snap["opened"])
        self.assertEqual(snap["front"]["measurement_receipt_no"], "MRC-6")
        self.assertEqual(snap["back_candidates"][0]["delivery_state"], STATE_TRANSMITTING)

        # 现场补传另一份后图并复核合格。
        recovery_service.intake_back(
            6, source=SOURCE_RETAKEN, image_ref="AFTER-BUDDHA-RETAKE-002.dng",
            captured_at="2026-12-05T09:30:00", batch="BATCH-20261205-09",
        )
        recovery_service.review_back(6, "RC-6-2", eligible=True)
        # 同时复核员重试原读数请求，原时候文件到达且同样合格。
        recovery_service.retry_back(6, "RC-6-1")
        recovery_service.review_back(6, "RC-6-1", eligible=True)

        snap = recovery_service.continue_acceptance(6)
        self.assertEqual(snap["adopted_back_receipt_no"], "RC-6-1")  # 原件优先
        self.assertEqual(snap["completion"]["receipt_no"], "CMP-6")

        accept = RestoreAcceptService()
        entry, _ = accept.run_action(6, "通过验收")
        self.assertIsNotNone(entry)
        self.assertEqual(entry["工序恢复凭据"][0]["后图出处"], SOURCE_ORIGINAL)

    def test_14_unknown_entries_and_bad_sources(self):
        with self.assertRaises(RestoreRecoveryError):
            recovery_service.recovery_status(999_999)
        with self.assertRaises(RestoreRecoveryError):
            recovery_service.intake_back(
                self.entry_id, source="未知来源", image_ref="x.dng", captured_at="2026-12-05T09:00:00",
            )
        with self.assertRaises(RestoreRecoveryError):
            recovery_service.retry_back(self.entry_id, "RC-1-1")

    def test_15_legacy_acceptance_without_recovery_unaffected(self):
        """未走中断恢复的工序与无关联实施记录的验收，沿用既有流程，不受凭据约束。"""
        from app.services.restore_process import RestoreProcessService

        accept = RestoreAcceptService()
        # 无任何关联实施记录的验收申请仍可正常通过。
        with store.edit("restore_accept"):
            rows = store.rows("restore_accept")
            orphan_id = max((int(r["id"]) for r in rows), default=0) + 1
            rows.append({
                "id": orphan_id, "status": "验收中", "pending": True, "abnormal": False,
                "关联方案": "与实施记录无匹配的独立方案", "验收项目": "常规验收",
                "验收标准": "GB/T 1", "验收结果": "", "整改意见": "", "验收人": "专家组",
                "验收日期": "2026-12-05", "备注说明": "",
            })
        entry, message = accept.run_action(orphan_id, "通过验收")
        self.assertIsNotNone(entry, message)
        self.assertEqual(entry["status"], "通过")
        self.assertNotIn("工序恢复凭据", entry)

        # 普通实施记录（无 recovery）的通用状态流转保持可用。
        plain_id = make_process("常规修复方案-无恢复")
        process_service = RestoreProcessService()
        entry, message = process_service.run_action(plain_id, "开始实施")
        self.assertIsNotNone(entry, message)
        entry, message = process_service.run_action(plain_id, "完成步骤")
        self.assertIsNotNone(entry, message)
        self.assertEqual(entry["status"], "已完成")
        self.assertIsNone(entry.get("recovery"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
