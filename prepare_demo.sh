#!/usr/bin/env bash
set -euo pipefail

# 输入：可选目录名；输出：全新的漏洞样例；拒绝覆盖已有项目。
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
uv run --locked python - "${1:-sql-demo}" <<'PY'
from pathlib import Path
import shutil
import sys

from app.opencode import WORKSPACE_ROOT, workspace

target = (WORKSPACE_ROOT / sys.argv[1]).resolve()
if target.exists():
    raise SystemExit(f"目录已存在，保留原代码，请换一个名称：{target}")
target = workspace(sys.argv[1])
shutil.copyfile(Path('examples/sql-demo/vulnerable/orders.py'), target / 'orders.py')
print(f"样例已准备：{target}")
PY
