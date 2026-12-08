"""源码快照与交付共用的文件规则；不按编程语言限制修复文件。"""
from pathlib import PurePosixPath

EXCLUDED = {'.git', '.venv', 'venv', 'node_modules', '__pycache__', '.pytest_cache',
            '.cache', '.codeguard', 'artifacts', '.tools', 'build', 'dist', 'target', '.codeguard-build'}
GENERATED_DIRS = {'tmp', 'temp', 'logs', '.mypy_cache', '.ruff_cache', 'CMakeFiles', 'Testing'}
GENERATED_SUFFIXES = {'.o', '.obj', '.a', '.so', '.dll', '.exe', '.pyc', '.pyo', '.log', '.gcda', '.gcno'}


# 输入项目相对路径与可选原始文件清单；输出是否保留，原有测试资源不会按生成物规则丢弃。
def include_file(name, baseline=None):
    path = PurePosixPath(name)
    if path.is_absolute() or '..' in path.parts or not path.parts:
        raise ValueError('候选文件路径越界')
    if any(part in EXCLUDED for part in path.parts) or path.name == '.env':
        return False
    if baseline is None or name in baseline:
        return True
    return not (any(part in GENERATED_DIRS for part in path.parts[:-1])
                or path.suffix.lower() in GENERATED_SUFFIXES
                or path.name in {'CMakeCache.txt', 'compile_commands.json', '.coverage'}
                or '.so.' in path.name)


# 输入原始与候选快照；输出可交付的完整候选，过滤新生成物并保留真实删除。
def delivery_files(baseline, candidate):
    return {name: content for name, content in candidate.items() if include_file(name, baseline)}
