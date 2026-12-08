#!/usr/bin/env bash
set -euo pipefail

# 输入：可选 --timeout 秒数；按项目目录与 PORT 查找服务，等待 FastAPI 完成退出清理。
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
python_bin=python3
if [[ -x .venv/bin/python ]]; then
    python_bin=.venv/bin/python
fi
exec "$python_bin" - "$PWD" "$@" <<'PY'
import argparse
import os
from pathlib import Path
import select
import signal
import sys
import time

from app.service_control import port_available, port_diagnostic

parser = argparse.ArgumentParser(prog='./stop.sh', description='关闭当前项目的 CodeGuard 服务，保留项目容器和磁盘。')
parser.add_argument('--timeout', type=float, default=60, help='等待正常退出的秒数，默认 60；超时不强杀')
args = parser.parse_args(sys.argv[2:])
if not 0 < args.timeout <= 86400:
    parser.error('--timeout 必须大于 0 且不超过 86400')
try:
    port = int(os.environ.get('PORT', '8001'))
    if not 1 <= port <= 65535:
        raise ValueError
except ValueError:
    parser.error('PORT 必须为 1–65535 的整数')
root = Path(sys.argv[1]).resolve()


# 输入 /proc 进程目录；输出是否为本项目、本端口的 uvicorn 服务，拒绝仅凭端口杀进程。
def matches(process):
    try:
        if (process / 'cwd').resolve() != root:
            return False
        command = (process / 'cmdline').read_bytes().rstrip(b'\0').decode().split('\0')
        if '-m' in command:
            module = command.index('-m')
            application = command[module + 1:module + 3]
        elif command and Path(command[0]).name == 'uvicorn':
            application = ['uvicorn', *command[1:2]]
        elif len(command) > 1 and Path(command[1]).name == 'uvicorn':
            application = ['uvicorn', *command[2:3]]
        else:
            return False
        if application != ['uvicorn', 'app.main:app']:
            return False
        configured_port = command[command.index('--port') + 1] if '--port' in command else '8000'
        return int(configured_port) == port
    except (OSError, ValueError, UnicodeError, IndexError):
        return False


handles = []
try:
    for process in Path('/proc').iterdir():
        if not process.name.isdigit() or not matches(process):
            continue
        try:
            # pidfd 绑定进程身份，避免 PID 被复用时误发信号。
            descriptor = os.pidfd_open(int(process.name))
            handles.append(descriptor)
            if not matches(process):
                handles.remove(descriptor)
                os.close(descriptor)
                continue
            signal.pidfd_send_signal(descriptor, signal.SIGTERM)
            print(f'已请求关闭 CodeGuard：PID {process.name}，端口 {port}。', flush=True)
        except ProcessLookupError:
            continue
    if not handles:
        if not port_available(port):
            print(f'未找到当前项目可关闭的服务，但端口 {port} 仍被占用。', file=sys.stderr)
            print(port_diagnostic(port), file=sys.stderr)
            sys.exit(1)
        print(f'本项目在端口 {port} 没有运行中的服务。')
        sys.exit(0)
    deadline = time.monotonic() + args.timeout
    pending = list(handles)
    while pending:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            print('等待退出超时，未强制终止；服务可能仍在保存任务产物或停止容器，可稍后重试。', file=sys.stderr)
            sys.exit(1)
        exited, _, _ = select.select(pending, [], [], min(remaining, 1))
        pending = [descriptor for descriptor in pending if descriptor not in exited]
    print('CodeGuard 服务已关闭；项目数据保留。')
except PermissionError:
    print('没有权限关闭服务，请使用启动服务的同一用户运行此脚本。', file=sys.stderr)
    sys.exit(1)
finally:
    for descriptor in handles:
        os.close(descriptor)
PY
