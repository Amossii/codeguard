#!/usr/bin/env bash
set -euo pipefail
# 输入配置环境变量；输出通用 OpenCode 沙箱镜像，Docker 自身缓存未变化的构建层。
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
command -v docker >/dev/null
command -v opencode >/dev/null
docker info >/dev/null
mkdir -p .tools/sandbox-build
exec 8>.tools/sandbox-build.lock
flock 8
cp "$(command -v opencode)" .tools/sandbox-build/opencode
cp docker/sandbox/Dockerfile .tools/sandbox-build/Dockerfile
rm -rf .tools/sandbox-build/runtime .tools/sandbox-build/app
rm -f .tools/sandbox-build/requirements.txt
mkdir -p .tools/sandbox-build/runtime
cp docker/sandbox/*.py .tools/sandbox-build/runtime/
cp app/workspace/file_policy.py .tools/sandbox-build/runtime/
docker build --tag "${CODEGUARD_SANDBOX_IMAGE:-codeguard-sandbox:1}" .tools/sandbox-build
