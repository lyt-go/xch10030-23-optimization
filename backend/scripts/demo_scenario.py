"""中断恢复完整场景演示：基于种子数据 ACC-6，打印每一步凭据状态（独立临时库）。"""
from __future__ import annotations

import json
import os
import sys
import tempfile

os.environ["WORKBENCH_DB"] = os.path.join(tempfile.mkdtemp(prefix="restore-demo-"), "demo.sqlite3")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.restore_accept import RestoreAcceptService  # noqa: E402
from app.services.restore_recovery import recovery_service as rs  # noqa: E402

print("=== 重开初始状态：前图已实测签收，原时候后图在途 ===")
s = rs.recovery_status(6)
print("前图:", s["front"]["image_ref"], "| 采集时间:", s["front"]["captured_at"],
      "| 实测凭据:", s["front"]["measurement_receipt_no"],
      "| 读数:", s["front"]["measurement"]["readings"])
print("后图:", [(c["receipt_no"], c["source"], c["delivery_state"]) for c in s["back_candidates"]])

print("\n=== 现场补传另一份后图（不同批次），复核确认合格但不指定采用 ===")
rs.intake_back(6, source="现场重拍", image_ref="AFTER-BUDDHA-RETAKE-002.dng",
               captured_at="2026-12-05T09:30:00", batch="BATCH-20261205-09")
rs.review_back(6, "RC-6-2", eligible=True)

print("\n=== 后图断开：复核员重试原读数请求，原时候相机文件到达并复核合格 ===")
rs.retry_back(6, "RC-6-1")
rs.review_back(6, "RC-6-1", eligible=True)

print("\n=== 继续原验收申请：唯一生效收件凭据 + 一次有效完工 ===")
s = rs.continue_acceptance(6)
print("采纳凭据:", s["adopted_back_receipt_no"], "| 完工凭据:",
      s["completion"]["receipt_no"], "| 申请号:", s["completion"]["application_no"])
print("实际采用出处可查:", json.dumps(s["completion"]["evidence"], ensure_ascii=False, indent=2))

print("\n=== 重复提交续验：不产生第二份完工证明 ===")
print(rs.continue_acceptance(6)["message"])

print("\n=== 修复验收按工序恢复凭据核对 ===")
acc = RestoreAcceptService()
entry, _ = acc.run_action(6, "通过验收")
print("首次通过:", entry["status"],
      "| 回填凭据:", json.dumps(entry["工序恢复凭据"], ensure_ascii=False))
_, msg2 = acc.run_action(6, "通过验收")
print("重复通过被拒:", msg2)
