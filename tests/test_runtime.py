"""真实子进程的退出码、超时及有界输出，避免以替身漏掉后端资源问题。"""

import asyncio
import sys
import unittest

from app.sandbox.runtime import command


class RuntimeTests(unittest.IsolatedAsyncioTestCase):
    # 输入分别写入 stdout/stderr 的失败命令；输出真实退出码和两路日志。
    async def test_nonzero_exit_preserves_both_streams(self):
        result = await command([sys.executable, '-c',
                                'import sys; print("out"); print("err", file=sys.stderr); sys.exit(7)'])
        self.assertEqual(result['exit_code'], 7)
        self.assertEqual(result['stdout'], 'out\n')
        self.assertEqual(result['stderr'], 'err\n')

    # 输入长时间休眠进程；输出超时异常，外层限时防止清理路径永久阻塞。
    async def test_timeout_terminates_without_hanging(self):
        async with asyncio.timeout(5):
            with self.assertRaises(TimeoutError):
                await command([sys.executable, '-c', 'import time; time.sleep(60)'], timeout=0.1)

    # 输入超出单路预算的输出；输出明确异常，不能截断后仍声称执行成功。
    async def test_excessive_output_is_rejected(self):
        async with asyncio.timeout(5):
            with self.assertRaisesRegex(RuntimeError, '日志预算'):
                await command([sys.executable, '-c', 'print("x" * 100000)'], limit=1024)
