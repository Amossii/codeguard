"""项目持久化和跨进程锁：真实 SQLite/文件锁，不调用 Docker。"""

import multiprocessing
import tempfile
import unittest

from app.state import StateStore, project_identity
from app.workflow.scheduling import AdmissionError


# 输入状态路径和项目；输出子进程抢锁结果，验证进程边界而非线程内替身。
def try_lock(root, project_id, queue):
    try:
        with StateStore(root).lock(project_id):
            queue.put('acquired')
    except AdmissionError:
        queue.put('busy')


class StateTests(unittest.TestCase):
    # 输入同一项目的不同工作副本；输出相同身份，重开数据库后映射仍存在。
    def test_persistence_identity_and_process_lock(self):
        with tempfile.TemporaryDirectory() as directory:
            project_id, identity = project_identity(project_key='/original/repo', directory='/copy/one')
            self.assertEqual(project_id, project_identity(project_key='/original/repo', directory='/copy/two')[0])
            store = StateStore(directory)
            store.register(project_id, identity)
            store.update(project_id, container_id='container-1', environment_status='ready')
            self.assertEqual(StateStore(directory).get(project_id)['container_id'], 'container-1')
            queue = multiprocessing.Queue()
            with store.lock(project_id):
                process = multiprocessing.Process(target=try_lock, args=(directory, project_id, queue))
                process.start()
                process.join(5)
                self.assertFalse(process.is_alive())
                self.assertEqual(queue.get(timeout=2), 'busy')
            with StateStore(directory).lock(project_id):
                pass
            store.task('task', project_id, 'running')
            store.interrupt_stale_tasks(project_id)
            with store.connect() as db:
                self.assertEqual(db.execute('SELECT state FROM tasks').fetchone()[0], 'interrupted')

    # 状态兜底更新不能清空报告；首次无报告及显式替换路径仍保持原有语义。
    def test_status_update_preserves_report_path(self):
        with tempfile.TemporaryDirectory() as directory:
            store = StateStore(directory)
            store.register('project', 'identity')
            store.task('task', 'project', 'running')
            with store.connect() as db:
                self.assertIsNone(db.execute('SELECT report FROM tasks').fetchone()[0])
            store.task('task', 'project', 'completed', '/artifacts/task/report.json')
            store.task('task', 'project', 'completed')
            with StateStore(directory).connect() as db:
                row = db.execute('SELECT state, report FROM tasks WHERE task_id=?', ('task',)).fetchone()
                self.assertEqual(tuple(row), ('completed', '/artifacts/task/report.json'))
            store.task('task', 'project', 'completed', '/new/report.json')
            with store.connect() as db:
                self.assertEqual(db.execute('SELECT report FROM tasks').fetchone()[0], '/new/report.json')
