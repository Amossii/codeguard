"""出口白名单和 DNS 私网防护；不发起外网连接。"""
import unittest
from unittest.mock import AsyncMock, patch

from app.sandbox.network import EgressProxy


class NetworkTests(unittest.IsolatedAsyncioTestCase):
    # 未授权域名、任意端口、白名单域名解析至私网均拒绝。
    async def test_egress_policy(self):
        proxy = EgressProxy('127.0.0.1', 'example.org')
        for host, port in [('evil.org', 443), ('example.org', 22)]:
            with self.assertRaises(ValueError):
                await proxy.resolve(host, port)
        loop = __import__('asyncio').get_running_loop()
        with patch.object(loop, 'getaddrinfo', AsyncMock(return_value=[(2, 1, 6, '', ('127.0.0.1', 443))])):
            with self.assertRaises(ValueError):
                await proxy.resolve('example.org', 443)
        with patch.object(loop, 'getaddrinfo', AsyncMock(return_value=[(2, 1, 6, '', ('8.8.8.8', 443))])):
            self.assertEqual(await proxy.resolve('example.org', 443), '8.8.8.8')
