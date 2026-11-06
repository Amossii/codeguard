"""固定样例与假模型组合测试：扫描和验收使用真实工具，不调用模型。"""

import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from app.checks import ROOT, scan, verify_sql_demo
from app.opencode import sse
from app.tasks import TaskRunner, snapshot


class FakeOpenCode:
    # 输入：修复行为、检测输出；作用：模拟模型，工具执行仍由实际流程负责。
    def __init__(self, repair=True, review='{"findings": []}'):
        self.repair = repair
        self.review = review
        self.roles = []

    # 输入：与真实适配器相同；输出：角色消息；修复时按需写入参考安全版本。
    async def run(self, path, prompt, agent=None, edit_files=None):
        self.roles.append(agent)
        if agent == "security-fixer" and self.repair:
            assert edit_files == ["orders.py"]
            shutil.copyfile(ROOT / "examples/sql-demo/safe/orders.py", path / "orders.py")
        yield sse("message.updated", {"properties": {"info": {"id": "msg", "role": "assistant"}}})
        # reasoning 的 delta 同样可能使用 field=text，不能混入最终 JSON。
        yield sse("message.part.updated", {"properties": {"part": {
            "type": "reasoning", "id": "reason", "messageID": "msg", "text": "",
        }}})
        yield sse("message.part.delta", {"properties": {
            "partID": "reason", "messageID": "msg", "field": "text", "delta": "internal analysis",
        }})
        yield sse("message.part.updated", {"properties": {"part": {
            "type": "text", "id": "part", "messageID": "msg",
            "text": self.review if agent == "security-reviewer" else "修改已完成，等待外部验收",
        }}})
        yield sse("done", {})


class TaskTests(unittest.IsolatedAsyncioTestCase):
    # 为每个测试创建独立源码与证据目录，避免修改真实实验文件。
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.project = self.root / "project"
        self.project.mkdir()
        shutil.copyfile(ROOT / "examples/sql-demo/vulnerable/orders.py", self.project / "orders.py")
        self.artifacts = self.root / "artifacts"
        self.patcher = patch("app.tasks.ARTIFACTS", self.artifacts)
        self.patcher.start()

    # 释放临时目录与模块变量覆盖。
    def tearDown(self):
        self.patcher.stop()
        self.temp.cleanup()

    # 输入：模式与模型；输出：真实流程的最终报告和事件。
    async def run_task(self, mode, fake=None, profile="sql-demo"):
        runner = TaskRunner(fake or FakeOpenCode())
        task_id = runner.reserve()
        frames = [frame async for frame in runner.run(task_id, self.project, "只允许查询自己的订单", mode, profile)]
        self.assertIsNone(runner.active)
        report = json.loads((self.artifacts / task_id / "report.json").read_text())
        return report, frames, self.artifacts / task_id

    # 真实扫描与验收必须区分漏洞版和安全版，且正常行为都保留。
    async def test_fixture_baselines(self):
        for variant, expected_issues, expected_passed in [("vulnerable", 1, False), ("safe", 0, True)]:
            path = ROOT / "examples/sql-demo" / variant
            scanned = await scan(path, ["orders.py"])
            checked = await verify_sql_demo(path)
            self.assertEqual(len(scanned["findings"]), expected_issues)
            self.assertEqual(checked["passed"], expected_passed)
            self.assertTrue(all(case["passed"] for case in checked["cases"] if case["group"] == "normal"))

    # 检测模式能确认真实问题，但不调用修复员，也不改变源码。
    async def test_detect_is_read_only(self):
        before = snapshot(self.project)
        fake = FakeOpenCode()
        report, frames, folder = await self.run_task("detect", fake)
        self.assertEqual(report["state"], "completed")
        self.assertEqual(report["findings"][0]["status"], "confirmed")
        self.assertEqual(fake.roles, ["security-reviewer"])
        self.assertEqual(snapshot(self.project), before)
        self.assertEqual((folder / "changes.diff").read_text(), "")
        self.assertIn("event: task.completed", frames[-1])

    # 修复成功必须由固定测试与扫描共同证明，同时产出原始证据和 diff。
    async def test_repair_verified_by_real_tools(self):
        report, _, folder = await self.run_task("repair")
        self.assertEqual(report["state"], "completed")
        self.assertEqual(report["findings"][0]["status"], "fixed")
        self.assertTrue(json.loads((folder / "verification-after.json").read_text())["passed"])
        self.assertIn("WHERE user_id = ?", (folder / "changes.diff").read_text())

    # 模型声称完成但没有真实修复，流程完成也不能标记 fixed。
    async def test_noop_repair_remains_unresolved(self):
        report, _, _ = await self.run_task("repair", FakeOpenCode(repair=False))
        self.assertEqual(report["state"], "completed")
        self.assertEqual(report["findings"][0]["status"], "unresolved")

    # 不支持的验证场景只输出未验证问题，不自动修改。
    async def test_no_profile_never_claims_confirmation(self):
        fake = FakeOpenCode()
        report, _, _ = await self.run_task("repair", fake, profile=None)
        self.assertEqual(report["findings"][0]["status"], "unverified")
        self.assertEqual(fake.roles, ["security-reviewer"])

    # 不合法模型输出必须使任务失败，不能悄悄当成没有漏洞。
    async def test_malformed_review_fails_with_evidence(self):
        report, frames, folder = await self.run_task("repair", FakeOpenCode(review="not JSON"))
        self.assertEqual(report["state"], "failed")
        self.assertTrue((folder / "reviewer.json").exists())
        self.assertIn("event: task.failed", frames[-1])

    # 占位在流开始前生效，提前关闭后仍保存取消状态并释放。
    async def test_busy_and_cancelled(self):
        runner = TaskRunner(FakeOpenCode())
        task_id = runner.reserve()
        with self.assertRaises(RuntimeError):
            runner.reserve()
        stream = runner.run(task_id, self.project, "test", "detect", None)
        await anext(stream)
        await stream.aclose()
        self.assertIsNone(runner.active)
        report = json.loads((self.artifacts / task_id / "report.json").read_text())
        self.assertEqual(report["state"], "cancelled")

    # 文件分析错误需保存原始工具输出并使任务失败。
    async def test_scanner_parse_error_fails_with_evidence(self):
        (self.project / "orders.py").write_text("def invalid(:\n")
        report, _, folder = await self.run_task("detect")
        self.assertEqual(report["state"], "failed")
        result = json.loads((folder / "scan-before.json").read_text())
        self.assertIn("error", result)
