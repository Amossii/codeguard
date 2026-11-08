"""C/C++ 检查适配：只执行固定 Clang 工具，编译数据库命令仅解析、不执行。"""

import json
import re
import shlex
from pathlib import Path

from app.checks import diagnostic, execute
from app.project import nearest_config
from app.toolchain import executable

TRANSLATION_UNITS = {".c", ".cc", ".cpp", ".cxx", ".C"}
DIAGNOSTIC = re.compile(r"^(.+?):(\d+):(\d+): (fatal error|error|warning): (.+)$", re.MULTILINE)


# 输入：编译数据库条目；输出：保留上下文的参数白名单；未知参数拒绝，避免默默改变构建含义。
def compile_arguments(entry: dict, source: Path) -> list[str]:
    args = entry.get("arguments") or shlex.split(entry.get("command", ""))
    if not isinstance(args, list) or not args or not all(isinstance(arg, str) for arg in args):
        raise ValueError("无有效编译参数")
    args = list(args)
    if Path(args[0]).name in {"ccache", "sccache", "distcc"}:
        args.pop(0)
    args = args[1:]  # 不执行数据库中的编译器或包装器。
    kept = []
    with_value = {"-I", "-isystem", "-iquote", "-idirafter", "-include", "-imacros", "-isysroot",
                  "--sysroot", "-target", "--target", "-std", "-D", "-U", "-x"}
    harmless = {"-c", "-g", "-pipe", "-MD", "-MMD", "-MP"}
    standalone = {"-pthread", "-m32", "-m64", "-nostdinc", "-nostdinc++", "-fms-extensions", "-fopenmp",
                  "-fPIC", "-fpic", "-fPIE", "-fpie"}
    index = 0
    while index < len(args):
        arg = args[index]
        if arg in {"-o", "-MF", "-MT", "-MQ"}:
            if index + 1 >= len(args):
                raise ValueError(f"缺少参数值：{arg}")
            index += 2
            continue
        if arg in with_value:
            if index + 1 >= len(args):
                raise ValueError(f"缺少参数值：{arg}")
            kept.extend(args[index:index + 2])
            index += 2
            continue
        if arg in standalone or re.fullmatch(r"-O[0-3sgz]?", arg) or arg.startswith(("-I", "-D", "-U", "-std=", "--sysroot=", "--target=")):
            kept.append(arg)
        elif arg in harmless or arg.startswith("-W"):
            pass  # 输出/告警参数由检查流程接管，优化/PIC 参数影响预定义宏，必须保留，不生成目标文件或依赖文件。
        elif not arg.startswith("-") and (Path(entry["directory"]) / arg).resolve() == source:
            pass
        else:
            raise ValueError(f"暂不支持的编译参数：{arg}")
        index += 1
    return kept


# 输入：项目分析；输出：源码到编译上下文的映射与数据库问题；不运行构建命令。
def compilation_contexts(path: Path, project: dict) -> tuple[dict, list[str]]:
    contexts, errors = {}, []
    for name in project["config_files"]:
        if Path(name).name != "compile_commands.json":
            continue
        try:
            entries = json.loads((path / name).read_bytes())
            if not isinstance(entries, list):
                raise TypeError("编译数据库必须为数组")
            for entry in entries:
                directory = Path(entry["directory"])
                directory = (directory if directory.is_absolute() else path / directory).resolve()
                if not directory.is_relative_to(path.resolve()) or not directory.is_dir():
                    raise ValueError("编译工作目录不存在或位于项目外")
                source = (directory / entry["file"]).resolve()
                relative = source.relative_to(path.resolve()).as_posix()
                if relative in project["source_files"]:
                    entry = {**entry, "directory": str(directory)}
                    arguments = compile_arguments(entry, source)
                    contexts.setdefault(relative, []).append({"cwd": directory,
                        "arguments": arguments, "database": name})
        except (ValueError, TypeError, KeyError, OSError) as exc:
            errors.append(f"{name}: {exc}")
    return contexts, errors


# 输入：Clang/tidy 原始输出与允许范围；输出：源码发现与构建上下文缺口，保留全部原文。
def parse_native(path: Path, project: dict, raw: dict, tool: str) -> tuple[list, list]:
    findings, gaps = [], []
    output = raw["stdout"] + "\n" + raw["stderr"]
    for match in DIAGNOSTIC.finditer(output):
        filename, line, column, severity, message = match.groups()
        if any(fragment in message.lower() for fragment in ("file not found", "no such file or directory",
                                                           "cannot find", "unknown argument", "unsupported option")):
            gaps.append(message)
            continue
        rule_match = re.search(r"\[([^\]]+)\]$", message)
        rule = rule_match[1] if rule_match else ("compile_error" if "error" in severity else "compiler_warning")
        finding = diagnostic(path, project["source_files"], filename, int(line), message, rule, tool, severity)
        if finding:
            finding["column"] = int(column)
            findings.append(finding)
        else:
            gaps.append(f"诊断位于本轮范围之外：{filename}")
    if raw["exit_code"] != 0 and not findings and not gaps:
        gaps.append("工具未完成检查，输出无法映射为本轮源码发现；请检查编译环境和工具配置")
    return findings, gaps


# 输入：项目分析；输出：按翻译单元执行的 Clang/clang-tidy 证据与覆盖状态。
async def scan_native(path: Path, project: dict) -> list[dict]:
    files = project["languages"].get("c", []) + project["languages"].get("cpp", [])
    units = [name for name in files if Path(name).suffix in TRANSLATION_UNITS]
    if not files:
        return []
    contexts, context_errors = compilation_contexts(path, project)
    databases = [name for name in project["config_files"] if Path(name).name == "compile_commands.json"]
    build_configs = [item["file"] for item in project["build_tools"] if item["tool"] in {"CMake", "Make", "Meson"}]
    results = []
    for tool in ("clang", "clang-tidy"):
        tool_path = executable(path, tool)
        if not tool_path or not units:
            results.append({"tool": tool, "files": files, "status": "skipped",
                            "reason": "工具未安装" if not tool_path else "只有头文件，没有翻译单元上下文"})
            continue
        for name in units:
            candidates = contexts.get(name, [])
            relevant_databases = []
            for database in databases:
                owner = Path(database).parent
                owner = owner.parent if owner.name in {"build", "out"} else owner
                if owner in Path(name).parents:
                    relevant_databases.append(database)
            relevant_errors = [error for error in context_errors
                               if any(error.startswith(database + ":") for database in relevant_databases)]
            if relevant_errors or ((relevant_databases or nearest_config(name, build_configs)) and not candidates):
                results.append({"tool": tool, "files": [name], "status": "blocked",
                                "reason": "; ".join(relevant_errors) or "缺少匹配的 compile_commands.json 条目"})
                continue
            if not candidates:
                candidates = [{"cwd": path, "arguments": ["-x", "c" if name.endswith(".c") else "c++"],
                               "database": None}]
            for context in candidates:
                source = str((path / name).resolve())
                flags = context["arguments"]
                # 仅语法/静态检查；不执行数据库命令，不生成对象文件，不启用自动修复。
                if tool == "clang":
                    command = [tool_path, *flags, "-fsyntax-only", "-fno-color-diagnostics",
                               "-fno-caret-diagnostics", "-H", source]
                else:
                    config = nearest_config(name, [file for file in project["config_files"] if Path(file).name == ".clang-tidy"])
                    config_flags = ([f"--config-file={(path / config).resolve()}"] if config else
                                    ["--config={Checks: 'clang-analyzer-*,bugprone-*'}"])
                    command = [tool_path, source, "--quiet", *config_flags,
                               "--", *flags, "-fno-color-diagnostics", "-fno-caret-diagnostics", "-H"]
                raw = await execute(command, context["cwd"])
                # 诊断相对路径以真实编译工作目录解析，避免嵌套项目位置错误。
                output = raw["stdout"] + "\n" + raw["stderr"]
                # 相对诊断位置按本次编译工作目录规范化，仅用于解析，不修改原始证据。
                def absolute(match, cwd=context["cwd"]):
                    filename = Path(match[1])
                    if not filename.is_absolute():
                        filename = cwd / filename
                    return f"{filename}:{match[2]}:{match[3]}: {match[4]}: {match[5]}"
                parsed = {**raw, "stdout": DIAGNOSTIC.sub(absolute, output), "stderr": ""}
                findings, gaps = parse_native(path, project, parsed, tool)
                included = []
                for header in re.findall(r"^\.+ (.+)$", output, re.MULTILINE):
                    header_path = (context["cwd"] / header).resolve()
                    if header_path.is_relative_to(path.resolve()):
                        header_name = header_path.relative_to(path.resolve()).as_posix()
                        if header_name in files:
                            included.append(header_name)
                results.append({"tool": tool, "files": sorted({name, *included}), "status": "blocked" if gaps else "completed",
                                "reason": "; ".join(gaps), "findings": findings, "raw": raw,
                                "context": {"database": context["database"],
                                            "mode": "compile_database" if context["database"] else "standalone_default_flags"}})
    for tool in ("clang", "clang-tidy"):
        covered = {name for item in results if item["tool"] == tool for name in item["files"]}
        headers = set(files) - set(units) - covered
        if headers:
            results.append({"tool": f"{tool}:headers", "files": sorted(headers), "status": "skipped",
                            "reason": "这些头文件未出现在翻译单元包含轨迹中，仅由 LLM 审查"})
    return results
