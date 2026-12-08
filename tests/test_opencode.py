"""使用假 HTTP 上游验证事件顺序、过滤和中断，无需调用付费模型。"""

import json
import unittest
from pathlib import Path

import httpx

from app.agent.opencode import OpenCode


class StreamTests(unittest.IsolatedAsyncioTestCase):
    # 会话仅开放当前源码目录的编辑，交互开关明确控制 question 权限。
    async def test_workspace_permissions(self):
        bodies = []
        def handle(request):
            if request.url.path == '/path':
                return httpx.Response(200, json={'worktree': '/tmp'})
            if request.url.path == '/session':
                bodies.append(json.loads(request.content))
                return httpx.Response(200, json={'id': 'ses_test'})
            return httpx.Response(204)
        manager = OpenCode()
        async with httpx.AsyncClient(base_url='http://test', transport=httpx.MockTransport(handle)) as client:
            manager.client = client
            for interactive in (False, True):
                stream = manager.run(Path('/tmp/task'), 'test', interactive=interactive)
                await anext(stream)
                await stream.aclose()
        self.assertEqual(bodies[0]['permission'][-1], {'permission': 'edit', 'pattern': 'task/*', 'action': 'allow'})
        for body, action in zip(bodies, ('deny', 'allow'), strict=True):
            self.assertIn({'permission': 'question', 'pattern': '*', 'action': action}, body['permission'])

    # 输入：模拟上游事件；输出：客户端 SSE；验证订阅先于任务提交及跨 Session 过滤。
    async def test_subscribe_before_prompt_and_filter_events(self):
        calls = []
        events = [
            {"type": "message.part.delta", "properties": {"sessionID": "other", "delta": "hidden"}},
            {"type": "message.part.delta", "properties": {"sessionID": "ses_test", "delta": "hello"}},
            {"type": "message.part.updated", "properties": {"part": {"sessionID": "ses_test", "type": "tool", "id": "part"}}},
            {"type": "session.status", "properties": {"sessionID": "ses_test", "status": {"type": "idle"}}},
        ]

        # 根据请求路径返回可控响应，记录上游调用顺序。
        def handle(request):
            calls.append(request.url.path)
            if request.url.path == "/path":
                return httpx.Response(200, json={"worktree": "/tmp"})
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
        self.assertEqual(calls, ["/path", "/session", "/event", "/session/ses_test/prompt_async"])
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
            if request.url.path == "/path":
                return httpx.Response(200, json={"worktree": "/tmp"})
            return httpx.Response(200, json={"id": "ses_test"})

        manager = OpenCode()
        async with httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(handle)) as client:
            manager.client = client
            stream = manager.run(Path("/tmp/task"), "write code")
            await anext(stream)
            await stream.aclose()
        self.assertEqual(calls, ["/path", "/session", "/session/ses_test/abort"])

    # 仅接受协议要求的 JSON 对象，不从正文或 Markdown 围栏提取兼容结果。
    async def test_structured_result_requires_json_object(self):
        from app.agent.opencode import structured_result
        result = structured_result({"text": "过程说明", "final_text": '{"cases":["one"]}'})
        self.assertEqual(result, {"cases": ["one"]})
        for text in ('```json\n{}\n```', "not JSON", '```json\n{}\n```\n```json\n{}\n```', "[]"):
            with self.assertRaises(ValueError):
                structured_result({"text": text})

    # 输入：截断、空正文和模型错误；输出：可读诊断，不能用看似合法的片段绕过结束校验。
    async def test_structured_result_rejects_incomplete_model_response(self):
        from app.agent.opencode import structured_result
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
            if request.url.path == "/path":
                return httpx.Response(200, json={"worktree": "/tmp"})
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

    # 两次提交使用同一 Session；续跑不再创建 Session，取消仍终止该 Session。
    async def test_resume_existing_session(self):
        calls = []
        def handle(request):
            calls.append(request.url.path)
            if request.url.path == '/path':
                return httpx.Response(200, json={'worktree': '/tmp'})
            if request.url.path == '/session':
                return httpx.Response(200, json={'id': 'ses_shared'})
            if request.url.path == '/event':
                event = {'type': 'session.idle', 'properties': {'sessionID': 'ses_shared'}}
                return httpx.Response(200, text='data: ' + json.dumps(event) + '\n\n')
            return httpx.Response(204)
        manager = OpenCode()
        async with httpx.AsyncClient(base_url='http://test', transport=httpx.MockTransport(handle)) as client:
            manager.client = client
            for session in (None, 'ses_shared'):
                frames = [frame async for frame in manager.run(Path('/tmp/task'), 'continue', session_id=session)]
                self.assertIn('event: done', frames[-1])
            stream = manager.run(Path('/tmp/task'), 'continue', session_id='ses_shared')
            await anext(stream)
            await stream.aclose()
        self.assertEqual(calls.count('/session'), 1)
        self.assertEqual(calls.count('/session/ses_shared/prompt_async'), 2)
        self.assertEqual(calls[-1], '/session/ses_shared/abort')
