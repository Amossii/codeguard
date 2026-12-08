#!/usr/bin/env bash
set -euo pipefail
# 输入：可选 --install-only 或 --background；准备依赖和镜像后以前台或后台方式启动。
install_only=false
background=false
for argument in "$@"; do
    case "$argument" in
        --install-only) install_only=true ;;
        --background) background=true ;;
        *) echo "用法：$0 [--install-only | --background]" >&2; exit 1 ;;
    esac
done
if [[ "$install_only" == true && "$background" == true ]]; then
    echo "--install-only 与 --background 不能同时使用。" >&2
    exit 1
fi
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
# 读取本机私有启动配置；该目录已被 Git 忽略，仓库不携带个人路径或凭据。
if [[ -f .codeguard/start.env ]]; then
    source .codeguard/start.env
fi
# 放宽 OpenCode 客户端输出预算；实际请求仍受模型声明和服务端限制。
export OPENCODE_EXPERIMENTAL_OUTPUT_TOKEN_MAX="${OPENCODE_EXPERIMENTAL_OUTPUT_TOKEN_MAX:-2147483647}"
export CODEGUARD_MAX_CONCURRENT_TASKS="${CODEGUARD_MAX_CONCURRENT_TASKS:-8}"
# 配置错误应在下载和构建前失败。
if [[ ! "$CODEGUARD_MAX_CONCURRENT_TASKS" =~ ^[0-9]+$ ]] || [[ ! "$CODEGUARD_MAX_CONCURRENT_TASKS" =~ [1-9] ]]; then
    echo "CODEGUARD_MAX_CONCURRENT_TASKS 必须为正整数。" >&2
    exit 1
fi
export PORT="${PORT:-8001}"
port="$PORT"
base_url="http://127.0.0.1:${port}"

# 启动前先检查端口，避免占用时仍下载依赖、构建镜像；仅安装模式不需要端口。
if [[ "$install_only" != true ]]; then
    python3 -m app.service_control
fi

uv sync --locked
./scripts/build-sandbox.sh
if [[ "$install_only" == true ]]; then exit 0; fi

# 输入：后台服务 PID；作用：退出时让 FastAPI 取消任务、停止容器进程并保留项目磁盘。
cleanup() {
    if [[ -n "${server_pid:-}" ]]; then
        kill -TERM "$server_pid" 2>/dev/null || true
        wait "$server_pid" 2>/dev/null || true
    fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# 构建期间端口可能被其他进程占用，启动前再次检查。
.venv/bin/python -m app.service_control

if [[ "$background" == true ]]; then
    mkdir -p .codeguard/logs
    log_file="$PWD/.codeguard/logs/server-$port.log"
    # 忽略终端挂断并断开标准输入输出；前台脚本仍等待就绪，失败由 cleanup 收尾。
    nohup .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port "$port" \
        --timeout-graceful-shutdown 10 >>"$log_file" 2>&1 </dev/null &
else
    .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port "$port" --timeout-graceful-shutdown 10 &
fi
server_pid=$!

# 最多等待约 30 秒；若进程提前退出，直接报告失败。
ready=false
for ((attempt = 0; attempt < 100; attempt++)); do
    if ! kill -0 "$server_pid" 2>/dev/null; then
        echo "FastAPI 启动失败。${log_file:+请查看日志：$log_file}" >&2
        exit 1
    fi
    if curl --noproxy '*' --fail --silent --max-time 1 "$base_url/health" >/dev/null; then
        ready=true
        break
    fi
    sleep 0.2
done
if [[ "$ready" != true ]]; then
    echo "等待 FastAPI 启动超时。${log_file:+请查看日志：$log_file}" >&2
    exit 1
fi

echo "服务已就绪，最多并发 $CODEGUARD_MAX_CONCURRENT_TASKS 个任务；接口文档：$base_url/docs"
if [[ "$background" == true ]]; then
    echo "已后台运行，PID：$server_pid；日志：$log_file"
    echo "运行 PORT=$port ./stop.sh 停止服务，项目容器保留。"
    # 就绪后将生命周期交给 stop.sh，正常退出启动脚本时不再终止服务。
    trap - EXIT INT TERM
    exit 0
fi
echo "按 Ctrl+C 或在另一终端运行 PORT=$port ./stop.sh 停止服务，项目容器保留。"
wait "$server_pid"
