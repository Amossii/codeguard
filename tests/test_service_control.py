"""端口冲突回归：真实监听 socket 与 uvicorn 进程，隔离现有服务和 Docker。"""

import os
import socket
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from app.agent.opencode import PROJECT_ROOT
from app.service_control import port_available


class ServiceControlTests(unittest.TestCase):
    # 输入无；真实占用一个系统分配的端口，供关闭/启动冲突检查复用。
    def listener(self):
        sock = socket.socket()
        sock.bind(('127.0.0.1', 0))
        sock.listen()
        self.addCleanup(sock.close)
        return sock, sock.getsockname()[1]

    # 别的服务占用端口时明确报错，不谎报已关闭，也不终止监听者。
    def test_stop_reports_foreign_listener(self):
        sock, port = self.listener()
        result = subprocess.run([str(PROJECT_ROOT / 'stop.sh')], cwd=PROJECT_ROOT,
                                env={**os.environ, 'PORT': str(port)}, capture_output=True,
                                text=True, check=False, timeout=15)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('仍被占用', result.stderr)
        self.assertFalse(port_available(port))
        self.assertGreater(sock.fileno(), 0)

    # 端口冲突在依赖同步前失败；用 uv 替身标记，避免测试意外触发下载或 Docker 构建。
    def test_start_checks_port_before_install(self):
        _, port = self.listener()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            marker = root / 'called'
            fake = root / 'uv'
            fake.write_text('#!/bin/sh\ntouch "$TEST_START_MARKER"\nexit 77\n')
            fake.chmod(0o755)
            env = {**os.environ, 'PORT': str(port), 'PATH': str(root) + os.pathsep + os.environ['PATH'],
                   'TEST_START_MARKER': str(marker)}
            result = subprocess.run([str(PROJECT_ROOT / 'start.sh')], cwd=PROJECT_ROOT, env=env,
                                    capture_output=True, text=True, check=False, timeout=15)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn('已被占用', result.stderr)
            self.assertNotIn('Traceback', result.stderr)
            self.assertFalse(marker.exists())

    # 当前目录的模块启动和 console-script 启动都能关闭，避免只匹配 python -m 一种形式。
    def test_stop_accepts_both_uvicorn_commands(self):
        for command in ([str(PROJECT_ROOT / '.venv/bin/python'), '-m', 'uvicorn'],
                        [str(PROJECT_ROOT / '.venv/bin/uvicorn')]):
            with self.subTest(command=command):
                with socket.socket() as sock:
                    sock.bind(('127.0.0.1', 0))
                    port = sock.getsockname()[1]
                server = subprocess.Popen([*command, 'app.main:app', '--host', '127.0.0.1', '--port', str(port),
                                           '--lifespan', 'off'], cwd=PROJECT_ROOT,
                                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                try:
                    deadline = time.monotonic() + 5
                    while port_available(port):
                        self.assertIsNone(server.poll())
                        if time.monotonic() > deadline:
                            self.fail('临时 uvicorn 启动超时')
                        time.sleep(0.02)
                    result = subprocess.run([str(PROJECT_ROOT / 'stop.sh'), '--timeout', '5'], cwd=PROJECT_ROOT,
                                            env={**os.environ, 'PORT': str(port)}, capture_output=True,
                                            text=True, check=False, timeout=10)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn('服务已关闭', result.stdout)
                    server.wait(timeout=5)
                    self.assertTrue(port_available(port))
                finally:
                    if server.poll() is None:
                        server.terminate()
                        server.wait(timeout=5)

    # 即使调用终端未设置 PORT，启动脚本也必须把 8001 导出给预检查，避免检查与监听端口分离。
    def test_start_exports_default_port_to_precheck(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            marker = root / 'precheck-port'
            fake_python = root / 'python3'
            fake_python.write_text('#!/bin/sh\nprintf "%s" "$PORT" > "$TEST_PORT_MARKER"\n')
            fake_python.chmod(0o755)
            fake_uv = root / 'uv'
            fake_uv.write_text('#!/bin/sh\nexit 77\n')
            fake_uv.chmod(0o755)
            env = {**os.environ, 'PORT': '', 'PATH': str(root) + os.pathsep + os.environ['PATH'],
                   'TEST_PORT_MARKER': str(marker)}
            result = subprocess.run([str(PROJECT_ROOT / 'start.sh')], cwd=PROJECT_ROOT, env=env,
                                    capture_output=True, text=True, check=False, timeout=5)
            self.assertEqual(result.returncode, 77, result.stderr)
            self.assertEqual(marker.read_text(), '8001')
