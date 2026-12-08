"""CLI 参数回归：使用假 curl 接收真实脚本的 JSON，不连接模型或服务。"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from app.agent.opencode import PROJECT_ROOT


class CheckScriptTests(unittest.TestCase):
    # 用独立 curl 替身截获脚本请求并发送正常 SSE，保留真实参数序列化与终端 formatter。
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.source = self.root / "demo"
        self.source.mkdir()
        (self.source / "main.py").write_text("value = 1\n")
        self.copies = []
        self.capture = self.root / "request.json"
        fake = self.root / "curl"
        fake.write_text('''#!/usr/bin/env python3
import os,sys
from pathlib import Path
if sys.argv[-1].endswith("/tasks"):
    Path(os.environ["CAPTURE_REQUEST"]).write_text(sys.stdin.read())
    print('{"task_id":"0123456789abcdef0123456789abcdef"}')
else:
    print('id: 1\\nevent: task_completed\\ndata: {"data":{"status":"completed","reason":"passed","report_url":"report.json"}}\\n')
''')
        fake.chmod(0o755)
        self.env = {**os.environ, "PATH": str(self.root) + os.pathsep + os.environ["PATH"],
                    "CAPTURE_REQUEST": str(self.capture)}

    # 清理临时命令与请求。
    def tearDown(self):
        for directory in self.copies:
            shutil.rmtree(directory)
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
                copy = PROJECT_ROOT / "opencode_tmp" / request["directory"]
                self.copies.append(copy)
                self.assertTrue(copy.name.startswith("demo-run-"))
                self.assertEqual((copy / "main.py").read_text(), "value = 1\n")
                self.assertEqual(request, {"directory": copy.name, "requirement": requirement,
                                          "max_rounds": rounds, "timeout_seconds": timeout, "project_key": str(self.source)})

    # 两次运行同一个含空格的绝对路径，第二次从原始样例重新复制，不受首个副本修改影响。
    def test_repeated_runs_copy_original(self):
        source = self.root / "sample with spaces"
        self.source.rename(source)
        for index in range(2):
            result = subprocess.run([str(PROJECT_ROOT / "check.sh"), str(source)], cwd=self.root,
                                    env=self.env, capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            request = json.loads(self.capture.read_text())
            copy = PROJECT_ROOT / "opencode_tmp" / request["directory"]
            self.copies.append(copy)
            self.assertEqual((copy / "main.py").read_text(), "value = 1\n")
            (copy / "main.py").write_text("value = 2\n")
        self.assertNotEqual(self.copies[0], self.copies[1])
        self.assertEqual((source / "main.py").read_text(), "value = 1\n")

    # 无效目录或包含工作区的祖先目录必须在请求发送前失败。
    def test_invalid_source_does_not_send_request(self):
        for source in [str(self.root / "missing"), str(PROJECT_ROOT), str(PROJECT_ROOT / "opencode_tmp")]:
            with self.subTest(source=source):
                result = subprocess.run([str(PROJECT_ROOT / "check.sh"), source], cwd=self.root,
                                        env=self.env, capture_output=True, text=True, timeout=15)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(self.capture.exists())

    # 工作区中即使存在同名目录，也不能替代调用目录下不存在的路径。
    def test_workspace_name_does_not_fallback(self):
        source = Path(tempfile.mkdtemp(prefix="cli-source-", dir=PROJECT_ROOT / "opencode_tmp"))
        self.copies.append(source)
        (source / "main.py").write_text("value = 1\n")
        result = subprocess.run([str(PROJECT_ROOT / "check.sh"), source.name], cwd=self.root,
                                env=self.env, capture_output=True, text=True, timeout=15)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("样例目录不存在", result.stderr)
        self.assertFalse(self.capture.exists())

    # Git URL 直接形成后端请求，不在脚本中克隆；可独立选择分支和交付模式。
    def test_git_url_arguments(self):
        cases = [
            (["git@github.com:owner/repo.git"], {"delivery": "branch"}),
            (["ssh://git@example.com:2222/owner/repo.git", "修复问题", "2", "300",
              "--base-branch", "master", "--delivery", "main"],
             {"delivery": "main", "base_branch": "master"}),
            (["https://github.com/owner/repo.git", "--delivery", "patch"], {"delivery": "patch"}),
        ]
        for args, fields in cases:
            with self.subTest(args=args):
                result = subprocess.run([str(PROJECT_ROOT / "check.sh"), *args], cwd=self.root,
                                        env=self.env, capture_output=True, text=True, timeout=15)
                self.assertEqual(result.returncode, 0, result.stderr)
                request = json.loads(self.capture.read_text())
                self.assertEqual(request["repository_url"], args[0])
                self.assertNotIn("directory", request)
                for key, value in fields.items():
                    self.assertEqual(request[key], value)
                self.assertEqual(request["max_rounds"], 2 if fields["delivery"] == "main" else 3)
                self.assertEqual(request["requirement"], "修复问题" if fields["delivery"] == "main" else "")

    # 非法模式、非法远程地址及本地目录误用远程参数，均不能发送请求。
    def test_invalid_git_arguments_do_not_send_request(self):
        for args in (["git@github.com:owner/repo.git", "--delivery", "force"],
                     ["https://token@github.com/owner/repo.git"], ["demo", "--delivery", "main"]):
            with self.subTest(args=args):
                result = subprocess.run([str(PROJECT_ROOT / "check.sh"), *args], cwd=self.root,
                                        env=self.env, capture_output=True, text=True, timeout=15)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(self.capture.exists())

    # 交互开关同时传入任务创建请求，原有不带开关的请求保持兼容。
    def test_interactive_flag(self):
        result = subprocess.run([str(PROJECT_ROOT / 'check.sh'), 'demo', '--interactive'], check=False, cwd=self.root,
                                env=self.env, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        request = json.loads(self.capture.read_text())
        self.copies.append(PROJECT_ROOT / 'opencode_tmp' / request['directory'])
        self.assertTrue(request['interactive'])


    # 业务需求与检测指令分别送入后端，本地复制路径也保留新增参数。
    def test_original_requirements_are_separate_from_instructions(self):
        result = subprocess.run([str(PROJECT_ROOT / "check.sh"), "demo", "单线程构建",
                                 "--original-requirements", "支持取消任务"], check=False, cwd=self.root,
                                env=self.env, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        request = json.loads(self.capture.read_text())
        self.copies.append(PROJECT_ROOT / "opencode_tmp" / request["directory"])
        self.assertEqual(request["requirement"], "单线程构建")
        self.assertEqual(request["original_requirements"], "支持取消任务")
