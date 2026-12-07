"""测试隔离：每个 pytest 会话使用独立的临时 SQLite，不碰开发运行库。

环境变量必须在 app.store 单例实例化之前设置；conftest 先于测试模块导入。
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

_TEST_DB = Path(tempfile.mkdtemp(prefix="fault-workbench-test-")) / "workbench.sqlite3"
os.environ.setdefault("WORKBENCH_DB", str(_TEST_DB))
