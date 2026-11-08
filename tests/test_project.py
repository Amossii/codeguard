"""项目范围、语言、构建标记与子项目配置选择测试。"""

import tempfile
import unittest
from pathlib import Path

from app.project import analyze, nearest_config, snapshot


class ProjectTests(unittest.TestCase):
    # 创建受控的混合语言仓库。
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name)

    # 清理项目目录。
    def tearDown(self):
        self.temp.cleanup()

    # 输入：相对路径与内容；作用：准备嵌套项目文件。
    def write(self, name, content=""):
        file = self.path / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content)

    # 单一 C 项目不再因缺少 .py 被拒绝；混合项目保存所有支持语言和只读配置。
    def test_mixed_languages_and_build_markers(self):
        for name, content in {"backend/api.py": "value = 1", "native/main.c": "int main(void) {return 0;}",
                              "native/lib.hpp": "#pragma once", "web/app.tsx": "export const value = 1;",
                              "web/package.json": '{"devDependencies":{"react":"*"},"packageManager":"pnpm@10"}',
                              "CMakeLists.txt": "project(example)"}.items():
            self.write(name, content)
        files = snapshot(self.path)
        project = analyze(self.path, files)
        self.assertEqual(set(project["languages"]), {"python", "c", "cpp", "typescript"})
        self.assertIn("react", project["project_types"])
        self.assertIn("CMake", {item["tool"] for item in project["build_tools"]})
        self.assertIn("web/package.json", project["config_files"])
        self.assertNotIn("web/package.json", project["source_files"])
        self.assertEqual(set(project["read_files"]), set(files))

    # 依赖/产物和凭据不进入 Agent 范围；build 中只提取编译数据库。
    def test_prune_dependencies_and_build_outputs(self):
        self.write("main.c", "int main(void) {return 0;}")
        self.write("node_modules/vendor/source.js", "ignored")
        self.write("build/generated.c", "ignored")
        self.write("build/compile_commands.json", "[]")
        self.write(".env", "SECRET=not-for-agent")
        self.assertEqual(set(snapshot(self.path)), {"main.c", "build/compile_commands.json"})

    # 无静态适配器的语言仍可进入 LLM 范围，后续调度必须报告未覆盖。
    def test_llm_only_language_is_visible(self):
        self.write("main.go", "package main")
        project = analyze(self.path, snapshot(self.path))
        self.assertEqual(project["languages"], {"go": ["main.go"]})

    # 兄弟子项目的配置不交叉使用；相同目录优先主 tsconfig 与 flat ESLint。
    def test_nearest_config_respects_subprojects(self):
        configs = ["tsconfig.json", "packages/a/tsconfig.json", "packages/b/tsconfig.json"]
        self.assertEqual(nearest_config("packages/a/src/index.ts", configs), "packages/a/tsconfig.json")
        self.assertEqual(nearest_config("packages/c/index.ts", configs), "tsconfig.json")
        self.assertIsNone(nearest_config("standalone.ts", ["other/tsconfig.json"]))
        self.assertEqual(nearest_config("app.ts", ["tsconfig.test.json", "tsconfig.json"]), "tsconfig.json")
        self.assertEqual(nearest_config("app.js", [".eslintrc.json", "eslint.config.mjs"]), "eslint.config.mjs")

    # 配置损坏是项目上下文缺口，不妨碍识别其他源码。
    def test_malformed_configuration_is_recorded(self):
        self.write("main.py", "value = 1")
        self.write("package.json", "not JSON")
        self.write("pyproject.toml", "[broken")
        project = analyze(self.path, snapshot(self.path))
        self.assertEqual(len(project["configuration_errors"]), 2)
        self.assertEqual(project["source_files"], ["main.py"])

    # 分析不执行 Python 构建脚本或 JS 配置。
    def test_configuration_is_read_only_data(self):
        self.write("app.js", "const value = 1;")
        self.write("eslint.config.mjs", "throw new Error('must not execute during analysis');")
        self.write("setup.py", "raise RuntimeError('must not execute')")
        project = analyze(self.path, snapshot(self.path))
        self.assertIn("setup.py", project["config_files"])
        self.assertNotIn("setup.py", project["source_files"])

    # 不追随源码或目录链接，也不把仅有 README 的目录当可检查项目。
    def test_links_and_no_source_rejected(self):
        self.write("README.md", "documentation")
        with self.assertRaises(ValueError):
            snapshot(self.path)
        self.write("main.c", "int value;")
        (self.path / "linked.c").symlink_to(self.path / "main.c")
        with self.assertRaises(ValueError):
            snapshot(self.path)

    # 超过旧的 100 文件/1 MB 阈值仍完整保存，报告使用实际统计而非截断结果。
    def test_file_count_and_size_have_no_fixed_cap(self):
        for index in range(125):
            self.write(f"pkg/file_{index}.py", f"value = {index}\n")
        large_source = "#" + "x" * 1_100_000 + "\n"
        self.write("large.py", large_source)
        files = snapshot(self.path)
        project = analyze(self.path, files)
        self.assertEqual(len(files), 126)
        self.assertEqual(files["large.py"], large_source.encode())
        self.assertEqual(project["limits"], {"files": None, "bytes": None})
        self.assertEqual(project["statistics"], {"file_count": 126, "total_bytes": sum(map(len, files.values()))})

    # 构建目录的编译数据库走特殊入口，也不受旧的大小上限约束。
    def test_large_compile_database_is_not_rejected(self):
        self.write("main.c", "int main(void) {return 0;}\n")
        database = "[]" + " " * 1_100_000
        self.write("build/compile_commands.json", database)
        files = snapshot(self.path)
        self.assertEqual(files["build/compile_commands.json"], database.encode())

    # README 是只读审查上下文，不应被当成源码或构建配置，更不能变成可修复目标。
    def test_readme_is_readonly_review_context(self):
        self.write("service.py", "value = 1\n")
        self.write("README.md", "value 的公开接口约定是返回 2。\n")
        self.write("packages/README.rst", "子项目说明\n")
        files = snapshot(self.path)
        project = analyze(self.path, files)
        self.assertEqual(project["documentation_files"], ["README.md", "packages/README.rst"])
        self.assertIn("README.md", project["read_files"])
        self.assertNotIn("README.md", project["source_files"])
        self.assertNotIn("README.md", project["config_files"])
        self.assertEqual(files["README.md"], "value 的公开接口约定是返回 2。\n".encode())
