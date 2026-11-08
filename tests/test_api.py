"""校验任务接口的就绪、输入与占用边界，不调用真实模型。"""

from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import httpx

from app.main import app, opencode, tasks


class ApiTests(unittest.IsolatedAsyncioTestCase):
    # 进程存在但 HTTP 客户端未就绪时，拒绝任务，避免启动竞争。
    async def test_starting_server_is_not_ready(self):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as client:
            with patch.object(opencode, "process", SimpleNamespace(returncode=None)), patch.object(opencode, "client", None):
                for route, payload in [
                    ("/tasks/run", {"directory": "demo", "requirement": "test"}),
                    ("/opencode/run", {"directory": "demo", "prompt": "test"}),
                ]:
                    response = await client.post(route, json=payload)
                    self.assertEqual(response.status_code, 409)

    # 目录越界、废弃参数和重复占用都应在开始流式响应前返回 HTTP 错误。
    async def test_task_input_and_busy_validation(self):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as client:
            with patch.object(opencode, "process", SimpleNamespace(returncode=None)), patch.object(opencode, "client", object()):
                response = await client.post("/tasks/run", json={"directory": "../app", "requirement": "test"})
                self.assertEqual(response.status_code, 400)
                for invalid in [{"mode": "repair"}, {"verification_profile": "sql-demo"},
                                {"max_rounds": 0}, {"max_rounds": 11},
                                {"timeout_seconds": 0}, {"timeout_seconds": 86401}]:
                    response = await client.post("/tasks/run", json={"directory": "demo", "requirement": "test", **invalid})
                    self.assertEqual(response.status_code, 422)
                with patch("app.main.workspace", return_value=Path("/tmp/task")), patch("app.main.snapshot", return_value={"a.py": b"pass"}):
                    task_id = tasks.reserve(Path("/tmp/task"))
                    try:
                        response = await client.post("/tasks/run", json={"directory": "demo", "requirement": "test"})
                        self.assertEqual(response.status_code, 409)
                    finally:
                        await tasks.release(task_id)

    # 默认请求与显式预算都转发到自动流程，响应结束后释放占位。
    async def test_auto_loop_budget_forwarding(self):
        calls = []
        async def run(task_id, path, requirement, max_rounds, timeout_seconds):
            calls.append((max_rounds, timeout_seconds))
            yield 'event: task.completed\ndata: {}\n\n'
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as client:
            with patch.object(opencode, "process", SimpleNamespace(returncode=None)), \
                 patch.object(opencode, "client", object()), \
                 patch("app.main.workspace", return_value=Path("/tmp/task")), \
                 patch("app.main.snapshot", return_value={"a.py": b"pass"}), \
                 patch.object(tasks, "run", run):
                for limits in [{}, {"max_rounds": 2, "timeout_seconds": 45}]:
                    response = await client.post("/tasks/run", json={"directory": "demo", "requirement": "test", **limits})
                    self.assertEqual(response.status_code, 200)
                    self.assertIn("event: task.completed", response.text)
                    self.assertEqual(tasks.registry.status()["active_count"], 0)
        self.assertEqual(calls, [(3, 7200), (2, 45)])

    # 仅目录、null、空串或空白都进入正常任务流程，统一传空串；有需求仍原样保留有效文本。
    async def test_requirement_is_optional_and_normalized(self):
        calls = []
        async def run(task_id, path, requirement, max_rounds, timeout_seconds):
            calls.append(requirement)
            yield 'event: task.completed\ndata: {}\n\n'
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as client:
            with patch.object(opencode, "process", SimpleNamespace(returncode=None)), \
                 patch.object(opencode, "client", object()), \
                 patch("app.main.workspace", return_value=Path("/tmp/task")), \
                 patch("app.main.snapshot", return_value={"a.py": b"pass"}), \
                 patch.object(tasks, "run", run):
                for extra in ({}, {"requirement": None}, {"requirement": ""}, {"requirement": " \n\t "},
                              {"requirement": "  保留接口行为  "}):
                    response = await client.post("/tasks/run", json={"directory": "demo", **extra})
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertEqual(tasks.registry.status()["active_count"], 0)
                for invalid in (False, 123, [], "x" * 20001):
                    response = await client.post("/tasks/run", json={"directory": "demo", "requirement": invalid})
                    self.assertEqual(response.status_code, 422)
        self.assertEqual(calls, ["", "", "", "", "保留接口行为"])
        schema = app.openapi()["components"]["schemas"]["TaskRequest"]
        self.assertNotIn("requirement", schema.get("required", []))

    # 多个请求真实重叠：容量拒绝与项目冲突不同，结束一项不能释放其他项目。
    async def test_concurrent_admission_status_and_cancellation(self):
        import asyncio
        from app.tasks import TaskRunner
        runner = TaskRunner(None, sandbox_factory=None, max_concurrent=3)
        entered = {name: asyncio.Event() for name in ["a", "b", "c"]}
        gates = {name: asyncio.Event() for name in entered}
        async def run(task_id, path, *args):
            try:
                entered[path.name].set()
                await gates[path.name].wait()
                yield 'event: task.completed\ndata: {}\n\n'
            finally:
                await runner.release(task_id)
        requests = []
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as client:
            with patch("app.main.tasks", runner), patch.object(runner, "run", run), \
                    patch.object(opencode, "process", SimpleNamespace(returncode=None)), \
                    patch.object(opencode, "client", object()), \
                    patch("app.main.workspace", side_effect=lambda name: Path("/tmp/concurrent") / name), \
                    patch("app.main.snapshot", return_value={"a.py": b"pass"}):
                try:
                    for name in entered:
                        requests.append(asyncio.create_task(client.post("/tasks/run", json={"directory": name})))
                    async with asyncio.timeout(5):
                        await asyncio.gather(*(event.wait() for event in entered.values()))
                    status = (await client.get("/tasks")).json()
                    self.assertEqual(status["active_count"], 3)
                    self.assertEqual(status["available_slots"], 0)
                    conflict = await client.post("/opencode/run", json={"directory": "a/sub", "prompt": "test"})
                    self.assertEqual(conflict.status_code, 409)
                    self.assertEqual(conflict.json()["detail"]["code"], "project_busy")
                    full = await client.post("/tasks/run", json={"directory": "d"})
                    self.assertEqual(full.status_code, 429)
                    self.assertEqual(full.headers["Retry-After"], "5")
                    self.assertEqual(full.json()["detail"]["code"], "capacity_full")
                    requests[0].cancel()
                    await asyncio.gather(requests[0], return_exceptions=True)
                    self.assertEqual(runner.registry.status()["active_count"], 2)
                    gates["b"].set()
                    self.assertEqual((await requests[1]).status_code, 200)
                    self.assertEqual(runner.registry.status()["active_count"], 1)
                    self.assertEqual(runner.registry.status()["tasks"][0]["directory"], "/tmp/concurrent/c")
                finally:
                    for gate in gates.values():
                        gate.set()
                    await asyncio.gather(*requests, return_exceptions=True)
        self.assertEqual(runner.registry.status()["active_count"], 0)
