"""宿主机 Git 工作区：持有 SSH 认证，容器只接收源码快照。"""

import os
import re
import shlex
from pathlib import Path
from urllib.parse import urlsplit

from app.sandbox.runtime import command
from app.workspace.file_policy import delivery_files
from app.workspace.source import snapshot


# 输入远程地址；输出合法地址；支持 HTTPS、ssh:// 和 user@host:path，禁止本地协议及内嵌密码。
def validate_repository_url(value):
    if any(char.isspace() or ord(char) < 32 for char in value):
        raise ValueError('仓库地址不能包含空白或控制字符')
    if re.fullmatch(r'[\w.-]+@[\w.-]+:[\w./-]+', value):
        return value
    url = urlsplit(value)
    if (url.scheme not in ('https', 'ssh') or not url.hostname or not url.path.strip('/')
            or url.password or url.query or url.fragment or (url.scheme == 'https' and url.username)):
        raise ValueError('仓库地址须为 HTTPS 或 SSH 地址，不能嵌入密码')
    return value


class GitWorkspace:
    # 输入可选仓库根目录；状态由磁盘保存，一个 project_id 对应一个工作副本，调用方持有项目锁。
    def __init__(self, root=None):
        self.root = Path(root or os.environ.get('CODEGUARD_REPOS_DIR', Path.home() / 'codeguard-repos')).expanduser().resolve()

    # 输入仓库和 Git 参数；输出 stdout；禁用仓库 hooks、交互提示，SSH key 仅由宿主机使用。
    async def git(self, path, *args):
        key = os.environ.get('CODEGUARD_SSH_KEY')
        ssh = 'ssh -o BatchMode=yes -o StrictHostKeyChecking=yes'
        if key:
            ssh += ' -o IdentitiesOnly=yes -i ' + shlex.quote(str(Path(key).expanduser().resolve()))
        result = await command(['env', '-u', 'GIT_DIR', '-u', 'GIT_WORK_TREE', '-u', 'GIT_INDEX_FILE',
                                'GIT_TERMINAL_PROMPT=0', 'GIT_SSH_COMMAND=' + ssh,
                                'git', '-c', 'core.hooksPath=/dev/null', '-c', 'commit.gpgSign=false',
                                '-c', 'user.name=CodeGuard', '-c', 'user.email=codeguard@localhost',
                                '-C', str(path), *args], timeout=300)
        if result['exit_code']:
            raise RuntimeError(f'Git {args[0]} 失败：{result["stderr"][-2000:]}')
        return result['stdout'].strip()

    # 输入来源、项目与任务 ID；输出工作副本元数据；每次从最新远程基线新建分支，拒绝覆盖脏目录。
    async def prepare(self, url, project_id, task_id, base_branch=None):
        validate_repository_url(url)
        path = self.root / project_id
        self.root.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            await self.git(self.root, 'clone', '--no-checkout', '--', url, str(path))
        if path.is_symlink() or not (path / '.git').is_dir():
            raise ValueError('目标目录不是受管理的 Git 仓库')
        if await self.git(path, 'remote', 'get-url', 'origin') != url:
            raise ValueError('已有仓库的 origin 与请求地址不一致')
        # 首次 --no-checkout 的索引尚未建立；后续任务必须拒绝任何未提交修改。
        if (path / '.git' / 'index').exists() and await self.git(path, 'status', '--porcelain', '--untracked-files=all'):
            raise ValueError('仓库存在未提交修改，请先处理后再运行')
        if base_branch is None:
            refs = await self.git(path, 'ls-remote', '--symref', 'origin', 'HEAD')
            base_branch = next((line.split()[1].removeprefix('refs/heads/') for line in refs.splitlines()
                                if line.startswith('ref: refs/heads/')), None)
            if not base_branch:
                raise ValueError('无法识别远程默认分支，请指定 base_branch')
        await self.git(path, 'check-ref-format', 'refs/heads/' + base_branch)
        await self.git(path, 'fetch', '--no-tags', 'origin',
                       f'+refs/heads/{base_branch}:refs/remotes/origin/{base_branch}')
        base = await self.git(path, 'rev-parse', 'refs/remotes/origin/' + base_branch)
        branch = 'codeguard/' + task_id
        await self.git(path, 'checkout', '-b', branch, base)
        return {'workdir': str(path), 'base_branch': base_branch, 'base_commit': base, 'branch': branch,
                'status': 'prepared'}

    # 输入已验证的基线和候选；输出提交及推送结果。仅写差异，保留快照排除的文件；主分支仅快进。
    async def deliver(self, info, baseline, candidate, delivery):
        if delivery not in ('branch', 'main'):
            raise ValueError('交付模式仅支持 branch 或 main')
        path = Path(info['workdir'])
        if await self.git(path, 'status', '--porcelain', '--untracked-files=all'):
            raise ValueError('检测期间宿主机仓库出现未提交修改')
        if (await self.git(path, 'rev-parse', 'HEAD') != info['base_commit']
                or await self.git(path, 'branch', '--show-current') != info['branch']):
            raise ValueError('检测期间宿主机分支或提交发生变化')
        if snapshot(path) != baseline:
            raise ValueError('宿主机源码与已验证基线不一致')
        candidate = delivery_files(baseline, candidate)
        changed = sorted(name for name in baseline.keys() | candidate.keys() if baseline.get(name) != candidate.get(name))
        info['changed_files'] = changed
        info['changed_bytes'] = sum(len(candidate.get(name, b'')) for name in changed)
        if not changed:
            info.update(status='no_changes')
            return
        for name in changed:
            target = path / name
            if Path(name).is_absolute() or '..' in Path(name).parts or '.git' in Path(name).parts:
                raise ValueError('候选文件路径越界')
            if name in candidate:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(candidate[name])
            else:
                target.unlink()
        await self.git(path, '--literal-pathspecs', 'add', '--', *changed)
        await self.git(path, 'commit', '-m', 'CodeGuard: validated repairs')
        info['commit'] = await self.git(path, 'rev-parse', 'HEAD')
        info['status'] = 'committed'
        if delivery == 'branch':
            await self.git(path, 'push', 'origin', 'HEAD:refs/heads/' + info['branch'])
            info.update(status='pushed', pushed_branch=info['branch'])
        elif delivery == 'main':
            base_branch = info['base_branch']
            await self.git(path, 'fetch', '--no-tags', 'origin',
                           f'+refs/heads/{base_branch}:refs/remotes/origin/{base_branch}')
            if await self.git(path, 'rev-parse', 'refs/remotes/origin/' + base_branch) != info['base_commit']:
                raise ValueError('远程主分支已更新，保留修复提交，请基于最新代码重新验证')
            local_refs = (await self.git(path, 'for-each-ref', '--format=%(refname)', 'refs/heads/')).splitlines()
            if 'refs/heads/' + base_branch in local_refs:
                await self.git(path, 'checkout', base_branch)
                await self.git(path, 'merge', '--ff-only', info['base_commit'])
                if await self.git(path, 'rev-parse', 'HEAD') != info['base_commit']:
                    raise ValueError('本地主分支存在额外提交，停止自动合并')
            else:
                await self.git(path, 'checkout', '-b', base_branch, info['base_commit'])
            await self.git(path, 'merge', '--ff-only', info['branch'])
            await self.git(path, 'push', 'origin', 'HEAD:refs/heads/' + base_branch)
            info.update(status='pushed', pushed_branch=base_branch)
