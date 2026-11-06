"""使用假 HTTP 上游验证事件顺序、过滤和中断，无需调用付费模型。"""

import json
from pathlib import Path
import unittest

import httpx

from app.opencode import OpenCode


class StreamTests(unittest.IsolatedAsyncioTestCase):
    # 验证角色与 Session 权限确实进入 HTTP 请求，reviewer 禁写、fixer 仅指定文件可写。
    async def test_agent_permissions_are_sent_to_server(self):
        bodies = []

        def handle(request):
            if request.url.path == "/path":
                return httpx.Response(200, json={"worktree": "/tmp"})
            if request.url.path == "/session":
                bodies.append(json.loads(request.content))
                return httpx.Response(200, json={"id": "ses_test"})
            return httpx.Response(204)

        manager = OpenCode()
        async with httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(handle)) as client:
            manager.client = client
            for role, files in [("security-reviewer", None), ("security-fixer", ["orders.py"])]:
                stream = manager.run(Path("/tmp/task"), "test", role, files)
                await anext(stream)
                await stream.aclose()
        self.assertEqual(bodies[0]["permission"][0], {"permission": "edit", "pattern": "*", "action": "deny"})
        self.assertEqual(bodies[1]["permission"][-1], {"permission": "edit", "pattern": "task/orders.py", "action": "allow"})

    # 输入：模拟上游事件；输出：客户端 SSE；验证订阅先于任务提交及跨 Session 过滤。
    async def test_subscribe_before_prompt_and_filter_events(self):
        calls = []
        events = [
            {"type": "message.part.delta", "properties": {"sessionID": "other", "delta": "hidden"}},
            {"type": "message.part.delta", "properties": {"sessionID": "ses_test", "delta": "hello"}},
            {"type": "session.status", "properties": {"sessionID": "ses_test", "status": {"type": "idle"}}},
        ]

        # 根据请求路径返回可控响应，记录上游调用顺序。
        def handle(request):
            calls.append(request.url.path)
            if request.url.path == "/session":
                return httpx.Response(200, json={"id": "ses_test"})
            if request.url.path == "/event":
                body = "".join(f"data: {json.dumps(event)}\n\n" for event in events)
                return httpx.Response(200, text=body)
            return httpx.Response(204)

        manager = OpenCode()
        async with httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(handle)) as client:
            manager.client = client
            frames = [frame async for frame in manager.run(Path("/tmp/task"), "write code")]
        self.assertEqual(calls, ["/session", "/event", "/session/ses_test/prompt_async"])
        self.assertTrue(frames[0].startswith("event: session\n"))
        self.assertIn('"delta": "hello"', frames[1])
        self.assertNotIn("hidden", "".join(frames))
        self.assertTrue(frames[-1].startswith("event: done\n"))

    # 输入：提前关闭的客户端流；输出：abort 调用；验证不遗留后台任务。
    async def test_closed_stream_aborts_session(self):
        calls = []

        # 创建 Session 后客户端断开；终止请求应带相同 Session ID。
        def handle(request):
            calls.append(request.url.path)
            return httpx.Response(200, json={"id": "ses_test"})

        manager = OpenCode()
        async with httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(handle)) as client:
            manager.client = client
            stream = manager.run(Path("/tmp/task"), "write code")
            await anext(stream)
            await stream.aclose()
        self.assertEqual(calls, ["/session", "/session/ses_test/abort"])
