"""容器工作流的状态与回写测试；模型、测试结果使用明确替身，真实 Docker 另测。"""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from app.opencode import sse
from app.sandbox import PythonSandbox
from app.tasks import TaskRunner


class FakeSandbox(PythonSandbox):
    instances = []
    repair = True
    run_command = True

    # 输入：真实工作流参数；作用：保留实际快照/冻结行为，只替换外部模型与 Docker。
    def __init__(self, *args):
        super().__init__(*args)
        self.fixed = False
        self.closed = False
        self.contexts = []
        self.instances.append(self)

    # 模拟已就绪的镜像与依赖，不调用外部环境。
    async def prepare(self):
        pass

    # 静态检查无发现，专门验证测试失败本身也能触发修复。
    async def scan(self):
        return {"findings": [], "coverage_gaps": [], "tools": []}

    # 模拟实际 pytest 结构；不声称此替身证明真实代码行为。
    async def run_tests(self, generated, evidence):
        suite = {"passed": self.fixed, "status": "passed" if self.fixed else "failed", "tests": 1,
                 "exit_code": 0 if self.fixed else 1, "cases": [],
                 "counts": {"passed": int(self.fixed), "failed": int(not self.fixed), "error": 0, "skipped": 0}}
        return {"passed": self.fixed, "evidence": str(evidence), "suites": {
            "generated": suite, "original": {"passed": False, "status": "not_present", "tests": 0,
                                               "exit_code": 5, "cases": [], "counts": {}}}}

    # 返回受控 OpenCode 事件，按角色只修改允许的目录。
    async def start_agent(self, role, allowed):
        owner = self
        class Backend:
            # 输入：与真实 OpenCode 相同；输出：单条最终文本和完成事件。
            async def run(self, path, prompt, agent=None, edit_files=None, read_files=None):
                owner.contexts.append(json.loads(prompt))
                if role == "test-writer":
                    (owner.draft / "test_value.py").write_text("from service import value\ndef test_value():\n    assert value == 2\n")
                    if owner.run_command:
                        owner.tool_calls += 1
                    text = '{"cases":[{"name":"test_value","expected":"2","reason":"requirement"}],"notes":[]}'
                elif role == "security-fixer":
                    if owner.repair:
                        (owner.project / "service.py").write_text("value = 2\n")
                        owner.fixed = True
                    text = "候选修改完成"
                else:
                    text = '{"findings":[]}'
                yield sse("message.updated", {"properties": {"info": {"id": "m", "role": "assistant"}}})
                yield sse("message.part.updated", {"properties": {"part": {"id": "p", "type": "text", "messageID": "m", "text": text}}})
                yield sse("done", {})
            # 模拟客户端关闭。
            async def stop(self):
                pass
        return "fake", Backend()

    # 没有真实容器，只保留接口形状。
    async def remove(self, name):
        pass

    # 关闭真实临时控制目录并记录最终清理。
    async def close(self):
        self.closed = True
        await super().close()


class WorkflowTests(unittest.IsolatedAsyncioTestCase):
    # 为原项目与任务证据创建独立目录。
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.project = self.root / "project"
        self.project.mkdir()
        (self.project / "service.py").write_text("value = 1\n")
        FakeSandbox.instances = []
        self.patcher = patch("app.tasks.ARTIFACTS", self.root / "artifacts")
        self.patcher.start()

    # 清理测试环境。
    def tearDown(self):
        self.patcher.stop()
        self.temp.cleanup()

    # 输入：沙箱替身；输出：落盘报告，校验占位与沙箱退出状态。
    async def run_task(self, factory=FakeSandbox, requirement="value 应为 2"):
        runner = TaskRunner(None, sandbox_factory=factory)
        task_id = runner.reserve(self.project)
        frames = [frame async for frame in runner.run(task_id, self.project, requirement)]
        self.assertEqual(runner.registry.status()["active_count"], 0)
        self.assertTrue(FakeSandbox.instances[-1].closed)
        folder = self.root / "artifacts" / task_id
        return json.loads((folder / "report.json").read_text()), frames, folder

    # 无静态发现但真实形状的测试失败时也修复，复测成功才回写并导出冻结测试。
    async def test_test_failure_triggers_repair_and_publish(self):
        report, frames, folder = await self.run_task()
        self.assertEqual(report["state"], "completed")
        self.assertTrue(report["published"])
        self.assertEqual(report["repairs"], 1)
        self.assertEqual((self.project / "service.py").read_text(), "value = 2\n")
        self.assertTrue(list((self.project / "tests/codeguard_generated").rglob("test_value.py")))
        self.assertTrue((folder / "test-manifest.json").exists())
        self.assertIn("event: tests.result", "".join(frames))

    # 候选未通过时原项目不变，失败版本仍可在任务目录检查。
    async def test_unresolved_candidate_is_not_published(self):
        class NoRepair(FakeSandbox):
            repair = False
        report, _, _ = await self.run_task(NoRepair)
        self.assertEqual(report["stop_reason"], "no_changes")
        self.assertFalse(report["published"])
        self.assertEqual((self.project / "service.py").read_text(), "value = 1\n")
        self.assertFalse((self.project / "tests").exists())

    # 没运行测试命令不能因模型声称“测试完成”而继续。
    async def test_test_agent_must_execute_command(self):
        class NoCommand(FakeSandbox):
            run_command = False
        report, _, _ = await self.run_task(NoCommand)
        self.assertEqual(report["state"], "failed")
        self.assertIn("未调用真实", report["error"])
        self.assertFalse(report["published"])

    # 外部用户修改原项目后，即使候选通过也拒绝覆盖。
    async def test_concurrent_host_edit_is_preserved(self):
        original = self.project
        class Concurrent(FakeSandbox):
            async def run_tests(self, generated, evidence):
                if self.fixed:
                    (original / "service.py").write_text("value = 99\n")
                return await super().run_tests(generated, evidence)
        report, _, _ = await self.run_task(Concurrent)
        self.assertEqual(report["state"], "failed")
        self.assertIn("外部修改", report["error"])
        self.assertEqual((self.project / "service.py").read_text(), "value = 99\n")

    # 流开始就断开时也保存取消报告、释放任务占位，不依赖客户端继续消费事件。
    async def test_closed_python_stream_releases_reservation(self):
        runner = TaskRunner(None, sandbox_factory=FakeSandbox)
        task_id = runner.reserve(self.project)
        stream = runner.run(task_id, self.project)
        await anext(stream)
        await stream.aclose()
        self.assertEqual(runner.registry.status()["active_count"], 0)
        report = json.loads((self.root / "artifacts" / task_id / "report.json").read_text())
        self.assertEqual(report["state"], "cancelled")
        self.assertFalse(report["published"])

    # 仓库中真实名为 project/ 的源码目录不能被误当成容器展示前缀裁掉。
    async def test_real_project_directory_name_is_preserved(self):
        (self.project / "project").mkdir()
        (self.project / "project/lib.py").write_text("value = 1\n")
        class Nested(FakeSandbox):
            async def start_agent(self, role, allowed):
                name, backend = await super().start_agent(role, allowed)
                original_run = backend.run
                async def run(*args, **kwargs):
                    async for frame in original_run(*args, **kwargs):
                        if role == "security-reviewer" and frame.startswith("event: message.part.updated"):
                            value = json.loads(frame.split("data: ", 1)[1])
                            value["properties"]["part"]["text"] = json.dumps({"findings": [{
                                "file": "project/lib.py", "line": 1, "title": "边界问题", "type": "logic",
                                "explanation": "测试定位路径", "recommendation": "结合需求检查"}]})
                            frame = sse("message.part.updated", value)
                        yield frame
                backend.run = run
                return name, backend
        report, _, _ = await self.run_task(Nested)
        self.assertNotEqual(report["state"], "failed", report)
        self.assertEqual(report["findings"][0]["file"], "project/lib.py")

    # 无需求时 Docker 路径仍生成/修复/验收，且仓库说明进入上下文并保持只读。
    async def test_repository_only_docker_workflow_uses_readme(self):
        (self.project / "README.md").write_text("公开接口契约：value 应为 2。\n")
        report, _, folder = await self.run_task(requirement=None)
        self.assertEqual(report["state"], "completed", report)
        self.assertFalse(report["requirement_provided"])
        self.assertEqual(report["review_basis"], "repository_evidence")
        self.assertEqual(report["project"]["documentation_files"], ["README.md"])
        for context in FakeSandbox.instances[-1].contexts:
            self.assertEqual(context["requirement"], "")
            self.assertFalse(context["requirement_provided"])
            self.assertIn("project/README.md", context["scope"])
        request = json.loads((folder / "request.json").read_text())
        self.assertEqual(request["requirement"], "")
        self.assertEqual((self.project / "README.md").read_text(), "公开接口契约：value 应为 2。\n")
