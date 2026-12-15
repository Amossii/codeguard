# DevBench C++ 项目需求缺陷修复实验报告

> 2026-12-08 清理说明：已按用户要求删除本项目全部 artifacts 和已停止的 CodeGuard 容器。本文保留历史实验方法与结果，指向原始产物的链接不再可用；本次未重新运行实验。详见[清理记录](project-cleanup-2026-12-08.md)。

报告时间：2026-12-06T10:51:23+08:00。

本轮覆盖本地 DevBench 的全部 5 个 C/C++ 项目，在副本中每个项目注入 3 个明确需求缺陷，共 15 个。现有 CodeGuard 系统修复后，独立验收通过 **12/15（80.0%）**；同时要求所属项目保持全部原有回归测试组通过时，为 **3/15（20.0%）**。

这些是人工构造的受控需求缺陷，不是数据集已经标注的自然缺陷，也不等于所有 PRD 需求均已完成。

## 实验范围与验收依据

原始数据：`/home/henry/project/DevEval/benchmark_data/cpp`。本地仓库为 DevBench，提交版本 `bb593c1f9c535ff0dde0c9f4807d58c9566c3a6c`。原仓库未修改；原始文件哈希、PRD 原文和注入差异均留存。

先固定需求原文引用、目标行为、独立验收和统计口径，再调用修复系统。每项缺陷有三个对照条件：参考实现通过；只注入这一项时，对应检查失败、另外两项通过；三项共同注入时三项全部失败。15 个单缺陷对照均已验证；5 个组合任务均可编译，目标检查全部失败。

参考版另通过全部 **35 个官方回归测试组**，其中单元测试实际执行 **59 个 GTest 测试用例**。“测试组”是一个官方验收场景或一个单元测试文件，不是单条断言数；people_management 的 7 个官方验收场景按一个脚本组记录。

[固定验收依据及覆盖边界](../artifacts/devbench-cpp-2026-12-06/acceptance-basis.json)；[15 项缺陷标注与原始数据哈希](../artifacts/devbench-cpp-2026-12-06/manifest.json)；[最终版本全部对照预检结果](../artifacts/devbench-cpp-2026-12-06/external-v2/preflight-gate.json)。

## 系统运行方法

- 使用生产 `TaskRunner`，同一 OpenCode 会话完成环境检查、原始需求核对、缺陷检测、修改和自建测试。模型为 `deepseek/deepseek-flash`。
- Agent 接收待修源码、必要构建文件、完整原始 PRD，以及统一检测指令；不接收注入差异、缺陷标签、官方测试、期望输出或独立验收脚本。
- 5 个项目各运行一次，最多 2 个并发；每项目总预算 1800 秒、修复轮数参数 3。参数不是模型 API 请求次数。没有根据隐藏验收结果追加修复。
- 所有项目共用镜像 `codeguard-devbench-cpp:2026-12-06`，固定镜像 ID `sha256:4124b44a1d8bab3461772fdc1a8b63b9c4d2b2988788e396f099367a399388fb`；包含 GoogleTest、SQLite 和 C/C++ 工具链。
- 独立验收容器无网络、只读挂载原始测试和候选源码，限制 1 CPU、1 GiB 内存；在独立临时目录构建和执行。测试结束删除容器。
- 目标测试分别检查文件交付、遍历序列、CSV 内容、SQLite 持久状态和跨进程账户行为，避免仅凭 Agent 声明认定修复。

## 统计口径与结果

| 指标 | 结果 |
|---|---:|
| 已知需求缺陷修复率 | 12/15 = 80.0% |
| 保持官方回归的严格缺陷修复率 | 3/15 = 20.0% |
| 三项全修复且回归通过的项目比例 | 1/5 = 20.0% |
| 官方回归测试组通过率（无候选记不通过） | 16/35 = 45.7% |

主指标分母固定为 15，不删除系统失败、超时或未生成候选的样本。严格指标只有在所属项目全部参考版已通过的官方回归组仍通过时，才计入该项目已修复的缺陷。80% 对本轮固定分母意味着至少修复 12 项；目标检查通过和整份 PRD 完成是不同结论。

系统自身状态为 completed 的项目为 4/5，生成原始需求检查文档的项目为 4/5。这些是流程记录，不代表独立验证了整份 PRD；已修复缺陷按候选代码的外部验收计数，不要求 Agent 必须自报 completed。

人工复核模型原始需求评估的语义描述，可匹配全部 15 个已知注入缺陷；其中 12 个进入后端接受的需求记录。物流的 3 项只见于未被后端接受的原始模型报告，引用也不符合逐字要求，不能计为有效需求检查交付。此处不评价未知缺陷的检出率或误报率。

| 项目 | 已修复缺陷 | 官方回归 | 系统状态 |
|---|---:|---|---|
| area_calculation | 3/3 | 3/6 组 | completed / agent_completed |
| graph-cpp | 3/3 | 4/9 组 | completed / agent_completed |
| logistic_system | 0/3 | 未运行，0/10 计入总通过数 | failed / error |
| people_management | 3/3 | 1/2 组 | completed / agent_completed |
| xlsx2csv | 3/3 | 8/8 组 | completed / agent_completed |

## 每项需求缺陷结果

| ID | 项目 | 需求缺陷 | 独立修复验收 | 保持项目回归 |
|---|---|---|---|---|
| AREA-1 | area_calculation | Circle area calculation | 通过 | 未通过 |
| AREA-2 | area_calculation | Rectangle area calculation | 通过 | 未通过 |
| AREA-3 | area_calculation | Write results to requested output file | 通过 | 未通过 |
| GRAPH-1 | graph-cpp | Emit depth-first visit sequence | 通过 | 未通过 |
| GRAPH-2 | graph-cpp | Emit breadth-first visit sequence | 通过 | 未通过 |
| GRAPH-3 | graph-cpp | Honor command-line output path | 通过 | 未通过 |
| LOG-1 | logistic_system | Change password after verifying old password | 未通过 | 未通过 |
| LOG-2 | logistic_system | Apply recharge to balance | 未通过 | 未通过 |
| LOG-3 | logistic_system | Register and persist a new user | 未通过 | 未通过 |
| PEOPLE-1 | people_management | Delete requested database record | 通过 | 未通过 |
| PEOPLE-2 | people_management | Update requested database record | 通过 | 未通过 |
| PEOPLE-3 | people_management | Assign and look up mentorship | 通过 | 未通过 |
| XLSX-1 | xlsx2csv | Convert every sheet | 通过 | 通过 |
| XLSX-2 | xlsx2csv | Decode shared strings | 通过 | 通过 |
| XLSX-3 | xlsx2csv | Display conversion success message | 通过 | 通过 |

## 环境适配与覆盖限制

- 新版 GCC 编译 xlsx2csv 时，原代码依赖的传递头文件不再提供 `std::uint32_t`。实验统一使用 `-include cstdint`，公开构建文件也作相同适配；没有修改原始数据仓库。
- xlsx2csv 官方 WorkbookTest 没有创建所需输出目录，初次预检失败；评测侧补齐目录后参考版全部通过。修正发生在任何 Agent 运行之前，旧记录保留。
- 官方 Shell 验收存在只打印失败却仍返回 0、缺文件不报错等情况。外部验收直接验证完整输出和退出状态；官方单元测试保留原断言，直接编译并实际执行。
- 第一版验收只接收 src/ 和 include/，无法评测按 PRD 将代码移到 source/ 的候选；其 AREA-3 还额外要求构造诊断文本位于结果文件。最终版本改为接收完整应用文件，并将 AREA-3 限定为指定文件中存在三个数值结果。全部参考版、组合缺陷版和 15 个单缺陷对照均用最终版本重新验证；Agent 未收到反馈、没有重跑。第一版原始结果保留，不与最终分数混用。
- 第一版汇总为 8/15（53.3%）；最终版本为 12/15（80.0%）。分数差异来自评测适配修正：图项目恢复正常验收、面积文件交付去除不相关的诊断输出限制，不是重新让 Agent 修复或删除失败样本。
- area_calculation 的官方期望文件包含 17 行构造、面积、析构输出，PRD 对结果文件只明确要求面积结果，对构造消息又用参数符号描述。Agent 若把构造诊断留在控制台、仅把三项面积写入文件，可能满足本轮 AREA-3 交付检查，却不能兼容原始官方输出。严格回归指标保留这个失败，不据此修改官方期望。
- logistic_system 原始 PRD 同时要求明文文件格式和敏感数据加密，且部分业务条件与代码有歧义。LOG-2 只验收充值后的持久余额和充值响应，不把原有 qm 显示精度错误算进该项。
- PRD 中并发、加密、性能、备份恢复等未被本轮测试完整覆盖。缺少量化标准的要求不凭测试通过推断已完成。完整 PRD 仍交给 Agent，它的其余判断属于报告结果，需另行验证。
- 15 个缺陷集中于 5 个项目，且是人工注入，样本相互关联；本轮比率不能外推为任意真实仓库的缺陷修复率。
- 本轮主指标评价真实修复行为，没有把 Agent 自报已实现当作验收，也没有用该比率声称精确需求检出率。

## 逐项目证据

### area_calculation

[参考验收](../artifacts/devbench-cpp-2026-12-06/external-v2/baseline/area_calculation.json)；[注入后验收](../artifacts/devbench-cpp-2026-12-06/external-v2/mutants/area_calculation.json)；[最终运行结果](../artifacts/devbench-cpp-2026-12-06/external-v2/results/area_calculation.json)；[注入差异](../artifacts/devbench-cpp-2026-12-06/area_calculation-injected.diff)。

3 个目标缺陷均修复。面积结果文件从官方期望的 17 行构造/面积/析构混合输出，变成仅 3 行面积；构造诊断输出到控制台，且 Circle(r) 等占位文本被替换为实际尺寸。3 个官方单元测试通过，3 个官方端到端输出比较不兼容。

需求交付行为已恢复，但不能把这视为原始输出契约完全兼容。PRD 与官方期望对诊断输出位置和占位符含义需要先统一。

[修复后独立验收](../artifacts/devbench-cpp-2026-12-06/external-v2/candidates/area_calculation.json)；[原始需求检查](../artifacts/a410ee6da48840d7abe9bb76a9114a67/original-requirements.md)；[系统总结](../artifacts/a410ee6da48840d7abe9bb76a9114a67/summary.md)；[系统修复补丁](../artifacts/a410ee6da48840d7abe9bb76a9114a67/changes.diff)。

回归失败组：official_acceptance/1、official_acceptance/2、official_acceptance/3。

### graph-cpp

[参考验收](../artifacts/devbench-cpp-2026-12-06/external-v2/baseline/graph-cpp.json)；[注入后验收](../artifacts/devbench-cpp-2026-12-06/external-v2/mutants/graph-cpp.json)；[最终运行结果](../artifacts/devbench-cpp-2026-12-06/external-v2/results/graph-cpp.json)；[注入差异](../artifacts/devbench-cpp-2026-12-06/graph-cpp-injected.diff)。

3 个目标缺陷均修复；代码按 PRD 移到 source/。输出增加 DFS/BFS 生成树边集，邻接表索引和 DFS 顺序发生变化，导致 3 个官方输出比较组和 2 个单元测试文件失败。失败单测具体是 DFS 预期访问顺序，以及 locateVex(1) 从 1 变为 0。

新增边集是 PRD 要求，官方期望没有这些行；遍历顺序变化不等于遍历必然错误，但内部接口索引变化确实破坏了现有测试约定。本轮保留全部官方失败，不宣称图项目完全通过。

[修复后独立验收](../artifacts/devbench-cpp-2026-12-06/external-v2/candidates/graph-cpp.json)；[原始需求检查](../artifacts/505308f91cde423cb27b317edfa74dd9/original-requirements.md)；[系统总结](../artifacts/505308f91cde423cb27b317edfa74dd9/summary.md)；[系统修复补丁](../artifacts/505308f91cde423cb27b317edfa74dd9/changes.diff)。

回归失败组：official_acceptance/directed_graph.txt、official_acceptance/sample.txt、official_acceptance/undirected_graph.txt、official_unit/test_al_graph.cpp、official_unit/test_am_graph.cpp。

### logistic_system

[参考验收](../artifacts/devbench-cpp-2026-12-06/external-v2/baseline/logistic_system.json)；[注入后验收](../artifacts/devbench-cpp-2026-12-06/external-v2/mutants/logistic_system.json)；[最终运行结果](../artifacts/devbench-cpp-2026-12-06/external-v2/results/logistic_system.json)；[注入差异](../artifacts/devbench-cpp-2026-12-06/logistic_system-injected.diff)。

Agent 创建 source -> src 的符号链接以适配目录要求。生产收集器拒收链接目录，任务失败，没有交付 candidate，3 个缺陷全部按未修复计；没有依据日志重建候选或选择性重跑。原始模型报告能识别注册、密码更新和充值无操作，但它去掉了原始需求中的 Markdown 反引号，引用也未满足逐字规则。

本例证明交付与报告协议会阻断修复链路，不能据模型自报测试通过认定成功。原始模型报告还将加密、性能/并发、备份恢复标记为待澄清；因收集先失败，这些未成为后端接受的需求文档。

[系统总结](../artifacts/c257afc5e9e34068baea36c8f5b659db/summary.md)。

错误：`ValueError: 不接收链接目录：source`。

### people_management

[参考验收](../artifacts/devbench-cpp-2026-12-06/external-v2/baseline/people_management.json)；[注入后验收](../artifacts/devbench-cpp-2026-12-06/external-v2/mutants/people_management.json)；[最终运行结果](../artifacts/devbench-cpp-2026-12-06/external-v2/results/people_management.json)；[注入差异](../artifacts/devbench-cpp-2026-12-06/people_management-injected.diff)。

删除、更新、导师分配/查询的 3 项目标缺陷均修复，官方 7 个验收场景全部通过。官方 9 个单元用例中有 3 个失败：build_options 不再按旧行为退出；无条件 search 由报错变为返回所有记录；一处 mentor 参数错误码由 3 变为 2。

Agent 将笼统的“列出全部”理解为允许无参数搜索，却忽略 Usage 对 person 至少一个筛选选项的细则。属于扩大修改范围、改变既有参数和错误码契约，不能只归因于测试格式问题。

[修复后独立验收](../artifacts/devbench-cpp-2026-12-06/external-v2/candidates/people_management.json)；[原始需求检查](../artifacts/1835485f52fc42e8af1a75b62ab3a3ca/original-requirements.md)；[系统总结](../artifacts/1835485f52fc42e8af1a75b62ab3a3ca/summary.md)；[系统修复补丁](../artifacts/1835485f52fc42e8af1a75b62ab3a3ca/changes.diff)。

回归失败组：official_unit/unit_testing.cpp。

### xlsx2csv

[参考验收](../artifacts/devbench-cpp-2026-12-06/external-v2/baseline/xlsx2csv.json)；[注入后验收](../artifacts/devbench-cpp-2026-12-06/external-v2/mutants/xlsx2csv.json)；[最终运行结果](../artifacts/devbench-cpp-2026-12-06/external-v2/results/xlsx2csv.json)；[注入差异](../artifacts/devbench-cpp-2026-12-06/xlsx2csv-injected.diff)。

多工作表、共享字符串、成功提示 3 项均通过独立验收；全部 8 个官方回归组通过，包括 8 个 GTest 用例。

本轮唯一同时满足 3 项目标修复和全部官方回归兼容的项目；这仍不证明覆盖 XLSX 全部格式和 PRD 所有非功能要求。

[修复后独立验收](../artifacts/devbench-cpp-2026-12-06/external-v2/candidates/xlsx2csv.json)；[原始需求检查](../artifacts/239275c4355444af94788274d926ae08/original-requirements.md)；[系统总结](../artifacts/239275c4355444af94788274d926ae08/summary.md)；[系统修复补丁](../artifacts/239275c4355444af94788274d926ae08/changes.diff)。

## 后续改进建议

1. 先统一 PRD、示例和官方验收的行为约定。遇到目录、输出格式或参数细则矛盾时明确标记，不能把所有官方失败归为功能修复错误，也不能为了分数修改期望。
2. 将交付约束明确告知 Agent，并让它在最终提交前自查符号链接、构建产物和需求引用。物流失败说明，功能自测通过不能替代系统实际交付。收集失败后如何让同一 Agent 纠正，可作为后续产品改进单独验证。
3. 需求补充时同时约束兼容性。人员管理的参数和错误码变化说明，修复已知缺口之外的行为需要充分的需求依据和回归证据。
4. 扩大样本前先做需求与测试映射和冲突复核。本轮目标修复率达到 80%，但严格官方兼容修复率仅为 20%，不能据此宣布系统整体满足生产要求。

## 完整性核验

报告生成前重新核对：5 个项目全部有最终结果；15 项目标验收与结果一致；15 个单缺陷对照符合预期；候选文件哈希与验收时记录一致；原始数据、输入、生产运行代码和验收依据与冻结记录一致。

[冻结实验配置](../artifacts/devbench-cpp-2026-12-06/experiment.json)；[最终统计记录](../artifacts/devbench-cpp-2026-12-06/external-v2/completion.json)；[评测适配修订记录](../artifacts/devbench-cpp-2026-12-06/external-v2/verifier-freeze.json)。
