"""单任务的检测、证据保存、一次修复和真实验证流程。"""

import asyncio
from contextlib import aclosing
import difflib
import hashlib
import json
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from app.checks import scan, verify_sql_demo
from app.opencode import PROJECT_ROOT, OpenCode, sse

ARTIFACTS = PROJECT_ROOT / "artifacts"
EXCLUDED = {".git", ".venv", "venv", "__pycache__", "node_modules"}


class Finding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    file: str
    line: int = Field(ge=1)
    title: str = Field(min_length=1)
    type: Literal["sql_injection", "other"]
    explanation: str = Field(min_length=1)
    recommendation: str = Field(min_length=1)


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid")
    findings: list[Finding]


# 输入：实验仓库；输出：Python 文件的字节快照；显式限制范围，拒绝符号链接。
def snapshot(path: Path) -> dict[str, bytes]:
    files = {}
    total = 0
    for file in sorted(path.rglob("*")):
        relative = file.relative_to(path)
        if any(part in EXCLUDED for part in relative.parts):
            continue
        if file.is_symlink():
            raise ValueError(f"实验版不接收符号链接：{relative}")
        if file.is_file() and file.suffix == ".py":
            total += file.stat().st_size
            if len(files) >= 100 or total > 1_000_000:
                raise ValueError("实验版要求 1–100 个 Python 文件，总大小不超过 1 MB")
            files[str(relative)] = file.read_bytes()
    if not files or len(files) > 100 or sum(map(len, files.values())) > 1_000_000:
        raise ValueError("实验版要求 1–100 个 Python 文件，总大小不超过 1 MB")
    return files


# 输入：目标文件与数据；作用：保存可追溯 JSON，不使用模型回复替代工具结果。
def save(path: Path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


# 输入：工具结果；作用：先保存原始证据，再让工具故障中止流程。
def save_checked(path: Path, result: dict):
    save(path, result)
    if result.get("error"):
        raise RuntimeError(result["error"])


class TaskRunner:
    # 输入：OpenCode 适配器；内部状态仅保留当前占用者，不引入后台队列。
    def __init__(self, opencode: OpenCode):
        self.opencode = opencode
        self.active = None

    # 输入：无；输出：任务 ID；在路由返回流之前占位，重复任务明确拒绝。
    def reserve(self) -> str:
        if self.active is not None:
            raise RuntimeError("已有任务运行中，请等待结束后再提交")
        self.active = uuid4().hex
        return self.active

    # 输入：任务 ID；作用：只释放本任务的占位，允许下一次请求。
    async def release(self, task_id: str):
        if self.active == task_id:
            self.active = None

    # 输入：角色、上下文、目录；输出：OpenCode 帧；结果文本保存在传入的字典中。
    async def agent(self, path, role, context, result, edit_files=None):
        texts, roles, part_types = {}, {}, {}
        completed = False
        stream = self.opencode.run(path, json.dumps(context, ensure_ascii=False), role, edit_files)
        try:
            async with asyncio.timeout(180):
                async for frame in stream:
                    kind = frame.splitlines()[0][7:]
                    data = json.loads(frame.split("data: ", 1)[1])
                    props = data.get("properties", {})
                    if kind in ("error", "session.error"):
                        yield frame
                        raise RuntimeError(f"{role} 执行失败")
                    if kind == "message.updated":
                        info = props.get("info", {})
                        roles[info.get("id")] = info.get("role")
                    elif kind == "message.part.updated":
                        part = props.get("part", {})
                        part_types[part.get("id")] = part.get("type")
                        if part.get("type") == "text" and roles.get(part.get("messageID")) == "assistant":
                            texts[part["id"]] = part.get("text", "")
                    elif kind == "message.part.delta" and props.get("field") == "text":
                        if roles.get(props.get("messageID")) == "assistant" and part_types.get(props.get("partID")) == "text":
                            key = props["partID"]
                            texts[key] = texts.get(key, "") + props.get("delta", "")
                    if kind == "done":
                        completed = True
                        break  # 角色结束不代表整个任务结束。
                    yield frame
        finally:
            await stream.aclose()
        if not completed:
            raise RuntimeError(f"{role} 没有结束事件")
        result["text"] = "\n".join(text for text in texts.values() if text)

    # 输入：任务、仓库、需求、模式和固定验收配置；输出：按阶段到达的 SSE 与落盘证据。
    async def run(self, task_id: str, path: Path, requirement: str, mode: str, profile: str | None):
        folder = ARTIFACTS / task_id
        report = {"task_id": task_id, "directory": str(path), "mode": mode,
                  "state": "received", "findings": [], "verification_profile": profile}
        sequence = 0
        baseline = None

        # 每条事件带任务 ID、顺序号和阶段，原始 OpenCode 事件作为其中一类。
        def event(kind, data):
            nonlocal sequence
            from datetime import datetime, timezone
            sequence += 1
            record = {"task_id": task_id, "sequence": sequence,
                      "time": datetime.now(timezone.utc).isoformat(),
                      "phase": report["state"], "data": data}
            with (folder / "events.jsonl").open("a") as output:
                output.write(json.dumps({"type": kind, **record}, ensure_ascii=False) + "\n")
            return sse(kind, record)

        # 角色 SSE 原样返回，另存为统一事件，防止终端 formatter 丢失原始结构。
        def record_agent(frame, hide_text=False):
            kind = frame.splitlines()[0][7:]
            data = json.loads(frame.split("data: ", 1)[1])
            event("opencode.event", {"type": kind, "payload": data})
            props = data.get("properties", {})
            if hide_text and (kind == "message.part.delta" or (
                kind == "message.part.updated" and props.get("part", {}).get("type") == "text"
            )):
                return None  # reviewer 的结构化 JSON 留在证据中，终端显示解析后的问题。
            return frame

        try:
            folder.mkdir(parents=True)
            save(folder / "request.json", {"requirement": requirement, "directory": str(path),
                                          "mode": mode, "verification_profile": profile})
            yield event("task.started", {"message": "开始检测", "report_directory": str(folder)})
            report["state"] = "preparing"
            baseline = snapshot(path)
            for name, content in baseline.items():
                file = folder / "baseline" / name
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_bytes(content)
            save(folder / "manifest.json", {
                "scope": "Python files only", "excluded_directories": sorted(EXCLUDED),
                "files": {name: hashlib.sha256(content).hexdigest() for name, content in baseline.items()},
                "prompts": {name: hashlib.sha256((PROJECT_ROOT / "prompts" / name).read_bytes()).hexdigest()
                            for name in ("detect.md", "repair.md")},
            })

            report["state"] = "detecting"
            yield event("phase.started", {"message": "正在运行 Bandit SQL 注入扫描"})
            before = await scan(path, list(baseline))
            save_checked(folder / "scan-before.json", before)
            findings = report["findings"]
            for item in before["findings"]:
                file = (path / item["filename"]).resolve().relative_to(path)
                findings.append({"file": str(file), "line": item["line_number"],
                                 "title": item["issue_text"], "type": "sql_injection",
                                 "explanation": item["code"], "recommendation": "检查是否需要参数化查询",
                                 "sources": ["bandit:B608"], "status": "candidate",
                                 "severity": item["issue_severity"]})
            yield event("phase.started", {"message": "只读检测 Agent 正在分析代码与用户需求"})
            result = {}
            async with aclosing(self.agent(path, "security-reviewer", {
                "requirement": requirement, "scope": list(baseline), "scan_findings": findings,
            }, result)) as stream:
                async for frame in stream:
                    display = record_agent(frame, hide_text=True)
                    if display:
                        yield display
            save(folder / "reviewer.json", result)
            if snapshot(path) != baseline:
                raise RuntimeError("检测阶段代码发生变化，停止后续流程")
            review = Review.model_validate_json(result["text"])
            for candidate in review.findings:
                item = candidate.model_dump()
                if item["file"] not in baseline or item["line"] > len(baseline[item["file"]].splitlines()):
                    raise ValueError("检测 Agent 返回了不存在的文件或行号")
                same = next((finding for finding in findings if all(
                    finding[key] == item[key] for key in ("file", "line", "type")
                )), None)
                if same:
                    same["sources"].append("security-reviewer")
                    same["model_analysis"] = item
                    same.update({key: item[key] for key in ("title", "explanation", "recommendation")})
                else:
                    findings.append({**item, "sources": ["security-reviewer"], "status": "candidate",
                                     "severity": "unassessed"})

            report["state"] = "verifying"
            for item in findings:
                item["status"] = "unverified"
                item["reason"] = "没有匹配的自动验证证据"
            confirmed = []
            if profile == "sql-demo":
                yield event("phase.started", {"message": "运行固定 SQL 样例验收：正常查询与注入输入"})
                verification = await verify_sql_demo(path)
                save_checked(folder / "verification-before.json", verification)
                yield event("validation.result", {"message": "修复前验收", "result": verification})
                normal_passed = all(case["passed"] for case in verification["cases"] if case["group"] == "normal")
                exploited = any(case["name"].startswith("injection_") and case.get("actual")
                                for case in verification["cases"])
                if normal_passed and exploited:
                    matching = next((item for item in findings if item["file"] == "orders.py"
                                     and item["type"] == "sql_injection"), None)
                    if matching is None:
                        matching = {"file": "orders.py", "line": 1, "title": "SQL 注入可绕过查询条件",
                                    "type": "sql_injection", "sources": ["fixed-verification"],
                                    "severity": "unassessed"}
                        findings.append(matching)
                    matching.update(status="confirmed", reason="固定注入输入返回了不应返回的记录",
                                    evidence="verification-before.json")
                    confirmed.append(matching)
            for index, item in enumerate(findings, 1):
                item["id"] = f"F{index}"
                yield event("finding.created", item)

            if mode == "repair" and confirmed:
                report["state"] = "repairing"
                yield event("phase.started", {"message": "修复 Agent 正在实施一次最小修改"})
                result = {}
                async with aclosing(self.agent(path, "security-fixer", {
                    "requirement": requirement, "confirmed_findings": confirmed,
                    "allowed_files": ["orders.py"], "verification": verification,
                }, result, ["orders.py"])) as stream:
                    async for frame in stream:
                        yield record_agent(frame)
                save(folder / "fixer.json", result)
                current = snapshot(path)
                changed = {name for name in baseline.keys() | current.keys() if baseline.get(name) != current.get(name)}
                if not changed <= {"orders.py"}:
                    raise RuntimeError("修复超出允许的源码范围")
                report["state"] = "validating"
                yield event("phase.started", {"message": "运行相同安全验收与再次扫描"})
                after = await verify_sql_demo(path)
                save_checked(folder / "verification-after.json", after)
                after_scan = await scan(path, list(current))
                save_checked(folder / "scan-after.json", after_scan)
                fixed = after["passed"] and after["exit_code"] == 0 and not after_scan["findings"]
                for item in confirmed:
                    item.update(status="fixed" if fixed else "unresolved", evidence=["verification-before.json",
                                "verification-after.json", "scan-before.json", "scan-after.json"],
                                reason="固定验收通过且 B608 无命中" if fixed else "修复后未满足全部验收条件")
                yield event("validation.result", {"message": "修复后验收", "result": after})
            report["state"] = "completed"
        except asyncio.CancelledError:
            report["state"] = "cancelled"
            raise
        except GeneratorExit:
            report["state"] = "cancelled"
            raise
        except Exception as exc:
            report.update(state="failed", error=f"{type(exc).__name__}: {exc}")
            for item in report["findings"]:
                if item["status"] == "confirmed" and mode == "repair":
                    item["status"] = "unresolved"
        finally:
            if folder.exists():
                if baseline is not None:
                    try:
                        current = snapshot(path)
                        diff = "".join("".join(difflib.unified_diff(
                            baseline.get(name, b"").decode(errors="replace").splitlines(keepends=True),
                            current.get(name, b"").decode(errors="replace").splitlines(keepends=True),
                            fromfile=f"before/{name}", tofile=f"after/{name}",
                        )) for name in sorted(baseline.keys() | current.keys()))
                        (folder / "changes.diff").write_text(diff)
                    except Exception as exc:
                        report["diff_error"] = str(exc)
                save(folder / "report.json", report)
                lines = [f"# CodeGuard 任务 {task_id}", f"状态：{report['state']}",
                         f"用户需求：{requirement}", f"仓库：{path}",
                         "本报告仅覆盖已执行的检查，不代表没有其他漏洞。", report.get("error", ""),
                         "修改见 [changes.diff](changes.diff)，原始事件见 [events.jsonl](events.jsonl)。"]
                for item in report["findings"]:
                    lines.extend([
                        f"## {item.get('id', '?')} {item['title']}",
                        f"位置：{item['file']}:{item['line']}（检测前版本）",
                        f"状态：{item['status']}；严重程度：{item.get('severity', 'unassessed')}",
                        f"来源：{', '.join(item['sources'])}",
                        item.get("explanation", ""), f"判定依据：{item.get('reason', '')}",
                        f"修复建议：{item.get('recommendation', '')}",
                        f"证据：{json.dumps(item.get('evidence', []), ensure_ascii=False)}",
                    ])
                (folder / "report.md").write_text("\n\n".join(lines) + "\n")
            await self.release(task_id)
        kind = "task.completed" if report["state"] == "completed" else "task.failed"
        yield event(kind, {"message": report.get("error", "本轮检测流程结束"),
                           "report": str(folder / "report.md"), "findings": report["findings"]})
