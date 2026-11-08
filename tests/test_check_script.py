"""CLI 参数回归：使用假 curl 接收真实脚本的 JSON，不连接模型或服务。"""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from app.opencode import PROJECT_ROOT


class CheckScriptTests(unittest.TestCase):
    # 用独立 curl 替身截获脚本请求并发送正常 SSE，保留真实参数序列化与终端 formatter。
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.capture = self.root / "request.json"
        fake = self.root / "curl"
        fake.write_text('''#!/usr/bin/env python3
import os,sys
from pathlib import Path
Path(os.environ["CAPTURE_REQUEST"]).write_text(sys.stdin.read())
print('event: task.completed\\ndata: {"data":{"message":"done","report":"report.md","findings":[]}}\\n')
''')
        fake.chmod(0o755)
        self.env = {**os.environ, "PATH": str(self.root) + os.pathsep + os.environ["PATH"],
                    "CAPTURE_REQUEST": str(self.capture)}

    # 清理临时命令与请求。
    def tearDown(self):
        self.temp.cleanup()

    # 支持仅目录、保留原始有需求调用，以及通过空需求设置预算。
    def test_optional_requirement_arguments(self):
        for args, requirement, rounds, timeout in [(["demo"], "", 3, 7200),
                (["demo", "需求文本"], "需求文本", 3, 7200), (["demo", "", "2", "300"], "", 2, 300)]:
            with self.subTest(args=args):
                result = subprocess.run([str(PROJECT_ROOT / "check.sh"), *args], cwd=self.root,
                                        env=self.env, capture_output=True, text=True, timeout=15)
                self.assertEqual(result.returncode, 0, result.stderr)
                request = json.loads(self.capture.read_text())
                self.assertEqual(request, {"directory": "demo", "requirement": requirement,
                                          "max_rounds": rounds, "timeout_seconds": timeout})
