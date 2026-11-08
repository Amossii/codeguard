"""离线执行现有 Python 静态管线；项目测试由 pytest 检查，不把 assert 当业务漏洞。"""
import asyncio
import json
from pathlib import Path
import sys

sys.path.insert(0, "/opt/codeguard")
from app.detection import scan
from app.project import analyze, snapshot

root = Path("/workspace/project")
project = analyze(root, snapshot(root))
project["languages"]["python"] = [name for name in project["languages"]["python"]
    if not (Path(name).name.startswith("test_") or Path(name).name.endswith("_test.py")
            or Path(name).name == "conftest.py" or {"tests", "test"} & set(Path(name).parts[:-1]))]
print(json.dumps(asyncio.run(scan(root, project)), ensure_ascii=False))
