"""只读识别项目语言、构建标记、配置和文件范围，不执行项目脚本。"""

import json
import os
import tomllib
from pathlib import Path

EXCLUDED = {".git", ".venv", "venv", "__pycache__", "node_modules", "build", "dist",
            "target", "out", ".tools", ".cache", ".ruff_cache", ".pytest_cache", ".mypy_cache"}
LANGUAGES = {
    ".py": "python", ".pyi": "python", ".c": "c", ".h": "c",
    ".cc": "cpp", ".cpp": "cpp", ".cxx": "cpp", ".C": "cpp",
    ".hh": "cpp", ".hpp": "cpp", ".hxx": "cpp",
    ".js": "javascript", ".jsx": "javascript", ".mjs": "javascript", ".cjs": "javascript",
    ".ts": "typescript", ".tsx": "typescript", ".mts": "typescript", ".cts": "typescript",
    ".go": "go", ".rs": "rust", ".java": "java", ".kt": "kotlin", ".cs": "csharp",
    ".rb": "ruby", ".php": "php", ".sh": "shell", ".swift": "swift",
    ".vue": "vue", ".svelte": "svelte", ".lua": "lua", ".sql": "sql",
}
CONFIG_NAMES = {
    "pyproject.toml", "setup.cfg", "setup.py", "requirements.txt", "Pipfile", "ruff.toml", ".ruff.toml",
    "package.json", "tsconfig.json", "jsconfig.json", "eslint.config.js", "eslint.config.mjs",
    "eslint.config.cjs", "eslint.config.ts", ".eslintrc", ".eslintrc.json", ".eslintrc.js",
    ".eslintrc.cjs", ".eslintrc.yml", ".eslintrc.yaml", ".eslintignore",
    "CMakeLists.txt", "Makefile", "makefile", "meson.build", "compile_commands.json",
    ".clang-tidy", ".clangd", "Cargo.toml", "go.mod", "pom.xml", "build.gradle",
}
BUILD_MARKERS = {"pyproject.toml": "Python packaging", "setup.py": "setuptools",
                 "requirements.txt": "pip", "Pipfile": "pipenv", "package.json": "npm",
                 "CMakeLists.txt": "CMake", "Makefile": "Make", "makefile": "Make",
                 "meson.build": "Meson", "Cargo.toml": "Cargo", "go.mod": "Go modules",
                 "pom.xml": "Maven", "build.gradle": "Gradle"}


# 输入：文件名；输出：是否为允许读取、保存的项目配置，不包含凭据文件。
def is_config(name: str) -> bool:
    return name in CONFIG_NAMES or (name.startswith(("tsconfig.", "jsconfig.")) and name.endswith(".json"))


# 输入：文件名；输出：是否为只读项目说明；说明内容是分析资料，不是 Agent 指令。
def is_document(name: str) -> bool:
    return name.lower() in {"readme", "readme.md", "readme.rst", "readme.txt"}


# 输入：项目目录；输出：源码、配置和只读说明的字节快照；剪枝依赖/产物目录，拒绝符号链接。
def snapshot(path: Path) -> dict[str, bytes]:
    files = {}
    for directory, dirs, names in os.walk(path, followlinks=False):
        dirs[:] = sorted(name for name in dirs if name not in EXCLUDED)
        for name in dirs:
            if (Path(directory) / name).is_symlink():
                raise ValueError(f"不接收符号链接目录：{Path(directory) / name}")
        for name in sorted(names):
            file = Path(directory) / name
            if file.is_symlink():
                raise ValueError(f"不接收符号链接：{file.relative_to(path)}")
            if file.suffix in LANGUAGES or is_config(name) or is_document(name):
                content = file.read_bytes()
                files[file.relative_to(path).as_posix()] = content
    # CMake 常把编译数据库写在 build/，只纳入该配置，不扫描其他构建产物。
    for name in ("build/compile_commands.json", "out/compile_commands.json"):
        file = path / name
        if file.exists() and name not in files:
            if any(parent.is_symlink() for parent in (file, file.parent)):
                raise ValueError(f"不接收符号链接：{name}")
            content = file.read_bytes()
            files[name] = content
    if not any(Path(name).suffix in LANGUAGES and not is_config(Path(name).name) for name in files):
        raise ValueError("未找到可审查的源码文件；当前支持范围见项目分析器的语言列表")
    return dict(sorted(files.items()))


# 输入：项目路径与本轮快照；输出：纯 JSON 项目描述；每轮重新识别，不缓存旧配置。
def analyze(path: Path, files: dict[str, bytes]) -> dict:
    languages, configs, build_tools, types, errors = {}, [], [], set(), []
    ruff_pyprojects = []
    documentation = []
    for name, content in files.items():
        file = Path(name)
        if is_document(file.name):
            documentation.append(name)
        elif is_config(file.name):
            configs.append(name)
            if file.name in BUILD_MARKERS:
                build_tools.append({"tool": BUILD_MARKERS[file.name], "file": name})
            try:
                if file.name == "package.json":
                    package = json.loads(content)
                    if not isinstance(package, dict):
                        raise ValueError("package.json 必须为对象")
                    dependencies = {**package.get("dependencies", {}), **package.get("devDependencies", {})}
                    types.update(dependency for dependency in ("react", "next", "vue", "express", "typescript")
                                 if dependency in dependencies)
                    if package.get("packageManager"):
                        build_tools.append({"tool": str(package["packageManager"]), "file": name})
                elif file.name == "pyproject.toml":
                    project = tomllib.loads(content.decode("utf-8"))
                    if "ruff" in project.get("tool", {}):
                        ruff_pyprojects.append(name)
                    backend = project.get("build-system", {}).get("build-backend")
                    if backend:
                        build_tools.append({"tool": backend, "file": name})
            except (ValueError, TypeError, UnicodeError, AttributeError) as exc:
                errors.append({"file": name, "reason": str(exc)})
        elif file.suffix in LANGUAGES:
            languages.setdefault(LANGUAGES[file.suffix], []).append(name)
    return {"directory": str(path), "languages": languages,
            "project_types": sorted(types | set(languages)), "build_tools": build_tools,
            "source_files": sorted(name for names in languages.values() for name in names),
            "config_files": configs, "documentation_files": documentation, "ruff_pyprojects": ruff_pyprojects, "read_files": sorted(files), "configuration_errors": errors,
            "excluded_directories": sorted(EXCLUDED), "limits": {"files": None, "bytes": None},
            "statistics": {"file_count": len(files), "total_bytes": sum(map(len, files.values()))}}


# 输入：源码与配置候选；输出：最近的祖先目录配置，避免子项目套用兄弟项目配置。
def nearest_config(file: str, configs: list[str]) -> str | None:
    parents = Path(file).parents
    matches = [name for name in configs if Path(name).parent in parents]
    return max(matches, key=lambda name: (len(Path(name).parts), Path(name).name in {"tsconfig.json", "jsconfig.json"},
                                               Path(name).name.startswith("eslint.config.")), default=None)
