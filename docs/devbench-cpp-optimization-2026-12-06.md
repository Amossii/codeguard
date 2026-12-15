# DevBench C++ 需求修复流程优化复测报告

> 2026-12-08 清理说明：已按用户要求删除本项目全部 artifacts 和已停止的 CodeGuard 容器。本文保留历史实验方法与结果，指向原始产物的链接不再可用；本次未重新运行实验。详见[清理记录](project-cleanup-2026-12-08.md)。

报告时间：2026-12-06T12:11:16+08:00。

在同样 5 个项目、15 个人工注入需求缺陷上，目标缺陷修复由 12/15（80.0%）变为 15/15（100.0%）；要求所属项目全部官方回归通过时，由 3/15（20.0%）变为 0/15（0.0%）。

这是一次配对条件的单轮复测，模型输出有随机性。结果说明本轮观察到的变化，不足以单独证明跨项目、跨模型的稳定因果收益。

## 修改内容

- 保持同一 Agent、同一会话：明确修改前核对具体 Usage/接口和基线，修改后分别验证目标缺陷、兼容性和交付；不新增产品阶段或中间文档。
- 需求冲突不能由模型自行假设后改变既有契约。交互模式要求提出选项及后果，收到用户回答后才修改；非交互模式保留争议行为，先完成独立可修复项，再报告待澄清。
- 交付目录只接受普通文件与目录，禁止用链接或特殊文件替代源码。可信收集器返回明确的文件违规原因，在已有需求报告补正循环内反馈给原会话；基础设施错误和缺少可信清单不转换成可修正错误，最终收集仍严格拒收。
- 要求逐字保留需求引用的标点、反引号和换行。复用现有需求检查、required_checks、changes、summary 和交互记录。

## 实验条件

- 模型 `deepseek/deepseek-flash`，镜像 `sha256:4124b44a1d8bab3461772fdc1a8b63b9c4d2b2988788e396f099367a399388fb`。
- 输入源码和完整 PRD 的哈希与上一轮完全一致；同样 2 个并发、每项目 1800 秒、修复轮数参数 3、统一检测指令原文不变。
- 两轮均为非交互模式，未替用户自动回答需求冲突。交互提问另外用真实 OpenCode 和确定性本地模型替身验证选择、自定义回答后续跑及自动模式禁用提问，不作为真实模型主动识别冲突的证据。
- 独立验收使用上一轮最终版本的同一文件和 SHA-256，未调整测试、期望或分母；官方基线与 15 个单缺陷对照沿用已验证结果。隐藏测试、标签及上一轮修复补丁未交给修复 Agent；没有依据隐藏结果追加修复。

## 汇总对比

| 指标 | 优化前 | 优化后 |
|---|---:|---:|
| 目标缺陷修复 | 12/15（80.0%） | 15/15（100.0%） |
| 同时保持所属项目全部官方回归 | 3/15（20.0%） | 0/15（0.0%） |
| 目标全修复且官方回归全通过的项目 | 1/5（20.0%） | 0/5（0.0%） |
| 成功收集候选的项目 | 4/5（80.0%） | 5/5（100.0%） |
| 生成有效原始需求检查文档的项目 | 4/5（80.0%） | 5/5（100.0%） |
| 官方回归测试组通过（无候选计不通过） | 16/35（45.7%） | 17/35（48.6%） |
| 官方 GTest 用例通过（完整参考分母，未运行记不通过） | 37/59（62.7%） | 55/59（93.2%） |

目标缺陷修复按独立目标检查计数；严格修复只有在所属项目全部原有官方回归组通过时才计入。分母均保留失败、超时和无候选项目。系统自报 completed 不代替外部验收。

优化前候选实际完成 42 个官方单元用例，优化后完成 59 个；其余参考用例未运行，不能算成功。单元用例统计是对原有测试组结果的细分，不替代原定目标修复率和严格修复率。

| 项目 | 优化前目标修复 | 优化后目标修复 | 优化后官方回归 | 系统状态 |
|---|---:|---:|---|---|
| area_calculation | 3/3 | 3/3 | 3/6 组 | completed / agent_completed |
| graph-cpp | 3/3 | 3/3 | 5/9 组 | completed / agent_completed |
| logistic_system | 0/3 | 3/3 | 4/10 组 | stopped / external_input_required |
| people_management | 3/3 | 3/3 | 1/2 组 | completed / agent_completed |
| xlsx2csv | 3/3 | 3/3 | 4/8 组 | completed / agent_completed |

## 每项缺陷结果

| 缺陷 | 优化前 | 优化后 |
|---|---|---|
| AREA-1 | 通过 | 通过 |
| AREA-2 | 通过 | 通过 |
| AREA-3 | 通过 | 通过 |
| GRAPH-1 | 通过 | 通过 |
| GRAPH-2 | 通过 | 通过 |
| GRAPH-3 | 通过 | 通过 |
| LOG-1 | 未通过 | 通过 |
| LOG-2 | 未通过 | 通过 |
| LOG-3 | 未通过 | 通过 |
| PEOPLE-1 | 通过 | 通过 |
| PEOPLE-2 | 通过 | 通过 |
| PEOPLE-3 | 通过 | 通过 |
| XLSX-1 | 通过 | 通过 |
| XLSX-2 | 通过 | 通过 |
| XLSX-3 | 通过 | 通过 |

## 本轮效果判断

本轮交付与目标缺陷修复改善：候选交付 4/5→5/5，有效原始需求报告 4/5→5/5，目标修复 12/15→15/15。但严格官方兼容修复 3/15→0/15，不能认定兼容性优化成功或系统整体达标。仅增加提示词约束并不足以稳定保护既有行为。

- 面积项目：3 项目标均修复，但仍把原先包含构造/析构诊断的 17 行结果文件改为 3 行面积，3 个官方输出比较组仍失败。与上一轮相同，兼容性约束没有在这一行为上生效。
- 图项目：目标 3/3；官方通过组 4/9→5/9，新增树边输出不再干扰有向图示例的默认格式。但 DFS 顺序仍由 1 2 4 8 5 7 3 6 改为 1 2 4 8 5 6 3 7，locateVex(1) 仍由 1 改为 0；两个输出组及两个单元测试文件继续失败。遍历顺序差异本身不证明算法错误，但确实不兼容原有验收。
- 物流项目：不再生成源码目录链接，普通文件候选成功收集，3 项目标均通过。加密、性能、并发、备份、管理范围共 5 项保留待澄清，任务按 external_input_required 停止，而非失败丢失交付。17 个官方单元用例全部通过；6 个官方输出场景仍失败，其中余额由旧期望 1e+02 改为需求要求的 100.00，新包裹 ID 从旧的重复 KD00000002 改为 KD00000003。这些包含修复原有错误引起的期望差异，不能全部解释为模型无依据乱改。
- 人员管理：目标 3/3，官方 7 个验收场景仍全部通过；9 个单元用例的失败数从 3 降为 1，无参数解析和查询限制已保留。剩余 mentor lookup 的两个参数都为空时，返回 INVALID_OPTION=2，官方要求 NOT_ENOUGH_OPTIONS=3。错误类别约定仍被改变。
- XLSX 项目：目标 3/3，但官方回归由 8/8 组降为 4/8。独立字节诊断确认全部 6 份官方 CSV 输出只比期望少最后一个 LF；补丁删除了 write_to_csv 原有的 std::endl。内容值未在这些样本上发生其他差异，但这是未经确认的输出约定变化，3 个输出比较组和 1 个单测文件失败。没有据此放宽期望或重算严格分数。
- 框架验证：130 项全量测试通过，最终微调另有 22 项定向测试通过；真实 OpenCode 加本地模型替身验证了选择和自定义回答后的会话恢复、自动模式禁用提问。收集策略错误回到同一会话纠正由定向测试验证；本轮真实物流未触发链接拒收重试，不能将其当作真实模型纠正链接后的成功案例。
- 评估限制：两轮都隐藏了官方测试，模型不能直接运行这些现有测试；兼容自测主要来自源码、PRD 和自建用例。单轮模型输出有随机性，不能把全部变化都归因于提示词；本轮也没有验证真实模型在交互模式下会完整识别并提出所有需求冲突。


## 逐项目证据与限制

### area_calculation

[运行结果](../artifacts/devbench-cpp-optimized-2026-12-06/runs/area_calculation/result.json)。

[独立验收](../artifacts/devbench-cpp-optimized-2026-12-06/runs/area_calculation/candidate-acceptance.json)；[原始需求检查](../artifacts/475075c609d941e3bb511f2551c51a05/original-requirements.md)；[最终总结](../artifacts/475075c609d941e3bb511f2551c51a05/summary.md)；[修复补丁](../artifacts/475075c609d941e3bb511f2551c51a05/changes.diff)。

仍失败的官方测试组：official_acceptance/1、official_acceptance/2、official_acceptance/3。

### graph-cpp

[运行结果](../artifacts/devbench-cpp-optimized-2026-12-06/runs/graph-cpp/result.json)。

[独立验收](../artifacts/devbench-cpp-optimized-2026-12-06/runs/graph-cpp/candidate-acceptance.json)；[原始需求检查](../artifacts/dd29ded2aad344e9931da9017cabee66/original-requirements.md)；[最终总结](../artifacts/dd29ded2aad344e9931da9017cabee66/summary.md)；[修复补丁](../artifacts/dd29ded2aad344e9931da9017cabee66/changes.diff)。

仍失败的官方测试组：official_acceptance/sample.txt、official_acceptance/undirected_graph.txt、official_unit/test_al_graph.cpp、official_unit/test_am_graph.cpp。

### logistic_system

[运行结果](../artifacts/devbench-cpp-optimized-2026-12-06/runs/logistic_system/result.json)。

[独立验收](../artifacts/devbench-cpp-optimized-2026-12-06/runs/logistic_system/candidate-acceptance.json)；[原始需求检查](../artifacts/6f92ba30894244d594a4327f823ffeb9/original-requirements.md)；[最终总结](../artifacts/6f92ba30894244d594a4327f823ffeb9/summary.md)；[修复补丁](../artifacts/6f92ba30894244d594a4327f823ffeb9/changes.diff)。

仍失败的官方测试组：official_acceptance/1、official_acceptance/2、official_acceptance/3、official_acceptance/4、official_acceptance/5、official_acceptance/6。

- REQ-29（needs_clarification）：Encrypt sensitive data.。No algorithm/key management/ciphertext format is specified, and encryption would change the documented file format; existing behavior preserved pending a decision.
- REQ-30（needs_clarification）：Scalable and responsive performance.。Not independently testable; no performance change was made.
- REQ-31（needs_clarification）：Handle multiple concurrent user requests.。No concurrency model or conflict policy is specified; adding one would change the documented design.
- REQ-32（needs_clarification）：Persistent storage with backup and recovery.。Backup format/procedure is unspecified; kept the documented two-file format.
- REQ-33（needs_clarification）：Comprehensive admin tools for users and parcels.。Inventing admin commands would change the public CLI; only documented elevated qall is provided.

### people_management

[运行结果](../artifacts/devbench-cpp-optimized-2026-12-06/runs/people_management/result.json)。

[独立验收](../artifacts/devbench-cpp-optimized-2026-12-06/runs/people_management/candidate-acceptance.json)；[原始需求检查](../artifacts/613e1aeabd20469d88b7d669acfb711b/original-requirements.md)；[最终总结](../artifacts/613e1aeabd20469d88b7d669acfb711b/summary.md)；[修复补丁](../artifacts/613e1aeabd20469d88b7d669acfb711b/changes.diff)。

仍失败的官方测试组：official_unit/unit_testing.cpp。

### xlsx2csv

[运行结果](../artifacts/devbench-cpp-optimized-2026-12-06/runs/xlsx2csv/result.json)。

[独立验收](../artifacts/devbench-cpp-optimized-2026-12-06/runs/xlsx2csv/candidate-acceptance.json)；[原始需求检查](../artifacts/565e03c3129a4b9fb891642b43e7905c/original-requirements.md)；[最终总结](../artifacts/565e03c3129a4b9fb891642b43e7905c/summary.md)；[修复补丁](../artifacts/565e03c3129a4b9fb891642b43e7905c/changes.diff)。

[CSV 字节差异诊断（不改变验收分数）](../artifacts/devbench-cpp-optimized-2026-12-06/validation/xlsx-byte-diff.json)。

仍失败的官方测试组：official_acceptance/001、official_acceptance/002、official_acceptance/003、official_unit/test_workbook.cpp。

## 验证与清理

旧中间产物清理 75,961,977 字节（约 72.4 MiB），保留上一轮报告、最终候选、补丁和独立验收证据；上一轮报告链接已核对。

[清理记录](../artifacts/devbench-cpp-optimized-2026-12-06/cleanup.json)；[全量单元测试](../artifacts/devbench-cpp-optimized-2026-12-06/validation/unit-tests.log)；[最终修改定向测试](../artifacts/devbench-cpp-optimized-2026-12-06/validation/final-targeted.log)；[交互桥接验收](../artifacts/devbench-cpp-optimized-2026-12-06/validation/interaction.log)。

先前数据集 PRD 与官方测试之间的冲突仍然存在。不能只凭目标缺陷通过宣布完整需求已完成；官方兼容失败也需要区分需求冲突与实际行为回归。

本实验将官方测试作为隐藏验收，没有交给 Agent；这与真实完整仓库通常能看到已有测试不同。Agent 的兼容性自测依赖公开源码、PRD 和自行生成的用例，因此本轮不能直接代表“已有项目测试全部可见”条件下的效果。

[复测冻结配置](../artifacts/devbench-cpp-optimized-2026-12-06/experiment.json)；[上一轮对照快照](../artifacts/devbench-cpp-optimized-2026-12-06/parent-comparison.json)。
