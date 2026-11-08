"""自动循环的状态/边界测试，以及真实 Bandit 集成测试；模型使用可控替身。"""

import asyncio
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from app.checks import ROOT, execute
from app.detection import scan as scan_project
from app.opencode import sse
from app.tasks import TaskRunner, snapshot


class FakeOpenCode:
    # 输入：每轮审查文本与修复回调；状态记录角色、上下文和流是否关闭。
    def __init__(self, reviews=None, repair=None, delay=0):
        self.reviews = reviews or ['{"findings": []}']
        self.repair = repair
        self.delay = delay
        self.calls = []
        self.closed = []
        self.reviews_used = 0

    # 输入：与真实适配器相同；输出：带 reasoning 干扰的文本事件和结束事件。
    async def run(self, path, prompt, agent=None, edit_files=None, read_files=None):
        context = json.loads(prompt)
        self.calls.append((agent, context, edit_files))
        try:
            if self.delay:
                await asyncio.sleep(self.delay)
            if agent == "security-fixer" and self.repair:
                self.repair(path, context, edit_files)
            if agent == "security-reviewer":
                text = self.reviews[min(self.reviews_used, len(self.reviews) - 1)]
                self.reviews_used += 1
            else:
                text = "本轮修改完成，等待复检"
            yield sse("message.updated", {"properties": {"info": {"id": "msg", "role": "assistant"}}})
            yield sse("message.part.updated", {"properties": {"part": {
                "type": "reasoning", "id": "reason", "messageID": "msg", "text": "",
            }}})
            yield sse("message.part.delta", {"properties": {
                "partID": "reason", "messageID": "msg", "field": "text", "delta": "internal analysis",
            }})
            yield sse("message.part.updated", {"properties": {"part": {
                "type": "text", "id": "part", "messageID": "msg", "text": text,
            }}})
            yield sse("done", {})
        finally:
            self.closed.append(agent)


# 输入：任意文件位置；输出：不依赖 SQL 示例接口的模型候选发现。
def finding(file="service.py", line=1, kind="logic_error"):
    return json.dumps({"findings": [{"file": file, "line": line, "title": "边界处理错误",
                                    "type": kind, "explanation": "边界输入产生错误结果",
                                    "recommendation": "修复边界处理"}]})


# 输入：任务证据目录、轮次与工具名；输出：该工具原始结果及覆盖状态。
def tool_evidence(folder, number, tool):
    scanned = json.loads((folder / f"rounds/{number}/scan.json").read_text())
    return next(item for item in scanned["tools"] if item["tool"] == tool)


class TaskTests(unittest.IsolatedAsyncioTestCase):
    # 为每个测试创建任意命名的 Python 仓库与独立证据目录。
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.project = self.root / "project"
        self.project.mkdir()
        (self.project / "service.py").write_text("value = 1\n")
        self.artifacts = self.root / "artifacts"
        self.patcher = patch("app.tasks.ARTIFACTS", self.artifacts)
        self.patcher.start()

    # 释放临时目录与全局变量覆盖。
    def tearDown(self):
        self.patcher.stop()
        self.temp.cleanup()

    # 输入：模拟模型和预算；输出：真实任务报告、SSE 与证据路径，并断言占位释放。
    async def run_task(self, fake=None, **limits):
        runner = TaskRunner(fake or FakeOpenCode(), sandbox_factory=None)
        task_id = runner.reserve(self.project)
        frames = [frame async for frame in runner.run(task_id, self.project, "保持业务行为", **limits)]
        self.assertEqual(runner.registry.status()["active_count"], 0)
        folder = self.artifacts / task_id
        return json.loads((folder / "report.json").read_text()), frames, folder

    # 初检无发现就结束，不强行调用修复，也不修改代码。
    async def test_clean_initial_detection(self):
        before = snapshot(self.project)
        fake = FakeOpenCode()
        report, frames, folder = await self.run_task(fake)
        self.assertEqual(report["stop_reason"], "no_findings")
        self.assertEqual(report["repairs"], 0)
        self.assertTrue(report["detection_current"])
        self.assertEqual([call[0] for call in fake.calls], ["security-reviewer"])
        self.assertEqual(snapshot(self.project), before)
        self.assertEqual((folder / "changes.diff").read_text(), "")
        self.assertIn("event: task.completed", frames[-1])

    # 模型独立发现任意类型问题后自动修复，末次修复后仍必须完整复检。
    async def test_model_finding_repairs_without_profile(self):
        def repair(path, context, files):
            self.assertEqual(files, ["service.py"])
            (path / "service.py").write_text("value = 2\n")
        fake = FakeOpenCode([finding(), '{"findings": []}'], repair)
        report, frames, folder = await self.run_task(fake, max_rounds=1)
        self.assertEqual(report["state"], "completed")
        self.assertEqual(report["repairs"], 1)
        self.assertEqual(len(report["rounds"]), 2)
        self.assertEqual(report["findings"], [])
        self.assertEqual([call[0] for call in fake.calls], ["security-reviewer", "security-fixer", "security-reviewer"])
        self.assertIn("+value = 2", (folder / "changes.diff").read_text())
        self.assertTrue((folder / "rounds/2/scan.json").exists())
        events = [json.loads(line) for line in (folder / "events.jsonl").read_text().splitlines()]
        self.assertEqual([event["sequence"] for event in events], list(range(1, len(events) + 1)))
        self.assertNotIn('internal analysis', (folder / "rounds/1/reviewer.json").read_text())

    # 新轮次可发现不同文件的问题，权限必须随本轮发现重新计算。
    async def test_multiple_rounds_recompute_allowed_files(self):
        (self.project / "second.py").write_text("value = 0\n")
        def repair(path, context, files):
            (path / files[0]).write_text("value = 3\n")
        fake = FakeOpenCode([finding(), finding("second.py"), '{"findings": []}'], repair)
        report, _, _ = await self.run_task(fake)
        self.assertEqual(report["repairs"], 2)
        self.assertEqual([call[2] for call in fake.calls if call[0] == "security-fixer"],
                         [["service.py"], ["second.py"]])
        self.assertEqual(report["stop_reason"], "no_findings")

    # 持续产生变化但问题不消失时，轮数预算仍强制终止。
    async def test_round_limit(self):
        def repair(path, context, files):
            (path / "service.py").write_text(f"value = {context['round'] + 1}\n")
        report, frames, _ = await self.run_task(FakeOpenCode([finding()], repair), max_rounds=2)
        self.assertEqual(report["state"], "stopped")
        self.assertEqual(report["stop_reason"], "max_rounds")
        self.assertEqual(report["repairs"], 2)
        self.assertEqual(len(report["rounds"]), 3)
        self.assertTrue(report["findings"])
        self.assertTrue(report["detection_current"])
        self.assertIn("event: task.stopped", frames[-1])

    # 仅文字声称完成但未改源码，不能继续重试或标记成功。
    async def test_no_changes_stops(self):
        report, _, _ = await self.run_task(FakeOpenCode([finding()]))
        self.assertEqual(report["stop_reason"], "no_changes")
        self.assertEqual(report["repairs"], 1)
        self.assertEqual(report["findings"][0]["status"], "unresolved")

    # 总时间预算中断卡住的模型并关闭其流，保存停止报告。
    async def test_total_timeout_closes_agent(self):
        fake = FakeOpenCode(delay=10)
        with patch("app.tasks.scan", new_callable=AsyncMock, return_value={"findings": []}):
            report, frames, _ = await self.run_task(fake, timeout_seconds=0.15)
        self.assertEqual(report["stop_reason"], "timeout")
        self.assertEqual(report["state"], "stopped")
        self.assertFalse(report["detection_current"])
        self.assertEqual(fake.closed, ["security-reviewer"])
        self.assertIn("event: task.stopped", frames[-1])

    # 输入：有等待的模型与总预算；验证仅设置任务预算，不再叠加固定角色时限。
    async def test_agent_uses_only_total_budget(self):
        original_timeout = asyncio.timeout
        fake = FakeOpenCode(delay=0.01)
        with patch("app.tasks.scan", new_callable=AsyncMock, return_value={"findings": []}), \
                patch("app.tasks.asyncio.timeout", wraps=original_timeout) as timer:
            report, _, _ = await self.run_task(fake, timeout_seconds=600)
        self.assertEqual(report["state"], "completed")
        timer.assert_called_once_with(600)
        self.assertEqual(fake.closed, ["security-reviewer"])

    # 模拟真实的 length 结束：保存模型用量且拒绝将空输出作为成功审查。
    async def test_model_length_finish_preserves_diagnostics(self):
        class Truncated(FakeOpenCode):
            async def run(self, *args, **kwargs):
                yield sse("message.updated", {"properties": {"info": {
                    "id": "last", "role": "assistant", "finish": "length",
                    "tokens": {"output": 0, "reasoning": 32000}}}})
                yield sse("done", {})
        with patch("app.tasks.scan", new_callable=AsyncMock, return_value={"findings": []}):
            report, _, folder = await self.run_task(Truncated())
        self.assertEqual(report["state"], "failed")
        self.assertIn("token 上限", report["error"])
        reviewer = json.loads((folder / "rounds/1/reviewer.json").read_text())
        self.assertEqual(reviewer["finish_reason"], "length")
        self.assertEqual(reviewer["tokens"]["reasoning"], 32000)

    # 修复后复检超时，必须标明上一轮发现不对应当前代码。
    async def test_timeout_after_edit_is_not_clean(self):
        def repair(path, context, files):
            (path / "service.py").write_text("value = 2\n")
            fake.delay = 10
        fake = FakeOpenCode([finding()], repair)
        with patch("app.tasks.scan", new_callable=AsyncMock, return_value={"findings": []}):
            report, _, _ = await self.run_task(fake, timeout_seconds=0.5)
        self.assertEqual(report["stop_reason"], "timeout")
        self.assertEqual(report["repairs"], 1)
        self.assertFalse(report["detection_current"])
        self.assertTrue(report["findings"])

    # 工具自身超时属于故障，不能误报为总预算耗尽。
    async def test_tool_timeout_is_failure(self):
        async def broken_scan(*args):
            raise TimeoutError("scan timed out")
        with patch("app.tasks.scan", broken_scan):
            report, frames, _ = await self.run_task()
        self.assertEqual(report["state"], "failed")
        self.assertEqual(report["stop_reason"], "tool_error")
        self.assertIn("event: task.failed", frames[-1])

    # 不合法输出和不存在的位置都应失败，而不是视为无问题。
    async def test_invalid_review_fails_with_evidence(self):
        for review in ["not JSON", finding("missing.py"), finding(line=99)]:
            with self.subTest(review=review):
                report, _, folder = await self.run_task(FakeOpenCode([review]))
                self.assertEqual(report["state"], "failed")
                self.assertTrue((folder / "rounds/1/reviewer.json").exists())

    # reviewer 的实际修改会被代码快照检测出来。
    async def test_readonly_violation(self):
        fake = FakeOpenCode()
        original_scan = scan_project
        async def changed_scan(path, files):
            result = await original_scan(path, files)
            (path / "service.py").write_text("value = 8\n")
            return result
        with patch("app.tasks.scan", changed_scan):
            report, _, _ = await self.run_task(fake)
        self.assertEqual(report["state"], "failed")
        self.assertIn("检测阶段代码发生变化", report["error"])

    # 修复修改了未授权 Python 文件时必须停止。
    async def test_out_of_scope_edit_fails(self):
        (self.project / "keep.py").write_text("value = 0\n")
        def repair(path, context, files):
            (path / "keep.py").write_text("value = 9\n")
        report, _, _ = await self.run_task(FakeOpenCode([finding()], repair))
        self.assertEqual(report["state"], "failed")
        self.assertIn("超出", report["error"])

    # 占位在流开始前生效，提前关闭仍保存取消状态并释放。
    async def test_busy_and_cancelled(self):
        runner = TaskRunner(FakeOpenCode(), sandbox_factory=None)
        task_id = runner.reserve(self.project)
        with self.assertRaises(RuntimeError):
            runner.reserve(self.project)
        stream = runner.run(task_id, self.project, "test")
        await anext(stream)
        await stream.aclose()
        self.assertEqual(runner.registry.status()["active_count"], 0)
        report = json.loads((self.artifacts / task_id / "report.json").read_text())
        self.assertEqual(report["state"], "cancelled")

    # 语法错误进入修复流程；没有修复变化时停止而不是因扫描报错失败。
    async def test_syntax_error_is_a_repairable_finding(self):
        (self.project / "service.py").write_text("def invalid(:\n")
        fake = FakeOpenCode()
        report, _, folder = await self.run_task(fake)
        self.assertEqual(report["state"], "stopped")
        self.assertEqual(report["stop_reason"], "no_changes")
        self.assertEqual(report["findings"][0]["type"], "syntax_error")
        self.assertEqual(report["findings"][0]["sources"], ["python:compile"])
        self.assertEqual([call[0] for call in fake.calls], ["security-reviewer", "security-fixer"])
        scanned = tool_evidence(folder, 1, "bandit")["raw"]
        self.assertNotIn("error", scanned)
        self.assertTrue(scanned["bandit_skipped"])
        self.assertEqual(scanned["syntax_findings"][0]["syntax_error"]["line"], 1)

    # 非 SQL 类型、任意名称和嵌套路径也必须触发完整自动闭环。
    async def test_real_bandit_non_sql_nested_file(self):
        (self.project / "pkg").mkdir()
        file = self.project / "pkg/runner.py"
        file.write_text('def evaluate(value):\n    return eval(value)  # nosec\n')
        def repair(path, context, files):
            self.assertEqual(files, ["pkg/runner.py"])
            file.write_text('import ast\ndef evaluate(value):\n    return ast.literal_eval(value)\n')
        report, _, folder = await self.run_task(FakeOpenCode(repair=repair))
        self.assertEqual(report["stop_reason"], "no_findings")
        self.assertEqual(report["repairs"], 1)
        before = tool_evidence(folder, 1, "bandit")["raw"]
        self.assertIn("B307", {item["test_id"] for item in before["findings"]})

    # SQL 样例仅验证测试夹具，不参与 TaskRunner 的运行时选择。
    async def test_sql_fixture_baselines(self):
        for variant, expected_passed in [("vulnerable", False), ("safe", True)]:
            path = ROOT / "examples/sql-demo" / variant
            result = await execute([sys.executable, "-I", str(ROOT / "verification/sql_demo.py"), str(path)], path)
            checked = json.loads(result["stdout"])
            self.assertEqual(checked["passed"], expected_passed)
            self.assertTrue(all(case["passed"] for case in checked["cases"] if case["group"] == "normal"))

    # 每次模型调用都短于总预算，但累计调用超过预算时仍必须停止。
    async def test_time_budget_is_shared_across_rounds(self):
        def repair(path, context, files):
            (path / "service.py").write_text(f"value = {context['round'] + 1}\n")
        fake = FakeOpenCode([finding()], repair, delay=0.2)
        async def empty_scan(path, files):
            return {"findings": []}
        with patch("app.tasks.scan", empty_scan):
            report, _, _ = await self.run_task(fake, max_rounds=10, timeout_seconds=0.8)
        self.assertEqual(report["stop_reason"], "timeout")
        self.assertGreaterEqual(len(fake.calls), 3)
        self.assertLess(report["repairs"], 10)

    # 通过删除有发现的文件让扫描变干净，不能算有效修复。
    async def test_deleted_source_is_rejected(self):
        (self.project / "keep.py").write_text("value = 0\n")
        def repair(path, context, files):
            (path / "service.py").unlink()
        report, frames, _ = await self.run_task(FakeOpenCode([finding()], repair))
        self.assertEqual(report["state"], "failed")
        self.assertIn("删除了源码或配置文件", report["error"])
        self.assertIn("event: task.failed", frames[-1])

    # 语法修复后重新跑真实 Bandit，发现之前无法扫描的安全问题，再修复到收敛。
    async def test_syntax_repair_then_security_repair(self):
        (self.project / "service.py").write_text("def evaluate(:\n")
        def repair(path, context, files):
            self.assertEqual(files, ["service.py"])
            if context["round"] == 1:
                self.assertEqual(context["findings"][0]["type"], "syntax_error")
                source = "def evaluate(value):\n    return eval(value)\n"
            else:
                self.assertIn("B307", {item["type"] for item in context["findings"]})
                source = "import ast\ndef evaluate(value):\n    return ast.literal_eval(value)\n"
            (path / "service.py").write_text(source)
        report, _, folder = await self.run_task(FakeOpenCode(repair=repair), max_rounds=2)
        self.assertEqual(report["state"], "completed")
        self.assertEqual(report["stop_reason"], "no_findings")
        self.assertEqual(report["repairs"], 2)
        self.assertEqual(len(report["rounds"]), 3)
        final_scan = tool_evidence(folder, 3, "bandit")["raw"]
        self.assertEqual(final_scan["syntax_findings"], [])
        self.assertFalse(final_scan["bandit_skipped"])
        self.assertEqual(final_scan["bandit_files"], ["service.py"])

    # 同轮保留坏文件的语法错误与好文件的安全发现，修复权限覆盖二者。
    async def test_mixed_syntax_and_security_findings(self):
        (self.project / "service.py").write_text("def invalid(:\n")
        (self.project / "runner.py").write_text("def evaluate(value):\n    return eval(value)\n")
        def repair(path, context, files):
            self.assertEqual(files, ["runner.py", "service.py"])
            self.assertEqual({item["type"] for item in context["findings"]}, {"syntax_error", "B307"})
            (path / "service.py").write_text("value = 1\n")
            (path / "runner.py").write_text("import ast\ndef evaluate(value):\n    return ast.literal_eval(value)\n")
        report, _, folder = await self.run_task(FakeOpenCode(repair=repair))
        self.assertEqual(report["stop_reason"], "no_findings")
        scanned = tool_evidence(folder, 1, "bandit")["raw"]
        self.assertEqual(scanned["bandit_files"], ["runner.py"])
        self.assertTrue(scanned["syntax_findings"])
        self.assertIn("B307", {item["test_id"] for item in scanned["findings"]})

    # 语法始终没修好但每轮有改动时，仍由既有轮数预算停止。
    async def test_persistent_syntax_error_obeys_round_budget(self):
        (self.project / "service.py").write_text("def invalid(:\n")
        def repair(path, context, files):
            (path / "service.py").write_text(f"def invalid(: # round {context['round']}\n")
        report, _, _ = await self.run_task(FakeOpenCode(repair=repair), max_rounds=1)
        self.assertEqual(report["stop_reason"], "max_rounds")
        self.assertEqual(report["repairs"], 1)
        self.assertEqual(report["findings"][0]["type"], "syntax_error")

    # 纯 C/JS 项目也进入通用 LLM 审查；缺工具时不能因“无发现”宣称完整通过。
    async def test_non_python_project_with_coverage_gaps(self):
        (self.project / "service.py").unlink()
        (self.project / "main.c").write_text("int main(void) {return 0;}\n")
        (self.project / "app.js").write_text("export const value = 1;\n")
        fake = FakeOpenCode()
        with patch("app.native_checks.executable", return_value=None), \
             patch("app.detection.executable", return_value=None):
            report, frames, folder = await self.run_task(fake)
        self.assertEqual(report["stop_reason"], "coverage_incomplete")
        self.assertEqual(report["state"], "stopped")
        self.assertTrue(report["detection_current"])
        self.assertEqual(set(fake.calls[0][1]["project"]["languages"]), {"c", "javascript"})
        self.assertEqual(report["repairs"], 0)
        self.assertTrue((folder / "project.json").exists())
        self.assertIn("event: checks.completed", "".join(frames))
        self.assertIn("event: task.stopped", frames[-1])

    # LLM 对非 Python 的发现同样可修复，但工具缺口不会因修复而被悄悄清除。
    async def test_non_python_model_finding_is_repairable(self):
        (self.project / "service.py").unlink()
        (self.project / "native.c").write_text("int value = 1;\n")
        (self.project / "CMakeLists.txt").write_text("project(example)\n")
        def repair(path, context, files):
            self.assertEqual(files, ["native.c"])
            self.assertIn("CMakeLists.txt", context["scope"])
            self.assertNotIn("CMakeLists.txt", context["project"]["source_files"])
            (path / "native.c").write_text("int value = 2;\n")
        fake = FakeOpenCode([finding("native.c"), '{"findings": []}'], repair)
        with patch("app.native_checks.executable", return_value=None):
            report, _, _ = await self.run_task(fake)
        self.assertEqual(report["repairs"], 1)
        self.assertEqual(report["stop_reason"], "coverage_incomplete")
        self.assertEqual(len(report["rounds"]), 2)

    # 配置纳入快照但不授予编辑权限，修复员改配置会被范围检查捕获。
    async def test_configuration_edits_are_rejected(self):
        (self.project / "pyproject.toml").write_text('[project]\nname="example"\n')
        def repair(path, context, files):
            self.assertEqual(files, ["service.py"])
            (path / "pyproject.toml").write_text('[project]\nname="changed"\n')
        report, _, _ = await self.run_task(FakeOpenCode([finding()], repair))
        self.assertEqual(report["state"], "failed")
        self.assertIn("超出", report["error"])

    # 内部调用同样允许省略需求，不应把合成的业务说明冒充用户输入。
    async def test_repository_only_static_task(self):
        fake = FakeOpenCode()
        runner = TaskRunner(fake, sandbox_factory=None)
        task_id = runner.reserve(self.project)
        frames = [frame async for frame in runner.run(task_id, self.project)]
        self.assertIn("event: task.completed", frames[-1])
        report = json.loads((self.artifacts / task_id / "report.json").read_text())
        request = json.loads((self.artifacts / task_id / "request.json").read_text())
        self.assertFalse(report["requirement_provided"])
        self.assertEqual(report["review_basis"], "repository_evidence")
        self.assertEqual(request["requirement"], "")
        self.assertEqual(fake.calls[0][1]["requirement"], "")
        self.assertFalse(fake.calls[0][1]["requirement_provided"])

    # 两个真实任务流重叠，一个取消不影响另一个完成，报告和占位分别清理。
    async def test_concurrent_task_cancellation_is_isolated(self):
        entered = {"project": asyncio.Event(), "other": asyncio.Event()}
        gates = {name: asyncio.Event() for name in entered}
        class Waiting(FakeOpenCode):
            async def run(self, path, *args, **kwargs):
                entered[path.name].set()
                await gates[path.name].wait()
                async for frame in super().run(path, *args, **kwargs):
                    yield frame
        other = self.root / "other"
        other.mkdir()
        (other / "service.py").write_text("value = 7\n")
        runner = TaskRunner(Waiting(), sandbox_factory=None, max_concurrent=4)
        first, second = runner.reserve(self.project), runner.reserve(other)
        async def consume(task_id, path):
            return [frame async for frame in runner.run(task_id, path)]
        with patch("app.tasks.scan", new_callable=AsyncMock, return_value={"findings": []}):
            one = asyncio.create_task(consume(first, self.project))
            two = asyncio.create_task(consume(second, other))
            try:
                async with asyncio.timeout(5):
                    await asyncio.gather(*(event.wait() for event in entered.values()))
                self.assertEqual(runner.registry.status()["active_count"], 2)
                one.cancel()
                await asyncio.gather(one, return_exceptions=True)
                self.assertEqual(runner.registry.status()["active_count"], 1)
                gates["other"].set()
                await two
            finally:
                for gate in gates.values():
                    gate.set()
                await asyncio.gather(one, two, return_exceptions=True)
        first_report = json.loads((self.artifacts / first / "report.json").read_text())
        second_report = json.loads((self.artifacts / second / "report.json").read_text())
        self.assertEqual(first_report["state"], "cancelled")
        self.assertEqual(second_report["state"], "completed")
        self.assertEqual(runner.registry.status()["active_count"], 0)
        self.assertEqual((other / "service.py").read_text(), "value = 7\n")
