"""可信文件收集器：只输出普通项目文件，拒绝链接，排除构建/依赖产物。"""
import base64
import json
import os
import sys
from pathlib import Path

# 安全导入模式不自动搜索脚本目录；显式加入 root 管理的可信运行时路径。
sys.path.insert(0, str(Path(__file__).resolve().parent))
from file_policy import EXCLUDED, include_file


# 输入项目目录；输出 JSON 字节快照，语言无关；文件数和总量设独立传输预算。
def main():
    root = Path(sys.argv[1])
    manifest = root.parent / 'baseline-files.json'
    if not manifest.exists():
        raise ValueError('缺少可信原始文件清单，不能判断新增生成物；请迁移旧任务清单或新建任务')
    baseline = set(json.loads(manifest.read_text()))
    files, total = {}, 0
    for directory, dirs, names in os.walk(root, followlinks=False):
        dirs[:] = sorted(name for name in dirs if name not in EXCLUDED)
        for name in dirs:
            if (Path(directory) / name).is_symlink():
                relative = (Path(directory) / name).relative_to(root).as_posix()
                raise ValueError(f'不接收链接目录：{relative}')
        for name in sorted(names):
            file = Path(directory) / name
            relative = file.relative_to(root).as_posix()
            if not include_file(relative, baseline):
                continue
            if file.is_symlink() or not file.is_file():
                raise ValueError(f'不接收链接或特殊文件：{relative}')
            content = file.read_bytes()
            total += len(content)
            if total > 64 * 1024 * 1024 or len(files) >= 20000:
                raise ValueError('项目结果超出 64MiB/20000 文件的传输预算')
            files[str(relative)] = base64.b64encode(content).decode()
    print(json.dumps(files))

if __name__ == '__main__':
    try:
        main()
    except ValueError as exc:
        print('CODEGUARD_SOURCE_POLICY: ' + str(exc), file=sys.stderr)
        sys.exit(2)
