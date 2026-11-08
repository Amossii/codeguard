"""定位项目工具与 CodeGuard 受管工具，不要求调用方手动修改 PATH。"""

import shutil
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


# 输入：项目/配置目录与工具名；输出：可执行路径；JS 按 Node 目录层级找本地工具，再受管工具，最后 PATH。
def executable(path: Path, name: str) -> str | None:
    if name in {"eslint", "tsc"}:
        # 子目录配置可能共用仓库根目录或 monorepo 祖先的 node_modules。
        for directory in (path, *path.parents):
            local = directory / "node_modules" / ".bin" / name
            if local.is_file():
                return str(local.resolve())
    managed = PROJECT_ROOT / ".tools" / "bin" / name
    if managed.is_file():
        return str(managed)
    return shutil.which(name)
