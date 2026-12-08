"""使用真实本地 bare 上游验证 Git 流程；不访问用户远程或 SSH key。"""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.workspace.git_workspace import GitWorkspace, validate_repository_url
from app.workspace.source import snapshot


class GitWorkspaceTests(unittest.IsolatedAsyncioTestCase):
    # 输入临时目录；创建真实 master 上游和一个提交，返回独立被测工作区。
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.workspace = GitWorkspace(self.root / 'repos')
        self.upstream = self.root / 'upstream.git'
        self.seed = self.root / 'seed'
        await self.workspace.git(self.root, 'init', '--bare', '--initial-branch=master', str(self.upstream))
        await self.workspace.git(self.root, 'clone', str(self.upstream), str(self.seed))
        (self.seed / 'main.py').write_text('answer = 1\n')
        (self.seed / '.env').write_text('KEEP=1\n')
        await self.workspace.git(self.seed, 'add', '.')
        await self.workspace.git(self.seed, 'commit', '-m', 'baseline')
        await self.workspace.git(self.seed, 'push', 'origin', 'HEAD')

    # 测试专用：只绕过 API 的协议校验，真实执行 clone/fetch/checkout。
    async def prepare(self, task='first', branch=None):
        with patch('app.workspace.git_workspace.validate_repository_url'):
            return await self.workspace.prepare(str(self.upstream), 'project', task, branch)

    # 验证修复分支保留上游父提交，主分支不变，排除文件不被删除。
    async def test_branch_push_and_reuse_fetch(self):
        info = await self.prepare()
        path = Path(info['workdir'])
        baseline = snapshot(path)
        candidate = {**baseline, 'main.py': b'answer = 2\n'}
        await self.workspace.deliver(info, baseline, candidate, 'branch')
        self.assertEqual(info['status'], 'pushed')
        self.assertEqual(await self.workspace.git(self.upstream, 'rev-parse', 'master'), info['base_commit'])
        self.assertEqual(await self.workspace.git(self.upstream, 'rev-parse', info['branch'] + '^'), info['base_commit'])
        self.assertEqual((path / '.env').read_text(), 'KEEP=1\n')
        (self.seed / 'main.py').write_text('answer = 3\n')
        await self.workspace.git(self.seed, 'commit', '-am', 'upstream update')
        await self.workspace.git(self.seed, 'push', 'origin', 'HEAD')
        second = await self.prepare('second', 'master')
        self.assertNotEqual(second['base_commit'], info['base_commit'])
        self.assertEqual((path / 'main.py').read_text(), 'answer = 3\n')
        self.assertEqual(await self.workspace.git(path, 'rev-parse', info['branch']), info['commit'])

    # 验证主分支快进合并并推送，修复提交和本地主分支保持一致。
    async def test_merge_and_push_master(self):
        info = await self.prepare()
        baseline = snapshot(Path(info['workdir']))
        await self.workspace.deliver(info, baseline, {**baseline, 'main.py': b'answer = 2\n'}, 'main')
        self.assertEqual(info['pushed_branch'], 'master')
        self.assertEqual(await self.workspace.git(self.upstream, 'rev-parse', 'master'), info['commit'])
        self.assertEqual(await self.workspace.git(info['workdir'], 'branch', '--show-current'), 'master')

    # 验证无改动不提交，脏目录不覆盖。
    async def test_no_changes_and_dirty_rejection(self):
        info = await self.prepare()
        baseline = snapshot(Path(info['workdir']))
        await self.workspace.deliver(info, baseline, baseline, 'branch')
        self.assertEqual(info['status'], 'no_changes')
        (Path(info['workdir']) / 'untracked.txt').write_text('keep')
        with self.assertRaisesRegex(ValueError, '未提交'):
            await self.prepare('second')

    # 验证远程主分支竞争时停止交付，保留修复 commit，不覆盖远程新提交。
    async def test_upstream_update_blocks_main_push(self):
        info = await self.prepare()
        baseline = snapshot(Path(info['workdir']))
        (self.seed / 'other.py').write_text('upstream\n')
        await self.workspace.git(self.seed, 'add', '.')
        await self.workspace.git(self.seed, 'commit', '-m', 'concurrent update')
        await self.workspace.git(self.seed, 'push', 'origin', 'HEAD')
        with self.assertRaisesRegex(ValueError, '远程主分支已更新'):
            await self.workspace.deliver(info, baseline, {**baseline, 'main.py': b'answer = 2\n'}, 'main')
        self.assertIn('commit', info)
        self.assertNotEqual(await self.workspace.git(self.upstream, 'rev-parse', 'master'), info['commit'])

    # 验证推送被服务端拒绝时，修复提交仍保留在磁盘，不能报告 pushed。
    async def test_push_rejection_keeps_commit(self):
        info = await self.prepare()
        baseline = snapshot(Path(info['workdir']))
        hook = self.upstream / 'hooks' / 'pre-receive'
        hook.write_text('#!/bin/sh\nexit 1\n')
        hook.chmod(0o755)
        with self.assertRaisesRegex(RuntimeError, 'Git push'):
            await self.workspace.deliver(info, baseline, {**baseline, 'main.py': b'answer = 2\n'}, 'branch')
        self.assertEqual(info['status'], 'committed')
        self.assertEqual(await self.workspace.git(info['workdir'], 'rev-parse', 'HEAD'), info['commit'])

    # 输入宿主机检测期间的代码变化；不能将未验证内容提交。
    async def test_changed_host_source_rejected(self):
        info = await self.prepare()
        baseline = snapshot(Path(info['workdir']))
        (Path(info['workdir']) / 'main.py').write_text('unverified\n')
        with self.assertRaisesRegex(ValueError, '未提交'):
            await self.workspace.deliver(info, baseline, {**baseline, 'main.py': b'answer = 2\n'}, 'branch')

    # 输入各种 URL；只允许预期远程协议和无密码认证形式。
    def test_url_validation(self):
        for url in ('git@github.com:owner/repo.git', 'ssh://git@example.com:2222/owner/repo.git', 'https://github.com/owner/repo'):
            self.assertEqual(validate_repository_url(url), url)
        for url in ('file:///tmp/repo', '/tmp/repo', '-evil', 'https://token@github.com/a/b', 'ssh://git:secret@example.com/a', 'git@host:a\ncommand'):
            with self.assertRaises(ValueError):
                validate_repository_url(url)

    # 真实提交/推送后重新 clone，源码与生成测试同属一个 commit，测试可从新目录定位源码运行。
    async def test_generated_tests_are_pushed_and_run_in_fresh_checkout(self):
        import sys

        from app.sandbox.runtime import command

        (self.seed / 'tests').mkdir()
        (self.seed / 'tests/test_existing.py').write_text('# original test must stay unchanged\n')
        await self.workspace.git(self.seed, 'add', '.')
        await self.workspace.git(self.seed, 'commit', '-m', 'original tests')
        await self.workspace.git(self.seed, 'push', 'origin', 'HEAD')
        for mode in ('branch', 'main'):
            with self.subTest(mode=mode):
                info = await self.prepare('export-' + mode)
                baseline = snapshot(Path(info['workdir']))
                directory = 'tests/codeguard/export-' + mode
                test_file = directory + '/test_answer.py'
                content = (b"from pathlib import Path\nimport unittest\n"
                           b"class AnswerTests(unittest.TestCase):\n"
                           b"    # Read the delivered source relative to this test in a fresh checkout.\n"
                           b"    def test_answer(self):\n"
                           b"        root = Path(__file__).resolve().parents[3]\n"
                           b"        self.assertEqual((root / 'main.py').read_text(), 'answer = 2\\n')\n"
                           b"if __name__ == '__main__': unittest.main()\n")
                candidate = {**baseline, 'main.py': b'answer = 2\n', test_file: content,
                             'test/tmp/generated.icc': b'test output', 'tests/run.log': b'log',
                             directory + '/README.md': f'Run: python {test_file}\n'.encode()}
                await self.workspace.deliver(info, baseline, candidate, mode)
                self.assertNotIn('test/tmp/generated.icc', info['changed_files'])
                self.assertNotIn('tests/run.log', info['changed_files'])
                self.assertIn(test_file, info['changed_files'])
                self.assertFalse((Path(info['workdir']) / 'test/tmp/generated.icc').exists())
                checkout = self.root / ('checkout-' + mode)
                await self.workspace.git(self.root, 'clone', '--branch', info['pushed_branch'], str(self.upstream), str(checkout))
                self.assertEqual((checkout / test_file).read_bytes(), content)
                self.assertEqual((checkout / 'tests/test_existing.py').read_bytes(), baseline['tests/test_existing.py'])
                self.assertEqual(await self.workspace.git(checkout, 'rev-parse', 'HEAD'), info['commit'])
                result = await command([sys.executable, str(checkout / test_file)])
                self.assertEqual(result['exit_code'], 0, result['stderr'])
