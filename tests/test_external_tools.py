"""真实受管工具集成测试；未安装时显式跳过，./start.sh --install-only 可准备环境。"""

import json
import tempfile
import unittest
from pathlib import Path

from app.detection import eslint_checks, typescript_checks
from app.native_checks import scan_native
from app.project import analyze, snapshot
from app.toolchain import executable


class ExternalToolTests(unittest.IsolatedAsyncioTestCase):
    # 每个工具只读取独立临时项目，不借用固定业务样例接口。
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name)

    # 清理临时项目。
    def tearDown(self):
        self.temp.cleanup()

    # 输入：所需工具名；作用：环境未安装时明确跳过，不能伪装为真实工具验证通过。
    def require(self, *tools):
        for tool in tools:
            if not executable(self.path, tool):
                self.skipTest(f"{tool} 未安装；先执行 ./start.sh --install-only")

    # 真实 Clang/tidy 处理标准头文件，并通过 -H 记录项目头文件覆盖。
    async def test_real_cpp_compile_database_and_header_coverage(self):
        self.require("clang", "clang-tidy")
        (self.path / "value.hpp").write_text("inline int get_value() { return 1; }\n")
        (self.path / "main.cpp").write_text('#include <cstddef>\n#include "value.hpp"\nint main() { return get_value(); }\n')
        (self.path / "CMakeLists.txt").write_text("project(example)\n")
        (self.path / "compile_commands.json").write_text(json.dumps([
            {"directory": str(self.path), "file": "main.cpp", "arguments": ["c++", "-std=c++17", "-c", "main.cpp", "-o", "main.o"]}
        ]))
        records = await scan_native(self.path, analyze(self.path, snapshot(self.path)))
        self.assertEqual(len(records), 2)
        self.assertTrue(all(record["status"] == "completed" for record in records), records)
        self.assertTrue(all("value.hpp" in record["files"] for record in records))
        self.assertTrue(all(not record["findings"] for record in records), records)
        self.assertFalse((self.path / "main.o").exists())

    # 真实编译错误与真实 analyzer 诊断都能映射为可修复的源码位置。
    async def test_real_native_diagnostics(self):
        self.require("clang", "clang-tidy")
        source = self.path / "main.c"
        source.write_text("int main(void) { return unknown; }\n")
        records = await scan_native(self.path, analyze(self.path, snapshot(self.path)))
        self.assertTrue(any(item["type"] == "compile_error" for record in records for item in record["findings"]))
        source.write_text("int main(void) { int *p = 0; return *p; }\n")
        records = await scan_native(self.path, analyze(self.path, snapshot(self.path)))
        tidy = next(record for record in records if record["tool"] == "clang-tidy")
        self.assertIn("clang-analyzer-core.NullDereference", {item["type"] for item in tidy["findings"]})

    # 真实 ESLint 使用目标项目配置，发现 no-undef，且不自动修改源文件。
    async def test_real_eslint_managed_installation(self):
        self.require("eslint")
        source = "const value = missingName;\n"
        (self.path / "main.js").write_text(source)
        (self.path / "eslint.config.mjs").write_text('export default [{files:["**/*.js"],rules:{"no-undef":"error"}}];\n')
        records = await eslint_checks(self.path, analyze(self.path, snapshot(self.path)))
        self.assertEqual(records[0]["status"], "completed", records)
        self.assertIn("no-undef", {item["type"] for item in records[0]["findings"]})
        self.assertEqual((self.path / "main.js").read_text(), source)

    # 真实 tsc 能发现类型不匹配，且不写 JS、声明或 build-info。
    async def test_real_tsc_managed_installation(self):
        self.require("tsc")
        (self.path / "main.ts").write_text("export const value: string = 1;\n")
        (self.path / "tsconfig.json").write_text('{"compilerOptions":{"strict":true},"include":["main.ts"]}')
        records = await typescript_checks(self.path, analyze(self.path, snapshot(self.path)))
        self.assertEqual(records[0]["status"], "completed", records)
        self.assertIn("TS2322", {item["type"] for item in records[0]["findings"]})
        self.assertEqual({file.name for file in self.path.iterdir()}, {"main.ts", "tsconfig.json"})
