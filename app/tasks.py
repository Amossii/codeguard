"""有界的自动检测、修复、复检流程与逐轮证据保存。"""

import asyncio
from contextlib import aclosing
import difflib
import hashlib
import json
from pathlib import Path
from time import monotonic

from pydantic import BaseModel, ConfigDict, Field

from app.detection import scan
from app.project import EXCLUDED, analyze, snapshot
from app.opencode import PROJECT_ROOT, OpenCode, sse, structured_result
from app.sandbox import PythonSandbox
from app.scheduling import TaskRegistry

ARTIFACTS = PROJECT_ROOT / "artifacts"
# 测试阶段给模型更长的总预算；仍保留任务级截止时间。
DEFAULT_TIMEOUT_SECONDS = 7200
MAX_TIMEOUT_SECONDS = 86400


class Finding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    file: str
    line: int = Field(ge=1)
    title: str = Field(min_length=1)
    type: str = Field(min_length=1)
    explanation: str = Field(min_length=1)
    recommendation: str = Field(min_length=1)


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid")
    findings: list[Finding]


# 输入：目标文件与数据；作用：保存可追溯 JSON，不使用模型回复替代工具结果。
def save(path: Path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


# 输入：工具结果；作用：先保存原始证据，再让工具故障中止流程。
def save_checked(path: Path, result: dict):
    save(path, result)
    if result.get("error"):
        raise RuntimeError(result["error"])


class TaskRunner:
    # 输入：OpenCode、沙箱工厂和可选并发上限；状态由项目级任务登记表管理。
    def __init__(self, opencode: OpenCode, sandbox_factory=PythonSandbox, max_concurrent: int | None = None):
        self.opencode = opencode
        self.registry = TaskRegistry(max_concurrent)
        self.sandbox_factory = sandbox_factory

    # 输入：项目路径和任务类型；输出：任务 ID；流建立前完成容量和目录互斥检查。
    def reserve(self, path: Path, kind: str = "repair") -> str:
        return self.registry.reserve(path, kind)

    # 输入：任务 ID；作用：幂等释放该任务，供正常结束、断流和异常清理共用。
    async def release(self, task_id: str):
        self.registry.release(task_id)

    # 输入：角色、上下文、目录；输出：OpenCode 帧；结果文本保存在传入的字典中。
    async def agent(self, path, role, context, result, edit_files=None):
        texts, roles, part_types, part_messages = {}, {}, {}, {}
        final_message = None
        completed = False
        last_assistant = {}
        stream = self.opencode.run(path, json.dumps(context, ensure_ascii=False), role, edit_files, context["scope"])
        try:
            # 角色调用共用外层任务总预算，避免大仓库审查被固定单次时限截断。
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
                    if info.get("role") == "assistant":
                        last_assistant = info
                        if info.get("finish") == "stop":
                            final_message = info.get("id")
                elif kind == "message.part.updated":
                    part = props.get("part", {})
                    part_types[part.get("id")] = part.get("type")
                    part_messages[part.get("id")] = part.get("messageID")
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
        # 会话空闲不保证模型正常完成；保留结束原因供结构化结果校验和故障诊断。
        result["finish_reason"] = last_assistant.get("finish")
        result["tokens"] = last_assistant.get("tokens", {})
        result["model_error"] = last_assistant.get("error")
        result["text"] = "\n".join(text for text in texts.values() if text)
        result["final_text"] = "\n".join(text for key, text in texts.items() if part_messages.get(key) == final_message) if final_message else result["text"]

    # 输入：任务、多语言仓库、需求和预算；输出：实时 SSE、逐轮证据和最终报告。
    async def run(self, task_id: str, path: Path, requirement: str | None = None,
                  max_rounds: int = 3, timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS):
        requirement = (requirement or "").strip()
        if self.sandbox_factory is not None:
            try:
                python_only = set(analyze(path, snapshot(path))["languages"]) == {"python"}
            except BaseException:
                await self.release(task_id)
                raise
            if python_only:
                from app.python_workflow import PythonWorkflow
                workflow = PythonWorkflow(self, self.sandbox_factory)
                try:
                    async with aclosing(workflow.run(task_id, path, requirement, max_rounds, timeout_seconds, ARTIFACTS)) as frames:
                        async for frame in frames:
                            yield frame
                finally:
                    await self.release(task_id)
                return
        folder = ARTIFACTS / task_id
        report = {"task_id": task_id, "directory": str(path), "state": "received", "requirement_provided": bool(requirement),
                  "review_basis": "user_requirement" if requirement else "repository_evidence",
                  "findings": [], "rounds": [], "repairs": 0, "stop_reason": None,
                  "max_rounds": max_rounds, "timeout_seconds": timeout_seconds,
                  "detection_current": False, "coverage_gaps": [], "tools": [], "execution": "host-static",
                  "runtime_tests": {"status": "not_run", "reason": "当前任务使用静态流程"}}
        sequence = 0
        baseline = None
        budget = None
        started = monotonic()

        # 输入：事件类型和数据；输出：带阶段、轮次、时间的 SSE，同时追加原始日志。
        def event(kind, data):
            nonlocal sequence
            from datetime import datetime, timezone
            sequence += 1
            record = {"task_id": task_id, "sequence": sequence,
                      "time": datetime.now(timezone.utc).isoformat(),
                      "phase": report["state"], "round": len(report["rounds"]), "data": data}
            with (folder / "events.jsonl").open("a") as output:
                output.write(json.dumps({"type": kind, **record}, ensure_ascii=False) + "\n")
            return sse(kind, record)

        # 输入：Agent SSE；作用：保存原始事件，可隐藏 reviewer 的 JSON 文本。
        def record_agent(frame, hide_text=False):
            kind = frame.splitlines()[0][7:]
            data = json.loads(frame.split("data: ", 1)[1])
            event("opencode.event", {"type": kind, "payload": data})
            if hide_text and (kind == "message.part.delta" or (
                kind == "message.part.updated" and data.get("properties", {}).get("part", {}).get("type") == "text"
            )):
                return None
            return frame

        try:
            folder.mkdir(parents=True)
            if not 1 <= max_rounds <= 10 or not 0 < timeout_seconds <= MAX_TIMEOUT_SECONDS:
                raise ValueError(f"max_rounds 必须为 1–10，timeout_seconds 必须大于 0 且不超过 {MAX_TIMEOUT_SECONDS}")
            save(folder / "request.json", {"requirement": requirement, "requirement_provided": bool(requirement), "directory": str(path),
                                          "max_rounds": max_rounds, "timeout_seconds": timeout_seconds})
            budget = asyncio.timeout(timeout_seconds)
            async with budget:
                yield event("task.started", {"message": "开始自动检测与修复", "report_directory": str(folder)})
                report["state"] = "preparing"
                baseline = snapshot(path)
                for name, content in baseline.items():
                    file = folder / "baseline" / name
                    file.parent.mkdir(parents=True, exist_ok=True)
                    file.write_bytes(content)
                initial_project = analyze(path, baseline)
                report["project"] = initial_project
                save(folder / "project.json", initial_project)
                save(folder / "manifest.json", {
                    "scope": "Recognized source files and read-only project configurations", "excluded_directories": sorted(EXCLUDED),
                    "files": {name: hashlib.sha256(content).hexdigest() for name, content in baseline.items()},
                    "prompts": {name: hashlib.sha256((PROJECT_ROOT / "prompts" / name).read_bytes()).hexdigest()
                                for name in ("detect.md", "repair.md")},
                })
                # N 次修复最多执行 N+1 次检测，最后一次检测判定末次修复结果。
                for number in range(1, max_rounds + 2):
                    report["state"] = "detecting"
                    report["detection_current"] = False
                    current = snapshot(path)
                    round_folder = folder / "rounds" / str(number)
                    round_folder.mkdir(parents=True)
                    for name, content in current.items():
                        file = round_folder / "input" / name
                        file.parent.mkdir(parents=True, exist_ok=True)
                        file.write_bytes(content)
                    entry = {"round": number, "findings": [], "evidence": f"rounds/{number}",
                             "files": {name: hashlib.sha256(content).hexdigest() for name, content in current.items()}}
                    report["rounds"].append(entry)
                    project = analyze(path, current)
                    report["project"] = project
                    save(round_folder / "project.json", project)
                    yield event("phase.started", {"message": f"第 {number} 轮：项目分析与静态工具检查",
                                                  "languages": list(project["languages"])})
                    scanned = await scan(path, project)
                    entry["tools"] = scanned.get("tools", [])
                    entry["coverage_gaps"] = scanned.get("coverage_gaps", [])
                    report["tools"] = entry["tools"]
                    report["coverage_gaps"] = entry["coverage_gaps"]
                    save_checked(round_folder / "scan.json", scanned)
                    yield event("checks.completed", {
                        "message": f"静态检查结束，覆盖缺口 {len(report['coverage_gaps'])} 项",
                        "checks": [{key: value for key, value in item.items() if key in {"tool", "status", "reason", "files"}}
                                   for item in report["tools"]]})
                    findings = scanned["findings"]
                    for item in findings:
                        if item["file"] not in project["source_files"] or not 1 <= item["line"] <= max(len(current[item["file"]].splitlines()), 1):
                            raise ValueError("静态工具返回了范围外的源码文件或行号")
                    result = {}
                    yield event("phase.started", {"message": f"第 {number} 轮：只读 Agent 分析"})
                    async with aclosing(self.agent(path, "security-reviewer", {
                        "requirement": requirement, "requirement_provided": bool(requirement), "scope": list(current), "scan_findings": findings,
                        "project": project, "coverage_gaps": report["coverage_gaps"],
                        "static_checks": [{key: value for key, value in item.items() if key not in {"raw", "findings"}}
                                          for item in report["tools"]],
                        "round": number,
                    }, result)) as stream:
                        async for frame in stream:
                            display = record_agent(frame, hide_text=True)
                            if display:
                                yield display
                    save(round_folder / "reviewer.json", result)
                    if snapshot(path) != current:
                        raise RuntimeError("检测阶段代码发生变化，停止后续流程")
                    review = Review.model_validate(structured_result(result))
                    for candidate in review.findings:
                        item = candidate.model_dump()
                        if item["file"] not in project["source_files"] or item["line"] > max(len(current[item["file"]].splitlines()), 1):
                            raise ValueError("检测 Agent 返回了不存在的文件或行号")
                        same = next((finding for finding in findings
                                     if all(finding[key] == item[key] for key in ("file", "line", "type"))), None)
                        if same:
                            same["sources"].append("security-reviewer")
                            same["model_analysis"] = item
                        else:
                            findings.append({**item, "sources": ["security-reviewer"],
                                             "status": "unresolved", "severity": "unassessed"})
                    for index, item in enumerate(findings, 1):
                        item.update(id=f"R{number}-F{index}", round=number,
                                    reason=("Python 编译器确认语法错误，等待修复与复检" if "python:compile" in item["sources"]
                                            else "检测发现，尚无通用运行时漏洞复现证据"))
                    entry["findings"] = findings
                    report["findings"] = findings
                    report["detection_current"] = True
                    save(round_folder / "findings.json", findings)
                    for item in findings:
                        yield event("finding.created", item)
                    if not findings:
                        report.update(state="stopped" if report["coverage_gaps"] else "completed",
                                      stop_reason="coverage_incomplete" if report["coverage_gaps"] else "no_findings")
                        break
                    if report["repairs"] >= max_rounds:
                        report.update(state="stopped", stop_reason="max_rounds")
                        break

                    report["state"] = "repairing"
                    report["detection_current"] = False
                    report["repairs"] += 1
                    allowed = sorted({item["file"] for item in findings})
                    result = {}
                    yield event("phase.started", {"message": f"第 {number} 轮：修复本轮发现"})
                    async with aclosing(self.agent(path, "security-fixer", {
                        "requirement": requirement, "requirement_provided": bool(requirement), "findings": findings, "scope": list(current),
                        "allowed_files": allowed, "round": number, "project": project,
                        "coverage_gaps": report["coverage_gaps"],
                    }, result, allowed)) as stream:
                        async for frame in stream:
                            yield record_agent(frame)
                    save(round_folder / "fixer.json", result)
                    after = snapshot(path)
                    changed = sorted(name for name in current.keys() | after.keys()
                                     if current.get(name) != after.get(name))
                    entry["changed_files"] = changed
                    if current.keys() - after.keys():
                        raise RuntimeError("修复删除了源码或配置文件，停止后续流程")
                    if not set(changed) <= set(allowed):
                        raise RuntimeError("修复超出本轮允许的源码范围")
                    if not changed:
                        report.update(state="stopped", stop_reason="no_changes", detection_current=True)
                        break
        except (asyncio.CancelledError, GeneratorExit):
            report.update(state="cancelled", stop_reason="cancelled")
            raise
        except TimeoutError as exc:
            if budget is not None and budget.expired():
                report.update(state="stopped", stop_reason="timeout")
            else:
                report.update(state="failed", stop_reason="tool_error", error=f"TimeoutError: {exc}")
        except Exception as exc:
            report.update(state="failed", stop_reason="error", error=f"{type(exc).__name__}: {exc}")
        finally:
            # 即使证据落盘失败也释放占位，避免后续任务永远返回 busy。
            try:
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
                    report["duration_seconds"] = round(monotonic() - started, 6)
                    save(folder / "report.json", report)
                    lines = [f"# CodeGuard 任务 {task_id}", f"状态：{report['state']}",
                             f"停止原因：{report['stop_reason']}", f"用户需求：{requirement or '未提供，依据仓库证据审查'}", f"仓库：{path}",
                             f"修复次数：{report['repairs']}；检测轮数：{len(report['rounds'])}",
                             f"最近完整检测是否对应当前代码：{report['detection_current']}",
                             "本报告仅覆盖项目分析所列源码、已执行静态工具与模型审查；未发现不等于没有漏洞。",
                             "未执行用户项目功能测试或通用漏洞复现，不声称业务回归验证通过。",
                             "修改见 [changes.diff](changes.diff)，原始事件见 [events.jsonl](events.jsonl)。",
                             report.get("error", "")]
                    lines.append(f"项目语言：{', '.join(report.get('project', {}).get('languages', {}))}")
                    for gap in report["coverage_gaps"]:
                        lines.append(f"未覆盖：{gap['tool']} — {gap['reason']}；文件：{', '.join(gap['files'])}")
                    for entry in report["rounds"]:
                        lines.append(f"## 第 {entry['round']} 轮（行号对应本轮检测时版本）")
                        lines.append(f"证据：[{entry['evidence']}]({entry['evidence']}/)")
                        for item in entry["findings"]:
                            lines.append(f"- {item['id']} {item['file']}:{item['line']} {item['title']}；"
                                         f"来源：{', '.join(item['sources'])}；{item['reason']}")
                        lines.append(f"修改文件：{', '.join(entry.get('changed_files', [])) or '无记录'}")
                    (folder / "report.md").write_text("\n\n".join(lines) + "\n")
            finally:
                await self.release(task_id)
        messages = {"no_findings": "复检未发现问题（限本次检测范围）", "max_rounds": "达到修复轮数上限，仍有发现",
                    "coverage_incomplete": "当前未报告问题，但静态检查存在覆盖缺口，请查看报告",
                    "timeout": "达到任务总时间上限，当前修改可能尚未复检", "no_changes": "修复未产生代码变化，停止重试"}
        yield event(f"task.{report['state']}", {
            "message": report.get("error") or messages.get(report["stop_reason"], "任务结束"),
            "stop_reason": report["stop_reason"], "detection_current": report["detection_current"],
            "coverage_gaps": report["coverage_gaps"],
            "report": str(folder / "report.md"), "findings": report["findings"]})
