#!/usr/bin/env bash
set -euo pipefail

# 输入：可选的目录名和需求；输出：可读的实时进度，默认生成二分查找示例。
if (( $# != 0 && $# != 2 )); then
    echo "用法：$0 [工作目录 '代码需求']" >&2
    exit 1
fi

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
port="${PORT:-8000}"
directory="${1:-binary-search}"
prompt="${2:-请创建 binary_search.py，实现 Python 二分查找，找到返回索引，否则返回 -1。直接使用文件编辑工具。}"

if [[ ! -x .venv/bin/python ]]; then
    echo "请先在另一个终端运行 ./start.sh，等待服务就绪。" >&2
    exit 1
fi

# 使用 JSON 序列化处理引号和换行；-N 确保事件抵达时立即显示。
.venv/bin/python - "$directory" "$prompt" <<'PY' |
import json
import sys

print(json.dumps({"directory": sys.argv[1], "prompt": sys.argv[2]}, ensure_ascii=False))
PY
    curl --noproxy '*' -N --fail-with-body --silent --show-error \
        --connect-timeout 5 \
        -H 'Content-Type: application/json' \
        --data-binary @- "http://127.0.0.1:${port}/opencode/run" |
    .venv/bin/python -u -m app.stream_output
