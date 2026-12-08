"""项目级持久化 Docker 生命周期；不包含语言识别或依赖安装分支。"""

import asyncio
import base64
import json
import os
import secrets
from urllib.parse import urlsplit

import anyio

from app.agent.model_settings import capture_runtime
from app.agent.opencode import PROJECT_ROOT, OpenCode
from app.sandbox.network import EgressProxy
from app.sandbox.runtime import command, docker
from app.state import now
from app.workspace.source import SourceCollectionError, archive


class SandboxManager:
    # 输入持久化存储；状态只缓存代理与 HTTP 连接，容器映射始终以 SQLite 为准。
    def __init__(self, store):
        self.store = store
        self.image = os.environ.get('CODEGUARD_SANDBOX_IMAGE', 'codeguard-sandbox:1')
        self.network = os.environ.get('CODEGUARD_NETWORK', 'codeguard-internal')
        self.proxy = None
        self.proxy_url = None
        self.clients = {}
        self.disk_limit = int(os.environ.get('CODEGUARD_DISK_LIMIT_MB', '8192')) * 1024 * 1024
        self.init_lock = asyncio.Lock()

    # 输入无；作用是准备隔离网络、受控出口并检查服务重启后的真实容器状态。
    async def initialize(self):
        async with self.init_lock:
            if self.proxy:
                return
            found = await command(['docker', 'network', 'inspect', self.network])
            if found['exit_code']:
                await docker('network', 'create', '--internal', '--label', 'codeguard.managed=true', self.network)
            network = json.loads((await docker('network', 'inspect', self.network))['stdout'])[0]
            if not network.get('Internal') or (network.get('Labels') or {}).get('codeguard.managed') != 'true':
                raise RuntimeError('沙箱网络必须是 CodeGuard 管理的 internal 网络')
            gateway = network['IPAM']['Config'][0]['Gateway']
            self.proxy = EgressProxy(gateway)
            self.proxy_url = await self.proxy.start()
            for project in self.store.projects():
                try:
                    with self.store.lock(project['project_id']):
                        self.store.interrupt_stale_tasks(project['project_id'])
                        state = await self.inspect(project)
                        # 上次后端崩溃时可能仍有 Shell，先停止，再由新任务恢复。
                        if state and state['State']['Running']:
                            await self.stop(project['project_id'])
                        self.store.update(project['project_id'], status='stopped' if state else 'missing')
                except Exception as exc:
                    from app.workflow.scheduling import AdmissionError
                    if not isinstance(exc, AdmissionError):
                        raise

    # 输入项目映射；输出真实 Docker inspect，不依赖保存的名称推断是否存在。
    async def inspect(self, project):
        target = project.get('container_id') or project.get('container_name')
        if not target:
            return None
        result = await command(['docker', 'container', 'inspect', target])
        if result['exit_code']:
            if 'No such' in result['stderr']:
                return None
            raise RuntimeError(result['stderr'])
        state = json.loads(result['stdout'])[0]
        if (state['Config'].get('Labels') or {}).get('codeguard.project') != project['project_id']:
            raise RuntimeError('容器标签与持久化项目身份不一致，拒绝操作')
        return state

    # 输入项目 ID；输出唯一绑定容器；停止的容器重启，消失的容器重建，旧损坏容器保留供排查。
    async def get_or_create_project_container(self, project_id, recover=True):
        await self.initialize()
        project = self.store.get(project_id)
        state = await self.inspect(project)
        if state and state['State'].get('Dead'):
            with self.store.connect() as db:
                db.execute('INSERT INTO recoveries VALUES(?,?,?,?)', (project_id, state['Id'], 'dead container', now()))
            self.store.update(project_id, generation=project['generation'] + 1, container_id=None, container_name=None)
            project = self.store.get(project_id)
            state = None
        if not state:
            # 固定名称用于恢复 create 成功但数据库写入前崩溃的窗口。
            name = f"codeguard-{project_id}-{project['generation']}"
            orphan = await command(['docker', 'container', 'inspect', name])
            if not orphan['exit_code']:
                self.store.update(project_id, container_name=name)
                state = await self.inspect(self.store.get(project_id))
            else:
                args = ['create', '--name', name, '--label', f'codeguard.project={project_id}',
                        '--label', 'codeguard.managed=true', '--init', '--user', '1000:1000',
                        '--cap-drop=ALL', '--cap-add=CHOWN', '--cap-add=DAC_OVERRIDE', '--cap-add=FOWNER',
                        '--cap-add=SETUID', '--cap-add=SETGID', '--security-opt=no-new-privileges',
                        '--pids-limit', os.environ.get('CODEGUARD_PIDS', '256'),
                        '--cpus', os.environ.get('CODEGUARD_CPUS', '2'),
                        '--memory', os.environ.get('CODEGUARD_MEMORY', '2g'), '--memory-swap', os.environ.get('CODEGUARD_MEMORY', '2g'),
                        '--ulimit', 'fsize=1073741824:1073741824', '--network', self.network,
                        '--tmpfs', f'/run/codeguard:rw,nosuid,nodev,size={int(os.environ.get("CODEGUARD_CONTROL_TMPFS_MB", "128"))}m,mode=0755',
                        '--tmpfs', '/tmp:rw,nosuid,nodev,size=256m,mode=1777',
                        '--log-driver=local', '--log-opt=max-size=10m', '--log-opt=max-file=1', '--log-opt=compress=false']
                if os.environ.get('CODEGUARD_STORAGE_SIZE'):
                    args += ['--storage-opt', 'size=' + os.environ['CODEGUARD_STORAGE_SIZE']]
                created = await docker(*args, self.image)
                self.store.update(project_id, container_id=created['stdout'].strip(), container_name=name)
                state = await self.inspect(self.store.get(project_id))
        self.store.update(project_id, container_id=state['Id'], container_name=state['Name'].lstrip('/'))
        if not state['State']['Running']:
            try:
                await docker('start', state['Id'])
            except RuntimeError as exc:
                if not recover:
                    raise
                # 记录旧容器且不删除磁盘；恢复只重试一次，避免无限创建。
                with self.store.connect() as db:
                    db.execute('INSERT INTO recoveries VALUES(?,?,?,?)', (project_id, state['Id'], str(exc), now()))
                self.store.update(project_id, generation=project['generation'] + 1, container_id=None, container_name=None)
                return await self.get_or_create_project_container(project_id, recover=False)

        self.store.update(project_id, status='running', last_used=now())
        await self.checked(project_id, ['chown', '0:0', '/workspace'], root=True)
        await self.checked(project_id, ['chmod', '755', '/workspace'], root=True)
        return state['Id']

    # 输入项目 ID；输出实际容器和 OpenCode 健康状态，不返回模型凭据或密码。
    async def status(self, project_id):
        project = self.store.get(project_id)
        if not project:
            raise KeyError(project_id)
        state = await self.inspect(project)
        project['status'] = state['State']['Status'] if state else 'missing'
        project['opencode_status'] = 'stopped'
        if state and state['State']['Running']:
            result = await self.exec(project_id, ['curl', '-s', '-o', '/dev/null', '-w', '%{http_code}', 'http://127.0.0.1:4096/global/health'])
            project['opencode_status'] = 'running' if result['stdout'] in ('200', '401') else 'unavailable'
        return project

    # 输入项目 ID 与明确命令；输出容器内真实执行结果，超时/日志溢出时停止容器以终止后代进程。
    async def exec(self, project_id, argv, *, root=False, data=None, timeout=60, cwd=None, limit=4 * 1024 * 1024):
        container = self.store.get(project_id)['container_id']
        args = ['docker', 'exec', '-i']
        if self.proxy_url:
            for key in ('http_proxy', 'https_proxy', 'HTTP_PROXY', 'HTTPS_PROXY'):
                args += ['--env', key + '=' + self.proxy_url]
            args += ['--env', 'NO_PROXY=localhost,127.0.0.1', '--env', 'no_proxy=localhost,127.0.0.1']
        if root:
            args += ['--user', '0:0', '--env', 'HOME=/root', '--env', 'PATH=/usr/sbin:/usr/bin:/sbin:/bin',
                     '--env', 'PYTHONPATH=', '--env', 'PYTHONSAFEPATH=1', '--env', 'GIT_CONFIG_NOSYSTEM=1',
                     '--env', 'GIT_CONFIG_GLOBAL=/dev/null', '--env', 'GIT_CONFIG_SYSTEM=/dev/null']
        if cwd:
            args += ['--workdir', cwd]
        elif root:
            args += ['--workdir', '/']
        args += [container, *argv]
        try:
            return await command(args, data=data, timeout=timeout, limit=limit)
        except BaseException:
            with anyio.CancelScope(shield=True):
                await self.stop(project_id)
            raise

    # 输入固定管理命令；输出成功结果，不将失败命令当作执行完成。
    async def checked(self, project_id, argv, **kwargs):
        result = await self.exec(project_id, argv, **kwargs)
        if result['exit_code']:
            raise RuntimeError(result['stderr'][-2000:] or result['stdout'][-2000:])
        return result

    # 输入目标文件和字节；作用是以 stdin 写入临时凭据或任务数据，秘密不出现在 docker inspect 环境变量中。
    async def put(self, project_id, path, data, mode=0o600, owner=0):
        script = 'import os,sys; p=sys.argv[1]; os.makedirs(os.path.dirname(p),exist_ok=True); open(p,"wb").write(sys.stdin.buffer.read()); os.chmod(p,int(sys.argv[2])); os.chown(p,int(sys.argv[3]),int(sys.argv[3]))'
        await self.checked(project_id, ['python3', '-c', script, path, str(mode), str(owner)], root=True, data=data)

    # 输入项目 ID；输出连接容器 OpenCode 的适配器，配置与 auth 仅写入 tmpfs。
    async def connect(self, project_id, model_runtime=None):
        await self.get_or_create_project_container(project_id)
        if project_id in self.clients:
            await self.clients.pop(project_id).stop()
        # 正常任务结束会 stop；若服务仍活着，关闭旧 server 和安装 broker 再加载最新配置。
        await self.exec(project_id, ['pkill', '-f', '^/usr/local/bin/opencode serve'], root=True)
        await self.exec(project_id, ['pkill', '-f', '^python3 /opt/codeguard/install_server.py'], root=True)
        model_runtime = model_runtime if model_runtime is not None else capture_runtime(self.store.model_settings())
        config = json.loads(json.dumps(model_runtime['config']))
        if model_runtime.get('settings') and self.proxy:
            host = urlsplit(model_runtime['settings']['base_url']).hostname
            if host not in self.proxy.allowed:
                self.proxy.allowed.append(host)
        config.update({'plugin': [], 'instructions': [], 'snapshot': False, 'permission': {'*': 'deny'}, 'agent': {}})
        config['agent']['codeguard'] = {
            'mode': 'primary', 'prompt': (PROJECT_ROOT / 'prompts/workflow.md').read_text(),
            'permission': {'*': 'deny', 'read': 'allow', 'glob': 'allow', 'grep': 'allow', 'list': 'allow',
                           'edit': 'allow', 'bash': 'allow', 'external_directory': 'allow', 'question': 'allow'}}
        proxies = {key: self.proxy_url for key in ('HTTP_PROXY', 'HTTPS_PROXY', 'http_proxy', 'https_proxy')}
        env = {**proxies, 'XDG_CONFIG_HOME': '/home/agent/.cache/codeguard-config', 'XDG_STATE_HOME': '/run/codeguard/state', 'NO_PROXY': 'localhost,127.0.0.1', 'no_proxy': 'localhost,127.0.0.1',
               'OPENCODE_ENABLE_QUESTION_TOOL': 'true',
               'OPENCODE_EXPERIMENTAL_OUTPUT_TOKEN_MAX': os.environ.get('OPENCODE_EXPERIMENTAL_OUTPUT_TOKEN_MAX', '2147483647')}
        env.update(model_runtime['env'])
        password = secrets.token_urlsafe(24)
        runtime = {'config': config, 'env': env, 'password': password, 'auth': model_runtime['auth']}
        await self.checked(project_id, ['mkdir', '-p', '/run/codeguard/config', '/run/codeguard/data', '/run/codeguard/state'], root=True)
        await self.checked(project_id, ['chown', '1000:1000', '/run/codeguard/config', '/run/codeguard/data', '/run/codeguard/state'], root=True)
        await self.put(project_id, '/run/codeguard/runtime.json', json.dumps(runtime).encode(), owner=1000)
        await self.put(project_id, '/run/codeguard/proxy.json', json.dumps(proxies).encode())
        await docker('exec', '--user', '0:0', '--detach', self.store.get(project_id)['container_id'], '/usr/bin/python3', '/opt/codeguard/install_server.py')
        await docker('exec', '--detach', self.store.get(project_id)['container_id'], '/usr/bin/python3', '/opt/codeguard/server.py')
        state = await self.inspect(self.store.get(project_id))
        address = state['NetworkSettings']['Networks'][self.network]['IPAddress']
        client = OpenCode()
        try:
            await client.connect(f'http://{address}:4096', password)
        except BaseException:
            await client.stop()
            await self.stop(project_id)
            raise
        self.clients[project_id] = client
        return client

    # 输入源码快照；输出全新任务目录与源码基线，不触碰历史任务。
    async def prepare_code(self, project_id, task_id, files):
        root = f'/workspace/tasks/{task_id}'
        await self.checked(project_id, ['mkdir', '-p', '/workspace/tasks'], root=True)
        await self.checked(project_id, ['chown', '-R', '0:0', '/workspace/tasks'], root=True)
        await self.checked(project_id, ['mkdir', '-p', root + '/source', root + '/build'], root=True)
        await self.checked(project_id, ['tar', '-x', '-C', root + '/source'], root=True, data=archive(files))
        for args in (['git', 'init', root + '/source'], ['git', '-C', root + '/source', 'add', '.'],
                     ['git', '-C', root + '/source', '-c', 'user.email=codeguard@localhost', '-c', 'user.name=CodeGuard', 'commit', '--allow-empty', '-m', 'task baseline'],
                     ['git', '-C', root + '/source', 'checkout', '-b', 'codeguard/' + task_id]):
            await self.checked(project_id, args, root=True)
        await self.checked(project_id, ['chown', '-R', '1000:1000', root + '/build'], root=True)
        # 清单置于 Agent 不可写的任务根目录；既有资源可保留，新增生成物不交付。
        await self.put(project_id, root + '/baseline-files.json', json.dumps(sorted(files)).encode())
        return root, await self.collect(project_id, root + '/source')

    # 输入容器目录；输出经过可信收集器校验的文件字节，不信任 Agent 自报源码。
    async def collect(self, project_id, directory):
        state = await self.inspect(self.store.get(project_id))
        if state and not state['State']['Running']:
            # 超时/超限已停止进程时，只重启可信 PID 1 以读取保留文件，不启动 Agent。
            await docker('start', state['Id'])
        # 同步可信收集器，确保复用项目容器时规则与后端一致。
        await self.put(project_id, '/opt/codeguard/file_policy.py', (PROJECT_ROOT / 'app/workspace/file_policy.py').read_bytes())
        await self.put(project_id, '/opt/codeguard/collect.py', (PROJECT_ROOT / 'docker/sandbox/collect.py').read_bytes())
        result = await self.exec(project_id, ['python3', '/opt/codeguard/collect.py', directory], root=True, limit=96 * 1024 * 1024)
        if result['exit_code']:
            message = result['stderr'][-2000:] or result['stdout'][-2000:]
            detail = message.removeprefix('CODEGUARD_SOURCE_POLICY: ').strip()
            if (result['exit_code'] == 2 and message.startswith('CODEGUARD_SOURCE_POLICY: ')
                    and detail.startswith(('不接收链接', '项目结果超出'))):
                raise SourceCollectionError(detail)
            raise RuntimeError(message)
        return {name: base64.b64decode(data) for name, data in json.loads(result['stdout']).items()}

    # 输入安装开关；作用是在自主执行期间开放受控安装，收尾时关闭。
    async def installation(self, project_id, enabled):
        validation = 'from pathlib import Path; paths=[Path("/opt/environment"),Path("/home/agent/.local"),Path("/home/agent/.local/lib"),Path("/home/agent/.local/bin")]; assert not any(p.is_symlink() for p in paths), "环境目录不允许符号链接"'
        await self.checked(project_id, ['/usr/bin/python3', '-c', validation], root=True)
        if enabled:
            await self.put(project_id, '/run/codeguard/install-enabled', b'0')
            await self.checked(project_id, ['mkdir', '-p', '/home/agent/.local/lib', '/home/agent/.local/bin'], root=True)
            await self.checked(project_id, ['chown', '-R', '1000:1000', '/opt/environment', '/home/agent/.local'], root=True)
        else:
            await self.checked(project_id, ['rm', '-f', '/run/codeguard/install-enabled'], root=True)
            await self.checked(project_id, ['chown', '-R', '0:0', '/opt/environment', '/home/agent/.local/lib', '/home/agent/.local/bin'], root=True)

    # 输入任务目录；收尾时冻结源码副本，不再提供按文件开放的阶段权限。
    async def freeze_source(self, project_id, root):
        await self.checked(project_id, ['chown', '-R', '0:0', root + '/source'], root=True)
        await self.checked(project_id, ['chmod', '-R', 'a-w', root + '/source'], root=True)

    # 输入任务目录；开放当前副本供统一 Agent 编辑，历史任务仍由 root 持有。
    async def autonomous_permissions(self, project_id, root):
        await self.checked(project_id, ['chown', '-R', '1000:1000', root + '/source'], root=True)
        await self.checked(project_id, ['chmod', '-R', 'u+rwX', root + '/source'], root=True)

    # 输入项目 ID；作用是监控整容器磁盘预算，超限停止容器；默认是周期检查，支持存储驱动硬配额另行配置。
    async def watch_disk(self, project_id):
        failures = 0
        while True:
            try:
                state = json.loads((await docker('inspect', '--size', self.store.get(project_id)['container_id']))['stdout'])[0]
            except (RuntimeError, ValueError, KeyError, IndexError) as exc:
                failures += 1
                # 统计与临时文件删除可能竞争；短暂失败不会立即中断 Agent。
                if failures >= 5:
                    await self.stop(project_id)
                    raise RuntimeError('连续 5 次无法统计容器磁盘，已停止执行：' + str(exc)) from exc
            else:
                failures = 0
                if state.get('SizeRw', 0) > self.disk_limit:
                    await self.stop(project_id)
                    raise RuntimeError('项目容器超过磁盘预算，已停止')
            await asyncio.sleep(2)

    # 输入项目 ID；作用是保留容器磁盘，仅停止进程并清除 tmpfs 凭据。
    async def stop(self, project_id):
        client = self.clients.pop(project_id, None)
        if client:
            await client.stop()
        project = self.store.get(project_id)
        if project and project.get('container_id'):
            await docker('stop', '--time', '3', project['container_id'], timeout=20)
            self.store.update(project_id, status='stopped')

    # 输入项目 ID；输出删除的容器 ID；按项目标签覆盖当前、历史及创建后未写入数据库的容器。
    async def remove_project(self, project_id):
        result = await docker('ps', '-aq', '--filter', f'label=codeguard.project={project_id}')
        identities = result['stdout'].split()
        # 在任何删除前逐一验证归属，避免误删其他项目容器。
        for identity in identities:
            await self.inspect({'project_id': project_id, 'container_id': identity})
        client = self.clients.pop(project_id, None)
        if client:
            await client.stop()
        for identity in identities:
            await docker('rm', '--force', '--volumes', identity)
        return identities

    # 输入无；作用是停止本服务使用的容器并关闭代理，保留所有项目映射及磁盘。
    async def close(self):
        for project_id in list(self.clients):
            await self.stop(project_id)
        if self.proxy:
            await self.proxy.close()
