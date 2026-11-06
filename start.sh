#!/usr/bin/env bash
set -euo pipefail

# 无参数；切换到脚本所在目录，保证从任意目录启动时都使用本项目。
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
port="${PORT:-8000}"
base_url="http://127.0.0.1:${port}"

uv sync --locked

# 输入：后台服务 PID；作用：退出时让 FastAPI 执行清理，停止 OpenCode。
cleanup() {
    if [[ -n "${server_pid:-}" ]]; then
        kill -TERM "$server_pid" 2>/dev/null || true
        wait "$server_pid" 2>/dev/null || true
    fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# 先确认端口空闲，避免把启动请求发给同端口的其他服务。
.venv/bin/python - "$port" <<'PY'
import socket
import sys

with socket.socket() as sock:
    sock.bind(("127.0.0.1", int(sys.argv[1])))
PY

.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port "$port" &
server_pid=$!

# 最多等待约 30 秒；若进程提前退出，直接报告失败。
ready=false
for ((attempt = 0; attempt < 100; attempt++)); do
    if ! kill -0 "$server_pid" 2>/dev/null; then
        echo "FastAPI 启动失败。" >&2
        exit 1
    fi
    if curl --noproxy '*' --fail --silent --max-time 1 "$base_url/health" >/dev/null; then
        ready=true
        break
    fi
    sleep 0.2
done
if [[ "$ready" != true ]]; then
    echo "等待 FastAPI 启动超时。" >&2
    exit 1
fi

echo "正在启动 OpenCode Server…"
curl --noproxy '*' --fail-with-body --silent --show-error --max-time 40 \
    -X POST "$base_url/opencode/start"
echo
echo "服务已就绪，接口文档：$base_url/docs"
echo "按 Ctrl+C 停止 FastAPI 和 OpenCode Server。"
wait "$server_pid"
