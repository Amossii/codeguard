#!/usr/bin/env bash
set -euo pipefail

# 输入：无；作用：同步 Python、安装锁定的 JS 工具和缺失的 Clang，无需 sudo。
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
project_root="$PWD"
source "$project_root/scripts/toolchain-env.sh"
node_version="22.22.2"
llvm_version="${CODEGUARD_LLVM_VERSION:-18}"
if [[ ! "$llvm_version" =~ ^[0-9]+$ ]]; then
    echo "CODEGUARD_LLVM_VERSION 必须为发行版仓库提供的 LLVM 主版本号。" >&2
    exit 1
fi
mkdir -p .tools/bin
# 并行启动时避免 npm ci/原生工具解包互相覆盖。
exec 9>.tools/install.lock
flock 9
command -v uv >/dev/null || { echo "请先安装 uv：https://docs.astral.sh/uv/getting-started/installation/" >&2; exit 1; }
uv sync --locked

# 输入：无；作用：复用兼容 Node，缺少时校验官方归档 SHA-256 后本地安装。
install_node() {
    if command -v node >/dev/null && command -v npm >/dev/null &&
       node -e 'const [major,minor]=process.versions.node.split(".").map(Number);process.exit(major>22||(major===22&&minor>=13)?0:1)'; then
        return
    fi
    case "$(uname -s):$(uname -m)" in
        Linux:x86_64) node_platform="linux-x64" ;;
        Linux:aarch64|Linux:arm64) node_platform="linux-arm64" ;;
        *) echo "Node 自动安装目前支持 Linux x64/arm64；请先安装 Node >=22.13 与 npm。" >&2; exit 1 ;;
    esac
    local stage archive
    stage="$(mktemp -d "$project_root/.tools/node-stage.XXXXXX")"
    archive="node-v${node_version}-${node_platform}.tar.xz"
    echo "安装 Node ${node_version} 到 .tools/node…"
    curl --fail --location --retry 3 --connect-timeout 15 --max-time 600 \
        "https://nodejs.org/dist/v${node_version}/${archive}" -o "$stage/$archive"
    curl --fail --location --retry 3 --connect-timeout 15 --max-time 60 \
        "https://nodejs.org/dist/v${node_version}/SHASUMS256.txt" -o "$stage/SHASUMS256.txt"
    (cd "$stage" && awk -v file="$archive" '$2 == file {print}' SHASUMS256.txt > selected.sha256 &&
        test -s selected.sha256 && sha256sum --check selected.sha256)
    mkdir "$stage/root"
    tar -xJf "$stage/$archive" --strip-components=1 -C "$stage/root"
    "$stage/root/bin/node" --version
    if [[ -d .tools/node ]]; then mv .tools/node "$stage/previous"; fi
    mv "$stage/root" .tools/node
    rm -rf -- "$stage"
    hash -r
}

# 输入：无；作用：为受管 JS 工具创建包装器，直接 API 启动时也可找到本地 Node。
write_js_wrappers() {
    local tool
    for tool in eslint tsc; do
        cat > ".tools/bin/$tool" <<'WRAPPER'
#!/usr/bin/env bash
set -euo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
if [[ -x "$root/.tools/node/bin/node" ]]; then node_bin="$root/.tools/node/bin/node"; else node_bin="$(command -v node)"; fi
case "$(basename -- "$0")" in
    eslint) cli="$root/tools/javascript/node_modules/eslint/bin/eslint.js" ;;
    tsc) cli="$root/tools/javascript/node_modules/typescript/bin/tsc" ;;
esac
exec "$node_bin" "$cli" "$@"
WRAPPER
        chmod +x ".tools/bin/$tool"
    done
}

# 输入：无；作用：锁文件改变或安装损坏时运行 npm ci，不触碰被检查项目的依赖。
install_javascript() {
    local signature
    signature="$(cat tools/javascript/package.json tools/javascript/package-lock.json | sha256sum | awk '{print $1}')"
    if [[ ! -f .tools/javascript.sha256 || "$(cat .tools/javascript.sha256)" != "$signature" ]] ||
       ! node tools/javascript/node_modules/eslint/bin/eslint.js --version >/dev/null 2>&1 ||
       ! node tools/javascript/node_modules/typescript/bin/tsc --version >/dev/null 2>&1; then
        echo "安装 CodeGuard 的 ESLint / TypeScript（npm ci）…"
        npm ci --prefix tools/javascript --ignore-scripts --include=optional --no-audit --no-fund
        printf '%s\n' "$signature" > .tools/javascript.sha256
    fi
    write_js_wrappers
}

# 输入：无；作用：下载发行版软件包及缺失依赖，解包到 .tools/native，不改系统软件包状态。
install_native() {
    if command -v clang >/dev/null && command -v clang++ >/dev/null && command -v clang-tidy >/dev/null &&
       clang --version >/dev/null 2>&1 && clang++ --version >/dev/null 2>&1 && clang-tidy --version >/dev/null 2>&1; then
        return
    fi
    if ! command -v apt-get >/dev/null || ! command -v dpkg-deb >/dev/null; then
        echo "Clang 自动安装目前支持 Debian/Ubuntu；其他系统请安装 clang 和 clang-tidy 后重试。" >&2
        exit 1
    fi
    local stage
    stage="$(mktemp -d "$project_root/.tools/native-stage.XXXXXX")"
    mkdir -p "$stage/packages" "$stage/root"
    echo "解析 Clang ${llvm_version} 与 clang-tidy 的发行版依赖…"
    LC_ALL=C apt-get -s --no-install-recommends install "clang-$llvm_version" "clang-tidy-$llvm_version" > "$stage/plan.txt"
    # 只使用 APT 的模拟计划选择包和版本。下载/解包不执行包安装脚本，也不执行 sudo。
    .venv/bin/python - "$stage/plan.txt" "$llvm_version" > "$stage/packages.txt" <<'PY'
import re
import sys
from pathlib import Path

# 资源头文件必须随本地编译器放置，不能只依赖系统已经安装的 common 包。
packages = {f"clang-{sys.argv[2]}": None, f"clang-tidy-{sys.argv[2]}": None,
            f"libclang-common-{sys.argv[2]}-dev": None}
for line in Path(sys.argv[1]).read_text().splitlines():
    match = re.match(r"^Inst (\S+)(?: \[[^]]+\])? \((\S+)", line)
    if match:
        packages[match[1]] = match[2]
for name, version in packages.items():
    print(f"{name}={version}" if version else name)
PY
    local -a packages
    mapfile -t packages < "$stage/packages.txt"
    (cd "$stage/packages" && apt-get download "${packages[@]}")
    local package
    for package in "$stage/packages/"*.deb; do
        dpkg-deb --extract "$package" "$stage/root"
    done
    printf '%s\n' "$llvm_version" > "$stage/root/llvm-version"
    # 先检测动态链接依赖，再替换已安装目录；失败时保留 staging 供排查。
    local lib_paths="" directory
    for directory in "$stage/root/usr/lib/"*-linux-gnu "$stage/root/usr/lib/llvm-$llvm_version/lib"; do
        if [[ -d "$directory" ]]; then lib_paths="$directory${lib_paths:+:$lib_paths}"; fi
    done
    LD_LIBRARY_PATH="$lib_paths${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" "$stage/root/usr/lib/llvm-$llvm_version/bin/clang" --version
    LD_LIBRARY_PATH="$lib_paths${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" "$stage/root/usr/lib/llvm-$llvm_version/bin/clang-tidy" --version
    if [[ -d .tools/native ]]; then mv .tools/native "$stage/previous"; fi
    mv "$stage/root" .tools/native
    local tool
    for tool in clang clang++ clang-tidy; do
        cat > ".tools/bin/$tool" <<'WRAPPER'
#!/usr/bin/env bash
set -euo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
native="$root/.tools/native"
version="$(cat "$native/llvm-version")"
lib_paths=""
for directory in "$native/usr/lib/"*-linux-gnu "$native/usr/lib/llvm-$version/lib"; do
    if [[ -d "$directory" ]]; then lib_paths="$directory${lib_paths:+:$lib_paths}"; fi
done
export LD_LIBRARY_PATH="$lib_paths${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
exec "$native/usr/lib/llvm-$version/bin/$(basename -- "$0")" "$@"
WRAPPER
        chmod +x ".tools/bin/$tool"
    done
    cp "$stage/packages.txt" .tools/native/packages.txt
    rm -rf -- "$stage"
    hash -r
}

install_node
install_javascript
install_native

# 工具能打印版本不代表能找到标准头文件；启动前检查实际 C/C++ 解析能力。
printf '#include <stdio.h>\nint main(void) { return 0; }\n' | clang -x c -fsyntax-only -
printf '#include <cstddef>\nint main() { return 0; }\n' | clang++ -x c++ -fsyntax-only -
.venv/bin/python -m ruff --version
.venv/bin/python -m bandit --version
node --version
eslint --version
tsc --version
clang --version
clang-tidy --version
echo "CodeGuard 工具链就绪；项目自身的编译数据库、ESLint/TS 配置及依赖仍由项目提供。"
