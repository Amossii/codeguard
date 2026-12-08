"""Docker 生命周期替身测试；真实 Docker 验收通过 verification.autonomous_e2e 单独执行。"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from app.agent.model_settings import read_config
from app.sandbox.containers import SandboxManager
from app.state import StateStore
from app.workspace.source import SourceCollectionError


class Engine:
    # 输入无；状态模拟真实容器 ID、标签和运行状态，记录所有 Docker 操作。
    def __init__(self):
        self.containers, self.calls, self.counter = {}, [], 0

    # 输入 inspect argv；输出存在/不存在的真实形状响应。
    async def command(self, argv, **kwargs):
        target = argv[-1]
        state = next((row for row in self.containers.values() if target in (row['Id'], row['Name'].lstrip('/'))), None)
        return {'exit_code': 0 if state else 1, 'stdout': json.dumps([state]) if state else '',
                'stderr': '' if state else 'No such container'}

    # 输入 Docker argv；输出生命周期结果，同时检查项目边界。
    async def docker(self, *args, **kwargs):
        self.calls.append(args)
        if args[0] == 'create':
            self.counter += 1
            identity = 'container-' + str(self.counter)
            project = next(arg.split('=', 1)[1] for arg in args if str(arg).startswith('codeguard.project='))
            self.containers[identity] = {'Id': identity, 'Name': '/' + args[args.index('--name') + 1],
                'Config': {'Labels': {'codeguard.project': project}}, 'State': {'Running': False, 'Status': 'exited'}}
            return {'stdout': identity, 'exit_code': 0}
        if args[0] in ('start', 'stop'):
            state = self.containers[args[-1]]
            state['State']['Running'] = args[0] == 'start'
            state['State']['Status'] = 'running' if args[0] == 'start' else 'exited'
            return {'stdout': '', 'exit_code': 0}
        raise AssertionError(args)


class ContainerTests(unittest.IsolatedAsyncioTestCase):
    # 只有可信收集器的文件违规返回可纠正错误；可信清单缺失和基础设施故障必须保留失败性质。
    async def test_collection_policy_errors_are_distinct_from_infrastructure(self):
        with tempfile.TemporaryDirectory() as directory:
            store = StateStore(directory)
            store.register('p', 'project')
            manager = SandboxManager(store)
            cases = [
                (2, 'CODEGUARD_SOURCE_POLICY: 不接收链接目录：source\n', SourceCollectionError),
                (2, 'CODEGUARD_SOURCE_POLICY: 缺少可信原始文件清单\n', RuntimeError),
                (1, 'container unavailable', RuntimeError),
            ]
            with patch.object(manager, 'inspect', AsyncMock(return_value={'State': {'Running': True}})), \
                    patch.object(manager, 'put', AsyncMock()):
                for code, message, error in cases:
                    with self.subTest(message=message), patch.object(manager, 'exec', AsyncMock(return_value={
                            'exit_code': code, 'stdout': '', 'stderr': message})), self.assertRaises(error):
                        await manager.collect('p', '/workspace/tasks/t/source')

    # 首次创建、再次复用、停止重启、重开映射、不同项目和容器丢失恢复均复用同一套逻辑。
    async def test_lifecycle_persistence_and_recovery(self):
        with tempfile.TemporaryDirectory() as directory:
            store = StateStore(directory)
            store.register('one', 'one')
            store.register('two', 'two')
            manager = SandboxManager(store)
            engine = Engine()
            with patch('app.sandbox.containers.command', engine.command), patch('app.sandbox.containers.docker', engine.docker), \
                    patch.object(manager, 'initialize', AsyncMock()), patch.object(manager, 'checked', AsyncMock()):
                first = await manager.get_or_create_project_container('one')
                self.assertEqual(first, await manager.get_or_create_project_container('one'))
                await manager.stop('one')
                self.assertEqual(first, await manager.get_or_create_project_container('one'))
                restored = SandboxManager(StateStore(directory))
                with patch.object(restored, 'initialize', AsyncMock()), patch.object(restored, 'checked', AsyncMock()):
                    self.assertEqual(first, await restored.get_or_create_project_container('one'))
                second = await manager.get_or_create_project_container('two')
                self.assertNotEqual(first, second)
                del engine.containers[first]
                self.assertNotEqual(first, await manager.get_or_create_project_container('one'))
            creates = [call for call in engine.calls if call[0] == 'create']
            self.assertEqual(len(creates), 3)
            for args in creates:
                text = ' '.join(args)
                self.assertNotIn('--privileged', text)
                self.assertNotIn('docker.sock', text)
                self.assertIn('--memory', args)
                self.assertIn('--pids-limit', args)
                self.assertIn('--cpus', args)
                self.assertIn('--network', args)

    # 项目标签不符时禁止操作，即使数据库里记录了该容器 ID。
    async def test_wrong_project_label_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            store = StateStore(directory)
            store.register('one', 'one')
            store.update('one', container_id='foreign')
            manager = SandboxManager(store)
            state = {'Config': {'Labels': {'codeguard.project': 'two'}}}
            with patch('app.sandbox.containers.command', AsyncMock(return_value={'exit_code': 0, 'stdout': json.dumps([state])})), \
                    self.assertRaisesRegex(RuntimeError, '标签'):
                await manager.inspect(store.get('one'))

    # 超时不仅杀 docker CLI，还必须停止整个项目容器，防止遗留测试进程。
    async def test_exec_timeout_stops_container(self):
        with tempfile.TemporaryDirectory() as directory:
            store = StateStore(directory)
            store.register('one', 'one')
            store.update('one', container_id='id')
            manager = SandboxManager(store)
            with patch('app.sandbox.containers.command', AsyncMock(side_effect=TimeoutError)), patch.object(manager, 'stop', AsyncMock()) as stop:
                with self.assertRaises(TimeoutError):
                    await manager.exec('one', ['test'])
                stop.assert_awaited_once_with('one')

    # JSONC 的 URL、注释和尾逗号均正常解析，不破坏 provider 地址。
    async def test_config_jsonc(self):
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / 'config.jsonc'
            file.write_text('{"provider":{"url":"https://example.org/a//b"}, // comment\n"model":"m",}')
            self.assertEqual(read_config(file)['provider']['url'], 'https://example.org/a//b')

    # 无法重新启动的旧容器保留，新一代容器只恢复一次，并记录旧 ID 和原因。
    async def test_start_failure_preserves_old_container(self):
        with tempfile.TemporaryDirectory() as directory:
            store = StateStore(directory)
            store.register('one', 'one')
            manager, engine = SandboxManager(store), Engine()
            with patch('app.sandbox.containers.command', engine.command), patch('app.sandbox.containers.docker', engine.docker), \
                    patch.object(manager, 'initialize', AsyncMock()), patch.object(manager, 'checked', AsyncMock()):
                old = await manager.get_or_create_project_container('one')
                await manager.stop('one')
                # 输入故障容器；输出启动失败，其他生命周期行为仍走同一替身引擎。
                async def failing(*args, **kwargs):
                    if args[0] == 'start' and args[-1] == old:
                        raise RuntimeError('damaged runtime')
                    return await engine.docker(*args, **kwargs)
                with patch('app.sandbox.containers.docker', failing):
                    new = await manager.get_or_create_project_container('one')
                self.assertNotEqual(new, old)
                self.assertIn(old, engine.containers)
                self.assertEqual(store.get('one')['generation'], 1)
                with store.connect() as db:
                    self.assertEqual(db.execute('SELECT container_id FROM recoveries').fetchone()[0], old)

    # 磁盘预算超限必须停止容器并使监控任务报错，不能仅记录告警。
    async def test_disk_budget_stops_container(self):
        with tempfile.TemporaryDirectory() as directory:
            store = StateStore(directory)
            store.register('one', 'one')
            store.update('one', container_id='id')
            manager = SandboxManager(store)
            with patch('app.sandbox.containers.docker', AsyncMock(return_value={'stdout': json.dumps([{'SizeRw': manager.disk_limit + 1}])})), \
                    patch.object(manager, 'stop', AsyncMock()) as stop:
                with self.assertRaisesRegex(RuntimeError, '磁盘预算'):
                    await manager.watch_disk('one')
                stop.assert_awaited_once_with('one')

    # root 控制脚本不能使用 Agent 可修改的 PATH、Python 当前目录或 Git 全局配置。
    async def test_root_commands_use_trusted_environment(self):
        with tempfile.TemporaryDirectory() as directory:
            store = StateStore(directory)
            store.register('one', 'one')
            store.update('one', container_id='id')
            manager = SandboxManager(store)
            with patch('app.sandbox.containers.command', AsyncMock(return_value={'exit_code': 0, 'stdout': '', 'stderr': ''})) as execute:
                await manager.exec('one', ['python3', '-c', 'pass'], root=True)
                argv = execute.call_args.args[0]
                self.assertIn('PATH=/usr/sbin:/usr/bin:/sbin:/bin', argv)
                self.assertIn('PYTHONSAFEPATH=1', argv)
                self.assertIn('GIT_CONFIG_GLOBAL=/dev/null', argv)
                self.assertEqual(argv[argv.index('--workdir') + 1], '/')

    # 临时统计失败恢复后继续监控；连续失败有上限，不能无限失去磁盘监管。
    async def test_disk_inspection_retries_transient_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            store = StateStore(directory)
            store.register('one', 'one')
            store.update('one', container_id='id')
            manager = SandboxManager(store)
            results = [RuntimeError('lstat temporary file missing'), {'stdout': '[{"SizeRw": 0}]'},
                       {'stdout': json.dumps([{'SizeRw': manager.disk_limit + 1}])}]
            with patch('app.sandbox.containers.docker', AsyncMock(side_effect=results)) as inspect, \
                    patch('app.sandbox.containers.asyncio.sleep', AsyncMock()), patch.object(manager, 'stop', AsyncMock()) as stop:
                with self.assertRaisesRegex(RuntimeError, '磁盘预算'):
                    await manager.watch_disk('one')
                self.assertEqual(inspect.await_count, 3)
                stop.assert_awaited_once()
            with patch('app.sandbox.containers.docker', AsyncMock(side_effect=RuntimeError('unavailable'))) as inspect, \
                    patch('app.sandbox.containers.asyncio.sleep', AsyncMock()), patch.object(manager, 'stop', AsyncMock()) as stop:
                with self.assertRaisesRegex(RuntimeError, '连续 5 次'):
                    await manager.watch_disk('one')
                self.assertEqual(inspect.await_count, 5)
                stop.assert_awaited_once()
