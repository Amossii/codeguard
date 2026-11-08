"""Python 容器闭环：先生成/冻结测试，再修改源码，真实复测与静态复检通过后回写。"""

import asyncio
from contextlib import aclosing
import difflib
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
from time import monotonic

import anyio

from app.opencode import sse, structured_result
from app.project import analyze, snapshot
from app.sandbox import is_test, test_snapshot


class PythonWorkflow:
    # 输入：任务控制器与沙箱工厂；内部状态完全属于本次调用，不共用容器或测试基准。
    def __init__(self, runner, factory):
        self.runner, self.factory = runner, factory

    # 输入：项目与预算；输出：实时事件、候选 diff、固定测试和真实执行证据。
    async def run(self, task_id, path, requirement, max_rounds, timeout_seconds, artifacts):
        from app.tasks import MAX_TIMEOUT_SECONDS, Review, TaskRunner, save
        folder = artifacts / task_id
        folder.mkdir(parents=True)
        baseline = snapshot(path)
        project = analyze(path, baseline)
        business = [name for name in project["source_files"] if not is_test(name)]
        report = {"task_id": task_id, "directory": str(path), "execution": "python-docker", "state": "preparing",
                  "requirement_provided": bool(requirement),
                  "review_basis": "user_requirement" if requirement else "repository_evidence",
                  "stop_reason": None, "findings": [], "rounds": [], "repairs": 0, "project": project,
                  "coverage_gaps": [], "tests": None, "published": False, "detection_current": False,
                  "max_rounds": max_rounds, "timeout_seconds": timeout_seconds}
        sequence = 0
        sandbox = None
        budget = asyncio.timeout(timeout_seconds)
        started = monotonic()

        # 输入：类型和数据；输出：按顺序保存并发送的任务事件，角色结束不会结束整个任务。
        def event(kind, data):
            nonlocal sequence
            sequence += 1
            record = {"task_id": task_id, "sequence": sequence, "time": datetime.now(timezone.utc).isoformat(), "phase": report["state"],
                      "round": len(report["rounds"]), "data": data}
            with (folder / "events.jsonl").open("a") as output:
                output.write(json.dumps({"type": kind, **record}, ensure_ascii=False) + "\n")
            return sse(kind, record)

        # 输入：角色、业务上下文、编辑范围和结果容器；输出：真实容器 OpenCode 事件。
        async def agent(role, context, allowed, result):
            name, backend = await sandbox.start_agent(role, allowed)
            try:
                adapter = TaskRunner(backend, sandbox_factory=None)
                read_files = ["project/" + name for name in snapshot(sandbox.project)]
                read_files += ["tests/" + name for name in test_snapshot(sandbox.frozen)]
                if role == "test-writer":
                    read_files.append("tests/*")
                ctx = {"requirement": requirement, "requirement_provided": bool(requirement), "scope": read_files, "business_files": business,
                       "project": {**project, "directory": "/workspace/project"}, **context}
                edits = ["tests/*"] if role == "test-writer" else ["project/" + name for name in allowed]
                async with aclosing(adapter.agent(Path("/workspace"), role, ctx, result, edits)) as frames:
                    async for frame in frames:
                        kind = frame.splitlines()[0][7:]
                        event("opencode.event", {"role": role, "frame": frame})
                        if role != "security-reviewer" or kind not in {"message.part.updated", "message.part.delta"}:
                            yield frame
            finally:
                with anyio.CancelScope(shield=True):
                    await backend.stop()
                    await sandbox.remove(name)

        try:
            save(folder / "request.json", {"requirement": requirement, "requirement_provided": bool(requirement), "directory": str(path),
                                          "max_rounds": max_rounds, "timeout_seconds": timeout_seconds})
            from app.sandbox import write_snapshot
            write_snapshot(baseline, folder / "baseline")
            save(folder / "project.json", project)
            save(folder / "manifest.json", {"execution": "python-docker",
                "files": {name: hashlib.sha256(content).hexdigest() for name, content in baseline.items()},
                "prompts": {name: hashlib.sha256((Path(__file__).resolve().parents[1] / "prompts" / name).read_bytes()).hexdigest()
                            for name in ("docker-review.md", "docker-test.md", "docker-fix.md")}})
            if not business:
                raise ValueError("没有可修复的 Python 业务源码")
            if not 1 <= max_rounds <= 10 or not 0 < timeout_seconds <= MAX_TIMEOUT_SECONDS:
                raise ValueError("修复次数/时间预算超出允许范围")
            async with budget:
                yield event("task.started", {"message": "开始 Python 容器测试与修复", "report_directory": str(folder)})
                sandbox = self.factory(task_id, folder, baseline, self.runner.opencode)
                await sandbox.prepare()
                for number in range(1, max_rounds + 2):
                    report["state"] = "detecting"
                    report["detection_current"] = False
                    round_folder = folder / "rounds" / str(number)
                    round_folder.mkdir(parents=True)
                    current = snapshot(sandbox.project)
                    write_snapshot(current, round_folder / "input")
                    entry = {"round": number, "findings": []}
                    report["rounds"].append(entry)
                    yield event("phase.started", {"message": f"第 {number} 轮：断网容器静态检查"})
                    scanned = await sandbox.scan()
                    save(round_folder / "scan.json", scanned)
                    if scanned.get("error"):
                        raise RuntimeError(scanned["error"])
                    report["coverage_gaps"] = scanned.get("coverage_gaps", [])
                    entry["tools"] = scanned.get("tools", [])
                    yield event("checks.completed", {"message": "容器静态检查完成", "checks": [
                        {key: value for key, value in tool.items() if key in {"tool", "files", "status", "reason"}}
                        for tool in entry["tools"]]})
                    findings = scanned["findings"]
                    result = {}
                    yield event("phase.started", {"message": "容器审查 Agent 正在分析需求和源码"})
                    async for frame in agent("security-reviewer", {"scan_findings": findings,
                                            "previous_tests": report["tests"]}, [], result):
                        yield frame
                    save(round_folder / "reviewer.json", result)
                    for candidate in Review.model_validate(structured_result(result)).findings:
                        item = candidate.model_dump()
                        if item["file"] not in business:
                            item["file"] = item["file"].removeprefix("project/")
                        if item["file"] not in business or item["line"] > max(len(current[item["file"]].splitlines()), 1):
                            raise ValueError("审查 Agent 返回范围外源码位置")
                        if not any(all(old[key] == item[key] for key in ("file", "line", "type")) for old in findings):
                            findings.append({**item, "sources": ["security-reviewer"], "severity": "unassessed"})
                    if snapshot(sandbox.project) != current:
                        raise RuntimeError("只读检测阶段源码发生变化")
                    for index, item in enumerate(findings, 1):
                        if item["file"] not in business:
                            raise ValueError("静态工具发现位于不可修改的测试或配置中")
                        item.update(id=f"R{number}-F{index}", status="unresolved")
                        yield event("finding.created", item)
                    report["findings"] = entry["findings"] = findings
                    save(round_folder / "findings.json", findings)
                    if number == 1:
                        report["state"] = "writing_tests"
                        yield event("phase.started", {"message": "测试 Agent 编写用例并运行 codeguard-test"})
                        result = {}
                        async for frame in agent("test-writer", {"findings": findings}, [], result):
                            yield frame
                        save(folder / "test-plan.json", result)
                        plan = structured_result(result)
                        if not isinstance(plan.get("cases"), list) or not plan["cases"]:
                            raise ValueError("测试 Agent 未提供测试设计")
                        if sandbox.tool_calls == 0:
                            raise ValueError("测试 Agent 未调用真实 codeguard-test")
                        sandbox.freeze()
                        save(folder / "test-manifest.json", {name: hashlib.sha256(content).hexdigest()
                                                             for name, content in sandbox.test_files.items()})
                    report["state"] = "validating"
                    yield event("phase.started", {"message": "在独立断网容器运行冻结测试与原有测试"})
                    tests = await sandbox.run_tests(sandbox.frozen, round_folder / "tests")
                    report["tests"] = entry["tests"] = tests
                    if number == 1:
                        report["baseline_tests"] = tests
                    report["detection_current"] = True
                    yield event("tests.result", {"message": "修复前测试基线" if number == 1 else "修复后真实复测", "result": tests})
                    generated = tests["suites"]["generated"]
                    if generated.get("tests", 0) == 0 or generated.get("counts", {}).get("skipped", 0):
                        report.update(state="stopped", stop_reason="invalid_generated_tests")
                        break
                    errors = any(suite.get("counts", {}).get("error", 0) for suite in tests["suites"].values())
                    if errors and not any(item["type"] == "syntax_error" for item in findings):
                        report.update(state="stopped", stop_reason="test_environment_incomplete")
                        break
                    if not findings and tests["passed"]:
                        if report["coverage_gaps"]:
                            report.update(state="stopped", stop_reason="coverage_incomplete")
                        else:
                            self.publish(path, baseline, sandbox, task_id)
                            report.update(state="completed", stop_reason="checks_and_tests_passed", published=True)
                        break
                    if report["repairs"] >= max_rounds:
                        report.update(state="stopped", stop_reason="max_rounds")
                        break
                    report["state"] = "repairing"
                    report["detection_current"] = False
                    report["repairs"] += 1
                    # 测试失败可能尚未定位到某行；给出真实失败轨迹，不伪造“已定位”的源码发现。
                    allowed = business if not tests["passed"] else sorted({item["file"] for item in findings})
                    result = {}
                    yield event("phase.started", {"message": "修复 Agent 修改业务源码，冻结测试保持只读"})
                    async for frame in agent("security-fixer", {"findings": findings, "tests": tests,
                                            "allowed_files": allowed}, allowed, result):
                        yield frame
                    save(round_folder / "fixer.json", result)
                    after = snapshot(sandbox.project)
                    changed = {name for name in current.keys() | after.keys() if current.get(name) != after.get(name)}
                    if current.keys() - after.keys() or not changed <= set(allowed):
                        raise RuntimeError("容器修复超出业务源码范围")
                    if test_snapshot(sandbox.frozen) != sandbox.test_files:
                        raise RuntimeError("冻结测试发生变化")
                    if not changed:
                        report.update(state="stopped", stop_reason="no_changes", detection_current=True)
                        break
        except (asyncio.CancelledError, GeneratorExit):
            report.update(state="cancelled", stop_reason="cancelled")
            raise
        except TimeoutError as exc:
            report.update(state="stopped" if budget.expired() else "failed",
                          stop_reason="timeout" if budget.expired() else "tool_timeout", error=str(exc))
        except Exception as exc:
            report.update(state="failed", stop_reason="error", error=f"{type(exc).__name__}: {exc}")
        finally:
            try:
                if sandbox:
                    try:
                        await sandbox.close()
                    except Exception as exc:
                        report.update(state="failed", stop_reason="cleanup_failed", error=str(exc))
                    try:
                        candidate = snapshot(sandbox.project)
                        diff = "".join("".join(difflib.unified_diff(
                            baseline.get(name, b"").decode(errors="replace").splitlines(keepends=True),
                            candidate.get(name, b"").decode(errors="replace").splitlines(keepends=True),
                            fromfile=f"before/{name}", tofile=f"after/{name}")) for name in sorted(baseline.keys() | candidate.keys()))
                        (folder / "changes.diff").write_text(diff)
                    except Exception as exc:
                        report["diff_error"] = str(exc)
                report["duration_seconds"] = monotonic() - started
                save(folder / "report.json", report)
                lines = [f"# CodeGuard Python Docker 任务 {task_id}",
                         f"状态：{report['state']}；停止原因：{report['stop_reason']}",
                         f"修复尝试：{report['repairs']}；是否回写原项目：{report['published']}",
                         "审查依据：" + ("用户需求与仓库证据" if requirement else "未提供需求，仅依据仓库证据"),
                         "[候选修改](changes.diff)、[结构化报告与测试证据](report.json)、[测试设计](test-plan.json)。"]
                for label, result in (("修复前", report.get("baseline_tests")), ("最终复测", report.get("tests"))):
                    if result:
                        for suite_name, suite in result["suites"].items():
                            lines.append(f"{label} {suite_name}：{suite['status']}；用例 {suite['tests']}；"
                                         f"退出码 {suite['exit_code']}；计数 {suite.get('counts', {})}")
                if report.get("error"):
                    lines.append(report["error"])
                lines.append("测试通过只覆盖实际运行用例，不证明没有其他问题；原有测试缺失会明确记录。")
                (folder / "report.md").write_text("\n\n".join(lines) + "\n")
            finally:
                await self.runner.release(task_id)
        kind = "task.completed" if report["state"] == "completed" else "task.stopped" if report["state"] == "stopped" else "task.failed"
        messages = {"checks_and_tests_passed": "静态复检与测试通过，已回写源码和回归测试", "max_rounds": "达到修复上限，候选修改未回写",
                    "no_changes": "修复未产生变化，原项目未改动", "timeout": "达到总预算，候选修改未回写"}
        yield event(kind, {"message": report.get("error") or messages.get(report["stop_reason"], report["stop_reason"]), "report": str(folder / "report.md"),
                           "findings": report["findings"], "published": report["published"], "tests": report["tests"],
                           "detection_current": report["detection_current"], "coverage_gaps": report["coverage_gaps"]})

    # 输入：原项目、原始快照与已验证候选；作用：仅在未被外部修改时回写，并保存新增回归测试。
    @staticmethod
    def publish(path, baseline, sandbox, task_id):
        if snapshot(path) != baseline:
            raise RuntimeError("原项目在执行期间被外部修改，拒绝覆盖")
        candidate = snapshot(sandbox.project)
        changed = [name for name in baseline if baseline[name] != candidate[name]]
        destination = path / "tests" / "codeguard_generated" / ("task_" + task_id)
        if not destination.resolve().is_relative_to(path.resolve()):
            raise ValueError("测试导出路径越界")
        written = []
        try:
            for name in changed:
                file = path / name
                mode = file.stat().st_mode
                with tempfile.NamedTemporaryFile(dir=file.parent, prefix=".codeguard-", delete=False) as temp:
                    temp.write(candidate[name])
                    temporary = Path(temp.name)
                temporary.chmod(mode & 0o777)
                os.replace(temporary, file)
                written.append(name)
            from app.sandbox import write_snapshot
            destination.mkdir(parents=True, exist_ok=False)
            write_snapshot(sandbox.test_files, destination)
        except BaseException:
            for name in written:
                (path / name).write_bytes(baseline[name])
            if destination.exists():
                shutil.rmtree(destination)
            raise
