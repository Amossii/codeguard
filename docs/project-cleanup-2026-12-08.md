# 项目清理记录（2026-12-08）

本次按用户要求清除实验中间产物和已停止的 CodeGuard 容器，检查当前源码、测试、脚本及引用关系。未提交或推送 Git 改动。

## 已删除

| 路径 | 原占用（MiB） | 原因 |
| --- | ---: | --- |
| `artifacts` | 119.250 | 用户授权清除全部实验中间产物 |
| `.tools/native` | 296.973 | 旧版宿主机 LLVM 工具链，当前流程仅在 Docker 内构建和检测 |
| `.tools/node` | 202.965 | 旧版宿主机 Node 工具链，当前流程不引用 |
| `.tools/bin` | 0.023 | 旧版工具包装脚本，依赖已废弃的工具目录 |
| `.tools/sandbox-build` | 204.492 | 可由 scripts/build-sandbox.sh 重建的镜像构建上下文 |
| `args.sh` | 0.004 | 无引用的 Bash 参数教学样例 |
| `output.txt` | 0.004 | 无引用的临时输出文件 |
| `prepare_demo.sh` | 0.004 | 旧 SQL 示例入口，引用的 examples/sql-demo 已被之前的改动删除 |
| `tools` | 0.004 | 仅剩空目录 |
| `app/__pycache__` | 0.395 | 可再生成的 Python/测试/静态检查缓存 |
| `tests/__pycache__` | 0.770 | 可再生成的 Python/测试/静态检查缓存 |
| `verification/__pycache__` | 0.387 | 可再生成的 Python/测试/静态检查缓存 |
| `docker/sandbox/__pycache__` | 0.020 | 可再生成的 Python/测试/静态检查缓存 |
| `.pytest_cache` | 0.047 | 可再生成的 Python/测试/静态检查缓存 |
| `.ruff_cache` | 0.121 | 可再生成的 Python/测试/静态检查缓存 |

文件清理前的已分配空间合计约 **825.5 MiB**；目录空间由文件系统统计，非文件内容长度。

删除容器：
- `codeguard-75cee6514c415d7c8e0345403f824fe4-0`（`0762fc25dd3e`），已停止；可写层约 204.9 MiB。

容器可写层是 Docker 报告值，不与文件统计合并声称精确物理磁盘回收量；镜像层及构建缓存共享，未做全局 prune。删除前取得项目锁并确认全部已记录任务为终态。同步清空该容器对应数据库项目的容器 ID/名称，将环境置为未知，下一次任务按既有流程重新创建容器。

## 保留及原因

- `app/`：通过 AST 检查引用，所有非包标记模块均被当前应用、测试或验证脚本引用；本次没有确认可删除的生产模块。引用存在不等于所有函数都必要，本次不据此作深层重构。
- `tests/` 与 `verification/fixtures/`：当前自动测试和端到端验收所需。`candidate_holdout.py` 被 `test_project_matrix.py` 引用，不能按“旧实验文件”直接删掉。
- `verification/`：可复用的验收程序、实验构造和统计逻辑，保留。DevBench v1 与 v2 之间存在导入/脚本调用关系，不能只删旧 oracle 而留下调用方。HumanEval 的控制器、配额恢复、重验及汇总脚本也有引用关系，保留以便重新实验；旧实验数据已清空，依赖旧结果路径的恢复和汇总不能直接运行。
- `verification/sql_demo.py`：不被生产路径使用，但它是可独立使用的 SQLite 正常行为/注入防护验收器，本次保留；旧 `prepare_demo.sh` 引用了已不存在的示例源码，单独删除该失效入口。
- `docs/`：保留实验方法、数值结果和技术设计。历史报告中指向 artifacts 的链接随本次删除失效，不能再逐项核验原始候选、补丁或工具日志；本次没有重算结果。
- `humaneval/`、`sample/`：测试数据和用户样例，不是运行中间产物。
- `hello.sh`：用户要求创建的仓库测试入口，保留。
- `.venv/`、`uv.lock`、镜像：当前运行依赖与可重建依据，保留。下次构建镜像时会重新生成 `.tools/sandbox-build`，这是预期行为。
- `.codeguard/projects.sqlite3`：保留历史任务元数据和模型设置表；未删除 204 条任务历史。对应历史 artifacts 已不存在，历史报告下载可能返回 404。
- `.git/`、既有未提交修改、宿主机托管 Git 仓库及远程分支：未清理。未按全局 `git clean` 清除用户文件。
- `.tools/sandbox-build.lock` 与 `.codeguard/locks/`：保留锁文件，避免并发操作因锁文件 inode 被替换而失去互斥。
- 其他项目的 Docker 容器、共享镜像和卷：未清理。

## 后续可选整理

如果今后确认不再复现某一整组实验，可以把 HumanEval 或 DevBench 的整组驱动、恢复、统计脚本迁移至实验归档目录，或连同相关测试和文档一起删除；不能只按文件名判定无用。本次不改动这些复现实验能力。

## 验证

- 完整自动测试：`PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q -p no:cacheprovider`，**135 passed，67 subtests passed**，17.28 秒。
- `bash -n start.sh stop.sh check.sh hello.sh scripts/build-sandbox.sh` 通过。
- Docker 按 `codeguard.managed=true` 查询，剩余容器数为 0；其他项目容器未操作。
- 项目目录总占用从约 893 MiB 降至约 67 MiB（`du` 四舍五入值）。
- 未重新跑付费模型、benchmark、镜像构建或推送代码；本次验证范围为删除后的现有自动测试及 Shell 语法。
