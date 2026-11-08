"""明确参数的通用 Python 静态扫描工具，由 CodeGuard 调用，不开放任意 shell。"""

import asyncio
import ast
import errno
from contextlib import suppress
from importlib.metadata import version
import json
from pathlib import Path
import sys
from time import monotonic

ROOT = Path(__file__).resolve().parents[1]


# 输入：固定命令数组、工作目录、超时；输出：真实进程结果；超时或取消时清理进程。
async def execute(command: list[str], cwd: Path, timeout: int = 30) -> dict:
    started = monotonic()
    process = await asyncio.create_subprocess_exec(
        *command, cwd=cwd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout)
    except BaseException:
        if process.returncode is None:
            with suppress(ProcessLookupError):
                process.kill()
            await process.wait()
        raise
    return {"command": command, "cwd": str(cwd), "exit_code": process.returncode,
            "duration_seconds": round(monotonic() - started, 6),
            "stdout": stdout.decode(errors="replace"), "stderr": stderr.decode(errors="replace")}


# 输入：固定命令前缀、完整文件列表、工作目录；输出：逐批文件与原始进程结果，不丢文件。
async def execute_file_batches(command: list[str], files: list[str], cwd: Path) -> list[tuple[list[str], dict]]:
    try:
        return [(files, await execute([*command, *files], cwd))]
    except OSError as exc:
        # 只处理操作系统参数长度限制；权限、文件不存在等故障保留原始异常。
        if exc.errno != errno.E2BIG or len(files) <= 1:
            raise
        middle = len(files) // 2
        left = await execute_file_batches(command, files[:middle], cwd)
        right = await execute_file_batches(command, files[middle:], cwd)
        return left + right


# 输入：Python 仓库和明确文件列表；输出：语法发现与有效文件的 Bandit 原始结果。
async def scan(path: Path, files: list[str]) -> dict:
    valid_files, syntax_findings = [], []
    for name in files:
        source = (path / name).read_bytes()
        try:
            # 只编译不执行，不导入项目，不生成 __pycache__；保留源文件编码声明。
            tree = ast.parse(source, filename=str(path / name))
            compile(tree, str(path / name), "exec", dont_inherit=True)
        except SyntaxError as exc:
            # EOF 的报错行可能位于文件之外；展示位置限定在真实行内，原始位置另存。
            line = min(max(exc.lineno or 1, 1), max(len(source.splitlines()), 1))
            syntax_findings.append({
                "file": name, "line": line, "title": f"Python 语法错误：{exc.msg}",
                "type": "syntax_error", "explanation": f"{type(exc).__name__}: {exc}",
                "recommendation": "修复语法并保留原有业务意图，随后重新进行完整检测",
                "sources": ["python:compile"], "severity": "unassessed", "status": "unresolved",
                "syntax_error": {"exception": type(exc).__name__, "message": exc.msg,
                                 "line": exc.lineno, "offset": exc.offset, "text": exc.text},
            })
        else:
            valid_files.append(name)
    metadata = {"tool_version": version("bandit"), "python_version": sys.version,
                "syntax_checked_files": files, "syntax_findings": syntax_findings,
                "bandit_files": valid_files, "bandit_skipped": not valid_files}
    if not valid_files:
        # 没有可解析文件时不启动 Bandit；语法发现仍进入修复，不能当作全仓库无问题。
        return {**metadata, "findings": [], "skip_reason": "no_parseable_files"}
    batches = await execute_file_batches(
        [sys.executable, "-I", "-m", "bandit", "--ignore-nosec", "-f", "json", "--"], valid_files, path)
    # 单批保留原有证据结构，多批逐一保存真实进程结果，不伪造一次总命令或退出码。
    result = batches[0][1] if len(batches) == 1 else {"runs": [raw for _, raw in batches]}
    result.update(metadata)
    findings = []
    for _, raw in batches:
        if raw["exit_code"] not in (0, 1):
            return {**result, "error": f"Bandit 执行失败：{raw['stderr']}"}
        try:
            data = json.loads(raw["stdout"])
        except ValueError:
            return {**result, "error": "Bandit 没有返回有效 JSON"}
        if data.get("errors"):
            return {**result, "error": f"Bandit 无法分析部分文件：{data['errors']}"}
        findings.extend(data["results"])
    result["findings"] = findings
    return result


# 输入：工具诊断位置与项目源码范围；输出：统一发现；范围外诊断返回 None，不能授权修复。
def diagnostic(path: Path, files: list[str], filename: str, line: int, message: str,
               rule: str, tool: str, severity: str = "unassessed") -> dict | None:
    file = Path(filename)
    file = (file if file.is_absolute() else path / file).resolve()
    try:
        name = file.relative_to(path.resolve()).as_posix()
    except ValueError:
        return None
    if name not in files:
        return None
    line = min(max(line, 1), max(len(file.read_bytes().splitlines()), 1))
    return {"file": name, "line": line, "title": message, "type": rule,
            "explanation": message, "recommendation": "结合项目上下文实施最小修改，并重新检查",
            "sources": [tool], "severity": severity, "status": "unresolved"}
