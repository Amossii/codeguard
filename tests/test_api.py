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

    # 目录越界、模式错误和重复占用都应在开始流式响应前返回 HTTP 错误。
    async def test_task_input_and_busy_validation(self):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as client:
            with patch.object(opencode, "process", SimpleNamespace(returncode=None)), patch.object(opencode, "client", object()):
                response = await client.post("/tasks/run", json={"directory": "../app", "requirement": "test"})
                self.assertEqual(response.status_code, 400)
                response = await client.post("/tasks/run", json={"directory": "demo", "requirement": "test", "mode": "unknown"})
                self.assertEqual(response.status_code, 422)
                with patch("app.main.workspace", return_value=Path("/tmp/task")), patch("app.main.snapshot", return_value={"a.py": b"pass"}):
                    task_id = tasks.reserve()
                    try:
                        response = await client.post("/tasks/run", json={"directory": "demo", "requirement": "test"})
                        self.assertEqual(response.status_code, 409)
                    finally:
                        await tasks.release(task_id)
