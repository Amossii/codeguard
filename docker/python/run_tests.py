"""可信 pytest 入口：先加载镜像中的框架，再加入项目/依赖路径；不生成源码产物。"""
import os
from pathlib import Path
import sys

os.environ["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
os.environ.pop("PYTEST_ADDOPTS", None)
import pytest

# 引擎已从可信镜像加载；项目及 wheel 依赖只在断网测试进程中导入。
sys.path[:0] = ["/workspace/project", "/workspace/project/src", "/deps/site-packages"]
mode = sys.argv[1]
if mode == "generated":
    targets = ["/workspace/tests"]
else:
    targets = [str(file) for file in Path("/workspace/project").rglob("*.py")
               if (file.name.startswith("test_") or file.name.endswith("_test.py"))]
if not targets:
    targets = ["/workspace/empty-tests"]
args = ["-q", "--import-mode=importlib", "-c", "/opt/codeguard/pytest.ini", "-p", "no:cacheprovider",
        "--basetemp=/tmp/pytest", "--junitxml=/results/junit.xml"]
if mode == "generated":
    args += ["--noconftest"]
raise SystemExit(pytest.main([*args, *targets]))
