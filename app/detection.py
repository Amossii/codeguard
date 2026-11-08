"""根据项目分析调度静态工具；统一发现、工具证据与未覆盖原因，先于 LLM 执行。"""

import json
import re
import sys
from pathlib import Path

from app.checks import diagnostic, execute, execute_file_batches
from app.checks import scan as scan_python
from app.native_checks import scan_native
from app.project import nearest_config
from app.toolchain import executable


# 输入：配置分组；输出：每组源码与其最近配置，支持单仓库多个子项目。
def groups(files: list[str], configs: list[str]) -> list[tuple[str | None, list[str]]]:
    grouped = {}
    for file in files:
        grouped.setdefault(nearest_config(file, configs), []).append(file)
    return list(grouped.items())


# 输入：Python 项目描述；输出：编译、Bandit、Ruff 的标准工具记录。
async def python_checks(path: Path, project: dict) -> list[dict]:
    files = project["languages"].get("python", [])
    if not files:
        return []
    raw = await scan_python(path, files)
    results = [{"tool": "python:compile", "files": files, "status": "completed",
                "findings": raw["syntax_findings"], "python_version": raw["python_version"]}]
    findings = []
    for item in raw.get("findings", []):
        found = diagnostic(path, files, item["filename"], item["line_number"], item["issue_text"],
                           item["test_id"], f"bandit:{item['test_id']}", item["issue_severity"])
        if not found:
            return results + [{"tool": "bandit", "files": files, "status": "error",
                               "reason": "Bandit 返回范围外诊断", "raw": raw}]
        found["explanation"] = item["code"]
        findings.append(found)
    results.append({"tool": "bandit", "files": raw["bandit_files"],
                    "status": "error" if raw.get("error") else "skipped" if raw["bandit_skipped"] else "completed",
                    "reason": raw.get("error") or raw.get("skip_reason", ""),
                    "blocked_by_source": raw["bandit_skipped"], "findings": findings, "raw": raw})
    valid = raw["bandit_files"]
    if not valid:
        results.append({"tool": "ruff", "files": files, "status": "skipped",
                        "blocked_by_source": True, "reason": "等待语法修复后运行"})
        return results
    configs = [name for name in project["config_files"] if Path(name).name in {"ruff.toml", ".ruff.toml"}]
    configs += project.get("ruff_pyprojects", [])
    for config, selected in groups(valid, configs):
        # 只使用本轮识别的项目配置；无配置时隔离全局/父目录设置，避免机器配置污染结果。
        config_flags = ["--config", str((path / config).resolve())] if config else ["--isolated", "--select", "E4,E7,E9,F"]
        command = [sys.executable, "-I", "-m", "ruff", "check", *config_flags,
                   "--no-fix", "--no-cache", "--no-force-exclude", "--no-respect-gitignore",
                   "--ignore-noqa", "--output-format", "json", "--"]
        for batch_files, raw_ruff in await execute_file_batches(command, selected, path):
            record = {"tool": "ruff", "files": batch_files, "config": config, "raw": raw_ruff, "findings": []}
            if raw_ruff["exit_code"] not in (0, 1):
                record.update(status="blocked", reason="Ruff 配置或运行环境错误，见原始输出")
            else:
                try:
                    messages = json.loads(raw_ruff["stdout"])
                    if not isinstance(messages, list):
                        raise TypeError("Ruff JSON 必须是数组")
                    for item in messages:
                        found = diagnostic(path, batch_files, item["filename"], item["location"]["row"], item["message"],
                                           item.get("code") or "syntax_error", "ruff")
                        if not found:
                            raise ValueError("Ruff 返回范围外诊断")
                        record["findings"].append(found)
                    record["status"] = "completed"
                except (ValueError, KeyError, TypeError) as exc:
                    record.update(status="error", reason=f"Ruff 输出无法解析：{exc}")
            results.append(record)
    return results


# 输入：JS/TS 与配置；输出：ESLint 的 JSON 诊断与实际覆盖；忽略文件不算通过。
async def eslint_checks(path: Path, project: dict) -> list[dict]:
    files = project["languages"].get("javascript", []) + project["languages"].get("typescript", [])
    configs = [name for name in project["config_files"]
               if Path(name).name.startswith(("eslint.config.", ".eslintrc"))]
    results = []
    for config, selected in groups(files, configs):
        tool = executable(path / Path(config).parent if config else path, "eslint") or executable(path, "eslint")
        record = {"tool": "eslint", "files": selected, "config": config, "findings": []}
        if not config or not tool:
            record.update(status="skipped", reason="缺少 ESLint 项目配置" if not config else "ESLint 未安装")
            results.append(record)
            continue
        cwd = path / Path(config).parent
        command = [tool, "--format", "json", "--no-fix", "--config", str((path / config).resolve()), "--"]
        paths = [str((path / name).resolve()) for name in selected]
        for batch_paths, raw in await execute_file_batches(command, paths, cwd):
            batch_files = [Path(name).relative_to(path.resolve()).as_posix() for name in batch_paths]
            record = {"tool": "eslint", "files": batch_files, "config": config, "findings": []}
            record["raw"] = raw
            if raw["exit_code"] not in (0, 1):
                record.update(status="blocked", reason="ESLint 配置、插件或运行环境错误，见原始输出")
            else:
                try:
                    messages = json.loads(raw["stdout"])
                    covered, gaps = set(), []
                    if not isinstance(messages, list):
                        raise TypeError("ESLint JSON 必须是数组")
                    for file in messages:
                        relative = Path(file["filePath"]).resolve().relative_to(path.resolve()).as_posix()
                        if relative not in batch_files:
                            raise ValueError("ESLint 返回范围外文件")
                        covered.add(relative)
                        for item in file["messages"]:
                            message = item["message"]
                            if not item.get("ruleId") and not item.get("fatal") and "ignored" in message.lower():
                                gaps.append(f"{relative}: {message}")
                                continue
                            found = diagnostic(path, batch_files, relative, item.get("line") or 1, message,
                                               item.get("ruleId") or "syntax_error", "eslint",
                                               "error" if item.get("severity") == 2 else "warning")
                            if found:
                                record["findings"].append(found)
                    if covered != set(batch_files):
                        gaps.append(f"ESLint 未报告文件：{sorted(set(batch_files) - covered)}")
                    record.update(status="blocked" if gaps else "completed", reason="; ".join(gaps))
                except (ValueError, KeyError, TypeError) as exc:
                    record.update(status="error", reason=f"ESLint 输出无法解析：{exc}")
            results.append(record)
    return results


# 输入：TS 或配置了 jsconfig 的 JS 项目；输出：类型/语法发现与配置、依赖缺口。
async def typescript_checks(path: Path, project: dict) -> list[dict]:
    configs = [name for name in project["config_files"] if Path(name).name.startswith(("tsconfig", "jsconfig"))]
    files = list(project["languages"].get("typescript", []))
    files += [name for name in project["languages"].get("javascript", []) if nearest_config(name, configs)]
    results = []
    pattern = re.compile(r"^(.+)\((\d+),(\d+)\): (?:error|warning) TS(\d+): (.+)$")
    for config, selected in groups(files, configs):
        cwd = path / Path(config).parent if config else path
        tool = executable(cwd, "tsc") or executable(path, "tsc")
        record = {"tool": "tsc", "files": selected, "config": config, "findings": []}
        if not config or not tool:
            record.update(status="skipped", reason="缺少 tsconfig/jsconfig" if not config else "TypeScript 未安装")
            results.append(record)
            continue
        # 禁止任何 JS/declaration/build-info 产物。配置引用错误单独报告，不调用构建脚本。
        raw = await execute([tool, "--project", str((path / config).resolve()), "--noEmit", "--pretty", "false",
                             "--incremental", "false", "--composite", "false", "--emitDeclarationOnly", "false",
                             "--listFiles"], cwd)
        record["raw"] = raw
        gaps, covered = [], set()
        for line in (raw["stdout"] + "\n" + raw["stderr"]).splitlines():
            match = pattern.match(line)
            if match:
                filename, row, column, code, message = match.groups()
                file = (cwd / filename).resolve()
                found = diagnostic(path, project["source_files"], str(file), int(row), message, f"TS{code}", "tsc", "error")
                # 依赖/配置错误不能通过改业务代码来掩盖。
                if code in {"2307", "2688", "6053", "7016"} or not found:
                    gaps.append(line)
                else:
                    found["column"] = int(column)
                    record["findings"].append(found)
                    covered.add(found["file"])
            elif re.match(r"^error TS\d+:", line):
                gaps.append(line)
            elif line.strip():
                file = Path(line.strip())
                if file.is_absolute() and file.is_relative_to(path.resolve()):
                    covered.add(file.relative_to(path.resolve()).as_posix())
        missing = set(selected) - covered
        if missing:
            gaps.append(f"tsc 未覆盖这些文件（可能被项目配置排除）：{sorted(missing)}")
        if raw["exit_code"] not in (0, 1, 2) or (raw["exit_code"] and not record["findings"] and not gaps):
            gaps.append("tsc 未完成检查，见原始输出")
        record.update(status="blocked" if gaps else "completed", reason="; ".join(gaps))
        results.append(record)
    return results


# 输入：本轮项目分析；输出：静态发现、工具记录和覆盖缺口；工具先运行，再由调用方启用 LLM。
async def scan(path: Path, project: dict) -> dict:
    tools = []
    tools.extend(await python_checks(path, project))
    tools.extend(await scan_native(path, project))
    tools.extend(await eslint_checks(path, project))
    tools.extend(await typescript_checks(path, project))
    supported = {"python", "c", "cpp", "javascript", "typescript"}
    for language, files in project["languages"].items():
        if language not in supported:
            tools.append({"tool": f"static:{language}", "files": files, "status": "skipped",
                          "reason": "当前仅提供 LLM 审查，未接入该语言静态工具"})
    gaps = [{"tool": item["tool"], "files": item["files"], "reason": item.get("reason", "")}
            for item in tools if item["status"] in {"skipped", "blocked", "error"} and not item.get("blocked_by_source")]
    gaps.extend({"tool": "project", "files": [item["file"]], "reason": item["reason"]}
                for item in project["configuration_errors"])
    result = {"project": project, "tools": tools,
              "findings": [finding for item in tools for finding in item.get("findings", [])], "coverage_gaps": gaps}
    errors = [item.get("reason", item["tool"]) for item in tools if item["status"] == "error"]
    if errors:
        result["error"] = "; ".join(errors)
    return result
