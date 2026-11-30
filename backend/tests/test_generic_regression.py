"""回归测试：通用资源骨架（登记/列表/动作/导出）在跨模块事务改造后保持原行为。

运行：backend/.venv/bin/python -I tests/test_generic_regression.py
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fastapi.testclient import TestClient  # noqa: E402

from support import _point_services_at_new_store, rebuild_services  # noqa: E402

_point_services_at_new_store()
rebuild_services()

from app.main import app  # noqa: E402

client = TestClient(app)


class GenericRegressionTest(unittest.TestCase):
    def test_health_and_overview_include_receipt_module(self):
        body = client.get("/api/health").json()
        self.assertTrue(body["ok"])
        overview = client.get("/api/overview").json()
        names = {row["name"] for row in overview["modules"]}
        self.assertIn("verification_receipt", names)
        self.assertIn("in_situ_test", names)

    def test_generic_module_crud_and_action(self):
        # 项目登记走的是未被定制的基类流程，验证旧契约不变。
        resp = client.post("/api/project_register", json={"values": {
            "项目编号": "PROJ-X", "项目名称": "回归项目", "工程地点": "本地",
        }})
        self.assertEqual(resp.json()["ok"], True)
        new_id = resp.json()["entry"]["id"]
        self.assertEqual(resp.json()["entry"]["status"], "待立项")

        resp = client.post(
            f"/api/project_register/{new_id}/actions",
            json={"action": "确认立项", "values": {}},
        )
        self.assertEqual(resp.json()["ok"], True)
        self.assertEqual(resp.json()["entry"]["status"], "已立项")

        page = client.get("/api/project_register", params={"keyword": "PROJ-X"}).json()
        self.assertTrue(any(row["id"] == new_id for row in page["items"]))

    def test_export_still_works(self):
        resp = client.get("/api/verification_receipt/export")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("text/csv", resp.headers["content-type"])

    def test_unknown_module_and_bad_action(self):
        self.assertEqual(client.get("/api/not_exist").status_code, 404)
        resp = client.post("/api/in_situ_test/999/actions", json={"action": "记录数据"})
        self.assertEqual(resp.json()["ok"], False)


if __name__ == "__main__":
    unittest.main(verbosity=2)
