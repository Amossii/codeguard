"""真实 SQLite 与异步 HTTP 替身验证提问、重连、回传和取消，不调用付费模型。"""

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import httpx

from app.agent.interactions import handle_question
from app.state import StateStore
from app.workflow.task_events import TaskProgress


class InteractionTests(unittest.IsolatedAsyncioTestCase):
    # 输入临时路径；创建独立持久状态及模拟原生提问，隔离任务与测试。
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.store = StateStore(root / 'state')
        self.progress = TaskProgress(self.store, 'task', 'project', root)
        self.properties = {'id': 'que_1', 'sessionID': 'ses_1', 'questions': [{
            'header': '查找规则', 'question': '重复值返回哪个位置？',
            'options': [{'label': '任意位置', 'description': '返回任意匹配'},
                        {'label': '第一个位置', 'description': '返回左边界'}]}]}

    # 输入模拟原生问题；等待真实持久化事件出现，测试无需猜测模型响应时间。
    async def wait_pending(self):
        async with asyncio.timeout(2):
            while 'que_1' not in self.store.progress('task')['interactions']:
                await asyncio.sleep(0)

    # 问题落盘后重开存储仍能查询；选项/自定义均回到所属会话，完成后不重复回传。
    async def test_choice_and_custom_resume(self):
        for answer, expected in [({'option_id': 1}, '第一个位置'), ({'custom_text': '返回最后一个位置'}, '返回最后一个位置')]:
            with self.subTest(answer=answer):
                identifier = 'que_' + str(len(self.store.events('task')))
                properties = {**self.properties, 'id': identifier}
                calls = []

                # 输入回传请求；记录真实序列化结果并模拟 OpenCode 接受答案。
                def handle(request, calls=calls):
                    calls.append(request)
                    return httpx.Response(200, json=True)

                async with httpx.AsyncClient(base_url='http://opencode', transport=httpx.MockTransport(handle)) as http:
                    client = SimpleNamespace(client=http)
                    task = asyncio.create_task(handle_question(self.progress, properties, client, '/projects/source'))
                    try:
                        async with asyncio.timeout(2):
                            while identifier not in self.store.progress('task')['interactions']:
                                await asyncio.sleep(0)
                        restored = StateStore(self.store.root)
                        self.assertEqual(restored.progress('task')['status'], 'waiting_input')
                        self.assertFalse(task.done())
                        restored.publish('task', 'interaction_answered', {'interaction_id': identifier, 'answers': [answer]})
                        with self.assertRaises(ValueError):
                            restored.publish('task', 'interaction_answered', {'interaction_id': identifier, 'answers': [answer]})
                        await asyncio.wait_for(task, 2)
                        self.assertEqual(self.store.progress('task')['status'], 'running')
                        self.assertEqual(calls[0].url.path, f'/question/{identifier}/reply')
                        self.assertEqual(calls[0].url.params['directory'], '/projects/source')
                        self.assertEqual(json.loads(calls[0].content), {'answers': [[expected]]})
                        await handle_question(self.progress, properties, client, '/projects/source')
                        self.assertEqual(len(calls), 1)
                    finally:
                        task.cancel()
                        await asyncio.gather(task, return_exceptions=True)

    # 取消等待不会发送默认答案；终态使待答问题失效，迟到答案不能恢复任务。
    async def test_cancel_waiting(self):
        async with httpx.AsyncClient(base_url='http://opencode', transport=httpx.MockTransport(lambda r: self.fail('不应回传'))) as http:
            task = asyncio.create_task(handle_question(self.progress, self.properties, SimpleNamespace(client=http), '/source'))
            await self.wait_pending()
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.store.publish('task', 'task_completed', {'status': 'cancelled'})
            self.assertEqual(self.store.progress('task')['interactions']['que_1']['status'], 'interrupted')
            with self.assertRaises(ValueError):
                self.store.publish('task', 'interaction_answered', {'interaction_id': 'que_1', 'answers': [{'option_id': 0}]})

    # 无效答案在事务内拒绝，事件版本及 pending 状态均不能变化。
    async def test_invalid_answers_are_atomic(self):
        question = {**self.properties['questions'][0], 'allow_custom': False}
        self.store.publish('task', 'interaction_requested', {'interaction_id': 'que_1', 'questions': [question]})
        version = self.store.progress('task')['version']
        for answers in [[], [{'option_id': 99}], [{'custom_text': '自定义'}], [{'option_id': 0, 'custom_text': '冲突'}], [{'custom_text': ' '}]]:
            with self.assertRaises(ValueError):
                self.store.publish('task', 'interaction_answered', {'interaction_id': 'que_1', 'answers': answers})
            self.assertEqual(self.store.progress('task')['version'], version)
            self.assertEqual(self.store.progress('task')['interactions']['que_1']['status'], 'pending')

    # 等待沿用调用方预算；超时后关闭角色会使问题失效，下一次调用不再等待旧答案。
    async def test_timeout_closes_role_interaction(self):
        async with httpx.AsyncClient(base_url='http://opencode', transport=httpx.MockTransport(lambda r: self.fail('不应回传'))) as http:
            with self.assertRaises(TimeoutError):
                async with asyncio.timeout(0.05):
                    await handle_question(self.progress, self.properties, SimpleNamespace(client=http), '/source')
            self.progress.finish_turn()
            current = self.store.progress('task')
            self.assertEqual(current['status'], 'running')
            self.assertEqual(current['interactions']['que_1']['status'], 'interrupted')
            with self.assertRaises(ValueError):
                self.store.publish('task', 'interaction_answered', {'interaction_id': 'que_1', 'answers': [{'option_id': 0}]})
