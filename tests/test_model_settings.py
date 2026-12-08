"""模型配置：真实 SQLite/HTTP API，容器及模型服务使用替身，不消费外部 API。"""

import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
from pydantic import ValidationError

from app import main
from app.agent.model_settings import ModelSettings, capture_runtime
from app.sandbox.containers import SandboxManager
from app.state import StateStore


class ModelSettingsTests(unittest.IsolatedAsyncioTestCase):
    # 输入用户设置；验证协议映射、含斜杠模型名及凭据快照，不继承其他 Provider。
    async def test_runtime_protocols_and_validation(self):
        settings = {'base_url': 'https://relay.example/v1/', 'model_name': 'vendor/model', 'env_key': 'RELAY_KEY'}
        with patch.dict(os.environ, {'RELAY_KEY': 'test-secret'}):
            for protocol, package in [('openai-compatible', '@ai-sdk/openai-compatible'),
                                      ('openai-responses', '@ai-sdk/openai'), ('anthropic', '@ai-sdk/anthropic')]:
                selected = ModelSettings(**settings, api_type=protocol)
                runtime = capture_runtime(selected.model_dump())
                provider = runtime['config']['provider']['codeguard-custom']
                self.assertEqual(provider['npm'], package)
                self.assertEqual(provider['options'], {'baseURL': 'https://relay.example/v1', 'apiKey': 'test-secret'})
                self.assertEqual(runtime['config']['model'], 'codeguard-custom/vendor/model')
                self.assertEqual(runtime['config']['small_model'], runtime['config']['model'])
                self.assertIsNone(runtime['auth'])
            for field, value in [('base_url', 'https://user:secret@relay.example/v1'),
                                 ('base_url', 'https://relay.example/v1?key=secret'),
                                 ('base_url', 'http://relay.example:8080/v1'),
                                 ('base_url', 'file:///etc/passwd'), ('env_key', 'BAD-NAME'),
                                 ('model_name', '{env:RELAY_KEY}'), ('api_type', 'unknown')]:
                with self.subTest(field=field, value=value), self.assertRaises(ValidationError):
                    ModelSettings.model_validate({**settings, field: value})
        with patch.dict(os.environ, {'RELAY_KEY': ''}), self.assertRaisesRegex(ValueError, 'RELAY_KEY'):
            capture_runtime(settings)

    # 输入 HTTP 请求；验证持久化、错误状态、重置及响应和数据库不含实际密钥。
    async def test_settings_api(self):
        with tempfile.TemporaryDirectory() as directory:
            store = StateStore(directory)
            settings = {'base_url': 'https://relay.example/v1', 'model_name': 'model-a', 'env_key': 'RELAY_KEY'}
            with patch.object(main, 'store', store), patch.dict(os.environ, {'RELAY_KEY': 'test-secret'}):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(main.app), base_url='http://test') as client:
                    self.assertEqual((await client.get('/settings/model')).json()['source'], 'opencode')
                    response = await client.put('/settings/model', json=settings)
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertNotIn('test-secret', response.text)
                    self.assertTrue(response.json()['credential_configured'])
                    self.assertEqual(StateStore(directory).model_settings()['model_name'], 'model-a')
                    invalid = await client.put('/settings/model', json={**settings, 'env_key': 'UNSET_KEY_FOR_TEST'})
                    self.assertEqual(invalid.status_code, 400)
                    self.assertEqual((await client.put('/settings/model', json={**settings, 'api_key': 'secret'})).status_code, 422)
                    self.assertEqual(store.model_settings()['model_name'], 'model-a')
                    self.assertNotIn('test-secret', (Path(directory) / 'projects.sqlite3').read_bytes().decode(errors='ignore'))
                    response = await client.delete('/settings/model')
                    self.assertEqual(response.json()['source'], 'opencode')
                    self.assertIsNone(StateStore(directory).model_settings())

    # 输入一次任务和其后的默认配置切换；验证任务参数已固定，同时支持单次覆盖及准入前错误。
    async def test_task_snapshot_and_override(self):
        with tempfile.TemporaryDirectory() as directory:
            store = StateStore(Path(directory) / 'state')
            settings = ModelSettings(base_url='https://relay.example/v1', model_name='first', env_key='RELAY_KEY').model_dump()
            store.set_model_settings(settings)
            captured = []
            runner = SimpleNamespace(reserve=lambda path: 'a' * 32, release=AsyncMock())

            # 输入已准入任务；记录私有参数后立即释放锁，模拟任务接收边界。
            def start(task_id, project_id, lock, path, **kwargs):
                captured.append(kwargs['model_runtime'])
                lock.__exit__(None, None, None)
                return {'status': 'accepted'}

            with patch.object(main, 'store', store), patch.object(main, 'tasks', runner), \
                    patch.object(main, 'service', SimpleNamespace(start=start)), \
                    patch.object(main, 'workspace', return_value=Path(directory)), patch.object(main, 'snapshot'), \
                    patch.dict(os.environ, {'RELAY_KEY': 'first-secret'}):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(main.app), base_url='http://test') as client:
                    response = await client.post('/tasks', json={'directory': 'test'})
                    self.assertEqual(response.status_code, 202, response.text)
                    store.set_model_settings({**settings, 'model_name': 'second'})
                    os.environ['RELAY_KEY'] = 'second-secret'
                    self.assertEqual(captured[0]['settings']['model_name'], 'first')
                    self.assertEqual(captured[0]['config']['provider']['codeguard-custom']['options']['apiKey'], 'first-secret')
                    response = await client.post('/tasks', json={'directory': 'test', 'model': {**settings, 'model_name': 'override'}})
                    self.assertEqual(response.status_code, 202)
                    self.assertEqual(captured[1]['settings']['model_name'], 'override')
                    self.assertEqual(store.model_settings()['model_name'], 'second')
                    os.environ['RELAY_KEY'] = ''
                    self.assertEqual((await client.post('/tasks', json={'directory': 'test'})).status_code, 400)
                    self.assertEqual(len(captured), 2)

    # 输入固定快照；验证多次连接始终注入同一模型/密钥，放行中转域名且不修改快照。
    async def test_container_reconnect_uses_frozen_runtime(self):
        with tempfile.TemporaryDirectory() as directory:
            store = StateStore(directory)
            store.register('project', 'project')
            store.update('project', container_id='container')
            manager = SandboxManager(store)
            manager.proxy = SimpleNamespace(allowed=['api.openai.com'])
            manager.proxy_url = 'http://proxy:80'
            with patch.dict(os.environ, {'RELAY_KEY': 'first-secret'}):
                runtime = capture_runtime({'base_url': 'https://relay.example/v1', 'model_name': 'first', 'env_key': 'RELAY_KEY'})
            original = json.dumps(runtime)
            put = AsyncMock()
            state = {'NetworkSettings': {'Networks': {manager.network: {'IPAddress': '172.18.0.2'}}}}
            with patch.object(manager, 'get_or_create_project_container', AsyncMock()), \
                    patch.object(manager, 'exec', AsyncMock()), patch.object(manager, 'checked', AsyncMock()), \
                    patch.object(manager, 'put', put), patch.object(manager, 'inspect', AsyncMock(return_value=state)), \
                    patch('app.sandbox.containers.docker', AsyncMock()), patch('app.sandbox.containers.OpenCode') as adapter:
                adapter.return_value = SimpleNamespace(connect=AsyncMock(), stop=AsyncMock())
                for _ in range(2):
                    await manager.connect('project', model_runtime=runtime)
            payloads = [json.loads(call.args[2]) for call in put.await_args_list if call.args[1].endswith('runtime.json')]
            self.assertEqual(len(payloads), 2)
            for payload in payloads:
                self.assertEqual(payload['config']['model'], 'codeguard-custom/first')
                self.assertEqual(payload['config']['provider']['codeguard-custom']['options']['apiKey'], 'first-secret')
            self.assertEqual(json.dumps(runtime), original)
            self.assertEqual(manager.proxy.allowed.count('relay.example'), 1)

    # 输入默认与覆盖配置；任务执行器持久化公开选择，执行期间切换默认不改变已保存快照。
    async def test_service_persists_only_public_selection(self):
        from app.workflow.task_service import TaskService
        with tempfile.TemporaryDirectory() as directory:
            store = StateStore(directory)
            store.register('project', 'project')
            gate = asyncio.Event()

            # 输入任务；等待测试闸门，然后发布正常终态以释放项目锁。
            async def run(task_id, path, **kwargs):
                await gate.wait()
                store.publish(task_id, 'task_completed', {'status': 'completed'})
                if False:
                    yield ''

            service = TaskService(SimpleNamespace(run=run, registry=SimpleNamespace(release=lambda task_id: None)), store)
            settings = ModelSettings(base_url='https://relay.example/v1', model_name='first', env_key='RELAY_KEY').model_dump()
            with patch.dict(os.environ, {'RELAY_KEY': 'test-secret'}):
                runtime = capture_runtime(settings)
            lock = store.lock('project')
            lock.__enter__()
            current = service.start('task', 'project', lock, None, model_runtime=runtime)
            self.assertEqual(current['model'], settings)
            self.assertNotIn('test-secret', json.dumps(current))
            gate.set()
            await service.jobs['task']
            await asyncio.sleep(0)
            self.assertEqual(store.progress('task')['model'], settings)
