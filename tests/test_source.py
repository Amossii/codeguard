"""语言无关快照与安全传输边界。"""
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

from app.workspace.file_policy import delivery_files
from app.workspace.source import archive, snapshot


class SourceTests(unittest.TestCase):
    # 真实收集器对目录链接、文件链接和 FIFO 均拒收，不读取链接目标或返回部分成功快照。
    def test_collector_rejects_nonportable_files_with_policy_marker(self):
        project = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            task = Path(directory)
            source, runtime = task / 'source', task / 'runtime'
            source.mkdir()
            runtime.mkdir()
            (source / 'src').mkdir()
            (source / 'src/main.cc').write_text('int main() {}')
            (task / 'private').write_text('must not be read')
            (task / 'baseline-files.json').write_text(json.dumps(['src/main.cc']))
            shutil.copy(project / 'docker/sandbox/collect.py', runtime)
            shutil.copy(project / 'app/workspace/file_policy.py', runtime)
            for kind in ('directory_link', 'file_link', 'fifo'):
                with self.subTest(kind=kind):
                    invalid = source / 'invalid'
                    if kind == 'directory_link':
                        invalid.symlink_to('src', target_is_directory=True)
                    elif kind == 'file_link':
                        invalid.symlink_to(task / 'private')
                    else:
                        os.mkfifo(invalid)
                    result = subprocess.run([sys.executable, '-P', str(runtime / 'collect.py'), str(source)],
                                            check=False, capture_output=True, text=True, timeout=5)
                    self.assertEqual(result.returncode, 2)
                    self.assertTrue(result.stderr.startswith('CODEGUARD_SOURCE_POLICY: '))
                    self.assertEqual(result.stdout, '')
                    self.assertNotIn('must not be read', result.stderr)
                    invalid.unlink()
    # 输入修复源码、测试、配置、旧资源与新生成物；交付只过滤新增生成物，保留删除。
    def test_delivery_policy_preserves_tests_and_existing_resources(self):
        baseline = {'src/a.cc': b'old', 'test/tmp/fixture.bin': b'fixture', 'obsolete.cc': b'old'}
        candidate = {'src/a.cc': b'fixed', 'test/tmp/fixture.bin': b'fixture',
                     'tests/test_a.cc': b'test', 'tests/data/repro.bin': b'input',
                     'CMakeLists.txt': b'build test', 'requirements.txt': b'dep',
                     'test/tmp/generated.icc': b'temporary', 'test/run.log': b'log',
                     'src/a.o': b'object', 'build/a.cc': b'generated', '.env': b'secret'}
        result = delivery_files(baseline, candidate)
        self.assertEqual(set(result), {'src/a.cc', 'test/tmp/fixture.bin', 'tests/test_a.cc',
                                      'tests/data/repro.bin', 'CMakeLists.txt', 'requirements.txt'})
        with self.assertRaisesRegex(ValueError, '越界'):
            delivery_files(baseline, {'../outside': b'bad'})

    # 真实运行镜像收集脚本：超过预算的临时文件不被读取，原有同目录资源与新增回归测试保留。
    def test_collector_excludes_large_test_outputs_before_budget(self):
        project = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            task = Path(directory)
            source = task / 'source'
            (source / 'test/tmp').mkdir(parents=True)
            (source / 'test/tmp/original.dat').write_bytes(b'fixture')
            (source / 'test/regression.cc').write_text('regression')
            with (source / 'test/tmp/generated.icc').open('wb') as output:
                output.truncate(65 * 1024 * 1024)
            (task / 'baseline-files.json').write_text(json.dumps(['test/tmp/original.dat']))
            runtime = task / 'runtime'
            runtime.mkdir()
            shutil.copy(project / 'docker/sandbox/collect.py', runtime)
            shutil.copy(project / 'app/workspace/file_policy.py', runtime)
            result = subprocess.run([sys.executable, '-P', str(runtime / 'collect.py'), str(source)],
                                    capture_output=True, check=True, text=True)
            self.assertEqual(set(json.loads(result.stdout)), {'test/tmp/original.dat', 'test/regression.cc'})
            (task / 'baseline-files.json').unlink()
            result = subprocess.run([sys.executable, '-P', str(runtime / 'collect.py'), str(source)],
                                    check=False, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('缺少可信原始文件清单', result.stderr)

    # 输入含普通仓库或 worktree 元数据的目录；快照与归档只应包含源码。
    def test_git_metadata_is_excluded(self):
        for worktree in (False, True):
            with self.subTest(worktree=worktree), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                (root / 'main.cc').write_bytes(b'int main() {}')
                if worktree:
                    (root / '.git').write_text('gitdir: /missing/repo/.git/worktrees/sample\n')
                else:
                    (root / '.git').mkdir()
                    (root / '.git/config').write_text('private metadata')
                files = snapshot(root)
                self.assertEqual(set(files), {'main.cc'})
                with tarfile.open(fileobj=io.BytesIO(archive(files))) as tar:
                    self.assertEqual(tar.getnames(), ['main.cc'])

    # 未知语言、锁文件和资源应传输；链接不能跟随至项目外部。
    def test_arbitrary_files_and_symlinks(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'program.newlanguage').write_bytes(b'hello')
            (root / 'dependencies.lock').write_bytes(b'locked')
            (root / 'resource.dat').write_bytes(b'\x00\x01')
            (root / 'node_modules').mkdir()
            (root / 'node_modules/ignored').write_bytes(b'dependency')
            files = snapshot(root)
            self.assertEqual(set(files), {'program.newlanguage', 'dependencies.lock', 'resource.dat'})
            with tarfile.open(fileobj=io.BytesIO(archive(files))) as tar:
                self.assertEqual({member.name for member in tar}, set(files))
            (root / 'link').symlink_to('/etc/passwd')
            with self.assertRaisesRegex(ValueError, '链接'):
                snapshot(root)
