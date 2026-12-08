"""终端展示平台状态和执行命令，不显示原始文字、补丁或模型 JSON。"""

import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from unittest.mock import patch

import httpx

from app.agent.opencode import sse
from app.stream_output import Output, main, terminal_answer


class OutputTests(unittest.TestCase):
    # 工具和后端验证均通过 display 展示实际命令，不展开命令执行输出。
    def test_command_operation_display(self):
        output = Output()
        stream = StringIO()
        with redirect_stdout(stream):
            for display in ('正在执行命令：python -m pytest -q', '执行静态检查：python -m compileall src'):
                output.show('tool_started', {'data': {'display': display}})
        self.assertIn('正在执行命令：python -m pytest -q', stream.getvalue())
        self.assertIn('执行静态检查：python -m compileall src', stream.getvalue())

    # 输入已验证摘要和真正终态；中间事件不使终端提前结束，SSE id 与心跳不会显示。
    def test_summary_and_final_status(self):
        frames = ': heartbeat\n\nid: 1\n' + sse('validation_result', {'data': {
            'environment': 'ready', 'static': 'not_run', 'tests': 'passed'}})
        frames += 'id: 2\n' + sse('task_completed', {'data': {
            'status': 'completed', 'reason': 'passed', 'report_url': '/tasks/id/report.json'}})
        stream = StringIO()
        with patch('sys.stdin', StringIO(frames)), redirect_stdout(stream):
            self.assertEqual(main(), 0)
        self.assertIn('测试：passed', stream.getvalue())
        self.assertIn('报告：/tasks/id/report.json', stream.getvalue())
        self.assertNotIn('id: ', stream.getvalue())

    # 原始事件即使误入终端也不能被打印；正文、编辑输入、命令和 Diff 均忽略。
    def test_raw_events_are_ignored(self):
        output = Output()
        stream = StringIO()
        with redirect_stdout(stream):
            for kind in ('message.part.delta', 'message.part.updated', 'session', 'raw_log', 'done'):
                output.show(kind, {'data': {'content': 'SECRET CODE'}, 'properties': {'delta': 'SECRET CODE'}})
        self.assertEqual(stream.getvalue(), '')
        self.assertFalse(output.done)

    # 检测成功但交付失败，终端仍返回非零并提示人工处理。
    def test_delivery_failure_and_stopped_task(self):
        for status in ('completed', 'stopped', 'interrupted', 'cancelled'):
            frames = sse('task_completed', {'data': {'status': status, 'reason': 'delivery_failed',
                'attention': {'required': True, 'message': '处理认证后重新提交'}, 'detection_current': False}})
            stream = StringIO()
            with patch('sys.stdin', StringIO(frames)), redirect_stdout(stream):
                self.assertEqual(main(), 1)
            self.assertIn('处理认证后重新提交', stream.getvalue())

    # 订阅中断与任务失败分开表达；连接 EOF 不代表任务结束。
    def test_disconnected_subscription(self):
        stream = StringIO()
        with patch('sys.stdin', StringIO('')), redirect_stderr(stream):
            self.assertEqual(main(), 1)
        self.assertIn('后台任务不会因此取消', stream.getvalue())

    # 新任务优先显示简洁报告，原有完整报告链接继续可见。
    def test_simple_and_full_report_links(self):
        output = Output()
        stream = StringIO()
        with redirect_stdout(stream):
            output.show('task_completed', {'data': {'status': 'completed',
                'summary_markdown_url': '/tasks/id/summary.md', 'report_url': '/tasks/id/report.json'}})
        self.assertIn('简洁报告：/tasks/id/summary.md', stream.getvalue())
        self.assertIn('完整报告：/tasks/id/report.json', stream.getvalue())

    # 结构化问题展示选项和自定义入口；只有显式启用的回调会读取终端。
    def test_question_display_and_callback(self):
        received = []
        output = Output(received.append)
        data = {'interaction_id': 'que_1', 'questions': [{'question': '如何处理重复值？',
                'options': [{'label': '第一个', 'description': '左边界'}], 'allow_custom': True}]}
        stream = StringIO()
        with redirect_stdout(stream):
            output.show('interaction_requested', {'data': data})
            output.show('interaction_resolved', {'data': {'interaction_id': 'que_1'}})
        self.assertEqual(received, [data])
        self.assertIn('1. 第一个', stream.getvalue())
        self.assertIn('自定义', stream.getvalue())
        self.assertIn('继续执行', stream.getvalue())


    # SSE 使用 stdin 时答案仍从控制终端读取；错误编号可重试，自定义内容完整回传。
    def test_terminal_custom_answer(self):
        calls = []

        # 输入提交请求；记录答案 JSON，模拟后端接收，避免依赖网络服务。
        def handle(request):
            calls.append(request)
            return httpx.Response(202, json={})

        client = httpx.Client(base_url='http://test', transport=httpx.MockTransport(handle))
        question = {'interaction_id': 'que_1', 'questions': [{'question': '重复值？',
                    'options': [{'label': '任意'}], 'allow_custom': True}]}
        with patch('builtins.open', return_value=StringIO('9\nc\n返回最后一个位置\n')), \
                patch('app.stream_output.httpx.Client', return_value=client), redirect_stderr(StringIO()):
            terminal_answer('http://test', 'task', question)
        self.assertEqual(calls[0].url.path, '/tasks/task/interactions/que_1/reply')
        self.assertEqual(json.loads(calls[0].content), {'answers': [{'custom_text': '返回最后一个位置'}]})

    # 重连先从快照展示待答问题，再按版本订阅；不重放旧问题导致重复输入。
    def test_follow_restores_pending_question(self):
        question = {'interaction_id': 'que_1', 'status': 'pending', 'questions': [{
            'question': '重复值？', 'options': [{'label': '任意'}], 'allow_custom': True}]}
        queries = []

        # 输入快照/订阅请求；提供持久化版本和后续完成事件。
        def handle(request):
            queries.append(request)
            if request.url.path == '/tasks/task':
                return httpx.Response(200, json={'version': 7, 'interactions': {'que_1': question}, 'result': None})
            return httpx.Response(200, text=sse('interaction_resolved', {'data': {'interaction_id': 'que_1'}}) +
                                  sse('task_completed', {'data': {'status': 'completed'}}))

        client = httpx.Client(base_url='http://test', transport=httpx.MockTransport(handle))
        with patch('app.stream_output.httpx.Client', return_value=client), \
                patch('app.stream_output.terminal_answer') as answer, redirect_stdout(StringIO()):
            result = main(['--follow', '--interactive', '--task-id', 'task', '--base-url', 'http://test'])
        self.assertEqual(result, 0)
        answer.assert_called_once_with('http://test', 'task', question)
        self.assertEqual(queries[-1].url.params['after'], '7')
