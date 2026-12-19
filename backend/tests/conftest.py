"""在收集测试、导入默认应用之前，将配置和账本一起隔离到临时目录。"""

import os
from pathlib import Path
from tempfile import TemporaryDirectory


_sandbox = TemporaryDirectory(prefix="harnessray-tests-")
_root = Path(_sandbox.name)
os.environ["HARNESSRAY_ENV_FILE"] = str(_root / "empty.env")
os.environ["HARNESSRAY_DB_PATH"] = str(_root / "default.sqlite")
os.environ["HARNESSRAY_ALLOW_ENV_HOT_RELOAD"] = "false"
for name in ("HARNESSRAY_DEEPSEEK_API_KEY", "DEEPSEEK_API_KEY"):
    try:
        del os.environ[name]
    except KeyError:
        pass
