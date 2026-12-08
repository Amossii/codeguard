"""服务端口预检与占用诊断；只读诊断其他服务，不按端口终止进程。"""

import os
import re
import socket
import subprocess
import sys


# 输入端口；输出是否可绑定，与 uvicorn 一样允许地址复用，避免 TIME_WAIT 被误判为监听服务。
def port_available(port):
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(('127.0.0.1', port))
        except OSError:
            return False
    return True


# 输入已占用端口；输出 Docker 发布端口及监听信息，缺少工具/权限时保留可执行的排查提示。
def port_diagnostic(port):
    lines = [f'端口 {port} 已被占用。']
    try:
        result = subprocess.run(['docker', 'ps', '--format', '{{.Names}}\t{{.Ports}}'],
                                capture_output=True, text=True, check=False, timeout=3)
        for row in result.stdout.splitlines():
            if re.search(rf':{port}->', row):
                lines.append('Docker 容器：' + row)
    except (OSError, subprocess.TimeoutExpired):
        pass
    try:
        result = subprocess.run(['ss', '-ltnp', f'sport = :{port}'],
                                capture_output=True, text=True, check=False, timeout=3)
        if result.returncode == 0 and result.stdout.strip():
            lines.append(result.stdout.strip())
    except (OSError, subprocess.TimeoutExpired):
        pass
    alternative = next((candidate for candidate in range(port + 1, min(port + 11, 65536))
                        if port_available(candidate)), None)
    if alternative is not None:
        lines.append(f'可换用空闲端口：PORT={alternative} ./start.sh；关闭时使用 PORT={alternative} ./stop.sh。')
    lines.append('不会自动关闭占用端口的其他服务。')
    return '\n'.join(lines)


# 输入 PORT 环境变量；端口无效或被占用时返回非零，在下载、构建镜像前阻止启动。
def main():
    try:
        port = int(os.environ.get('PORT', '8001'))
        if not 1 <= port <= 65535:
            raise ValueError
    except ValueError:
        print('PORT 必须为 1–65535 的整数。', file=sys.stderr)
        return 1
    if not port_available(port):
        print(port_diagnostic(port), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
