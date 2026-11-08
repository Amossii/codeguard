#!/usr/bin/env bash
set -euo pipefail

# 输入：目录、可选需求、修复轮数及总秒数；输出：实时检测与修复进度。
if (( $# < 1 || $# > 4 )); then
    echo "用法：$0 目录 ['用户需求'] [最大修复轮数，默认3] [总秒数，默认7200]" >&2
    exit 1
fi
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
if [[ ! -x .venv/bin/python ]]; then
    echo "请先运行 ./start.sh。" >&2
    exit 1
fi
.venv/bin/python - "$1" "${2:-}" "${3:-3}" "${4:-7200}" <<'PY' |
import json
import sys

print(json.dumps({"directory": sys.argv[1], "requirement": sys.argv[2], "max_rounds": int(sys.argv[3]),
                  "timeout_seconds": int(sys.argv[4])}, ensure_ascii=False))
PY
    curl --noproxy '*' -N --fail-with-body --silent --show-error --connect-timeout 5 \
        -H 'Content-Type: application/json' --data-binary @- \
        "http://127.0.0.1:${PORT:-8000}/tasks/run" |
    .venv/bin/python -u -m app.stream_output
