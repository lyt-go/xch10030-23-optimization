"""HTTP 端到端冒烟：启动真实 uvicorn，经网络演练中断恢复全流程（独立临时库）。"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
import urllib.error

_tmpdir = tempfile.mkdtemp(prefix="restore-http-test-")
db_path = os.path.join(_tmpdir, "http.sqlite3")
env = dict(os.environ, WORKBENCH_DB=db_path)
base = "http://127.0.0.1:8011"

server = subprocess.Popen(
    [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8011"],
    env=env, cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
)
try:
    for _ in range(50):
        try:
            with urllib.request.urlopen(f"{base}/api/health", timeout=1) as resp:
                if json.load(resp)["ok"]:
                    break
        except (urllib.error.URLError, ConnectionError):
            time.sleep(0.2)
    else:
        raise RuntimeError("后端服务未在预期时间内启动")

    def call(method: str, path: str, body: dict | None = None) -> dict:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            return json.load(resp)

    def post(path: str, **body) -> dict:
        data = call("POST", path, body)
        assert data["ok"], f"{path} 失败：{data['message']}"
        return data

    # 1. 种子恢复场景可查：ACC-6 前图已签收、原时候后图在途。
    listed = call("GET", "/api/restore/recoveries")
    assert listed["total"] >= 1
    seed = call("GET", "/api/restore/recoveries/6")
    assert seed["front"]["measurement_receipt_no"] == "MRC-6"
    assert seed["back_candidates"][0]["delivery_state"] == "传输中"

    # 2. 新工序重开 + 前图馆外实测签收。
    created = call("POST", "/api/restore_process", {"values": {
        "关联方案": "HTTP冒烟修复方案", "操作步骤": "中断工序", "使用材料": "金箔"}})
    assert created["ok"]
    entry_id = created["entry"]["id"]

    post(f"/api/restore/recoveries/{entry_id}/open",
         front_image="HTTP-BEFORE.dng", captured_at="2026-12-05T08:00:00", batch="HB1")
    post(f"/api/restore/recoveries/{entry_id}/front-measurement",
         measured_by="馆外复核员吴工", readings="附着力2.3MPa")

    # 3. 原时候后图在途 + 现场重拍已收件。
    post(f"/api/restore/recoveries/{entry_id}/back-intake",
         source="原时候相机文件", image_ref="HTTP-AFTER-CAM.dng",
         captured_at="2026-12-05T08:20:00", batch="HB1", delivery_state="传输中")
    post(f"/api/restore/recoveries/{entry_id}/back-intake",
         source="现场重拍", image_ref="HTTP-AFTER-RETAKE.dng",
         captured_at="2026-12-05T09:10:00", batch="HB2")

    # 传输中复核被拒。
    bad = call("POST", f"/api/restore/recoveries/{entry_id}/back-review",
               {"receipt_no": f"RC-{entry_id}-1", "eligible": True})
    assert not bad["ok"]

    # 4. 重试原读数请求，原件到达；两张均复核合格（不指定采用）。
    post(f"/api/restore/recoveries/{entry_id}/back-retry", receipt_no=f"RC-{entry_id}-1")
    post(f"/api/restore/recoveries/{entry_id}/back-review",
         receipt_no=f"RC-{entry_id}-1", eligible=True)
    post(f"/api/restore/recoveries/{entry_id}/back-review",
         receipt_no=f"RC-{entry_id}-2", eligible=True)

    # 5. 续验：原件优先、唯一生效、一次完工；重复提交幂等。
    done = post(f"/api/restore/recoveries/{entry_id}/continue-acceptance")
    assert done["entry"]["adopted_back_receipt_no"] == f"RC-{entry_id}-1"
    assert done["entry"]["completion"]["receipt_no"] == f"CMP-{entry_id}"
    again = post(f"/api/restore/recoveries/{entry_id}/continue-acceptance")
    assert again["entry"]["completion"]["receipt_no"] == f"CMP-{entry_id}"
    assert "唯一生效凭据" in again["message"]

    # 6. 验收按恢复凭据核对，通过后回填凭据；重复通过被拒。
    accept = call("POST", "/api/restore_accept", {"values": {
        "关联方案": "HTTP冒烟修复方案", "验收项目": "续验", "验收标准": "GB/T 30686-2014"}})
    accept_id = accept["entry"]["id"]
    assert call("POST", f"/api/restore_accept/{accept_id}/actions",
                {"action": "组织验收"})["ok"]
    passed = call("POST", f"/api/restore_accept/{accept_id}/actions",
                  {"action": "通过验收"})
    assert passed["ok"], passed["message"]
    assert passed["entry"]["工序恢复凭据"][0]["完工凭据"] == f"CMP-{entry_id}"
    duplicate = call("POST", f"/api/restore_accept/{accept_id}/actions",
                     {"action": "通过验收"})
    assert not duplicate["ok"] and "不得重复登记" in duplicate["message"]

    # 7. 原案回查：前图采集时间/测量、采纳出处、未采纳留档均在。
    trace = call("GET", f"/api/restore/recoveries/{entry_id}")
    ev = trace["completion"]["evidence"]
    assert ev["front_captured_at"] == "2026-12-05T08:00:00"
    assert ev["back_source"] == "原时候相机文件"
    assert len(ev["archived_not_adopted"]) == 1
    assert ev["archived_not_adopted"][0]["receipt_no"] == f"RC-{entry_id}-2"

    print("HTTP 端到端冒烟全部通过")
finally:
    server.terminate()
    server.wait(timeout=10)
