"""root 安装 broker：阶段开关、次数限制、包名校验与固定 apt 参数。"""
import json
import os
import re
import socketserver
import subprocess
from pathlib import Path


class Installer(socketserver.StreamRequestHandler):
    # 输入一行包名 JSON；输出日志，仅可信系统仓库的包可以由受控 root 进程安装。
    def handle(self):
        try:
            packages = json.loads(self.rfile.readline(8192))
            enabled = Path('/run/codeguard/install-enabled')
            if not enabled.exists():
                raise ValueError('当前阶段禁止系统包安装')
            count = int(enabled.read_text())
            if count >= 6:
                raise ValueError('本任务系统安装请求已达 6 次上限')
            if not isinstance(packages, list) or not packages or len(packages) > 40 or any(
                    not isinstance(item, str) or not re.fullmatch(r'[a-z0-9][a-z0-9+.-]*', item) for item in packages):
                raise ValueError('仅支持明确包名，每次最多 40 个')
            enabled.write_text(str(count + 1))
            env = {'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'HOME': '/root', 'DEBIAN_FRONTEND': 'noninteractive'}
            env.update(json.loads(Path('/run/codeguard/proxy.json').read_text()))
            outputs = []
            code = 0
            for args in (['update'], ['install', '-y', '--no-install-recommends', '--', *packages]):
                run = subprocess.run(['/usr/bin/apt-get', *args], env=env, capture_output=True, timeout=600)
                outputs.append((run.stdout + run.stderr).decode(errors='replace')[-200000:])
                code = run.returncode
                if code:
                    break
            result = {'exit_code': code, 'output': '\n'.join(outputs)}
        except Exception as exc:
            result = {'exit_code': 1, 'output': str(exc)}
        self.wfile.write(json.dumps(result).encode())

if __name__ == '__main__':
    target = Path('/run/codeguard/install.sock')
    target.unlink(missing_ok=True)
    with socketserver.UnixStreamServer(str(target), Installer) as server:
        os.chmod(target, 0o666)
        server.serve_forever()
