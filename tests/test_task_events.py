"""真实 SQLite 验证平台事件，不依赖模型生成文字。"""

import json
import tempfile
import unittest
from pathlib import Path

from app.agent.opencode import sse
from app.state import StateStore
from app.workflow.task_events import TaskProgress


class TaskEventTests(unittest.TestCase):
    # 输入临时目录；创建真实持久化状态及转换器，事件测试之间完全隔离。
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = StateStore(self.root / 'state')
        self.store.register('project', 'project')
        self.store.task('task', 'project', 'running')
        self.progress = TaskProgress(self.store, 'task', 'project', self.root)
        self.progress.root = '/workspace/tasks/task'

    # 输入工具状态；只输出结构化平台数据，完整路径不会由文本增量拼接。
    def tool(self, status, tool='edit', path='/workspace/tasks/task/source/nested/hello.py'):
        return sse('message.part.updated', {'properties': {'part': {
            'type': 'tool', 'id': 'part', 'sessionID': 'ses', 'messageID': 'msg', 'callID': 'call', 'tool': tool,
            'state': {'status': status, 'input': {'filePath': path, 'oldString': 'SECRET OLD',
                'newString': 'SECRET NEW', 'command': 'SECRET COMMAND'}, 'output': 'SECRET OUTPUT'}}}})

    # 正文、工具输入及输出仅进原始日志；重复完成、迟到运行事件不会影响当前操作。
    def test_tool_mapping_and_no_raw_leak(self):
        self.progress.adapt(sse('message.part.delta', {'properties': {'delta': 'SECRET TEXT'}}))
        self.assertEqual(self.store.events('task'), [])
        self.progress.adapt(self.tool('running'))
        self.progress.adapt(self.tool('running'))
        rows = self.store.events('task')
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['data']['file'], 'source/nested/hello.py')
        self.assertEqual(len(self.store.progress('task')['active_operations']), 1)
        self.progress.adapt(self.tool('completed'))
        self.progress.adapt(self.tool('completed'))
        self.progress.adapt(self.tool('running'))
        self.assertEqual(len(self.store.events('task')), 2)
        self.assertEqual(self.store.progress('task')['active_operations'], {})
        self.assertEqual(self.store.progress('task')['changed_files'], {})
        self.assertNotIn('SECRET', json.dumps(self.store.events('task')))
        self.assertIn('SECRET', (self.root / 'execution/raw-opencode.jsonl').read_text())

    # bash 命令进入实时操作和持久事件，编辑正文及命令输出仍然不公开。
    def test_bash_command_is_visible_in_snapshot_and_events(self):
        command = 'python -m pytest "tests/test hello.py" -q'
        for status in ('running', 'completed'):
            frame = self.tool(status, tool='bash')
            payload = json.loads(frame.split('data: ', 1)[1])
            payload['properties']['part']['state']['input']['command'] = command
            self.progress.adapt(sse('message.part.updated', payload))
            if status == 'running':
                active = next(iter(self.store.progress('task')['active_operations'].values()))
                self.assertEqual(active['command'], command)
                self.assertIn(command, active['display'])
        events = self.store.events('task')
        self.assertEqual([row['data']['command'] for row in events], [command, command])
        self.assertNotIn('SECRET', json.dumps(events))
        self.assertEqual(self.store.progress('task')['active_operations'], {})

    # 工具通知不能证明文件变更；实际快照确认 added/modified/deleted/restored。
    def test_file_reconciliation_and_restore(self):
        before = {'one.py': b'old', 'deleted.py': b'gone'}
        after = {'one.py': b'new', 'new.py': b'added'}
        self.progress.reconcile(before, after)
        self.progress.reconcile({}, {'test_one.py': b'test'}, 'tests')
        value = self.store.progress('task')
        self.assertEqual(value['changed_files']['source/deleted.py']['change'], 'deleted')
        self.assertEqual(value['changed_files']['source/new.py']['change'], 'added')
        self.assertIn('tests/test_one.py', value['changed_files'])
        version = value['version']
        self.progress.reconcile(before, after)
        self.assertEqual(self.store.progress('task')['version'], version)
        self.progress.reconcile(before, before)
        self.assertEqual(set(self.store.progress('task')['changed_files']), {'tests/test_one.py'})

    # 阶段状态、回放序号、终态在重新打开 SQLite 后保持一致。
    def test_persistence_replay_and_terminal_freeze(self):
        self.progress.emit('task_status', {'status': 'running'})
        self.progress.round = 2
        self.progress.set_phase('execution')
        snapshot = self.store.progress('task')
        self.progress.set_phase('execution', 'completed')
        self.progress.emit('task_completed', {'status': 'completed', 'reason': 'passed'})
        restored = StateStore(self.root / 'state')
        rows = restored.events('task', snapshot['version'])
        self.assertEqual([row['sequence'] for row in rows], [3, 4])
        self.assertEqual(restored.progress('task')['status'], 'completed')
        self.assertEqual(len(restored.progress('task')['phases']), 1)
        with self.assertRaisesRegex(ValueError, '已结束'):
            self.progress.set_phase('execution')
        self.assertEqual(len(restored.events('task')), 4)

    # 服务重启把无主运行任务标记中断并增加终态事件，不自动恢复执行。
    def test_restart_marks_interrupted(self):
        self.progress.emit('task_status', {'status': 'running'})
        self.store.interrupt_stale_tasks('project')
        current = self.store.progress('task')
        self.assertEqual(current['status'], 'interrupted')
        self.assertTrue(current['attention']['required'])
        self.assertEqual(self.store.events('task')[-1]['type'], 'task_completed')
        self.store.interrupt_stale_tasks('project')
        self.assertEqual(self.store.progress('task')['version'], current['version'])

    # 若终态已落盘但旧任务行尚未来得及更新，重启不能把成功改成中断。
    def test_restart_preserves_committed_terminal_state(self):
        self.progress.emit('task_completed', {'status': 'completed'})
        self.store.interrupt_stale_tasks('project')
        self.assertEqual(self.store.progress('task')['status'], 'completed')
        with self.store.connect() as db:
            self.assertEqual(db.execute('SELECT state FROM tasks WHERE task_id=?', ('task',)).fetchone()['state'], 'completed')

    # 日志达到预算时写截断标记并停止追加；不影响后续工具事件的状态转换。
    def test_bounded_raw_log_and_role_cleanup(self):
        self.progress.raw_size = 32 * 1024 * 1024
        self.progress.adapt(self.tool('running'))
        self.progress.adapt(self.tool('running'))
        self.assertTrue(self.progress.raw_truncated)
        self.assertEqual(len((self.root / 'execution/raw-opencode.jsonl').read_text().splitlines()), 1)
        self.progress.finish_turn()
        self.assertEqual(self.store.progress('task')['active_operations'], {})
        self.assertEqual(self.store.progress('task')['status'], 'accepted')

    # 仓库外工具路径不公开；相对父目录可映射到独立测试目录。
    def test_public_paths(self):
        self.assertIsNone(self.progress.public_path('/etc/passwd'))
        self.assertEqual(self.progress.public_path('../tests/test_hello.py'), 'tests/test_hello.py')
        self.assertEqual(self.progress.public_path('nested/hello.py'), 'source/nested/hello.py')
