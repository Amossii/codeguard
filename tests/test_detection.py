"""语言调度、诊断归一化、覆盖缺口和命令边界；外部语言工具使用受控输出。"""

import errno
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from app.detection import eslint_checks, python_checks, scan, typescript_checks
from app.native_checks import compilation_contexts, scan_native
from app.project import analyze, snapshot


# 输入：工具输出；输出：与真实进程相同的最小原始证据。
def process_result(stdout="", stderr="", code=0):
    return {"command": ["mock-tool"], "cwd": "/mock", "exit_code": code,
            "stdout": stdout, "stderr": stderr, "duration_seconds": 0}


class DetectionTests(unittest.IsolatedAsyncioTestCase):
    # 创建临时项目并允许测试逐项写入源码和配置。
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name)

    # 清理文件。
    def tearDown(self):
        self.temp.cleanup()

    # 输入：路径和源码；作用：准备本轮检测输入。
    def write(self, name, content=""):
        file = self.path / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content)
        return file

    # 输出：根据当前文件重新生成的项目分析。
    def project(self):
        return analyze(self.path, snapshot(self.path))

    # Python 管线使用真实 AST/编译器、Ruff 和 Bandit，统一报告不同来源。
    async def test_python_real_tools(self):
        self.write("service.py", "def evaluate(value):\n    return eval(value) + missing_name\n")
        result = await scan(self.path, self.project())
        self.assertNotIn("error", result)
        self.assertEqual(result["coverage_gaps"], [])
        self.assertEqual({item["tool"] for item in result["tools"]}, {"python:compile", "bandit", "ruff"})
        self.assertTrue({"B307", "F821"} <= {item["type"] for item in result["findings"]})

    # 缺 Clang/tidy/ESLint/tsc 时仍保留 Python 发现并明确混合项目的缺口。
    async def test_mixed_missing_tools_never_means_clean(self):
        self.write("main.c", "int main(void) {return 0;}")
        self.write("app.ts", "export const value = 1;")
        self.write("tsconfig.json", "{}")
        self.write("eslint.config.mjs", "export default [];")
        self.write("api.py", "value = missing_name\n")
        with patch("app.native_checks.executable", return_value=None), \
             patch("app.detection.executable", return_value=None):
            result = await scan(self.path, self.project())
        self.assertEqual({gap["tool"] for gap in result["coverage_gaps"]}, {"clang", "clang-tidy", "eslint", "tsc"})
        self.assertIn("F821", {item["type"] for item in result["findings"]})

    # JS/TS 需要项目配置，无配置时不假装选用了通用参数检查成功。
    async def test_js_missing_configuration(self):
        self.write("app.ts", "export const value = 1;")
        with patch("app.detection.executable", return_value="/tool"), \
             patch("app.detection.execute", new_callable=AsyncMock) as execute:
            result = await scan(self.path, self.project())
        execute.assert_not_awaited()
        self.assertEqual({item["tool"] for item in result["coverage_gaps"]}, {"eslint", "tsc"})

    # ESLint 解析错误进入修复发现，显式禁止 --fix，不执行 npm 脚本。
    async def test_eslint_parsing_error(self):
        source = self.write("app.js", "const = ;\n")
        self.write("eslint.config.mjs", "export default [];")
        output = [{"filePath": str(source), "messages": [{"fatal": True, "ruleId": None,
                    "severity": 2, "line": 1, "message": "Parsing error: Unexpected token"}]}]
        with patch("app.detection.executable", return_value="/tool/eslint"), \
             patch("app.checks.execute", new_callable=AsyncMock, return_value=process_result(json.dumps(output), code=1)) as execute:
            records = await eslint_checks(self.path, self.project())
        self.assertEqual(records[0]["status"], "completed")
        self.assertEqual(records[0]["findings"][0]["type"], "syntax_error")
        self.assertIn("--no-fix", execute.call_args.args[0])

    # ESLint 被配置忽略的文件和返回空列表都不能当作已经检查。
    async def test_eslint_ignored_or_omitted_files_are_gaps(self):
        source = self.write("app.ts", "export const value = 1;\n")
        self.write("eslint.config.mjs", "export default [];")
        for output in [[], [{"filePath": str(source), "messages": [{"ruleId": None, "severity": 1,
                            "message": "File ignored because no matching configuration was supplied."}]}]]:
            with patch("app.detection.executable", return_value="/tool/eslint"), \
                 patch("app.checks.execute", new_callable=AsyncMock, return_value=process_result(json.dumps(output))):
                records = await eslint_checks(self.path, self.project())
            self.assertEqual(records[0]["status"], "blocked")
            self.assertEqual(records[0]["findings"], [])

    # tsc 类型错误是源码发现；--noEmit 和禁止 incremental 防止生成构建产物。
    async def test_tsc_type_error_and_no_output_flags(self):
        source = self.write("app.ts", "const value: string = 1;\n")
        self.write("tsconfig.json", "{}")
        project = self.project()
        original_languages = json.dumps(project["languages"])
        raw = process_result(f"app.ts(1,7): error TS2322: Type 'number' is not assignable to type 'string'.\n{source}\n", code=2)
        with patch("app.detection.executable", return_value="/tool/tsc"), \
             patch("app.detection.execute", new_callable=AsyncMock, return_value=raw) as execute:
            records = await typescript_checks(self.path, project)
        self.assertEqual(records[0]["status"], "completed")
        self.assertEqual(records[0]["findings"][0]["type"], "TS2322")
        self.assertIn("--noEmit", execute.call_args.args[0])
        self.assertEqual(json.dumps(project["languages"]), original_languages)

    # 缺依赖、全局配置报错或项目未包含文件，都不是可随意修复的业务源码错误。
    async def test_tsc_environment_and_exclusions(self):
        self.write("app.ts", "import value from 'missing';\n")
        self.write("tsconfig.json", "{}")
        for raw in [process_result("app.ts(1,7): error TS2307: Cannot find module 'missing'.", code=2),
                    process_result("error TS18003: No inputs were found", code=2), process_result()]:
            with patch("app.detection.executable", return_value="/tool/tsc"), \
                 patch("app.detection.execute", new_callable=AsyncMock, return_value=raw):
                records = await typescript_checks(self.path, self.project())
            self.assertEqual(records[0]["status"], "blocked")
            self.assertEqual(records[0]["findings"], [])

    # CMake 项目没有编译数据库时不猜宏或 include 路径，也不自动构建。
    async def test_native_missing_compile_database(self):
        self.write("main.c", "int main(void) {return 0;}\n")
        self.write("CMakeLists.txt", "project(example)")
        with patch("app.native_checks.executable", return_value="/tool/clang"), \
             patch("app.native_checks.execute", new_callable=AsyncMock) as execute:
            records = await scan_native(self.path, self.project())
        execute.assert_not_awaited()
        self.assertTrue(all(record["status"] == "blocked" for record in records))

    # 编译数据库仅提取参数；保留宏/包含目录，移除 -c/-o，不执行数据库中存储的编译器。
    async def test_native_compile_database_arguments_and_findings(self):
        source = self.write("src/main.cpp", "int main() {return unknown;}\n")
        self.write("build/compile_commands.json", json.dumps([{"directory": str(self.path), "file": "src/main.cpp",
                   "arguments": ["untrusted-compiler", "-I", "src", "-DVALUE=1", "-std=c++20", "-O2", "-fPIC", "-c", "src/main.cpp", "-o", "main.o"]}]))
        raw = process_result(stderr=f"{source}:1:20: error: use of undeclared identifier 'unknown'\n", code=1)
        with patch("app.native_checks.executable", side_effect=lambda path, name: f"/fixed/{name}"), \
             patch("app.native_checks.execute", new_callable=AsyncMock, return_value=raw) as execute:
            records = await scan_native(self.path, self.project())
        self.assertTrue(all(record["status"] == "completed" for record in records))
        self.assertEqual(records[0]["findings"][0]["file"], "src/main.cpp")
        command = execute.call_args_list[0].args[0]
        self.assertEqual(command[0], "/fixed/clang")
        self.assertIn("-DVALUE=1", command)
        self.assertIn("-O2", command)
        self.assertIn("-fPIC", command)
        self.assertIn("-fsyntax-only", command)
        self.assertNotIn("-o", command)
        self.assertNotIn("-c", command)

    # 缺失头文件被归类为构建上下文缺口，不要求 Agent 删除 include。
    async def test_native_missing_header_is_not_source_fix(self):
        source = self.write("main.c", '#include "missing.h"\n')
        raw = process_result(stderr=f"{source}:1:10: fatal error: 'missing.h' file not found\n", code=1)
        with patch("app.native_checks.executable", return_value="/tool/clang"), \
             patch("app.native_checks.execute", new_callable=AsyncMock, return_value=raw):
            records = await scan_native(self.path, self.project())
        self.assertTrue(all(record["status"] == "blocked" for record in records))
        self.assertTrue(all(not record["findings"] for record in records))

    # 插件/响应文件等未支持编译选项必须报告缺口，不能执行或静默丢弃。
    async def test_unsafe_or_unsupported_compile_arguments(self):
        self.write("main.c", "int value;\n")
        self.write("compile_commands.json", json.dumps([{"directory": str(self.path), "file": "main.c",
                   "command": "clang -Xclang -load evil.so -c main.c"}]))
        contexts, errors = compilation_contexts(self.path, self.project())
        self.assertEqual(contexts, {})
        self.assertIn("不支持", errors[0])

    # 没有原生适配器的语言仍进入通用审查，但静态覆盖不能冒充完整。
    async def test_other_language_is_explicitly_llm_only(self):
        self.write("main.go", "package main\n")
        result = await scan(self.path, self.project())
        self.assertEqual(result["findings"], [])
        self.assertEqual(result["coverage_gaps"][0]["tool"], "static:go")

    # 独立头文件没有 TU 包含轨迹时保留覆盖缺口，不能借其他 C 文件的成功掩盖。
    async def test_unreferenced_header_is_not_silently_covered(self):
        self.write("main.c", "int main(void) {return 0;}\n")
        self.write("unused.h", "int value;\n")
        with patch("app.native_checks.executable", return_value="/tool/clang"), \
             patch("app.native_checks.execute", new_callable=AsyncMock, return_value=process_result()):
            records = await scan_native(self.path, self.project())
        self.assertEqual({record["tool"] for record in records if record["status"] == "skipped"},
                         {"clang:headers", "clang-tidy:headers"})

    # Clang 的真实包含轨迹标明已通过 TU 处理的项目头文件，而不是凭后缀猜覆盖。
    async def test_header_inclusion_trace_is_recorded(self):
        header = self.write("include/shared.h", "int value;\n")
        self.write("main.c", '#include "include/shared.h"\n')
        with patch("app.native_checks.executable", return_value="/tool/clang"), \
             patch("app.native_checks.execute", new_callable=AsyncMock,
                   return_value=process_result(stderr=f". {header}\n")):
            records = await scan_native(self.path, self.project())
        self.assertEqual(len(records), 2)
        self.assertTrue(all(record["status"] == "completed" for record in records))
        self.assertTrue(all("include/shared.h" in record["files"] for record in records))

    # Ruff 必须尊重项目显式规则，但没有配置时不继承开发机个人全局规则。
    async def test_ruff_project_configuration_is_readonly(self):
        source = self.write("service.py", "import os\nvalue = 1\n")
        self.write("ruff.toml", 'fix = true\n[lint]\nselect = ["F401"]\n')
        before = source.read_text()
        result = await scan(self.path, self.project())
        self.assertIn("F401", {finding["type"] for finding in result["findings"]})
        self.assertEqual(source.read_text(), before)
        ruff = next(item for item in result["tools"] if item["tool"] == "ruff")
        self.assertEqual(ruff["config"], "ruff.toml")
        self.assertIn("--no-fix", ruff["raw"]["command"])

    # 某子项目的构建标记/数据库不能让无关的独立 C 文件错误地缺少编译上下文。
    async def test_native_subproject_build_context_is_scoped(self):
        self.write("library/main.c", "int library_value;\n")
        self.write("library/CMakeLists.txt", "project(library)")
        self.write("library/compile_commands.json", json.dumps([{"directory": str(self.path),
                   "file": "library/main.c", "arguments": ["clang", "-c", "library/main.c"]}]))
        self.write("standalone/main.c", "int standalone_value;\n")
        with patch("app.native_checks.executable", return_value="/tool/clang"), \
             patch("app.native_checks.execute", new_callable=AsyncMock, return_value=process_result()):
            records = await scan_native(self.path, self.project())
        self.assertEqual(len(records), 4)
        self.assertTrue(all(record["status"] == "completed" for record in records))
        standalone = [record for record in records if record["files"] == ["standalone/main.c"]]
        self.assertTrue(all(record["context"]["mode"] == "standalone_default_flags" for record in standalone))

    # Ruff 拆批后按本批范围校验诊断，所有批次的问题都进入统一结果。
    async def test_ruff_argument_limit_preserves_all_findings(self):
        files = [f"file_{index}.py" for index in range(3)]
        for name in files:
            self.write(name, "value = missing_name\n")
        async def run(command, cwd):
            selected = command[command.index("--") + 1:]
            if len(selected) > 1:
                raise OSError(errno.E2BIG, "Argument list too long")
            return process_result(json.dumps([{"filename": str(self.path / selected[0]), "location": {"row": 1},
                                               "message": "Undefined name", "code": "F821"}]), code=1)
        baseline = {"syntax_findings": [], "python_version": "test", "bandit_files": files,
                    "bandit_skipped": False, "findings": []}
        with patch("app.detection.scan_python", new_callable=AsyncMock, return_value=baseline), \
             patch("app.checks.execute", side_effect=run):
            records = await python_checks(self.path, self.project())
        ruff = [record for record in records if record["tool"] == "ruff"]
        self.assertEqual(len(ruff), 3)
        self.assertTrue(all(record["status"] == "completed" for record in ruff))
        self.assertEqual([finding["file"] for record in ruff for finding in record["findings"]], files)

    # ESLint 拆批不能因拿完整文件列表校验某个子批，而误报其他文件未覆盖。
    async def test_eslint_argument_limit_preserves_coverage(self):
        files = [f"file_{index}.js" for index in range(3)]
        for name in files:
            self.write(name, "const value = missingName;\n")
        self.write("eslint.config.mjs", "export default [];\n")
        async def run(command, cwd):
            selected = command[command.index("--") + 1:]
            if len(selected) > 1:
                raise OSError(errno.E2BIG, "Argument list too long")
            return process_result(json.dumps([{"filePath": selected[0], "messages": [
                {"ruleId": "no-undef", "severity": 2, "line": 1, "message": "Undefined name"}]}]), code=1)
        with patch("app.detection.executable", return_value="/tool/eslint"), \
             patch("app.checks.execute", side_effect=run):
            records = await eslint_checks(self.path, self.project())
        self.assertEqual(len(records), 3)
        self.assertTrue(all(record["status"] == "completed" for record in records), records)
        self.assertEqual([finding["file"] for record in records for finding in record["findings"]], files)
