# 应用代码结构

`app/` 包含服务的生产代码。当前模块均有调用方；本次整理按职责移动文件，不删除业务模块、不改变检测修复流程，也不增加 Agent 阶段。

```text
app/
├── main.py              # FastAPI API、请求校验与服务生命周期
├── state.py             # SQLite 项目/任务状态、事件和跨进程项目锁
├── service_control.py   # 启动端口预检和占用诊断
├── stream_output.py     # check.sh 使用的终端进度展示及交互输入
├── agent/               # OpenCode 及模型交互
├── workflow/            # 后台任务与会话托管
├── sandbox/             # 容器和受控执行环境
├── workspace/           # 源码、Git 工作区与交付
└── reports/             # 报告协议、展示及工具调用记录
```

## 各目录职责

| 目录 | 模块 | 作用 |
| --- | --- | --- |
| `agent/` | `opencode.py` | OpenCode Session API、SSE 转发、会话中断及任务目录校验 |
| | `model_settings.py` | 模型配置、凭据引用、任务配置快照 |
| | `model_probe.py` | 解析当前模型并通过受控出口测试 API 可达和模型响应 |
| | `interactions.py` | Agent 问题、用户答案的校验和回传 |
| `workflow/` | `tasks.py` | 托管同一 Agent 会话、报告纠正与续跑、预算和产物收尾 |
| | `task_service.py` | 持有后台 asyncio 任务、取消、退出清理和锁释放 |
| | `scheduling.py` | 总并发准入和重叠任务互斥 |
| | `task_events.py` | 将执行活动转换成平台进度事件 |
| `sandbox/` | `containers.py` | Docker 生命周期、权限、配置注入、安装和磁盘监控 |
| | `network.py` | 域名白名单、DNS/公网 IP 校验和出口代理 |
| | `runtime.py` | 有超时、取消及输出限额的外部命令调用 |
| `workspace/` | `source.py` | 源码快照、归档、传输校验和内容摘要 |
| | `file_policy.py` | 输入/候选/Git 交付共用的文件过滤规则 |
| | `git_workspace.py` | 宿主机 Git 仓库准备、修复分支和远程交付 |
| | `patches.py` | 生成供审查的补丁，不覆盖原工程 |
| `reports/` | `workflow_report.py` | Agent 报告和需求检查的结构校验、完成状态读取 |
| | `summary_report.py` | 生成简洁报告及原始需求检查文档 |
| | `tool_log.py` | 提取真实工具调用记录，供追溯 |

## 在系统中的位置

HTTP 请求由 `main.py` 接收，交给 `workflow/task_service.py` 创建后台任务，再由 `workflow/tasks.py` 托管 Agent 会话。任务通过 `sandbox/` 管理隔离环境，通过 `agent/` 与 OpenCode 交互，通过 `workspace/` 收集和交付代码，通过 `reports/` 校验和生成报告。`state.py` 持久化项目、任务和事件，`stream_output.py` 供终端订阅进度。

这些目录是代码职责分组，不代表多个 Agent 或多条检测流程。报告的格式校验也不等于后端独立证明修复正确，工程判断仍由 Agent 和实际测试提供。

## 入口及路径约定

- 服务入口保持 `app.main:app`；`start.sh`、`stop.sh` 的用法不变。
- 命令行模块入口保持 `python -m app.service_control` 和 `python -m app.stream_output`。
- 源码模块导入采用新目录，例如 `from app.workflow.tasks import TaskRunner`。
- `agent/opencode.py` 中的项目根目录仍指向仓库根部；`opencode_tmp/`、`artifacts/`、`prompts/workflow.md` 的位置不变。
- 镜像构建将 `workspace/file_policy.py` 复制到容器可信运行目录，容器内 `/opt/codeguard/file_policy.py` 的位置不变。
- 实验冻结代码摘要使用递归扫描 `app/**/*.py`，包括所有子包；旧实验哈希不能与整理后的代码混作同一实验。
