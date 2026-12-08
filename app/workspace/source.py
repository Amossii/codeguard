"""与语言无关的源码传输和快照；不执行宿主机上的项目代码。"""

import hashlib
import io
import os
import tarfile
from pathlib import Path

from app.workspace.file_policy import EXCLUDED, include_file


class SourceCollectionError(ValueError):
    """可信收集器发现可纠正的交付文件违规；不表示传输或容器基础设施失败。"""


# 输入本地目录；输出全部项目文件的字节快照，包括未知语言和资源；拒绝链接及特殊文件。
def snapshot(path):
    files = {}
    total = 0
    for directory, dirs, names in os.walk(path, followlinks=False):
        dirs[:] = sorted(name for name in dirs if name not in EXCLUDED)
        for name in dirs:
            if (Path(directory) / name).is_symlink():
                raise ValueError(f"不接收符号链接目录：{name}")
        for name in sorted(names):
            file = Path(directory) / name
            relative = file.relative_to(path)
            # worktree 的 .git 是指向宿主机仓库的文件，也必须排除，避免污染容器独立仓库。
            if not include_file(relative.as_posix()):
                continue
            if file.is_symlink() or not file.is_file():
                raise ValueError(f"不接收链接或特殊文件：{relative}")
            content = file.read_bytes()
            total += len(content)
            if total > 64 * 1024 * 1024 or len(files) >= 20000:
                raise ValueError('项目超过 64MiB/20000 文件的传输预算')
            files[relative.as_posix()] = content
    if not files:
        raise ValueError("项目没有可传输的文件")
    return files


# 输入字节快照；输出仅含普通文件的 tar，不附带宿主机 UID、凭据或 Git 配置。
def archive(files):
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w") as tar:
        for name, content in files.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(content), 0o644
            tar.addfile(info, io.BytesIO(content))
    return output.getvalue()


# 输入文件快照和目标目录；作用是保存任务原始输入与候选以便审查。
def write_snapshot(files, directory):
    directory.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        target = directory / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)


# 输入字节快照；输出用于对比环境前后及测试冻结的内容摘要。
def hashes(files):
    return {name: hashlib.sha256(content).hexdigest() for name, content in files.items()}
