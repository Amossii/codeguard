"""后台启动验收：真实独立 Uvicorn，隔离依赖安装、Docker 和用户项目状态。"""

import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path

import httpx

from app.agent.opencode import PROJECT_ROOT
from app.service_control import port_available


class BackgroundStartTests(unittest.TestCase):
    # 输入最小临时应用；输出可运行脚本目录及端口，不安装依赖、不构建镜像。
    def fixture(self, broken=False):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        for name in ['start.sh', 'stop.sh']:
            shutil.copy2(PROJECT_ROOT / name, root / name)
        for folder in ['app', 'scripts', 'bin', '.venv/bin']:
            (root / folder).mkdir(parents=True, exist_ok=True)
        (root / 'app/__init__.py').touch()
        shutil.copy2(PROJECT_ROOT / 'app/service_control.py', root / 'app/service_control.py')
        (root / 'app/main.py').write_text(
            'raise RuntimeError("intentional startup failure")\n' if broken else
            'from fastapi import FastAPI\napp = FastAPI()\n'
            '@app.get("/health")\ndef health(): return {"status": "ok"}\n')
        for name in ['scripts/build-sandbox.sh', 'bin/uv']:
            script = root / name
            script.write_text('#!/bin/sh\nexit 0\n')
            script.chmod(0o755)
        interpreter = root / '.venv/bin/python'
        interpreter.write_text('#!/bin/sh\nexec ' + shlex.quote(str(PROJECT_ROOT / '.venv/bin/python')) + ' "$@"\n')
        interpreter.chmod(0o755)
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        env = {**os.environ, 'PORT': str(port), 'PATH': str(root / 'bin') + os.pathsep + os.environ['PATH']}
        return root, port, env

    # 后台启动返回后服务仍响应，重复启动拒绝，原 stop.sh 能正常关闭同一服务。
    def test_background_lifecycle(self):
        root, port, env = self.fixture()
        process_id = None
        try:
            result = subprocess.run([str(root / 'start.sh'), '--background'], cwd=root, env=env,
                                    capture_output=True, text=True, check=False, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            process_id = int(re.search(r'PID：(\d+)', result.stdout)[1])
            self.assertIn('已后台运行', result.stdout)
            log = root / f'.codeguard/logs/server-{port}.log'
            self.assertTrue(log.exists())
            self.assertIn('Uvicorn running', log.read_text())
            os.kill(process_id, signal.SIGHUP)
            with httpx.Client(trust_env=False) as client:
                self.assertEqual(client.get(f'http://127.0.0.1:{port}/health').json(), {'status': 'ok'})
            duplicate = subprocess.run([str(root / 'start.sh'), '--background'], cwd=root, env=env,
                                       capture_output=True, text=True, check=False, timeout=10)
            self.assertNotEqual(duplicate.returncode, 0)
            self.assertIn('已被占用', duplicate.stderr)
        finally:
            stopped = subprocess.run([str(root / 'stop.sh'), '--timeout', '5'], cwd=root, env=env,
                                     capture_output=True, text=True, check=False, timeout=10)
            # 仅作测试失败兜底，使用本次已确认创建的 PID，不接触其他服务。
            if process_id is not None and not port_available(port):
                os.kill(process_id, 15)
        self.assertEqual(stopped.returncode, 0, stopped.stderr)
        self.assertTrue(port_available(port))

    # 应用导入失败时启动命令非零退出，错误保存在日志，不声称后台就绪。
    def test_background_startup_failure(self):
        root, port, env = self.fixture(broken=True)
        result = subprocess.run([str(root / 'start.sh'), '--background'], cwd=root, env=env,
                                capture_output=True, text=True, check=False, timeout=10)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('FastAPI 启动失败', result.stderr)
        self.assertIn('intentional startup failure', (root / f'.codeguard/logs/server-{port}.log').read_text())
        self.assertTrue(port_available(port))

    # 互斥选项必须在安装或后台进程启动前失败。
    def test_incompatible_options(self):
        root, _, env = self.fixture()
        result = subprocess.run([str(root / 'start.sh'), '--background', '--install-only'], cwd=root, env=env,
                                capture_output=True, text=True, check=False, timeout=5)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('不能同时使用', result.stderr)
        self.assertFalse((root / '.codeguard/logs').exists())
