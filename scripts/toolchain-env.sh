#!/usr/bin/env bash
# 输入：无；作用：仅在当前进程树启用 CodeGuard 本地工具，不修改用户 shell 配置。
codeguard_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
export PATH="$codeguard_root/.tools/bin:$codeguard_root/.tools/node/bin:$PATH"
unset codeguard_root
