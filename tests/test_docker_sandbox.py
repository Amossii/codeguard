"""真实 Docker 隔离与 pytest 集成测试；不调用模型 API。"""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from app.opencode import DEFAULT_OUTPUT_TOKEN_MAX
from app.checks import execute
from app.sandbox import IMAGE, PythonSandbox


class DockerSandboxTests(unittest.IsolatedAsyncioTestCase):
    # 明确检查实际镜像；缺 Docker/镜像时跳过，不能把模拟结果冒充真实隔离测试。
    @classmethod
    def setUpClass(cls):
        if not shutil.which("docker"):
            raise unittest.SkipTest("Docker 未安装")
        checked = subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True, timeout=20)
        if checked.returncode:
            raise unittest.SkipTest("先执行 ./scripts/build-python-sandbox.sh")

    # 每个测试创建独立工作副本与控制 socket。
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.sandbox = PythonSandbox(self.root.name.replace("-", ""), self.root,
            {"service.py": b"value = 1\n", "README.md": b"value must equal 2\n", "pyproject.toml": b'[project]\nname="example"\n'}, None)
        self.sandbox.config = {}
        self.sandbox.auth_file = None
        await self.sandbox.prepare()

    # 无论断言结果如何都回收本测试容器，不留后台执行。
    async def asyncTearDown(self):
        await self.sandbox.close()
        self.temp.cleanup()

    # 固定同一测试在错误实现失败、修改实现后通过；原有测试缺失明确记为 not_present。
    async def test_real_failing_then_passing_pytest(self):
        (self.sandbox.draft / "test_value.py").write_text("from service import value\ndef test_value():\n    assert value == 2\n")
        self.sandbox.freeze()
        before = await self.sandbox.run_tests(self.sandbox.frozen, self.root / "before")
        self.assertFalse(before["passed"], before)
        self.assertEqual(before["suites"]["generated"]["counts"]["failed"], 1)
        self.assertEqual(before["suites"]["original"]["status"], "not_present")
        (self.sandbox.project / "service.py").write_text("value = 2\n")
        after = await self.sandbox.run_tests(self.sandbox.frozen, self.root / "after")
        self.assertTrue(after["passed"], after)
        self.assertEqual(before["test_hashes"], after["test_hashes"])
        self.assertEqual(self.sandbox.containers, set())

    # 验证进程 UID、只读源码、断网、无 Docker socket/模型凭据/测试触发 socket。
    async def test_offline_test_container_boundaries(self):
        probe = '''import os,socket,json
from pathlib import Path
assert os.getuid()!=0
for path in ['/var/run/docker.sock','/run/credentials/auth.json','/control/test.sock']:
    assert not Path(path).exists(),path
try:
    Path('/workspace/project/service.py').write_text('changed')
except OSError:
    pass
else:
    raise AssertionError('source writable')
sock=socket.socket();sock.settimeout(1)
assert sock.connect_ex(('1.1.1.1',80))!=0
print(json.dumps({'uid':os.getuid(),'offline':True,'source_readonly':True}))
'''
        result = await self.sandbox.run("probe", ["/opt/venv/bin/python", "-I", "-c", probe])
        self.assertEqual(result["exit_code"], 0, result)
        self.assertTrue(json.loads(result["stdout"])["offline"])
        self.assertEqual(result["network"], "none")

    # 在真实 fixer 容器验证源码可写、配置/固定测试不可写，并运行固定 codeguard-test 入口。
    async def test_agent_mounts_and_test_command_bridge(self):
        (self.sandbox.draft / "test_value.py").write_text("from service import value\ndef test_value():\n    assert value == 2\n")
        self.sandbox.freeze()
        name, backend = await self.sandbox.start_agent("security-fixer", ["service.py"])
        try:
            environment = await execute(["docker", "exec", name, "/opt/venv/bin/python", "-I", "-c",
                "import os; print(os.environ['OPENCODE_EXPERIMENTAL_OUTPUT_TOKEN_MAX'])"], self.root)
            self.assertEqual(environment["exit_code"], 0, environment)
            self.assertEqual(environment["stdout"].strip(), os.environ.get(
                "OPENCODE_EXPERIMENTAL_OUTPUT_TOKEN_MAX", DEFAULT_OUTPUT_TOKEN_MAX))
            probe = '''from pathlib import Path
Path('/workspace/project/service.py').write_text('value = 2\\n')
assert Path('/workspace/project/README.md').read_text() == 'value must equal 2\\n'
for name in ['/workspace/tests/test_value.py','/workspace/project/pyproject.toml','/workspace/project/README.md']:
    try: Path(name).write_text('tampered')
    except OSError: pass
    else: raise AssertionError(name+' writable')
'''
            checked = await execute(["docker", "exec", name, "/opt/venv/bin/python", "-I", "-c", probe], self.root)
            self.assertEqual(checked["exit_code"], 0, checked)
            command = await execute(["docker", "exec", name, "codeguard-test"], self.root, timeout=90)
            self.assertEqual(command["exit_code"], 0, command)
            self.assertTrue(json.loads(command["stdout"])["passed"], command)
            self.assertEqual(self.sandbox.tool_calls, 1)
        finally:
            await backend.stop()
            await self.sandbox.remove(name)

    # 真实超时后立即确认容器已删除，不能残留后台测试。
    async def test_timeout_removes_real_container(self):
        with self.assertRaises(TimeoutError):
            await self.sandbox.run("hang", ["/opt/venv/bin/python", "-I", "-c", "import time; time.sleep(60)"], timeout=0.2)
        self.assertEqual(self.sandbox.containers, set())

    # 现有 Python 扫描同样在断网容器中运行，测试 assert 不被当成业务漏洞。
    async def test_real_container_static_checks(self):
        (self.sandbox.project / "test_existing.py").write_text("def test_existing():\n    assert True\n")
        (self.sandbox.project / "bandit.py").write_text("raise RuntimeError('must not execute')\n")
        (self.sandbox.project / "ruff.py").write_text("raise RuntimeError('must not execute')\n")
        result = await self.sandbox.scan()
        self.assertEqual(result["findings"], [])
        self.assertEqual(result["coverage_gaps"], [])
        self.assertEqual(result["container_execution"]["network"], "none")

    # 两个沙箱同时执行同名模块/测试，预期值不同，各自成功证明源码和证据目录隔离。
    async def test_parallel_projects_have_isolated_test_results(self):
        import asyncio
        other = PythonSandbox("b" + self.sandbox.task_id, self.root / "second",
                              {"service.py": b"value = 7\n"}, None)
        other.config = {}
        other.auth_file = None
        try:
            await other.prepare()
            for sandbox, expected in [(self.sandbox, 1), (other, 7)]:
                (sandbox.draft / "test_value.py").write_text(
                    f"from service import value\ndef test_value():\n    assert value == {expected}\n")
                sandbox.freeze()
            first, second = await asyncio.gather(
                self.sandbox.run_tests(self.sandbox.frozen, self.root / "parallel-first"),
                other.run_tests(other.frozen, other.folder / "parallel-second"))
            self.assertTrue(first["passed"], first)
            self.assertTrue(second["passed"], second)
            self.assertNotEqual(first["test_hashes"], second["test_hashes"])
            self.assertEqual(self.sandbox.containers, set())
            self.assertEqual(other.containers, set())
        finally:
            await other.close()
