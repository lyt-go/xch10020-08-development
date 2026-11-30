"""测试引导：把 backend 目录加入 sys.path，并用每用例独立的临时 sqlite 仓库。

运行：backend/.venv/bin/python -I tests/test_verification_flow.py
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))


def _point_services_at_new_store() -> object:
    """新建临时库，并把所有已导入模块里绑定的旧 store 单例替换掉。"""
    import app.store as store_module

    old_store = store_module.store
    new_store = store_module.Store()
    store_module.store = new_store
    for module in list(sys.modules.values()):
        if getattr(module, "store", None) is old_store:
            module.store = new_store
    return new_store


def rebuild_services() -> None:
    """模拟服务重启：底层 sqlite 文件不变，按当前 store 单例重建服务注册表。"""
    import app.services as services_module

    services_module.SERVICES = {
        key: type(service)() for key, service in services_module.SERVICES.items()
    }


class StoreTestCase(unittest.TestCase):
    """每个用例拿到一个全新的临时数据库，互不污染。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="workbench-test-")
        os.environ["WORKBENCH_DB"] = str(Path(self._tmp.name) / "test.sqlite3")
        _point_services_at_new_store()
        rebuild_services()
        self.addCleanup(self._tmp.cleanup)

    def service(self, key: str):
        import app.services as services_module

        return services_module.SERVICES[key]

    def store(self):
        import app.store as store_module

        return store_module.store
