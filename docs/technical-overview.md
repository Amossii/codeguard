# CodeGuard 技术概述

## 职责边界

CodeGuard 托管容器中的自主 OpenCode 会话。OpenCode 负责环境准备、缺陷检测、测试选择与设计、代码修改、需求判断和最终复检；后端不编排这些业务步骤，也不裁决修复正确性。

后端管理项目身份、跨进程锁、并发准入、Docker 隔离、出口代理、时间与磁盘预算、取消、进度持久化和产物。原始输入与容器任务副本隔离，任务结束保留容器和候选。

## 会话与状态

任务的输入是源码副本、用户需求、修复轮数建议和硬时间预算。运行状态包括 session_id、最新合法 Agent 报告、工具调用记录以及剩余预算。

首次创建 session，此后报告纠正和继续修复均复用 session_id。OpenCode 空闲只表示本次回复结束，不等于任务完成。后端按结构协议读取报告：有未通过的 required_checks、未完成审查或未解决问题/需求且不需外部介入则继续；coverage_gaps 仅作展示，具体必需检查由 Agent 按任务范围声明，有外部阻塞则保存部分结果。相同报告与源码连续两次无变化则停止，连续三次格式错误则停止。模型/连接错误最多连续尝试三次，保留原 session；任务总超时始终优先。

修复轮数由 Agent 在会话内管理，后端不按模型工具次数推算修复轮次。各次回复保存在 agent-turn-*.json，session_id 保存在报告里。重启不自动续跑，遗留任务标记 interrupted。

## 权限和证据

统一角色由 prompts/workflow.md 定义。本次 source 副本允许编辑，依赖安装在整个执行期间开放；不再冻结测试或只开放已定位文件。历史任务保持 root 所有，Agent 不获得 root 或宿主机仓库写权限。源码输入、候选收集仍拒绝链接和超过预算的内容。

Agent 应在最终修改后实际重跑验证，不能弱化断言、伪造成功。后端保存真实 bash 调用及输出在 tool-calls.json，但不审核命令是否充分或将退出码自动等同于工程正确。report.json 和摘要明确标注 assessment_source=opencode。

## 生命周期与容错

磁盘统计瞬时失败先重试，连续五次失败或真实超限停止容器。会话异常、超时和取消均尝试 abort，随后冻结副本并收集候选、补丁和报告，停止容器。各项收尾失败独立记录，避免辅助失败遮盖已有成果。取消/超时后的候选不被旧报告认证，detection_current=false。

本地目录永不自动覆盖。远程 Git 交付仍由宿主机管理，只根据 Agent 报告完成状态执行；脏工作区、基线变化和推送失败按原规则处理，不强推。

## 主要模块

| 模块 | 职责 |
| --- | --- |
| app/workflow/tasks.py | 会话托管、报告续跑和产物收尾 |
| app/agent/opencode.py | Session API、复用会话、事件转发和 abort |
| app/reports/workflow_report.py | 报告格式与未解决项读取 |
| app/sandbox/containers.py | 容器、权限、安装与磁盘监控 |
| app/workflow/task_service.py | 后台任务、取消、容量和锁释放 |
| app/workflow/task_events.py | 持久化平台事件和工具活动 |
| app/reports/summary_report.py | 自主会话报告展示 |
| app/workspace/git_workspace.py | 远程仓库准备和交付 |
