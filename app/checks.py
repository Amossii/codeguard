"""明确参数的扫描与样例验收工具，由 CodeGuard 调用，不开放任意 shell。"""

import asyncio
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


# 输入：Python 仓库和明确文件列表；输出：Bandit B608 原始结果与候选问题。
async def scan(path: Path, files: list[str]) -> dict:
    result = await execute([sys.executable, "-m", "bandit", "-t", "B608", "-f", "json", "--", *files], path)
    result["tool_version"] = version("bandit")
    if result["exit_code"] not in (0, 1):
        return {**result, "error": f"Bandit 执行失败：{result['stderr']}"}
    try:
        data = json.loads(result["stdout"])
    except ValueError:
        return {**result, "error": "Bandit 没有返回有效 JSON"}
    if data.get("errors"):
        return {**result, "error": f"Bandit 无法分析部分文件：{data['errors']}"}
    result["findings"] = data["results"]
    return result


# 输入：满足 sql-demo API 契约的可信实验仓库；输出：固定测试的真实结果，不执行仓库测试脚本。
async def verify_sql_demo(path: Path) -> dict:
    result = await execute([sys.executable, "-I", str(ROOT / "verification/sql_demo.py"), str(path)], path)
    if result["exit_code"] not in (0, 1):
        return {**result, "error": f"验收程序异常：{result['stderr']}"}
    try:
        data = json.loads(result["stdout"])
    except ValueError:
        return {**result, "error": f"验收程序没有有效结果：{result['stderr']}"}
    if len(data.get("cases", [])) != 6:
        return {**result, "error": "验收结果不完整"}
    result.update(data)
    return result
