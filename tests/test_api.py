"""任务 API：独立执行、查询、重连、取消与锁；不创建模型或 Docker。"""

import asyncio
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
import uvicorn

from app import main
from app.state import StateStore
from app.workflow.scheduling import TaskRegistry
from app.workflow.task_service import TaskService


class ControlledRunner:
    # 输入存储；用显式闸门控制后台工作流，仅用于验证任务生命周期。
    def __init__(self, store):
        self.store = store
        self.registry = TaskRegistry()
        self.started = asyncio.Event()
        self.finish = asyncio.Event()
        self.shutting_down = False

    def reserve(self, path):
        return self.registry.reserve(path)

    async def release(self, task_id):
        self.registry.release(task_id)

    # 输入任务参数；落盘生命周期事件，订阅者可以完全不消费。
    async def run(self, task_id, path, **kwargs):
        self.store.publish(task_id, 'task_status', {'status': 'running'})
        self.started.set()
        await self.finish.wait()
        self.store.publish(task_id, 'task_completed', {'status': 'completed', 'reason': 'passed'})
        if False:
            yield ''


class ApiTests(unittest.IsolatedAsyncioTestCase):
    # 输入临时目录；独立替换服务全局依赖，使用真实 SQLite、项目锁和 HTTP 路由。
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.store = StateStore(root / 'state')
        self.source = root / 'source'
        self.source.mkdir()
        (self.source / 'main.any').write_text('hello')
        self.runner = ControlledRunner(self.store)
        self.service = TaskService(self.runner, self.store)
        self.patches = [patch.object(main, 'store', self.store), patch.object(main, 'tasks', self.runner),
                        patch.object(main, 'service', self.service), patch.object(main, 'workspace', return_value=self.source)]
        for value in self.patches:
            value.start()
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(main.app), base_url='http://test')

    # 先中断后台任务并释放锁，再拆除临时依赖，防止泄漏至下一个测试。
    async def asyncTearDown(self):
        await self.service.close()
        await self.client.aclose()
        for value in reversed(self.patches):
            value.stop()
        self.temp.cleanup()

    # 创建返回 202；不订阅也持续执行，项目锁和容量一直保留到终态。
    async def test_detached_task_snapshot_and_lock(self):
        response = await self.client.post('/tasks', json={'directory': 'copy', 'project_key': 'stable'})
        self.assertEqual(response.status_code, 202, response.text)
        task_id = response.json()['task_id']
        await self.runner.started.wait()
        self.assertEqual((await self.client.get('/tasks/' + task_id)).json()['status'], 'running')
        duplicate = await self.client.post('/tasks', json={'directory': 'copy2', 'project_key': 'stable'})
        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual(self.runner.registry.status()['active_count'], 1)
        self.runner.finish.set()
        await self.service.jobs[task_id]
        await asyncio.sleep(0)
        self.assertEqual((await self.client.get('/tasks/' + task_id)).json()['status'], 'completed')
        self.assertEqual(self.runner.registry.status()['active_count'], 0)
        # 同项目可再次取得锁。
        with self.store.lock(self.store.progress(task_id)['project_id']):
            pass

    # 工作流保存报告后，真实完成回调的状态兜底不得覆盖 SQLite 中的路径。
    async def test_completion_callback_preserves_persisted_report(self):
        response = await self.client.post('/tasks', json={'directory': 'copy'})
        self.assertEqual(response.status_code, 202, response.text)
        task_id = response.json()['task_id']
        await self.runner.started.wait()
        project_id = self.store.progress(task_id)['project_id']
        report_path = str(Path(self.temp.name) / 'report.json')
        Path(report_path).write_text('{}')
        self.store.task(task_id, project_id, 'completed', report_path)
        job = self.service.jobs[task_id]
        self.runner.finish.set()
        await job
        await asyncio.sleep(0)
        with self.store.connect() as db:
            row = db.execute('SELECT state, report FROM tasks WHERE task_id=?', (task_id,)).fetchone()
            self.assertEqual(tuple(row), ('completed', report_path))
        self.assertNotIn(task_id, self.service.jobs)
        self.assertEqual(self.runner.registry.status()['active_count'], 0)
        with self.store.lock(project_id):
            pass

    # 关闭一个订阅生成器不改变后台任务；已读取序号后的事件可在完成后重放。
    async def test_subscriber_disconnect_and_replay(self):
        created = (await self.client.post('/tasks', json={'directory': 'copy'})).json()
        task_id = created['task_id']
        await self.runner.started.wait()
        response = await main.task_events(task_id, after=0, last_event_id=None)
        iterator = response.body_iterator
        first = await anext(iterator)
        self.assertTrue(first.startswith('id: 1\n'))
        await iterator.aclose()
        self.assertFalse(self.service.jobs[task_id].done())
        version = self.store.progress(task_id)['version']
        self.runner.finish.set()
        await self.service.jobs[task_id]
        replay = await self.client.get(created['events_url'], headers={'Last-Event-ID': str(version)})
        self.assertEqual(replay.status_code, 200)
        self.assertIn('event: task_completed', replay.text)
        self.assertNotIn('event: task_status', replay.text)
        ids = [int(line[4:]) for line in replay.text.splitlines() if line.startswith('id: ')]
        self.assertEqual(ids, [version + 1])
        for header in ('-1', 'invalid', '999999'):
            self.assertEqual((await self.client.get(created['events_url'], headers={'Last-Event-ID': header})).status_code, 400)

    # 显式取消可重复调用；任务尚未执行时也必须释放容量与项目锁。
    async def test_cancel_and_shutdown(self):
        created = (await self.client.post('/tasks', json={'directory': 'copy'})).json()
        task_id = created['task_id']
        job = self.service.jobs[task_id]
        for _ in range(2):
            self.assertEqual((await self.client.post(f'/tasks/{task_id}/cancel')).status_code, 202)
        await asyncio.gather(job, return_exceptions=True)
        await asyncio.sleep(0)
        self.assertEqual(self.store.progress(task_id)['status'], 'cancelled')
        self.assertEqual(self.runner.registry.status()['active_count'], 0)
        created = (await self.client.post('/tasks', json={'directory': 'copy'})).json()
        await self.runner.started.wait()
        await self.service.close()
        self.assertEqual(self.store.progress(created['task_id'])['status'], 'interrupted')

    # 参数校验、旧接口删除与不存在的资源不能触发任务。
    async def test_validation_and_removed_endpoint(self):
        for payload in ({}, {'directory': 'x', 'repository_url': 'https://github.com/x/y'},
                        {'repository_url': 'file:///tmp/repo'}, {'repository_url': 'https://token@github.com/x/y'},
                        {'directory': 'x', 'delivery': 'main'},
                        {'repository_url': 'git@github.com:owner/repo.git', 'delivery': 'force'}):
            self.assertEqual((await self.client.post('/tasks', json=payload)).status_code, 422)
        self.assertIn((await self.client.post('/tasks/run', json={'directory': 'x'})).status_code, (404, 405))
        for suffix in ('', '/events', '/report.json'):
            self.assertEqual((await self.client.get('/tasks/missing' + suffix)).status_code, 404)
        self.assertEqual((await self.client.post('/tasks/missing/cancel')).status_code, 404)

    # SSH 请求参数进入新接口，交付模式保持原含义。
    async def test_remote_modes(self):
        for mode in ('branch', 'main', 'patch'):
            response = await self.client.post('/tasks', json={
                'repository_url': f'git@github.com:owner/{mode}.git', 'base_branch': 'master', 'delivery': mode})
            self.assertEqual(response.status_code, 202, response.text)

    # 准入后存储失败也必须释放锁和容量，不能留下永远 busy 的项目。
    async def test_admission_storage_failure_releases_resources(self):
        with patch.object(self.store, 'interrupt_stale_tasks', side_effect=OSError('storage unavailable')):
            response = await self.client.post('/tasks', json={'directory': 'copy'})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.runner.registry.status()['active_count'], 0)
        self.assertEqual(self.service.jobs, {})

    # 真实 TCP/Uvicorn 验证浏览器关闭 SSE 后后台任务继续；不使用模型或 Docker。
    async def test_real_http_disconnect_does_not_cancel_task(self):
        sock = socket.socket()
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(main.app, host='127.0.0.1', port=port, lifespan='off',
                                               ws='none', access_log=False, log_level='critical'))
        server_job = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(5):
                while not server.started:
                    await asyncio.sleep(0.01)
            async with httpx.AsyncClient(base_url=f'http://127.0.0.1:{port}', trust_env=False) as client:
                created = (await client.post('/tasks', json={'directory': 'copy'})).json()
                task_id = created['task_id']
                await self.runner.started.wait()
                async with client.stream('GET', created['events_url']) as response:
                    async for line in response.aiter_lines():
                        if line.startswith('data: '):
                            break
                await asyncio.sleep(0.05)
                self.assertFalse(self.service.jobs[task_id].done())
                self.assertEqual((await client.get(created['status_url'])).json()['status'], 'running')
                self.runner.finish.set()
                await self.service.jobs[task_id]
                self.assertEqual((await client.get(created['status_url'])).json()['status'], 'completed')
        finally:
            server.should_exit = True
            await asyncio.wait_for(server_job, 5)
            sock.close()

    # 只提供已保存产物，缺少摘要直接返回 404，不从旧报告派生兼容视图。
    async def test_saved_summary_artifacts_only(self):
        with tempfile.TemporaryDirectory() as directory:
            artifacts = Path(directory)
            task_id = 'a' * 32
            folder = artifacts / task_id
            folder.mkdir()
            (folder / 'report.json').write_text('{"state":"failed"}')
            with patch.object(main, 'ARTIFACTS', artifacts):
                self.assertEqual((await self.client.get(f'/tasks/{task_id}/summary.json')).status_code, 404)
                (folder / 'summary.md').write_text('# 已保存的简洁报告\n')
                self.assertEqual((await self.client.get(f'/tasks/{task_id}/summary.md')).text, '# 已保存的简洁报告\n')
                self.assertEqual((await self.client.get(f'/tasks/{task_id}/raw-opencode.jsonl')).status_code, 404)
                self.assertEqual((await self.client.get(f'/tasks/{task_id}/verification.json')).status_code, 404)

    # 新布局沿用原下载 URL；优先新文件，回退旧文件，内部日志仍不公开。
    async def test_classified_artifacts_keep_download_urls(self):
        with tempfile.TemporaryDirectory() as directory:
            artifacts = Path(directory)
            task_id = 'b' * 32
            folder = artifacts / task_id
            for group in ('results', 'requirements', 'workspace', 'execution'):
                (folder / group).mkdir(parents=True)
            names = {'report.json': 'results', 'report.md': 'results',
                     'summary.json': 'results', 'summary.md': 'results',
                     'changes.diff': 'results', 'delivery-files.json': 'workspace',
                     'original-requirements.md': 'requirements'}
            with patch.object(main, 'ARTIFACTS', artifacts):
                for name, group in names.items():
                    with self.subTest(name=name):
                        current = folder / group / name
                        current.write_text('new artifact')
                        (folder / name).write_text('legacy artifact')
                        url = f'/tasks/{task_id}/{name}'
                        self.assertEqual((await self.client.get(url)).text, 'new artifact')
                        current.unlink()
                        self.assertEqual((await self.client.get(url)).text, 'legacy artifact')
                (folder / 'execution/raw-opencode.jsonl').write_text('private')
                self.assertEqual((await self.client.get(f'/tasks/{task_id}/raw-opencode.jsonl')).status_code, 404)

    # 回答只能提交到活跃任务的待答问题；重复提交、越界选项、终态和空白均拒绝。
    async def test_interaction_reply_api(self):
        created = (await self.client.post('/tasks', json={'directory': 'copy', 'interactive': True})).json()
        task_id = created['task_id']
        await self.runner.started.wait()
        self.store.publish(task_id, 'interaction_requested', {'interaction_id': 'que_1', 'questions': [{
            'question': '选择规则', 'options': [{'label': '第一个'}], 'allow_custom': True}]})
        url = f'/tasks/{task_id}/interactions/que_1/reply'
        self.assertEqual((await self.client.post(url, json={'answers': [{'custom_text': ' '}]})).status_code, 422)
        self.assertEqual((await self.client.post(url, json={'answers': [{'option_id': 99}]})).status_code, 409)
        response = await self.client.post(url, json={'answers': [{'custom_text': '最后一个'}]})
        self.assertEqual(response.status_code, 202, response.text)
        self.assertEqual(response.json()['data']['answers'], [['最后一个']])
        self.assertEqual((await self.client.post(url, json={'answers': [{'option_id': 0}]})).status_code, 409)
        self.runner.finish.set()
        await self.service.jobs[task_id]
        self.assertEqual((await self.client.post(url, json={'answers': [{'option_id': 0}]})).status_code, 409)
