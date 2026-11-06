#!/usr/bin/env bash
set -euo pipefail

# 输入：目录、需求、可选模式及验证配置；输出：实时检测与修复进度。
if (( $# < 2 || $# > 4 )); then
    echo "用法：$0 目录 '用户需求' [detect|repair] [sql-demo]" >&2
    exit 1
fi
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
if [[ ! -x .venv/bin/python ]]; then
    echo "请先运行 ./start.sh。" >&2
    exit 1
fi
.venv/bin/python - "$1" "$2" "${3:-detect}" "${4:-}" <<'PY' |
import json
import sys

print(json.dumps({"directory": sys.argv[1], "requirement": sys.argv[2], "mode": sys.argv[3],
                  "verification_profile": sys.argv[4] or None}, ensure_ascii=False))
PY
    curl --noproxy '*' -N --fail-with-body --silent --show-error --connect-timeout 5 \
        -H 'Content-Type: application/json' --data-binary @- \
        "http://127.0.0.1:${PORT:-8000}/tasks/run" |
    .venv/bin/python -u -m app.stream_output
