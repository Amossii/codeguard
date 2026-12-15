#!/usr/bin/env bash
set -euo pipefail

# 从脚本所在的 CodeGuard 目录提交 hello 仓库的交互式需求检查与修复任务。
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

./check.sh git@github.com:amossii2/hello.git \
  '依据原始需求检查并修复缺陷，保持已有接口和行为兼容。我开启了交互模式，你必须问我几个问题。比如说：你今天中午吃了什么。如果无法问，在最终的报告里面也展示一下。' \
  --base-branch main \
  --delivery branch \
  --original-requirements "$(cat "$HOME/project/code/hello/需求.md")" \
  --interactive
