"""工具查找优先级：项目 JS 工具、受管包装器、系统 PATH。"""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.toolchain import executable


class ToolchainTests(unittest.TestCase):
    # 为工具仓库和目标项目分别创建目录，避免读取实际安装环境。
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.project = self.root / "target"
        self.project.mkdir()
        self.patcher = patch("app.toolchain.PROJECT_ROOT", self.root)
        self.patcher.start()

    # 释放目录与模块覆盖。
    def tearDown(self):
        self.patcher.stop()
        self.temp.cleanup()

    # 输入：工具路径；作用：准备一个可执行文件。
    def tool(self, relative):
        file = self.root / relative
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("#!/bin/sh\nexit 0\n")
        file.chmod(0o755)
        return file

    # 目标项目自己固定的 ESLint 优先，防止升级 CodeGuard 工具改变已有项目语义。
    def test_project_js_tool_wins(self):
        local = self.tool("target/node_modules/.bin/eslint")
        self.tool(".tools/bin/eslint")
        with patch("app.toolchain.shutil.which", return_value="/system/eslint"):
            self.assertEqual(executable(self.project, "eslint"), str(local))

    # 不需要启动脚本修改 PATH，手动启动 API 也能找到本项目受管工具。
    def test_managed_tools_without_path_activation(self):
        for name in ("clang", "clang-tidy", "eslint", "tsc"):
            managed = self.tool(f".tools/bin/{name}")
            with patch("app.toolchain.shutil.which", return_value=None):
                self.assertEqual(executable(self.project, name), str(managed))

    # C/C++ 检查不执行目标项目 node_modules 中同名工具。
    def test_native_tool_does_not_use_project_node_modules(self):
        self.tool("target/node_modules/.bin/clang")
        with patch("app.toolchain.shutil.which", return_value="/system/clang"):
            self.assertEqual(executable(self.project, "clang"), "/system/clang")

    # 没有受管工具时保持系统安装兼容，全部缺失则明确返回 None。
    def test_system_fallback_and_missing_tool(self):
        with patch("app.toolchain.shutil.which", return_value="/system/clang-tidy"):
            self.assertEqual(executable(self.project, "clang-tidy"), "/system/clang-tidy")
        with patch("app.toolchain.shutil.which", return_value=None):
            self.assertIsNone(executable(self.project, "clang-tidy"))

    # 子目录的配置应复用项目根的 JS 依赖，不能提前选择 CodeGuard 的后备版本。
    def test_nested_configuration_uses_project_ancestor_tool(self):
        local = self.tool("target/node_modules/.bin/tsc")
        self.tool(".tools/bin/tsc")
        config_directory = self.project / "packages" / "web"
        config_directory.mkdir(parents=True)
        self.assertEqual(executable(config_directory, "tsc"), str(local))
