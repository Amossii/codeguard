"""保留真实工具记录，不根据日志替 Agent 作工程裁决。"""
import unittest

from app.agent.opencode import sse
from app.reports.tool_log import collect_command


class ToolLogTests(unittest.TestCase):
    # 输入 Bash 原始事件；输出供收集器消费的 SSE。
    def frame(self, exit_code, status='completed', output='log'):
        return sse('message.part.updated', {'properties': {'part': {
            'type': 'tool', 'tool': 'bash', 'callID': 'call', 'state': {
                'status': status, 'input': {'command': 'test-runner', 'workdir': '/source'},
                'metadata': {'exit': exit_code}, 'output': output}}}})

    def test_failed_command_is_recorded(self):
        calls = {}
        collect_command(self.frame(1), calls)
        self.assertEqual(calls['call']['exit_code'], 1)
        self.assertEqual(calls['call']['command'], 'test-runner')

    def test_unknown_exit_is_not_fabricated(self):
        for value in (None, True, '0'):
            calls = {}
            collect_command(self.frame(value), calls)
            self.assertIsNone(calls['call']['exit_code'])

    def test_running_ignored_and_large_output_bounded(self):
        calls = {}
        collect_command(self.frame(0, status='running'), calls)
        self.assertEqual(calls, {})
        collect_command(self.frame(0, output='x' * 300000), calls)
        self.assertTrue(calls['call']['output_truncated'])
        self.assertEqual(len(calls['call']['output']), 262144)
