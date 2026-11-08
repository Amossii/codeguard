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

    # 显式 scope 使用精确文件权限，嵌套文件可读，未列出的文件不会得到授权。
    async def test_explicit_nested_read_scope(self):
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
            stream = manager.run(Path("/tmp/task"), "test", "security-fixer",
                                 ["pkg/runner.py"], ["pkg/runner.py", "helper.py"])
            await anext(stream)
            await stream.aclose()
        reads = [item["pattern"] for item in bodies[0]["permission"]
                 if item["permission"] == "read" and item["action"] == "allow"]
        self.assertEqual(reads, ["task/pkg/runner.py", "task/helper.py"])
        edits = [item["pattern"] for item in bodies[0]["permission"]
                 if item["permission"] == "edit" and item["action"] == "allow"]
        self.assertEqual(edits, ["task/pkg/runner.py"])

    # 容器角色只允许固定测试命令；不能把 shell 的通配权限一起开放。
    async def test_container_role_has_only_fixed_test_command(self):
        bodies = []
        def handle(request):
            if request.url.path == "/path":
                return httpx.Response(200, json={"worktree": "/"})
            if request.url.path == "/session":
                bodies.append(json.loads(request.content))
                return httpx.Response(200, json={"id": "ses_test"})
            return httpx.Response(204)
        manager = OpenCode()
        manager.allow_test_command = True
        async with httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(handle)) as client:
            manager.client = client
            stream = manager.run(Path("/workspace"), "test", "test-writer", ["tests/*"], ["project/service.py", "tests/*"])
            await anext(stream)
            await stream.aclose()
        bash = [item for item in bodies[0]["permission"] if item["permission"] == "bash"]
        self.assertEqual(bash, [{"permission": "bash", "pattern": "codeguard-test", "action": "allow"}])
        self.assertIn({"permission": "edit", "pattern": "workspace/tests/*", "action": "allow"}, bodies[0]["permission"])

    # 允许常见单个 JSON 围栏，但错误或多个候选不能随意选一个当成结构化成功。
    async def test_structured_result_accepts_single_unambiguous_object(self):
        from app.opencode import structured_result
        result = structured_result({"text": "过程说明", "final_text": '完成。\n```json\n{"cases":["one"]}\n```'})
        self.assertEqual(result, {"cases": ["one"]})
        for text in ("not JSON", '```json\n{}\n```\n```json\n{}\n```', "[]"):
            with self.assertRaises(ValueError):
                structured_result({"text": text})

    # 输入：截断、空正文和模型错误；输出：可读诊断，不能用看似合法的片段绕过结束校验。
    async def test_structured_result_rejects_incomplete_model_response(self):
        from app.opencode import structured_result
        for result, message in [
            ({"text": "", "finish_reason": "length"}, "token 上限"),
            ({"text": '{"findings": []}', "finish_reason": "length"}, "token 上限"),
            ({"text": "", "finish_reason": "stop"}, "没有返回"),
            ({"text": "{}", "finish_reason": "tool-calls"}, "未正常完成"),
            ({"text": "", "model_error": {"name": "APIError"}}, "模型执行失败"),
        ]:
            with self.subTest(result=result), self.assertRaisesRegex(ValueError, message):
                structured_result(result)

    # 两个 Session 同时订阅同一上游，混合事件只能进入所属任务，均正常结束。
    async def test_concurrent_sessions_do_not_mix_events(self):
        import asyncio
        subscribed = 0
        both_ready = asyncio.Event()
        async def handle(request):
            nonlocal subscribed
            name = request.url.params["directory"].rsplit("/", 1)[-1]
            if request.url.path == "/session":
                return httpx.Response(200, json={"id": "ses_" + name})
            if request.url.path == "/event":
                subscribed += 1
                if subscribed == 2:
                    both_ready.set()
                await both_ready.wait()
                events = [
                    {"type": "message.part.delta", "properties": {"sessionID": "ses_a", "delta": "only-a"}},
                    {"type": "message.part.delta", "properties": {"sessionID": "ses_b", "delta": "only-b"}},
                    {"type": "session.status", "properties": {"sessionID": "ses_a", "status": {"type": "idle"}}},
                    {"type": "session.status", "properties": {"sessionID": "ses_b", "status": {"type": "idle"}}},
                ]
                return httpx.Response(200, text="".join("data: " + json.dumps(event) + "\n\n" for event in events))
            return httpx.Response(204)
        manager = OpenCode()
        async with httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(handle)) as client:
            manager.client = client
            async def consume(name):
                return "".join([frame async for frame in manager.run(Path("/tmp") / name, "test")])
            async with asyncio.timeout(5):
                first, second = await asyncio.gather(consume("a"), consume("b"))
        self.assertIn("only-a", first)
        self.assertNotIn("only-b", first)
        self.assertIn("only-b", second)
        self.assertNotIn("only-a", second)
        self.assertIn("event: done", first)
        self.assertIn("event: done", second)
