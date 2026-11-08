"""语法预检、Bandit 部分覆盖及工具故障分类，不执行项目业务代码。"""

import errno
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from app.checks import execute_file_batches, scan


class CheckTests(unittest.IsolatedAsyncioTestCase):
    # 为每个扫描测试准备独立项目。
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name)

    # 清理扫描输入。
    def tearDown(self):
        self.temp.cleanup()

    # 全部语法无效时不运行 Bandit，记录多种语法错误并保持展示行号有效。
    async def test_all_invalid_files_skip_bandit(self):
        sources = {"indent.py": "def f():\npass\n", "eof.py": "def f():\n",
                   "outside.py": "return 1\n", "broken.py": "def f(:\n"}
        for name, source in sources.items():
            (self.path / name).write_text(source)
        with patch("app.checks.execute", new_callable=AsyncMock) as execute:
            result = await scan(self.path, list(sources))
        execute.assert_not_awaited()
        self.assertNotIn("error", result)
        self.assertTrue(result["bandit_skipped"])
        self.assertEqual(result["bandit_files"], [])
        self.assertEqual(len(result["syntax_findings"]), 4)
        for item in result["syntax_findings"]:
            self.assertGreaterEqual(item["line"], 1)
            self.assertLessEqual(item["line"], len(sources[item["file"]].splitlines()))
        self.assertIn("IndentationError", {item["syntax_error"]["exception"] for item in result["syntax_findings"]})

    # 编译不执行顶层代码、不导入依赖、不生成 pyc，支持源文件编码声明。
    async def test_compile_does_not_execute_project(self):
        marker = self.path / "executed.txt"
        source = f"from pathlib import Path\nPath({str(marker)!r}).write_text('executed')\n"
        (self.path / "module.py").write_text(source)
        (self.path / "encoded.py").write_bytes("# coding: latin-1\nname = 'café'\n".encode("latin-1"))
        result = await scan(self.path, ["module.py", "encoded.py"])
        self.assertNotIn("error", result)
        self.assertEqual(result["syntax_findings"], [])
        self.assertFalse(marker.exists())
        self.assertFalse((self.path / "__pycache__").exists())

    # 保留真实工具故障：异常退出、非法 JSON、未知文件解析失败不能当作扫描通过。
    async def test_bandit_tool_errors_remain_fatal(self):
        (self.path / "valid.py").write_text("value = 1\n")
        for exit_code, stdout in [(2, ""), (0, "not JSON"),
                                  (0, json.dumps({"errors": [{"filename": "valid.py", "reason": "unexpected failure"}], "results": []}))]:
            with self.subTest(exit_code=exit_code, stdout=stdout):
                with patch("app.checks.execute", new_callable=AsyncMock,
                           return_value={"exit_code": exit_code, "stdout": stdout, "stderr": "tool error"}):
                    result = await scan(self.path, ["valid.py"])
                self.assertIn("error", result)
                self.assertFalse(result["bandit_skipped"])

    # 参数超过 OS 上限时拆分调用，成功批次严格覆盖全部输入且保留顺序。
    async def test_argument_limit_splits_without_dropping_files(self):
        files = [f"file_{index}.py" for index in range(9)]
        async def run(command, cwd):
            selected = command[2:]
            if len(selected) > 2:
                raise OSError(errno.E2BIG, "Argument list too long")
            return {"command": command, "exit_code": 0, "stdout": "[]", "stderr": ""}
        with patch("app.checks.execute", side_effect=run):
            batches = await execute_file_batches(["tool", "--"], files, self.path)
        self.assertEqual([file for selected, _ in batches for file in selected], files)
        self.assertTrue(all(raw["command"][2:] == selected for selected, raw in batches))

    # 非 E2BIG 的进程错误不拆批；只有一个文件仍超限也必须终止，不能无限递归。
    async def test_unrecoverable_process_errors_are_not_hidden(self):
        for number, files in [(errno.ENOENT, ["one.py", "two.py"]), (errno.E2BIG, ["one.py"])]:
            with self.subTest(errno=number):
                with patch("app.checks.execute", new_callable=AsyncMock,
                           side_effect=OSError(number, "process error")) as execute:
                    with self.assertRaises(OSError) as caught:
                        await execute_file_batches(["tool", "--"], files, self.path)
                    self.assertEqual(caught.exception.errno, number)
                    execute.assert_awaited_once()

    # Bandit 多批真实证据分别保存，任何批次的发现都必须合并进最终结果。
    async def test_bandit_merges_every_batch(self):
        files = [f"file_{index}.py" for index in range(7)]
        for name in files:
            (self.path / name).write_text("value = 1\n")
        async def run(command, cwd):
            selected = command[command.index("--") + 1:]
            if len(selected) > 2:
                raise OSError(errno.E2BIG, "Argument list too long")
            return {"command": command, "exit_code": 1, "stderr": "",
                    "stdout": json.dumps({"errors": [], "results": [{"filename": name} for name in selected]})}
        with patch("app.checks.execute", side_effect=run):
            result = await scan(self.path, files)
        self.assertNotIn("error", result)
        self.assertEqual([item["filename"] for item in result["findings"]], files)
        self.assertEqual(len(result["runs"]), 4)
        self.assertTrue(all("stdout" in run for run in result["runs"]))

    # 项目中同名 bandit.py/sitecustomize.py 只是被扫描数据，不能替代真实工具或在启动时执行。
    async def test_project_modules_do_not_shadow_checker(self):
        (self.path / "bandit.py").write_text("raise RuntimeError('project module must not execute')\n")
        marker = self.path / "executed.txt"
        (self.path / "sitecustomize.py").write_text(f"from pathlib import Path\nPath({str(marker)!r}).write_text('executed')\n")
        result = await scan(self.path, ["bandit.py", "sitecustomize.py"])
        self.assertNotIn("error", result)
        self.assertIn("-I", result["command"])
        self.assertFalse(marker.exists())
