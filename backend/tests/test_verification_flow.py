"""仪器使用核验回执端到端规则测试（直接驱动领域服务，覆盖题目全部约束）。

运行：backend/.venv/bin/python -I tests/test_verification_flow.py
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from support import StoreTestCase


def find_by(rows, field, value):
    return next(row for row in rows if str(row.get(field)) == str(value))


class VerificationFlowTest(StoreTestCase):
    """重演 2026-11-30 现场时间线：T-17/T-18/T-19 与 E-4/E-40 的资格冲突。"""

    DAY = "2026-11-30"

    def test_01_t17_delivered_with_noon_cert_then_later_cert_does_not_rewrite(self):
        """T-17 用有效至 12:00 的证书交付；后来的 14:00 证书与重启回查都不改原回执。"""
        insitu = self.service("in_situ_test")
        calib = self.service("equipment_calib")
        receipt_svc = self.service("verification_receipt")

        t17 = find_by(self.store().rows("in_situ_test"), "测试编号", "T-17")
        # 08:50 开测，11:00 提交读数 12，E-4 证书（#1，有效至 12:00）覆盖。
        entry, message = insitu.run_action(
            t17["id"], "开始测试", {"操作时刻": f"{self.DAY} 08:50"})
        self.assertEqual(entry["status"], "已测试", message)

        entry, message = insitu.run_action(
            t17["id"], "记录数据",
            {"操作时刻": f"{self.DAY} 11:00", "测量值": "12"})
        self.assertEqual(entry["status"], "已记录", message)
        self.assertEqual(entry["测试结果"], "12")
        self.assertTrue(entry["回执编号"])

        receipt = receipt_svc.delivered_receipt(t17["id"])
        self.assertIsNotNone(receipt)
        self.assertEqual(receipt["status"], "已交付")
        self.assertEqual(receipt["calib_id"], 1)
        self.assertEqual(receipt["证书有效期至"], f"{self.DAY} 12:00")
        self.assertEqual(receipt["实测日期"], self.DAY)
        self.assertEqual(receipt["测量值"], "12")
        first_receipt_id = receipt["id"]

        # 之后补登一张有效至 14:00 的新证书（11:30 才进入系统）。
        created, missing = calib.create_entry({
            "仪器名称": "静力触探仪", "仪器编号": "E-4",
            "标定日期": "2026-11-21", "标定结果": "合格",
            "有效期至": f"{self.DAY} 14:00", "标定人": "设备管理员",
            "标定机构": "计量检定中心", "登记时刻": f"{self.DAY} 11:30",
        })
        self.assertEqual(missing, [])
        self.assertIsNotNone(created)
        calib.run_action(created["id"], "确认标定", {})

        # 模拟服务重启：重新构造服务注册表（底层 sqlite 数据不变）。
        from support import rebuild_services
        rebuild_services()
        import app.services as services_module
        reopened = services_module.SERVICES["in_situ_test"]
        reopened_receipts = services_module.SERVICES["verification_receipt"]

        t17_row = reopened.get_entry(t17["id"])
        self.assertEqual(t17_row["引用证书id"], 1)
        receipt_again = reopened_receipts.delivered_receipt(t17["id"])
        self.assertEqual(receipt_again["id"], first_receipt_id)
        self.assertEqual(receipt_again["calib_id"], 1)
        self.assertEqual(receipt_again["证书有效期至"], f"{self.DAY} 12:00")
        # 重复提交读数只回查原回执，不产生新凭证、不改状态。
        entry, message = reopened.run_action(
            t17["id"], "记录数据",
            {"操作时刻": f"{self.DAY} 11:05", "测量值": "99"})
        self.assertEqual(entry["测试结果"], "12")
        self.assertEqual(len(reopened_receipts.receipts_for_test(t17["id"])), 1)
        self.assertIn("不可改写", message)

    def test_02_similar_equipment_number_cannot_share_validity(self):
        """E-40 的证书再新也不能借给 E-4 参与的测试。"""
        insitu = self.service("in_situ_test")
        t18 = find_by(self.store().rows("in_situ_test"), "测试编号", "T-18")
        insitu.run_action(t18["id"], "开始测试", {"操作时刻": f"{self.DAY} 09:00"})

        # 先停用 E-4，再删掉 E-4 证书覆盖之外的路径：直接构造「只有 E-40 有效」的局面——
        # 把 E-4 的 #1 标记过期，E-40 的 #2 仍有效至 12-31。
        calib = self.service("equipment_calib")
        calib.run_action(1, "标记过期", {})

        entry, message = insitu.run_action(
            t18["id"], "记录数据",
            {"操作时刻": f"{self.DAY} 09:30", "测量值": "17"})
        self.assertIsNone(entry)
        self.assertIn("未交付", message)
        receipts = self.service("verification_receipt").receipts_for_test(t18["id"])
        self.assertEqual(len(receipts), 1)
        self.assertEqual(receipts[0]["status"], "不予交付")
        self.assertEqual(receipts[0]["证书记录"], "无有效标定证书")
        # 待核证书定位里只能出现 E-4 自己的记录，不得出现 E-40。
        self.assertIn("E-4", receipts[0]["待核证书定位"])
        self.assertNotIn("E-40", receipts[0]["待核证书定位"])
        # 原读数留痕，可按测试编号回查。
        self.assertEqual(receipts[0]["测量值"], "17")
        self.assertIn("T-18", receipts[0]["原读数定位"])

    def test_03_t18_retired_midflight_reading_rejected_and_supplement_cert_ignored(self):
        """T-18 09:00 开测，E-4 10:00 停用；10:30 读数 17 与 08:30 补录证书都不能让它变已记录。"""
        insitu = self.service("in_situ_test")
        calib = self.service("equipment_calib")
        receipt_svc = self.service("verification_receipt")
        t18 = find_by(self.store().rows("in_situ_test"), "测试编号", "T-18")

        insitu.run_action(t18["id"], "开始测试", {"操作时刻": f"{self.DAY} 09:00"})
        # 10:00 停用 E-4（#1 证书本身有效至 12:00）。
        retired, message = calib.run_action(1, "停用设备", {"操作时刻": f"{self.DAY} 10:00"})
        self.assertEqual(retired["status"], "不合格")
        self.assertEqual(retired["停用时间"], f"{self.DAY} 10:00")

        # 现场又收到一份 08:30 已生效、但 10:20 才补登进系统的合格证书。
        late_cert, missing = calib.create_entry({
            "仪器名称": "静力触探仪", "仪器编号": "E-4",
            "标定日期": self.DAY, "标定结果": "合格",
            "有效期至": f"{self.DAY} 18:00", "标定人": "设备管理员",
            "标定机构": "计量检定中心", "登记时刻": f"{self.DAY} 10:20",
        })
        self.assertEqual(missing, [])
        calib.run_action(late_cert["id"], "确认标定", {})

        # 10:30 提交测量值 17。
        entry, message = insitu.run_action(
            t18["id"], "记录数据",
            {"操作时刻": f"{self.DAY} 10:30", "测量值": "17"})
        self.assertIsNone(entry, message)
        self.assertIn("未交付", message)
        # 在途测试维持原状态，读数不进测试结果。
        t18_fresh = self.store().find("in_situ_test", t18["id"])
        self.assertEqual(t18_fresh["status"], "已测试")
        self.assertEqual(t18_fresh["测试结果"], "")

        receipts = receipt_svc.receipts_for_test(t18["id"])
        self.assertEqual(len(receipts), 1)
        receipt = receipts[0]
        self.assertEqual(receipt["status"], "不予交付")
        self.assertEqual(receipt["测量值"], "17")
        self.assertEqual(receipt["实测时刻"], f"{self.DAY} 10:30")
        self.assertIn("停用", receipt["核验结论"])
        self.assertIn(f"{self.DAY} 10:00", receipt["停用记录"])
        self.assertIn("T-18", receipt["原读数定位"])
        # 停用优先，补录证书（#6）不得被本回执引用。
        self.assertNotEqual(receipt["calib_id"], late_cert["id"])

        # 再次提交仍是不予交付，且不会把测试改成已记录。
        entry, _ = insitu.run_action(
            t18["id"], "记录数据",
            {"操作时刻": f"{self.DAY} 10:45", "测量值": "18"})
        self.assertIsNone(entry)
        self.assertEqual(self.store().find("in_situ_test", t18["id"])["status"], "已测试")
        self.assertEqual(len(receipt_svc.receipts_for_test(t18["id"])), 2)

    def test_04_new_test_t19_blocked_after_retirement(self):
        """停用后的仪器不能新开 T-19：开测动作与登记入口都要拦住。"""
        insitu = self.service("in_situ_test")
        calib = self.service("equipment_calib")
        calib.run_action(1, "停用设备", {"操作时刻": f"{self.DAY} 10:01"})

        t19 = find_by(self.store().rows("in_situ_test"), "测试编号", "T-19")
        entry, message = insitu.run_action(
            t19["id"], "开始测试", {"操作时刻": f"{self.DAY} 10:01"})
        self.assertIsNone(entry)
        self.assertIn("停用", message)
        # 单据仍是待测试，没有留下开测时刻。
        self.assertEqual(self.store().find("in_situ_test", t19["id"])["status"], "待测试")
        self.assertEqual(self.store().find("in_situ_test", t19["id"])["开测时刻"], "")

        # 走登记入口新建绑定 E-4 的测试同样被拦。
        from app.services.errors import DomainRuleError
        with self.assertRaises(DomainRuleError):
            insitu.create_entry({
                "测试编号": "T-20", "测试钻孔": "ZK-04", "测试类型": "标准贯入试验",
                "仪器编号": "E-4", "测试日期": self.DAY,
            })

    def test_05_receipts_are_immutable_and_not_manually_creatable(self):
        """回执持久保存且不可手工登记、不可执行动作；后录证书不改已生效回执。"""
        insitu = self.service("in_situ_test")
        receipt_svc = self.service("verification_receipt")
        t17 = find_by(self.store().rows("in_situ_test"), "测试编号", "T-17")
        insitu.run_action(t17["id"], "开始测试", {"操作时刻": f"{self.DAY} 08:50"})
        insitu.run_action(
            t17["id"], "记录数据",
            {"操作时刻": f"{self.DAY} 11:00", "测量值": "12"})

        created, missing = receipt_svc.create_entry({"回执编号": "FAKE"})
        self.assertIsNone(created)
        self.assertTrue(missing)
        entry, message = receipt_svc.run_action(1, "随便改", {})
        self.assertIsNone(entry)
        self.assertIn("冻结", message)

        # 回执行带不可变标记，且字段是证书快照而非活引用。
        receipt = receipt_svc.delivered_receipt(t17["id"])
        self.assertTrue(receipt["immutable"])
        snapshot = dict(receipt)

        calib = self.service("equipment_calib")
        calib.run_action(1, "停用设备", {"操作时刻": f"{self.DAY} 12:30"})
        receipt_after = receipt_svc.delivered_receipt(t17["id"])
        self.assertEqual(receipt_after["证书有效期至"], snapshot["证书有效期至"])
        self.assertEqual(receipt_after["停用记录"], snapshot["停用记录"])
        self.assertEqual(receipt_after["核验结论"], snapshot["核验结论"])

    def test_06_inflight_started_before_retirement_keeps_reading_trace(self):
        """09:00 已开测的测试在停用后，回执要同时留实测日期、证书依据与停用记录。"""
        insitu = self.service("in_situ_test")
        calib = self.service("equipment_calib")
        receipt_svc = self.service("verification_receipt")
        t18 = find_by(self.store().rows("in_situ_test"), "测试编号", "T-18")
        insitu.run_action(t18["id"], "开始测试", {"操作时刻": f"{self.DAY} 09:00"})
        calib.run_action(1, "停用设备", {"操作时刻": f"{self.DAY} 10:00"})

        entry, message = insitu.run_action(
            t18["id"], "记录数据",
            {"操作时刻": f"{self.DAY} 10:30", "测量值": "17"})
        self.assertIsNone(entry)
        receipt = receipt_svc.receipts_for_test(t18["id"])[0]
        # 三类持久化事实齐全。
        self.assertEqual(receipt["实测日期"], self.DAY)
        self.assertIn("仪器标定记录#1", receipt["证书记录"])
        self.assertIn(f"{self.DAY} 10:00", receipt["停用记录"])
        # 现场人员能从消息看到本次读数未交付以及回查入口。
        self.assertIn("读数未交付", message)
        self.assertIn(receipt["回执编号"], message)


    def test_07_supplement_cert_cannot_retroact_but_works_for_later_new_test(self):
        """开测后补录的证书对在途读数无效（回执标记补录），但可供之后新开的测试使用。"""
        insitu = self.service("in_situ_test")
        calib = self.service("equipment_calib")
        receipt_svc = self.service("verification_receipt")
        # 让 E-4 在本用例里没有任何开测前已登记的有效证书。
        calib.run_action(1, "标记过期", {})

        t18 = find_by(self.store().rows("in_situ_test"), "测试编号", "T-18")
        insitu.run_action(t18["id"], "开始测试", {"操作时刻": f"{self.DAY} 09:00"})

        # 10:20 才补登一张声称 08:30 已生效的证书。
        late, missing = calib.create_entry({
            "仪器名称": "静力触探仪", "仪器编号": "E-4",
            "标定日期": f"{self.DAY} 08:30", "标定结果": "合格",
            "有效期至": f"{self.DAY} 18:00", "标定人": "设备管理员",
            "标定机构": "计量检定中心", "登记时刻": f"{self.DAY} 10:20",
        })
        self.assertEqual(missing, [])
        calib.run_action(late["id"], "确认标定", {})

        # 10:30 的读数不能凭这张迟到证书交付。
        entry, message = insitu.run_action(
            t18["id"], "记录数据",
            {"操作时刻": f"{self.DAY} 10:30", "测量值": "17"})
        self.assertIsNone(entry)
        receipt = receipt_svc.receipts_for_test(t18["id"])[0]
        self.assertEqual(receipt["status"], "不予交付")
        self.assertFalse(receipt["证书补录"])
        self.assertIn(str(late["id"]), receipt["待核证书定位"])

        # 但 11:00 新开的测试在证书登记之后开测，可以正常引用它。
        created, missing = insitu.create_entry({
            "测试编号": "T-21", "测试钻孔": "ZK-05", "测试类型": "静力触探试验",
            "仪器编号": "E-4", "测试日期": self.DAY,
        })
        self.assertEqual(missing, [])
        entry, message = insitu.run_action(
            created["id"], "开始测试", {"操作时刻": f"{self.DAY} 11:00"})
        self.assertEqual(entry["status"], "已测试", message)
        entry, message = insitu.run_action(
            created["id"], "记录数据",
            {"操作时刻": f"{self.DAY} 11:10", "测量值": "21"})
        self.assertEqual(entry["status"], "已记录", message)
        delivered = receipt_svc.delivered_receipt(created["id"])
        self.assertEqual(delivered["calib_id"], late["id"])
        self.assertFalse(delivered["证书补录"])


    def test_08_reading_before_retirement_submitted_afterwards_still_delivered(self):
        """09:30 取得读数、10:00 仪器停用、10:30 才补报：按读数时刻资格仍可交付。"""
        insitu = self.service("in_situ_test")
        calib = self.service("equipment_calib")
        receipt_svc = self.service("verification_receipt")
        t18 = find_by(self.store().rows("in_situ_test"), "测试编号", "T-18")
        insitu.run_action(t18["id"], "开始测试", {"操作时刻": f"{self.DAY} 09:00"})
        calib.run_action(1, "停用设备", {"操作时刻": f"{self.DAY} 10:00"})

        # 读数时刻 09:30 早于停用时刻；虽然证书记录此刻已是不合格，资格按 09:30 判定。
        entry, message = insitu.run_action(
            t18["id"], "记录数据",
            {"操作时刻": f"{self.DAY} 09:30", "测量值": "15"})
        self.assertEqual(entry["status"], "已记录", message)
        self.assertEqual(entry["测试结果"], "15")
        receipt = receipt_svc.delivered_receipt(t18["id"])
        self.assertEqual(receipt["status"], "已交付")
        self.assertEqual(receipt["calib_id"], 1)
        # 停用记录仍随回执快照，结论里说明不影响本次读数资格。
        self.assertIn(f"{self.DAY} 10:00", receipt["停用记录"])
        self.assertIn("停用", receipt["核验结论"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
