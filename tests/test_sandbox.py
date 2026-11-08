"""pytest 判定、测试冻结和 Docker 命令边界；不调用真实模型。"""

import asyncio
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from app.sandbox import PythonSandbox, test_snapshot as generated_snapshot, test_verdict as verdict


class SandboxTests(unittest.IsolatedAsyncioTestCase):
    # 创建独立任务和极小业务源码。
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.sandbox = PythonSandbox("abc123", self.root, {"service.py": b"value = 1\n"}, None)

    # 关闭 socket/容器状态并删除临时目录。
    async def asyncTearDown(self):
        with patch("app.sandbox.execute", new_callable=AsyncMock, return_value={"exit_code": 0}):
            await self.sandbox.close()
        self.temp.cleanup()

    # 测试成功必须有实际执行的用例，零收集、skip、xfail 与错误不能算通过。
    async def test_pytest_verdict_requires_executed_cases(self):
        xml = self.root / "junit.xml"
        for content, code, passed in [('<testsuites><testsuite><testcase name="ok"/></testsuite></testsuites>', 0, True),
                ('<testsuites><testsuite/></testsuites>', 0, False),
                ('<testsuites><testsuite><testcase><skipped/></testcase></testsuite></testsuites>', 0, False),
                ('<testsuites><testsuite><testcase><failure>bad</failure></testcase></testsuite></testsuites>', 1, False),
                ('<testsuites><testsuite><testcase><error>import</error></testcase></testsuite></testsuites>', 2, False)]:
            xml.write_text(content)
            self.assertEqual(verdict(code, xml, "generated")["passed"], passed)
        xml.write_text('<testsuites><testsuite/></testsuites>')
        self.assertEqual(verdict(5, xml, "original")["status"], "not_present")

    # 不允许由生成测试建立符号链接，让宿主机跟随读取其他文件。
    async def test_untrusted_report_symlink_is_rejected(self):
        target = self.root / "real.xml"
        target.write_text("secret")
        xml = self.root / "junit.xml"
        xml.symlink_to(target)
        self.assertEqual(verdict(0, xml, "generated")["status"], "missing_report")

    # 测试 Agent 只能生成 test_*.py，不能塞入检测配置或修改 conftest。
    async def test_freeze_rejects_configuration_and_links(self):
        for name in ("conftest.py", "pytest.ini"):
            file = self.sandbox.draft / name
            file.write_text("value = 1")
            with self.assertRaises(ValueError):
                self.sandbox.freeze()
            file.unlink()
        (self.sandbox.draft / "test_ok.py").write_text("def test_ok():\n    assert True\n")
        self.sandbox.freeze()
        before = generated_snapshot(self.sandbox.frozen)
        (self.sandbox.draft / "test_ok.py").write_text("def test_changed():\n    assert False\n")
        self.assertEqual(generated_snapshot(self.sandbox.frozen), before)

    # 测试容器断网、不挂载凭据/socket，普通用户、只读根、内存/PID/CPU 限制均下发给 Docker。
    async def test_resource_and_mount_flags(self):
        with patch("app.sandbox.execute", new_callable=AsyncMock,
                   return_value={"exit_code": 0, "stdout": "id", "stderr": ""}) as execute:
            await self.sandbox.launch("tests", ["python", "test.py"], [(self.root, "/workspace/project", True)])
        command = execute.call_args.args[0]
        for argument in ("--read-only", "--cap-drop=ALL", "--pids-limit=256", "--cpus=2", "--memory=2g"):
            self.assertIn(argument, command)
        self.assertEqual(command[command.index("--network") + 1], "none")
        self.assertNotIn("/var/run/docker.sock", " ".join(command))
        self.assertNotIn("auth.json", " ".join(command))
        self.assertIn("readonly", command[command.index("--mount") + 1])

    # 取消等待时仍请求 rm -f，不允许只终止宿主机 CLI 留下容器。
    async def test_cancelled_run_removes_container(self):
        async def command(args, *unused, **kwargs):
            if args[1] == "run":
                return {"exit_code": 0, "stdout": "id", "stderr": ""}
            if args[1] == "wait":
                raise asyncio.CancelledError()
            return {"exit_code": 0, "stdout": "", "stderr": ""}
        with patch("app.sandbox.execute", side_effect=command) as execute:
            with self.assertRaises(asyncio.CancelledError):
                await self.sandbox.run("tests", ["python", "test.py"])
        self.assertTrue(any(call.args[0][1:3] == ["rm", "--force"] for call in execute.call_args_list))
        self.assertEqual(self.sandbox.containers, set())

    # 固定测试入口验证 token，不接受任意命令参数，也不在未授权时运行测试。
    async def test_control_socket_rejects_unauthorized_calls(self):
        self.sandbox.bridge = await asyncio.start_unix_server(self.sandbox._handle_test, str(self.sandbox.socket), limit=8192)
        with patch.object(self.sandbox, "run_tests", new_callable=AsyncMock) as run:
            reader, writer = await asyncio.open_unix_connection(str(self.sandbox.socket))
            writer.write(b"POST /run-tests HTTP/1.1\r\nAuthorization: Bearer wrong\r\nContent-Length: 0\r\n\r\n")
            await writer.drain()
            response = await reader.read()
            writer.close()
            await writer.wait_closed()
        self.assertIn(b"403", response.split(b"\r\n")[0])
        run.assert_not_awaited()

    # --only-binary 不能单独阻止显式本地路径/URL 的源码构建，必须先验证声明格式。
    async def test_dependency_preflight_rejects_source_build_inputs(self):
        from app.sandbox import wheel_requirements
        self.assertEqual(wheel_requirements('# comment\nrequests>=2 # note\npytest; python_version>="3.12"\n'),
                         ['requests>=2', 'pytest; python_version>="3.12"'])
        for value in ("-e .", "-r other.txt", "./package", "--index-url https://example.com",
                      "package @ https://example.com/package.tar.gz", "package @ git+https://example.com/repo"):
            with self.assertRaises(ValueError):
                wheel_requirements(value)
        self.assertEqual(wheel_requirements("package @ https://example.com/package.whl"),
                         ["package @ https://example.com/package.whl"])

    # 宿主机外部改动冻结文件也不能绕过测试基准校验，任何容器运行前就应拒绝。
    async def test_modified_frozen_tests_are_rejected_before_execution(self):
        (self.sandbox.draft / "test_value.py").write_text("def test_value():\n    assert True\n")
        self.sandbox.freeze()
        (self.sandbox.frozen / "test_value.py").write_text("def test_value():\n    pass\n")
        with patch.object(self.sandbox, "run", new_callable=AsyncMock) as run:
            with self.assertRaises(RuntimeError):
                await self.sandbox.run_tests(self.sandbox.frozen, self.root / "evidence")
        run.assert_not_awaited()
