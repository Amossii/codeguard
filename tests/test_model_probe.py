"""模型探测使用模拟上游；验证真实请求格式和错误分类，不调用付费服务。"""

import json
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx

from app import main
from app.agent.model_probe import probe_model, resolve_probe
from app.state import StateStore


class ModelProbeTests(unittest.IsolatedAsyncioTestCase):
    # 输入三种协议；验证请求认证、路径及非空模型文本判定。
    async def test_protocols(self):
        cases = [
            ('openai-compatible', '/v1/chat/completions', {'choices': [{'message': {'content': 'OK'}}]}),
            ('openai-responses', '/v1/responses', {'output': [{'content': [{'type': 'output_text', 'text': 'OK'}]}]}),
            ('anthropic', '/v1/messages', {'content': [{'type': 'text', 'text': 'OK'}]}),
        ]
        for protocol, path, payload in cases:
            # 输入模拟请求；验证模型和凭据，仅在内存保留虚构密钥。
            def handle(request, path=path, protocol=protocol, payload=payload):
                self.assertEqual(request.url.path, path)
                self.assertEqual(json.loads(request.content)['model'], 'test-model')
                self.assertEqual(request.headers.get('x-api-key') if protocol == 'anthropic'
                                 else request.headers.get('authorization'), 'secret' if protocol == 'anthropic' else 'Bearer secret')
                return httpx.Response(200, json=payload)

            result = await probe_model({'base_url': 'https://example.com/v1', 'model_name': 'test-model',
                                        'api_type': protocol}, 'secret', None, transport=httpx.MockTransport(handle))
            self.assertTrue(result['available'], result)
            self.assertTrue(result['reachable'])
            self.assertNotIn('secret', json.dumps(result))

    # 输入上游拒绝、错误格式及网络失败；验证可达和可用是独立字段，错误正文不会泄露。
    async def test_failures(self):
        settings = {'base_url': 'https://example.com/v1', 'model_name': 'model', 'api_type': 'openai-compatible'}
        for status, payload, error in [(401, {'secret': 'secret'}, 'authentication_failed'),
                                       (402, {}, 'payment_required'), (429, {}, 'rate_limited'),
                                       (302, {}, 'upstream_http_error'), (200, {}, 'no_model_text'),
                                       (200, [], 'invalid_model_response')]:
            result = await probe_model(settings, 'secret', None,
                                       transport=httpx.MockTransport(lambda request, status=status, payload=payload: httpx.Response(status, json=payload)))
            self.assertTrue(result['reachable'])
            self.assertFalse(result['available'])
            self.assertEqual(result['error'], error)
            self.assertNotIn('secret', json.dumps(result))

        # 输入连接失败；不把尚未收到 HTTP 响应的请求认作可达。
        def fail(request):
            raise httpx.ConnectError('secret')

        result = await probe_model(settings, 'secret', None, transport=httpx.MockTransport(fail))
        self.assertFalse(result['reachable'])
        self.assertEqual(result['error'], 'connection_failed')

    # 输入继承的 Provider 配置；解析含斜杠名称和环境变量，不改变宿主机配置。
    async def test_inherited_config(self):
        runtime = {'config': {'model': 'relay/vendor/model', 'provider': {'relay': {
            'npm': '@ai-sdk/openai-compatible', 'options': {'baseURL': 'https://relay.example/v1',
                                                         'apiKey': '{env:PROBE_TEST_KEY}'}}}}, 'auth': None}
        with patch('app.agent.model_probe.capture_runtime', return_value=runtime), patch.dict(os.environ, {'PROBE_TEST_KEY': 'secret'}):
            settings, key = resolve_probe(None)
        self.assertEqual(settings['model_name'], 'vendor/model')
        self.assertEqual(key, 'secret')
        runtime['config']['model'] = ''
        with patch('app.agent.model_probe.capture_runtime', return_value=runtime), self.assertRaises(ValueError):
            resolve_probe(None)

    # 输入宿主机已有模型和 API 凭据；查询展开配置，无请求体测试复用同一模型且不泄密。
    async def test_inherited_settings_api(self):
        runtime = {'config': {'model': 'deepseek/deepseek-flash'},
                   'auth': {'deepseek': {'type': 'api', 'key': 'private-test-key'}}}
        with tempfile.TemporaryDirectory() as directory:
            store = StateStore(directory)
            manager = SimpleNamespace(proxy=SimpleNamespace(allowed=[]), proxy_url='http://proxy:80')
            with patch.object(main, 'store', store), patch.object(main, 'manager', manager), \
                    patch('app.agent.model_probe.capture_runtime', return_value=runtime), \
                    patch.object(main, 'probe_model', AsyncMock(return_value={'available': True})) as probe:
                async with httpx.AsyncClient(transport=httpx.ASGITransport(main.app), base_url='http://test') as client:
                    response = await client.get('/settings/model')
                    data = response.json()
                    self.assertEqual(data['source'], 'opencode')
                    self.assertEqual(data['settings']['model_name'], 'deepseek-flash')
                    self.assertEqual(data['settings']['base_url'], 'https://api.deepseek.com')
                    self.assertTrue(data['credential_configured'])
                    self.assertNotIn('private-test-key', response.text)
                    response = await client.post('/settings/model/test-current')
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertEqual(probe.await_args.args[0]['model_name'], 'deepseek-flash')
                    runtime['auth'] = None
                    with patch.dict(os.environ, {'DEEPSEEK_API_KEY': ''}):
                        data = (await client.get('/settings/model')).json()
                        self.assertEqual(data['settings']['model_name'], 'deepseek-flash')
                        self.assertFalse(data['credential_configured'])
                        self.assertEqual((await client.post('/settings/model/test-current')).status_code, 400)

    # 输入临时覆盖和默认设置；验证 API 不保存覆盖、代理未就绪时拒绝直连。
    async def test_api(self):
        settings = {'base_url': 'https://example.com/v1', 'model_name': 'test', 'env_key': 'PROBE_TEST_KEY'}
        with tempfile.TemporaryDirectory() as directory:
            store = StateStore(directory)
            manager = SimpleNamespace(proxy=SimpleNamespace(allowed=[]), proxy_url='http://proxy:80')
            with patch.object(main, 'store', store), patch.object(main, 'manager', manager), \
                    patch.dict(os.environ, {'PROBE_TEST_KEY': 'secret'}), \
                    patch.object(main, 'probe_model', AsyncMock(return_value={'available': True})) as probe:
                async with httpx.AsyncClient(transport=httpx.ASGITransport(main.app), base_url='http://test') as client:
                    response = await client.post('/settings/model/test', json=settings)
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertEqual(response.json()['source'], 'request')
                    self.assertIsNone(store.model_settings())
                    self.assertEqual(probe.await_args.args[2], 'http://proxy:80')
                    store.set_model_settings(settings)
                    self.assertEqual((await client.post('/settings/model/test')).json()['source'], 'codeguard')
                    manager.proxy_url = None
                    self.assertEqual((await client.post('/settings/model/test')).status_code, 503)
