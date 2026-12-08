"""项目删除：真实文件和 SQLite，Docker 使用替身以避免删除开发环境资源。"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx

from app import main
from app.sandbox.containers import SandboxManager
from app.state import StateStore


class ProjectDeleteTests(unittest.IsolatedAsyncioTestCase):
    # 输入临时资源；验证删除覆盖产物、托管副本和数据库，同时保护外部源码及其他项目。
    async def test_delete_cleanup_and_retry(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = StateStore(root / 'state')
            project, task, other = 'a' * 32, 'b' * 32, 'c' * 32
            source = root / 'original'
            source.mkdir()
            (source / 'main.py').write_text('original')
            store.register(project, str(source))
            store.register(other, 'other')
            store.task(task, project, 'completed')
            store.create_progress(task, project)
            store.publish(task, 'task_status', {'status': 'running'})
            with store.connect() as db:
                db.execute('INSERT INTO recoveries VALUES(?,?,?,?)', (project, 'old', 'dead', 'now'))
            artifacts, repos = root / 'artifacts', root / 'repos'
            (artifacts / task).mkdir(parents=True)
            (artifacts / task / 'report.json').write_text('{}')
            (artifacts / other).mkdir()
            repos.mkdir()
            # 链接只能删除本身，不能跟随到原始源码。
            (repos / project).symlink_to(source, target_is_directory=True)
            manager = SandboxManager(store)
            remove = AsyncMock(return_value=['current', 'old'])
            with patch.object(main, 'store', store), patch.object(main, 'manager', manager), \
                    patch.object(manager, 'remove_project', remove), patch.object(main, 'ARTIFACTS', artifacts), \
                    patch.dict('os.environ', {'CODEGUARD_REPOS_DIR': str(repos)}):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(main.app), base_url='http://test') as client:
                    url = '/projects/' + project
                    with store.lock(project):
                        self.assertEqual((await client.delete(url)).status_code, 409)
                    remove.assert_not_awaited()
                    remove.side_effect = RuntimeError('docker unavailable')
                    self.assertEqual((await client.delete(url)).status_code, 500)
                    self.assertIsNotNone(store.get(project))
                    self.assertTrue((artifacts / task).exists())
                    remove.side_effect = None
                    response = await client.delete(url)
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertEqual(response.json()['deleted_tasks'], 1)
                    self.assertEqual((await client.delete(url)).status_code, 404)
                    self.assertEqual((await client.get('/tasks/' + task)).status_code, 404)
                    self.assertEqual((await client.get('/tasks/' + task + '/report.json')).status_code, 404)
            self.assertIsNone(store.get(project))
            self.assertIsNotNone(store.get(other))
            self.assertFalse((repos / project).is_symlink())
            self.assertTrue((source / 'main.py').exists())
            self.assertFalse((artifacts / task).exists())
            self.assertTrue((artifacts / other).exists())
            with store.connect() as db:
                for table in ('tasks', 'task_events', 'task_progress', 'recoveries'):
                    self.assertEqual(db.execute(f'SELECT count(*) FROM {table}').fetchone()[0], 0)

    # 输入标签查询结果；验证当前及历史容器均删除，标签不符时不执行删除。
    async def test_remove_all_project_containers(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = SandboxManager(StateStore(directory))
            execute = AsyncMock(return_value={'stdout': 'current\nold\n'})
            inspect = AsyncMock(return_value={})
            with patch('app.sandbox.containers.docker', execute), patch.object(manager, 'inspect', inspect):
                self.assertEqual(await manager.remove_project('a' * 32), ['current', 'old'])
                self.assertEqual([call.args for call in execute.await_args_list][1:], [
                    ('rm', '--force', '--volumes', 'current'), ('rm', '--force', '--volumes', 'old')])
            execute.reset_mock()
            state = {'Config': {'Labels': {'codeguard.project': 'other'}}}
            with patch('app.sandbox.containers.docker', execute), patch('app.sandbox.containers.command', AsyncMock(
                    return_value={'exit_code': 0, 'stdout': json.dumps([state])})), \
                    self.assertRaisesRegex(RuntimeError, '标签'):
                await manager.remove_project('a' * 32)
            self.assertEqual(execute.await_count, 1)
