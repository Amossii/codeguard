#!/usr/bin/env bash
set -euo pipefail
# 输入：无；输出：含当前 OpenCode 与锁定 Python 依赖的镜像；只将显式文件加入构建上下文。
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
command -v docker >/dev/null || { echo "请先安装 Docker Engine 并允许当前用户访问 Docker。" >&2; exit 1; }
docker info >/dev/null
sandbox_image="${CODEGUARD_PYTHON_IMAGE:-codeguard-python:0.5}"
opencode_binary="$(command -v opencode)"
mkdir -p .tools/sandbox-build
exec 8>.tools/sandbox-build.lock
flock 8
container_apps=(app/__init__.py app/checks.py app/detection.py app/native_checks.py app/project.py app/toolchain.py)
fingerprint="$( { sha256sum "$opencode_binary" uv.lock pyproject.toml docker/python/Dockerfile docker/python/*.py docker/python/pytest.ini "${container_apps[@]}"; } | sha256sum | awk '{print $1}')"
if [[ -f .tools/sandbox-image.sha256 && "$(cat .tools/sandbox-image.sha256)" == "$fingerprint" ]] &&
   docker image inspect "$sandbox_image" >/dev/null 2>&1; then
    echo "Python 沙箱镜像已就绪：$sandbox_image"
    exit 0
fi
uv export --locked --no-emit-project --no-annotate --no-header --format requirements-txt --output-file .tools/sandbox-build/requirements.txt >/dev/null
cp "$opencode_binary" .tools/sandbox-build/opencode
rm -rf .tools/sandbox-build/app .tools/sandbox-build/runtime
mkdir -p .tools/sandbox-build/app .tools/sandbox-build/runtime
cp "${container_apps[@]}" .tools/sandbox-build/app/
cp docker/python/*.py docker/python/pytest.ini .tools/sandbox-build/runtime/
cp docker/python/Dockerfile .tools/sandbox-build/Dockerfile
docker build --tag "$sandbox_image" .tools/sandbox-build
printf '%s\n' "$fingerprint" > .tools/sandbox-image.sha256
echo "Python 沙箱镜像已构建：$sandbox_image"
