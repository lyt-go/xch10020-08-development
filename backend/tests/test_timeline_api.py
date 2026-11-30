"""端到端时间线演示：用临时库起 FastAPI，按题目顺序打真实 HTTP 请求。

运行：backend/.venv/bin/python -I tests/test_timeline_api.py
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

_tmp = tempfile.TemporaryDirectory(prefix="workbench-api-")
os.environ["WORKBENCH_DB"] = str(Path(_tmp.name) / "api.sqlite3")

from fastapi.testclient import TestClient  # noqa: E402
from support import _point_services_at_new_store, rebuild_services  # noqa: E402

_point_services_at_new_store()
rebuild_services()

from app.main import app  # noqa: E402

client = TestClient(app)
DAY = "2026-11-30"


def show(title: str) -> None:
    print(f"\n{'=' * 72}\n{title}\n{'=' * 72}")


def action(module: str, entry_id: int, act: str, values: dict | None = None) -> dict:
    resp = client.post(
        f"/api/{module}/{entry_id}/actions",
        json={"action": act, "values": values or {}},
    )
    body = resp.json()
    print(f"[{act}] ok={body['ok']} | {body['message']}")
    return body


def find_id(module: str, field: str, value: str) -> int:
    items = client.get(f"/api/{module}", params={"size": 200}).json()["items"]
    return next(row["id"] for row in items if str(row.get(field)) == value)


def list_receipts() -> list[dict]:
    return client.get("/api/verification_receipt", params={"size": 200}).json()["items"]


# --- T-17：12:00 证书交付，之后 14:00 证书不溯及 -----------------------------
show("T-17：08:50 开测 → 11:00 提交读数 12（E-4 证书有效至 12:00）")
t17 = find_id("in_situ_test", "测试编号", "T-17")
action("in_situ_test", t17, "开始测试", {"操作时刻": f"{DAY} 08:50"})
r = action("in_situ_test", t17, "记录数据", {"操作时刻": f"{DAY} 11:00", "测量值": "12"})
assert r["ok"] and r["entry"]["status"] == "已记录"

show("T-17：11:30 补登有效至 14:00 的新证书，原回执不变")
resp = client.post("/api/equipment_calib", json={"values": {
    "仪器名称": "静力触探仪", "仪器编号": "E-4", "标定日期": "2026-11-21",
    "标定结果": "合格", "有效期至": f"{DAY} 14:00", "标定人": "设备管理员",
    "标定机构": "计量检定中心", "登记时刻": f"{DAY} 11:30"}})
new_cert_id = resp.json()["entry"]["id"]
action("equipment_calib", new_cert_id, "确认标定")
t17_row = client.get(f"/api/in_situ_test/{t17}").json()
print(f"T-17 仍引用证书 id={t17_row['引用证书id']}（应为 1），回执 {t17_row['回执编号']}")
assert t17_row["引用证书id"] == 1

# --- T-18：09:00 开测，10:00 停用，10:30 读数 17，补录证书无效 ----------------
show("T-18：09:00 开测（在途测试）")
t18 = find_id("in_situ_test", "测试编号", "T-18")
action("in_situ_test", t18, "开始测试", {"操作时刻": f"{DAY} 09:00"})

show("E-4：10:00 停用（证书本身有效至 12:00）")
action("equipment_calib", 1, "停用设备", {"操作时刻": f"{DAY} 10:00"})

show("10:20 补登一份声称 08:30 已生效的合格证书（系统登记时刻 10:20）")
resp = client.post("/api/equipment_calib", json={"values": {
    "仪器名称": "静力触探仪", "仪器编号": "E-4", "标定日期": DAY,
    "标定结果": "合格", "有效期至": f"{DAY} 18:00", "标定人": "设备管理员",
    "标定机构": "计量检定中心", "登记时刻": f"{DAY} 10:20"}})
late_id = resp.json()["entry"]["id"]
action("equipment_calib", late_id, "确认标定")

show("T-18：10:30 现场提交测量值 17")
r = action("in_situ_test", t18, "记录数据", {"操作时刻": f"{DAY} 10:30", "测量值": "17"})
assert r["ok"] is False and "停用" in r["message"]
t18_row = client.get(f"/api/in_situ_test/{t18}").json()
print(f"T-18 状态={t18_row['status']}，测试结果={t18_row['测试结果']!r}（不得变成已记录）")
assert t18_row["status"] == "已测试" and t18_row["测试结果"] == ""

# --- T-19：10:01 新开测试必须被拦住 ------------------------------------------
show("T-19：10:01 尝试新开测试，必须拦截")
t19 = find_id("in_situ_test", "测试编号", "T-19")
r = action("in_situ_test", t19, "开始测试", {"操作时刻": f"{DAY} 10:01"})
assert r["ok"] is False
show("登记入口再建一台绑定 E-4 的新测试，同样拦截")
resp = client.post("/api/in_situ_test", json={"values": {
    "测试编号": "T-20", "测试钻孔": "ZK-04", "测试类型": "标准贯入试验",
    "仪器编号": "E-4", "测试日期": DAY}})
print(f"登记 ok={resp.json()['ok']} | {resp.json()['message']}")
assert resp.json()["ok"] is False

# --- 回执内容核查 ------------------------------------------------------------
show("全部核验回执（持久化的实测日期 / 证书依据 / 停用记录）")
for row in list_receipts():
    print(
        f"- {row['回执编号']} [{row['status']}] 测试={row['测试编号']} 仪器={row['仪器编号']} "
        f"实测={row['实测时刻']} 测量值={row['测量值']}\n"
        f"    证书：{row['证书记录']}（补录={row['证书补录']}）\n"
        f"    停用：{row['停用记录']}\n"
        f"    结论：{row['核验结论']}\n"
        f"    原读数：{row['原读数定位']}\n"
        f"    待核证书：{row['待核证书定位']}"
    )

receipts = list_receipts()
t18_receipt = next(r for r in receipts if r["测试编号"] == "T-18")
assert t18_receipt["status"] == "不予交付"
assert t18_receipt["测量值"] == "17"
assert t18_receipt["calib_id"] != late_id, "补录证书不得被停用回执引用"
assert "10:00" in t18_receipt["停用记录"]

# --- 回执模块不接受手工登记/动作 ---------------------------------------------
show("回执模块防篡改：手工登记与动作都被拒绝")
resp = client.post("/api/verification_receipt", json={"values": {"回执编号": "FAKE"}})
print(f"手工登记：ok={resp.json()['ok']} | {resp.json()['message']}")
assert resp.json()["ok"] is False
resp = client.post("/api/verification_receipt/1/actions", json={"action": "篡改"})
print(f"执行动作：ok={resp.json()['ok']} | {resp.json()['message']}")
assert resp.json()["ok"] is False

print("\n全部时间线断言通过 ✔")
_tmp.cleanup()
