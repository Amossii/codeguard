#!/usr/bin/env bash
set -euo pipefail

# 参数说明（运行 ./check.sh --help 可查看完整说明）：
#   目录或Git_URL：必填，本地目录使用独立副本；远程仓库由后端 clone/fetch。
#   检测指令：可选，默认空；原始业务需求使用 --original-requirements 单独提供。
#   最大修复轮数：可选，默认 3，范围 1–10。
#   总秒数：可选，默认 7200，范围 1–86400。
#   --base-branch：仅远程有效，实际目标分支名；默认识别远程默认分支。
#   --delivery：仅远程有效，branch/main/patch；默认 branch。
#     branch：验证通过后，提交并推送 codeguard/<task_id> 修复分支。
#     main：验证通过后，合并修复分支并推送 --base-branch 指定的目标分支。
#           这里 main 是模式名称，不代表名为 main 的分支；目标也可以是 master。
#     patch：仅保存候选、补丁和报告，不提交、不推送。
# 示例：./check.sh git@github.com:owner/repo.git --base-branch master --delivery main

# 输入无；输出参数说明与示例；查看帮助不依赖 Python 环境或后端服务。
usage() {
    cat <<'HELP'
用法：
  ./check.sh 目录或Git_URL ['检测指令'] [最大修复轮数] [总秒数] [选项]

位置参数（按顺序填写）：
  目录或Git_URL   必填。本地目录路径，或 SSH/HTTPS 仓库地址。
  检测指令       可选，默认空。含空格时加引号；跳过可传 ''。
  最大修复轮数   可选，默认 3，范围 1–10。
  总秒数         可选，默认 7200，范围 1–86400，包含 Git 操作与检测修复。

选项：
  --base-branch 分支名
      仅远程仓库有效。指定实际目标分支，例如 master 或 main。
      省略时自动识别远程默认分支，每次从该分支最新提交开始修复。
  --delivery branch|main|patch
      仅远程仓库有效，默认 branch：
      branch  验证通过后提交并推送 codeguard/<task_id> 修复分支。
      main    验证通过后，快进合并到目标分支，再推送目标分支。
              main 是交付模式名，不是分支名！
              配合 --base-branch master，最终合并并推送的就是 master。
      patch   仅生成候选、补丁和报告，不提交、不推送。
  --original-requirements 原始需求
      可选。核对原始代码是否实现这些业务需求；位置参数用于检测指令。
  --interactive
      开启业务提问，终端选择选项或输入自定义答案；等待仍计入总秒数。
  -h, --help
      显示本说明，不发送检测请求。

示例：
  ./check.sh ./sample/shop-demo
  ./check.sh ./sample/shop-demo '' 2 600
  ./check.sh git@github.com:owner/repo.git
  ./check.sh git@github.com:owner/repo.git '修复订单问题' 2 600 --delivery branch
  ./check.sh git@github.com:owner/repo.git --base-branch master --delivery main
  ./check.sh git@github.com:owner/repo.git --delivery patch

配置（均可省略，在启动后端前设置）：
  CODEGUARD_REPOS_DIR  宿主机仓库目录，默认 ~/codeguard-repos，由后端自动创建。
  CODEGUARD_SSH_KEY    SSH 私钥路径，默认使用宿主机 SSH 配置/ssh-agent。
  PORT                后端端口，默认 8001；脚本应与后端使用相同端口。

说明：本地输入只修改独立副本，不覆盖原目录。远程验证失败不推送；
      目标分支被其他人更新时停止自动合并，不强制推送。
      Ctrl+C 仅断开订阅，后台任务继续；显式取消使用 POST /tasks/<task_id>/cancel。
HELP
}
for argument in "$@"; do
    if [[ "$argument" == "--help" || "$argument" == "-h" ]]; then
        usage
        exit 0
    fi
done
if (( $# < 1 )); then
    usage >&2
    exit 1
fi
source_base="$PWD"
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
if [[ ! -x .venv/bin/python ]]; then
    echo "请先运行 ./start.sh。" >&2
    exit 1
fi
# 先完成校验和复制，失败时不向服务发送空请求。路径按调用者当前目录解析。
request_json="$(.venv/bin/python - "$source_base" "$@" <<'PYTHON'
import argparse
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile

from app.workspace.git_workspace import validate_repository_url

parser = argparse.ArgumentParser(description="检测本地目录或 Git 仓库；远程默认验证通过后推送修复分支")
parser.add_argument("source", help="本地目录或 Git URL")
parser.add_argument("requirement", nargs="?", default="")
parser.add_argument("rounds", nargs="?", type=int, default=3)
parser.add_argument("timeout", nargs="?", type=int, default=7200)
parser.add_argument("--original-requirements", default="", help="原始业务需求；省略则不进行需求符合性检查")
parser.add_argument("--base-branch", default=None, help="远程目标分支，默认识别远程默认分支")
parser.add_argument("--delivery", choices=("branch", "main", "patch"), default=None,
                    help="branch 推送修复分支（默认）；main 合并推送目标分支；patch 仅输出补丁")
parser.add_argument("--interactive", action="store_true", help="允许模型向用户提问")
args = parser.parse_intermixed_args(sys.argv[2:])

# 输入调用参数；输出远程仓库请求或本地唯一副本请求；远程克隆交由后端执行。
def prepare_request():
    rounds, timeout = args.rounds, args.timeout
    if not 1 <= rounds <= 10 or not 0 < timeout <= 86400:
        raise ValueError("修复轮数必须为 1–10，总秒数必须为 1–86400")
    request = {"requirement": args.requirement, "max_rounds": rounds, "timeout_seconds": timeout}
    if args.original_requirements:
        request["original_requirements"] = args.original_requirements
    if args.interactive:
        request["interactive"] = True
    if args.source.startswith(("https://", "ssh://")) or ("@" in args.source and ":" in args.source):
        validate_repository_url(args.source)
        request.update(repository_url=args.source, delivery=args.delivery or "branch")
        if args.base_branch is not None:
            request["base_branch"] = args.base_branch
        print(f"远程仓库：{args.source}；交付模式：{request['delivery']}（验证通过才推送）", file=sys.stderr)
        return request
    if args.base_branch is not None or args.delivery is not None:
        raise ValueError("--base-branch 和 --delivery 仅用于 Git URL")
    workspace = (Path.cwd() / "opencode_tmp").resolve()
    supplied = Path(args.source).expanduser()
    source = (supplied if supplied.is_absolute() else Path(sys.argv[1]) / supplied).resolve()
    if not source.is_dir():
        raise ValueError(f"样例目录不存在或不是文件夹：{source}")
    if workspace.is_relative_to(source):
        raise ValueError("样例目录不能是 opencode_tmp 或其父目录，避免递归复制工作区")
    workspace.mkdir(parents=True, exist_ok=True)
    prefix = re.sub(r"[^a-zA-Z0-9_-]", "-", source.name)[:60] or "sample"
    target = Path(tempfile.mkdtemp(prefix=prefix + "-run-", dir=workspace))
    try:
        # 保留链接本身，不跟随链接复制外部数据；后端仍按现有规则校验链接。
        shutil.copytree(source, target, dirs_exist_ok=True, symlinks=True)
    except BaseException:
        shutil.rmtree(target)
        raise
    print(f"原始样例：{source}\n检测副本：{target}\n本次只修改副本，原始样例保持不变。", file=sys.stderr)
    return {"directory": target.name, "requirement": args.requirement, "max_rounds": rounds,
            "timeout_seconds": timeout, "project_key": str(source),
            **({"interactive": True} if args.interactive else {}),
            **({"original_requirements": args.original_requirements} if args.original_requirements else {})}

try:
    print(json.dumps(prepare_request(), ensure_ascii=False))
except (ValueError, OSError) as exc:
    print(f"准备检测请求失败：{exc}", file=sys.stderr)
    sys.exit(1)
PYTHON
)"
# 创建任务只返回 JSON；后续连接仅订阅状态，Ctrl+C 不会取消后台任务。
created="$(printf '%s\n' "$request_json" |
    curl --noproxy '*' --fail-with-body --silent --show-error --connect-timeout 5 \
        -H 'Content-Type: application/json' --data-binary @- \
        "http://127.0.0.1:${PORT:-8001}/tasks")"
task_id="$(printf '%s\n' "$created" | .venv/bin/python -c '
import json, re, sys
value = json.load(sys.stdin)["task_id"]
if not isinstance(value, str) or not re.fullmatch("[a-f0-9]{32}", value):
    raise SystemExit("服务返回的 task_id 无效")
print(value)
')"
echo "任务：$task_id"
echo "查询：http://127.0.0.1:${PORT:-8001}/tasks/$task_id"
echo "Ctrl+C 只停止订阅；取消任务请 POST /tasks/$task_id/cancel。"
formatter_args=()
for argument in "$@"; do
    if [[ "$argument" == "--interactive" ]]; then
        formatter_args=(--interactive --base-url "http://127.0.0.1:${PORT:-8001}" --task-id "$task_id")
    fi
done
curl --noproxy '*' -N --fail-with-body --silent --show-error --connect-timeout 5 \
    "http://127.0.0.1:${PORT:-8001}/tasks/$task_id/events" |
    .venv/bin/python -u -m app.stream_output "${formatter_args[@]}"
