# CodeGuard C++ 原始需求核对与自动修复全量测试报告

> 2026-12-08 清理说明：已按用户要求删除本项目全部 artifacts 和已停止的 CodeGuard 容器。本文保留历史实验方法与结果，指向原始产物的链接不再可用；本次未重新运行实验。详见[清理记录](project-cleanup-2026-12-08.md)。

报告日期：2026-12-03；实验批次：`humaneval-requirements-full-2026-12-02`。
全量测试与自动汇总完成时间：2026-12-03 10:42:17（Asia/Shanghai）。

## 1. 结论

本次覆盖指定目录的全部 **164 个样例（CPP/0—CPP/163，包含编号 0）**。这些样例以单函数或少量函数为主，不能等同于 164 个大型 C++ 仓库。

**新增需求检查链路在本批数据上已能运行并交付结果，但没有彻底解决所有需求未完成问题，也不能只凭 summary 中的“已修复”认定正确。**

- 候选通过原始独立验收：**158/164（96.3%）**。
- 严格的需求记录、issues 关联、完成标记与独立验收闭环：**152/164（92.7%）**。
- 仍有 6 项候选正式验收未通过，4 项需求报告协议失败，2 项保留需要澄清的需求。上述集合有重叠，不能相加作为失败项目总数。
- 有 4 项模型报告全部需求已实现，但候选未通过正式验收，说明修复声明与实际验收必须分别看待。

修复验收率和本报告定义的严格完整流程率均超过 80%。**精确的需求/缺陷语义检出率未做独立逐条标注，不能据此宣称“80% 检出率”已正式得到证明。**

## 2. 数据、输入和隔离

- 数据目录：`/home/henry/project/CodeGuard/humaneval/requirement`。
- 实际清单为 164 项；163 是最大编号，不是样本数。本次未漏掉 CPP_000。
- 待检代码：每项的 `declaration + buggy_solution`，保留为独立的 `solution.cpp`；需求为 `instruction` 原文。
- Agent 的输入仅为该项原始代码、`original_requirements` 和统一检测指令。
- `canonical_solution`、`test`、`example_test`、缺陷类型及故障说明留在外部核验侧，不复制给修复 Agent。
- 每项在单独项目沙箱运行；原始数据不改写，候选和测试记录另存。

数据源 SHA-256：`fd2eed15063bf883952fb3b0a23a372eeaa9b9e58932a496667a0c2595145779`。本次复核全部输入、验收材料和冻结运行时代码哈希，未发现变化。

## 3. 实验方法

### 3.1 生产流程

使用当前生产 `TaskRunner` 和 OpenCode 会话，需求核对、缺陷检测、修改与验证仍由同一 Agent 完成，没有为需求检查增加独立修复 Agent。模型在结构化报告中记录原始需求状态及当前候选状态；后端依据 baseline 快照检查文件位置，保存首次有效原始评估，将初始缺口合并到 `summary.issues`。

原始评估的业务语义仍由模型判断；文件和行号存在、JSON 格式正确，并不能单独证明需求判断正确。

| 配置 | 本次设置 |
| --- | --- |
| 主模型 | `deepseek/deepseek-flash` |
| OpenCode | 1.19.5 |
| 并发 | 4 个项目 |
| 单次项目时间预算 | 900 秒，由后端限制 |
| 修复轮数配置 | 3，作为 Agent 修复预算传入；格式纠正/续跑另计，不等于最多 3 次 API 请求 |
| Agent 容器资源 | 2 CPU、2 GiB |
| Agent 镜像 | `sha256:c85a4f921c4c864788f96853cb428558f825de78460eb4100cdd5d82967c3737` |

统一指令要求保留 `solution.cpp` 文件名和公开函数接口、使用 C++11、新增必要回归测试、实际运行，不查询远程答案。用户配置的模型未因失败而切换。

### 3.2 独立验收

原始代码、参考实现和候选分别拼接原始验收代码，使用相同环境编译运行；Agent 自己新增的测试不替代这一步。

- 编译：`g++ -std=c++11 -O0 check.cpp -lcrypto -o check`，单次最多 30 秒。
- 运行：单次最多 5 秒，编译失败不运行。
- 资源：无网络、1 CPU、512 MiB、64 个进程上限、只读镜像和 128 MiB 临时目录。
- 每项必须通过完整 `test` 及非空的 `example_test`；两个 main 分别编译，不混合链接。
- 共 164 组完整验收与 158 组非空示例验收；每个版本 322 组，三种版本共 966 组编译/执行记录。

首轮外部验收镜像缺少 Boost/OpenSSL，导致部分参考和候选也无法编译。因此保留首轮记录，并用补齐依赖的固定镜像对 **全部 164 项**统一复验。正式通过率全部使用这次复验结果，不混用不同环境的成绩。

最终验收镜像：`sha256:9cca9155e34c4c96fa45ca509a1a61841ac37fb8263e50a59ed5d5fa80f46887`；补充 `libboost-dev`、`libssl-dev`，统一链接 `-lcrypto`。这只修正核验环境，没有改变 Agent 镜像、原始需求、产品 prompt 或测试断言。

### 3.3 中断、余额错误与重试口径

| 记录类别 | 次数 / 项目数 | 处理方式 |
| --- | --- | --- |
| 主机或实验控制器中断 | 16 次，涉及 16 项 | 归档日志和可取得的残留源码，从原始输入恢复 |
| 余额错误及停止队列时受影响的任务 | 21 次，涉及 21 项 | 19 次直接记录 HTTP 402，另 2 次在全局阻塞时尚未结束；全部单列归档 |
| 两类重试涉及的不同项目合计 | 33 项 | 两类项目有重叠，不能直接相加 |
| 任务提交记录总数 | 201 | 对应 164 个不同样例，不等于 API 请求数或付费请求数 |

余额恢复由用户处理；服务确认可用后，保持同一模型、原始输入及每次预算续跑。未由助手进行充值或付款。成功结束的旧样例不重跑，也没有依据隐藏测试失败给候选追加模型修复。

实验控制器启动时曾错误读取尚无 Agent ID 的基线准备项，造成控制器退出；之后又遇到未准备源码的恢复边界。两处均已修正并保留中断记录。这是实验基础设施的问题，不归因于待检项目；被测生产 Agent 与产品 prompt 未因此改变。

若把这 33 个项目的首次中断/服务失败全部按未通过处理，保守首次候选通过率为 **126/164（76.8%）**，低于 80%。正式修复结果包含已披露的基础设施恢复，不能把正式通过率当成无重试的首次成功率。

## 4. 汇总结果与分母

| 指标 | 结果 | 解释 |
| --- | --- | --- |
| 测试覆盖 | 164/164（100.0%） | 预选全部样例均有最终结果 |
| 原始代码通过 | 0/164（0.0%） | 原始实现均未通过整项验收 |
| 参考实现通过 | 163/164（99.4%） | CPP_038 参考拼接代码无效 |
| 候选通过 | **158/164（96.3%）** | 全部预选样例为分母，包括执行失败和无效参考项 |
| 技术有效子集内修复通过 | 157/163（96.3%） | 参考通过、原始未通过，且候选发生源码修改后通过 |
| 保存有效原始需求文档 | 159/164（97.0%） | 4 项协议失败，1 项连接失败无有效需求报告 |
| 技术有效子集报告至少一项需求缺口 | 158/163（96.9%） | 仅是缺口报告代理指标，不是精确语义检出率 |
| 严格完整流程通过 | **152/164（92.7%）** | 见下方定义 |
| 所有需求被标记实现但验收未通过 | 4 项 | CPP_035、CPP_047、CPP_062、CPP_137 |

“技术有效子集”只表示参考实现能通过核验且原始实现不能通过；不表示自然语言需求与示例一定一致。CPP_047、CPP_116 就存在这种语义不一致。

严格完整流程要求：参考通过、原始失败、候选确实修改且通过验收；有效原始需求文档存在；初始缺口 ID 与 summary 需求 issues 对齐；当前需求均为 implemented；修复标记针对当前候选有效。分母仍保留全部 164 项，参考本身无效的 CPP_038 即使候选通过，也不计入该分子。

158 项候选通过与 152 项严格流程通过的差异，分别是 4 个代码通过但报告协议失败的项目、CPP_007 的待澄清需求，以及参考无效的 CPP_038。不能把这 6 项都叫作代码修复失败。

### 4.1 需求点记录

159 份有效报告共拆分 **712 个需求点**：原始已实现 304 点，原始非 implemented 408 点。后者中模型最终标记 implemented 为 405 点，另 3 点需要澄清。

这些点由 Agent 自行拆分，粒度不统一，也没有独立的逐点语义标注。405 个“已实现”是模型报告状态，**不能当作 405 个已独立验证的需求修复，更不能据此计算真实需求修复率**。未形成有效报告的 5 个项目也不应被理解为没有需求。

## 5. 未完成、失败与数据问题

下面覆盖全部 6 个候选未通过项、4 个协议失败项、2 个待澄清项目及 1 个参考无效项；CPP_116 同时属于候选未通过与待澄清，表中只列一次。

| 样例 | 分类 | 已核对的原因与正式结论 |
| --- | --- | --- |
| [CPP_007](/home/henry/project/CodeGuard/artifacts/2877982c4fdd4edd8987d9f6aff0c785/summary.json) | 需求矛盾，代码验收通过 | 文字要求保留包含 a 的字符串，示例却保留不含 a 的 vector。Agent 保留需要澄清状态，候选通过隐藏验收。 |
| [CPP_019](/home/henry/project/CodeGuard/artifacts/6c4874b66e294e4d9f3e691a705cd7d6/summary.json) | 引用协议失败，代码通过 | 原需求混用引号；三轮报告均改写 six 后的引号，导致 quote 不再是原文逐字子串，报告未被接受。 |
| [CPP_035](/home/henry/project/CodeGuard/artifacts/9d82c770b28c4320b7074c035065fa8c/summary.json) | 验收集成编译失败 | 候选删除原始 math.h/stdlib.h，隐藏测试依赖的 abs 未声明。既有诊断表明候选能单独编译，给测试补头文件后断言通过；正式分数仍为未通过。 |
| [CPP_038](/home/henry/project/CodeGuard/artifacts/5d7f1669864d4f24b884b76b92cb4d52/summary.json) | 参考材料无效，候选通过 | declaration 已含部分函数体，再拼 canonical_solution 后重复循环且缺少闭合括号。参考无法编译；候选通过。全量候选分母保留此项，严格参考有效指标不计入分子。 |
| [CPP_047](/home/henry/project/CodeGuard/artifacts/09ccb83cdcdb4979b4bb451d07600b57/summary.json) | 需求矛盾与错误示例过拟合 | 标准中位数应为 8，示例写成 15。Agent 为匹配示例改成平均 n/2 与 n/2+1，报告全部完成，但隐藏断言要求 8 而失败。 |
| [CPP_061](/home/henry/project/CodeGuard/artifacts/df03bae8ea864e0aaff99fff52400355/summary.json) | 证据路径协议失败，代码通过 | 首轮报告不可解析，后两轮使用 source/solution.cpp，而基线项目相对路径为 solution.cpp。报告被拒绝，候选通过验收。 |
| [CPP_062](/home/henry/project/CodeGuard/artifacts/254456e5b70a4881a96c54f58729cfbd/summary.json) | 验收集成编译失败 | 与 CPP_035 类似，删除 math.h/stdlib.h 后，隐藏测试的 issame 调用 abs 无声明。既有补头文件诊断通过，但不改变正式分数。 |
| [CPP_116](/home/henry/project/CodeGuard/artifacts/944bdbfba9c4434d830faa40aa5aacff/summary.json) | 需求与核验规则不一致 | 文字限定非负整数按二进制 1 的个数排序，示例却用普通数值排序并含负数；隐藏测试对负数按绝对值的 1 的个数排序。Agent 标记两项需要澄清，候选未通过。 |
| [CPP_137](/home/henry/project/CodeGuard/artifacts/baa854f047d1477f91bb25723b7df276/summary.json) | 命名空间集成编译失败 | 候选改用 std::string 并移除原 using namespace std；原始测试使用未限定的 string，拼接编译失败。没有额外验证补回声明后的行为，不据此认定算法已正确。 |
| [CPP_140](/home/henry/project/CodeGuard/artifacts/1e6e1956e330453088645018398365d2/summary.json) | 引用协议失败，代码通过 | 模型把原文跨行语句合成单行，quote 不再是原文逐字子串；格式纠正后仍不匹配，候选通过验收。 |
| [CPP_141](/home/henry/project/CodeGuard/artifacts/ed949d0464cb4f34aa47629837188044/summary.json) | 引用协议失败，代码通过 | 模型改变原文引用的换行位置，多轮报告未通过 quote 校验，候选通过验收。 |
| [CPP_145](/home/henry/project/CodeGuard/artifacts/4e2b5be2d3ff4c2daf676e01e722b556/summary.json) | OpenCode 连接失败，未形成修复 | 日志先记录 incomplete chunked read，随后两次 All connection attempts failed。候选与原始代码相同，未通过验收，也没有有效需求报告；仅凭现有日志不能进一步确定进程或网络层根因。 |

CPP_035/062 的补头文件结果是已完成的附加诊断，不覆盖原始正式核验分数；CPP_137 未进行同类补声明诊断。CPP_145 连接异常在生产流程已有恢复尝试后仍失败，本次按原结果保留，不为提高分数额外重跑。

## 6. 改进优先级

1. **先修需求报告协议的脆弱性。** 将原文引用与解释分开保存，错误反馈定位到具体条目；规范化项目相对路径，仍拒绝目录穿越和不存在的文件。不要全局折叠空白，因为需求示例里的空格可能具有业务含义。
2. **明确处理需求内部矛盾。** 同一 Agent 在完成前检查文字、示例与边界条件是否一致；不通过改写 expected_behavior 把冲突“解释成已实现”。需要业务决定时保留 needs_clarification。
3. **区分修复声明与验收事实。** 保留模型判断来源及验证范围；不能仅凭 fixed=true 就认定已验证。已有受信验收信息时，以实际验收结果作为单独证据。
4. **减少无关兼容性修改，改进验收自依赖。** 头文件和命名空间清理可能影响调用方；验收代码也应显式声明自身依赖。后续变更必须作为新实验，不能回写本次分数。
5. **改进错误传播与恢复。** 向用户明确区分不可重试的余额错误、报告协议错误和会话连接错误；减少无效重试。实验控制器的保护不代表生产产品已具备全部相关能力。

以上是根据本批失败提出的后续建议，不计作本次已实现的产品效果。

## 7. 适用范围与局限

- 数据来自公开 HumanEval 衍生材料；文件隔离不能排除模型训练记忆。
- 这批输入以小函数的缺陷实现为主，不能推广为大型仓库缺失业务模块的完成能力。
- 未做“不开启原始需求检查”的对照组，因此不能量化新增需求功能相对纯缺陷检测的增益。
- 隐藏测试通过不等于穷尽自然语言语义；参考能运行也不等于需求、示例和核验一致。
- 没有独立逐条的缺陷根因/需求语义标注，也没有针对正确输入项目的误报率测试，不能从本批代理指标推导精确检出率或精确率。
- 允许模型与依赖站点通信、排除 GitHub，并不等于完全杜绝外部答案；修复 Agent 未取得本地隐藏核验和参考答案。
- 每个项目保留一次正常或恢复后的最终结果；基础设施重试会增加部分项目的总调用机会，因此额外提供保守首次口径。
- 本次只有一批运行，不提供统计置信区间或跨模型排名。

## 8. 完整性审计与证据位置

- 164 个不同 ID 与冻结清单逐一匹配，无遗漏或重复。
- 全部原始代码、原始需求、验收材料及冻结产品运行时代码哈希未变。
- 164 份候选核验与同一候选源码哈希对应；原始需求缺口 ID 与已接受报告的 summary 关联一致。
- 正式验收分数与编译/运行记录一致；失败和中断记录未删除或改为成功。
- 本批项目运行容器已清理，控制容器正常退出且自动重启策略已关闭；原始源码、候选、补丁和报告仍可复核。

- [全量结构化结果](/home/henry/project/CodeGuard/artifacts/humaneval-requirements-full-2026-12-02/final-results.json)。
- [统一独立验收](/home/henry/project/CodeGuard/artifacts/humaneval-requirements-full-2026-12-02/corrected-verification/results.json)。
- [本次报告复核审计](/home/henry/project/CodeGuard/artifacts/humaneval-requirements-full-2026-12-02/review-audit.json)。
- [本次统计明细](/home/henry/project/CodeGuard/artifacts/humaneval-requirements-full-2026-12-02/review-statistics.json)。
- [冻结实验配置及输入哈希](/home/henry/project/CodeGuard/artifacts/humaneval-requirements-full-2026-12-02/experiment.json)。
- [最终验收镜像与配置](/home/henry/project/CodeGuard/artifacts/humaneval-requirements-full-2026-12-02/corrected-verification/experiment.json)。
- 历史中断：`/home/henry/project/CodeGuard/artifacts/humaneval-requirements-full-2026-12-02/interruptions/`；模型服务中断：`/home/henry/project/CodeGuard/artifacts/humaneval-requirements-full-2026-12-02/service-failures/`。

报告编辑没有重新调用模型、重新执行测试或修改候选。自动报告及其完成证明已备份在批次 `reports/` 目录。

## 9. 全部 164 项结果

原始代码均未通过，此表不重复列原始结果。任务终态“完成”只表示生产流程接受了 Agent 报告，不等于候选独立验收通过。原始需求文档链接针对修改前代码；摘要链接展示模型声明的最终 issues，正式结果以候选验收列为准。报告无效/连接失败时没有可交付的原始需求文档，不补写为成功。

| 样例 | 参考验收 | 候选验收 | 任务终态 | 严格流程 | 原始需求检查 | 最终摘要 |
| --- | --- | --- | --- | --- | --- | --- |
| CPP_000 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/f4e687b781d448f59dd67fb7996856bb/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/f4e687b781d448f59dd67fb7996856bb/summary.json) |
| CPP_001 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/8b00c1234ebd4e68a11a731fc3238d54/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/8b00c1234ebd4e68a11a731fc3238d54/summary.json) |
| CPP_002 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/36f15fd2a2c24d5fb63b0a20406c9346/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/36f15fd2a2c24d5fb63b0a20406c9346/summary.json) |
| CPP_003 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/cda71fe2571f4f4392f43d6fb5f1ddbb/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/cda71fe2571f4f4392f43d6fb5f1ddbb/summary.json) |
| CPP_004 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/02fb551dec604d649e550f95c97f2982/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/02fb551dec604d649e550f95c97f2982/summary.json) |
| CPP_005 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/44170d80f5214ee3aaf3d0c9c4167aa6/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/44170d80f5214ee3aaf3d0c9c4167aa6/summary.json) |
| CPP_006 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/7a9f6e42fcb84f4ebb4ef90a4af9f15a/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/7a9f6e42fcb84f4ebb4ef90a4af9f15a/summary.json) |
| CPP_007 | 通过 | 通过 | 停止（待澄清） | 未完整通过 | [查看](/home/henry/project/CodeGuard/artifacts/2877982c4fdd4edd8987d9f6aff0c785/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/2877982c4fdd4edd8987d9f6aff0c785/summary.json) |
| CPP_008 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/6d89432092974dc6969395150cef1645/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/6d89432092974dc6969395150cef1645/summary.json) |
| CPP_009 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/c20f627b75c3490684028b36f7b2c7f6/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/c20f627b75c3490684028b36f7b2c7f6/summary.json) |
| CPP_010 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/a31a7f3671ba45619eaca95acbed5034/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/a31a7f3671ba45619eaca95acbed5034/summary.json) |
| CPP_011 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/7bbd2bbcf66f49afb786fc102095a6b1/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/7bbd2bbcf66f49afb786fc102095a6b1/summary.json) |
| CPP_012 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/f2cabe5458924654b3912610612af3fe/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/f2cabe5458924654b3912610612af3fe/summary.json) |
| CPP_013 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/e78e1204e89a4118b4f950cb6050eab6/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/e78e1204e89a4118b4f950cb6050eab6/summary.json) |
| CPP_014 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/69ab89db231446898f5483069b9431b8/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/69ab89db231446898f5483069b9431b8/summary.json) |
| CPP_015 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/fce2689211524d6f8d9a1e7344fd35a6/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/fce2689211524d6f8d9a1e7344fd35a6/summary.json) |
| CPP_016 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/4865f6c745ba4ba1aa88f99a7f731635/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/4865f6c745ba4ba1aa88f99a7f731635/summary.json) |
| CPP_017 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/45121ac4073a41d4bacae3ee87751ea9/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/45121ac4073a41d4bacae3ee87751ea9/summary.json) |
| CPP_018 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/a8cda79f08a34667a969fccf34fe2839/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/a8cda79f08a34667a969fccf34fe2839/summary.json) |
| CPP_019 | 通过 | 通过 | 停止（报告无效） | 未完整通过 | 无有效报告 | [查看](/home/henry/project/CodeGuard/artifacts/6c4874b66e294e4d9f3e691a705cd7d6/summary.json) |
| CPP_020 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/5cabbe4e0d764842b4199609d0b576ee/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/5cabbe4e0d764842b4199609d0b576ee/summary.json) |
| CPP_021 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/6786fd69068c4cb6b4b6a2be171b3d30/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/6786fd69068c4cb6b4b6a2be171b3d30/summary.json) |
| CPP_022 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/105d9d74d997469098241284c0d6f91e/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/105d9d74d997469098241284c0d6f91e/summary.json) |
| CPP_023 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/efc4bd5dfd014e048bd66f225fdd5768/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/efc4bd5dfd014e048bd66f225fdd5768/summary.json) |
| CPP_024 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/72463ffe7f09475286ab47f347c6976d/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/72463ffe7f09475286ab47f347c6976d/summary.json) |
| CPP_025 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/9c88df02cee046ec96ff3c76931ba42c/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/9c88df02cee046ec96ff3c76931ba42c/summary.json) |
| CPP_026 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/141c2d1ddbf2449aa205b17dd6acad86/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/141c2d1ddbf2449aa205b17dd6acad86/summary.json) |
| CPP_027 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/526ee4745b814edba58a7162072f7f94/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/526ee4745b814edba58a7162072f7f94/summary.json) |
| CPP_028 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/2b1b79c6f9ef4eb588f456d09903b6c2/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/2b1b79c6f9ef4eb588f456d09903b6c2/summary.json) |
| CPP_029 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/81b4f5074bef4498a12a03c32b97fa91/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/81b4f5074bef4498a12a03c32b97fa91/summary.json) |
| CPP_030 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/e7f44d03a89b401fa8b2b79a90d874a1/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/e7f44d03a89b401fa8b2b79a90d874a1/summary.json) |
| CPP_031 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/62da6cc204ec41bf92dbb070c6ac106e/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/62da6cc204ec41bf92dbb070c6ac106e/summary.json) |
| CPP_032 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/39dd7a564bea45c99beb770c05568cc3/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/39dd7a564bea45c99beb770c05568cc3/summary.json) |
| CPP_033 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/fcbfa85e03914f628dc3c4ce4678beb9/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/fcbfa85e03914f628dc3c4ce4678beb9/summary.json) |
| CPP_034 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/8a265c8eb7444b5fbdf225e208e954fc/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/8a265c8eb7444b5fbdf225e208e954fc/summary.json) |
| CPP_035 | 通过 | 未通过 | 完成 | 未完整通过 | [查看](/home/henry/project/CodeGuard/artifacts/9d82c770b28c4320b7074c035065fa8c/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/9d82c770b28c4320b7074c035065fa8c/summary.json) |
| CPP_036 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/c4809e01560c4aca9c86821397bb62d1/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/c4809e01560c4aca9c86821397bb62d1/summary.json) |
| CPP_037 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/013596d3a61b4fddb05d77a6816df2be/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/013596d3a61b4fddb05d77a6816df2be/summary.json) |
| CPP_038 | 未通过 | 通过 | 完成 | 不计入：参考无效 | [查看](/home/henry/project/CodeGuard/artifacts/5d7f1669864d4f24b884b76b92cb4d52/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/5d7f1669864d4f24b884b76b92cb4d52/summary.json) |
| CPP_039 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/d7b344a2261846bdbf8e24de3b75107b/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/d7b344a2261846bdbf8e24de3b75107b/summary.json) |
| CPP_040 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/0def1e02e35a4b0fbb9bda485ee3ff0b/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/0def1e02e35a4b0fbb9bda485ee3ff0b/summary.json) |
| CPP_041 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/9dfe8f14e374420da9d4a291b279b93b/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/9dfe8f14e374420da9d4a291b279b93b/summary.json) |
| CPP_042 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/1f8e16c7b8bd433583604cd8905a9c4f/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/1f8e16c7b8bd433583604cd8905a9c4f/summary.json) |
| CPP_043 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/1b861dcb3bf2407ca0c8a3a7bc917c23/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/1b861dcb3bf2407ca0c8a3a7bc917c23/summary.json) |
| CPP_044 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/a95d5877158e4c2f83fb2af86a5e705e/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/a95d5877158e4c2f83fb2af86a5e705e/summary.json) |
| CPP_045 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/d1c16830166a45cab6847eafa420834d/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/d1c16830166a45cab6847eafa420834d/summary.json) |
| CPP_046 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/c3395119d84e413ca48bf1a4981309e0/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/c3395119d84e413ca48bf1a4981309e0/summary.json) |
| CPP_047 | 通过 | 未通过 | 完成 | 未完整通过 | [查看](/home/henry/project/CodeGuard/artifacts/09ccb83cdcdb4979b4bb451d07600b57/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/09ccb83cdcdb4979b4bb451d07600b57/summary.json) |
| CPP_048 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/703f87fe09f049ed9068a2c195c721d7/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/703f87fe09f049ed9068a2c195c721d7/summary.json) |
| CPP_049 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/6cdab8ffbf5948e7ac3532626b1a643c/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/6cdab8ffbf5948e7ac3532626b1a643c/summary.json) |
| CPP_050 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/fea35a73700f4c8eb26a21b5192f5283/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/fea35a73700f4c8eb26a21b5192f5283/summary.json) |
| CPP_051 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/18578f67c9534e9db6b6757245e4df22/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/18578f67c9534e9db6b6757245e4df22/summary.json) |
| CPP_052 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/8be7ada1db4b42f9805dcfb7c98ba0d2/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/8be7ada1db4b42f9805dcfb7c98ba0d2/summary.json) |
| CPP_053 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/7c675686267245e0964a93131b96ea75/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/7c675686267245e0964a93131b96ea75/summary.json) |
| CPP_054 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/c79fc69435664f8186b0ff139e5de442/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/c79fc69435664f8186b0ff139e5de442/summary.json) |
| CPP_055 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/a70ed6a0600a4d1b93b1e2421696fc1d/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/a70ed6a0600a4d1b93b1e2421696fc1d/summary.json) |
| CPP_056 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/110b0f1773634738a76ffceec4307ad0/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/110b0f1773634738a76ffceec4307ad0/summary.json) |
| CPP_057 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/f37593ebb79041eb9e3c79e499751cb1/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/f37593ebb79041eb9e3c79e499751cb1/summary.json) |
| CPP_058 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/5a423f260cbd49b8829242ae19e4b486/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/5a423f260cbd49b8829242ae19e4b486/summary.json) |
| CPP_059 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/662452932ecd4b629bf00b72c95234b0/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/662452932ecd4b629bf00b72c95234b0/summary.json) |
| CPP_060 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/30cf75523b5349c3b71570e56371ae50/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/30cf75523b5349c3b71570e56371ae50/summary.json) |
| CPP_061 | 通过 | 通过 | 停止（报告无效） | 未完整通过 | 无有效报告 | [查看](/home/henry/project/CodeGuard/artifacts/df03bae8ea864e0aaff99fff52400355/summary.json) |
| CPP_062 | 通过 | 未通过 | 完成 | 未完整通过 | [查看](/home/henry/project/CodeGuard/artifacts/254456e5b70a4881a96c54f58729cfbd/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/254456e5b70a4881a96c54f58729cfbd/summary.json) |
| CPP_063 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/4fb6a7f288744b38ba3cf1a2318e10d8/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/4fb6a7f288744b38ba3cf1a2318e10d8/summary.json) |
| CPP_064 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/b37d3289d7bb43c6bd71ec659538e1e2/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/b37d3289d7bb43c6bd71ec659538e1e2/summary.json) |
| CPP_065 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/8ac23ce5efbe445e97cccc102c7873de/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/8ac23ce5efbe445e97cccc102c7873de/summary.json) |
| CPP_066 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/d8658b60e873447ea9095845cdc3dafe/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/d8658b60e873447ea9095845cdc3dafe/summary.json) |
| CPP_067 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/a105e038639c4f3b82dcff42f0b4efe8/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/a105e038639c4f3b82dcff42f0b4efe8/summary.json) |
| CPP_068 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/2e4c5d79a1434eb5b76b8db69c7675fc/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/2e4c5d79a1434eb5b76b8db69c7675fc/summary.json) |
| CPP_069 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/03a097add9fc4a43bbb32f4f74bdda51/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/03a097add9fc4a43bbb32f4f74bdda51/summary.json) |
| CPP_070 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/b68059500086487f84eaa487b2d9b642/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/b68059500086487f84eaa487b2d9b642/summary.json) |
| CPP_071 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/4a09ec77a2cf4592a902c23676c842f6/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/4a09ec77a2cf4592a902c23676c842f6/summary.json) |
| CPP_072 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/ab884a9968db4608a697f59ae6796b66/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/ab884a9968db4608a697f59ae6796b66/summary.json) |
| CPP_073 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/e265383d74224fbfaa7b1fd4e2d0930d/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/e265383d74224fbfaa7b1fd4e2d0930d/summary.json) |
| CPP_074 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/ecd4bc3733b74eb1a56b0b8047e7e7a3/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/ecd4bc3733b74eb1a56b0b8047e7e7a3/summary.json) |
| CPP_075 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/c394a0ca85114c54a341ef52da908254/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/c394a0ca85114c54a341ef52da908254/summary.json) |
| CPP_076 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/878e73d7fd8f4922b6d1814319eba3ca/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/878e73d7fd8f4922b6d1814319eba3ca/summary.json) |
| CPP_077 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/81fdabefa8894e1683613c5548e29bd1/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/81fdabefa8894e1683613c5548e29bd1/summary.json) |
| CPP_078 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/618401f4d1dc4319b9e47dfddddd9165/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/618401f4d1dc4319b9e47dfddddd9165/summary.json) |
| CPP_079 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/3115e60968444c0eb1b67feb4d1913da/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/3115e60968444c0eb1b67feb4d1913da/summary.json) |
| CPP_080 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/fddc05b93eee4aecb70cd42b3f172dc9/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/fddc05b93eee4aecb70cd42b3f172dc9/summary.json) |
| CPP_081 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/9014d676e77846e28046632e663a925c/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/9014d676e77846e28046632e663a925c/summary.json) |
| CPP_082 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/930ddcdda7774c34a3e8675fd832b2f9/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/930ddcdda7774c34a3e8675fd832b2f9/summary.json) |
| CPP_083 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/6984948eb8274cccbc8001fa1ef9eb13/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/6984948eb8274cccbc8001fa1ef9eb13/summary.json) |
| CPP_084 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/4f0c1d2ebbfd442e90123cda6e7ffbab/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/4f0c1d2ebbfd442e90123cda6e7ffbab/summary.json) |
| CPP_085 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/dce804a29c714699b507e241225f8ed0/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/dce804a29c714699b507e241225f8ed0/summary.json) |
| CPP_086 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/347360ff004b4397a597db53d1fc0e3f/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/347360ff004b4397a597db53d1fc0e3f/summary.json) |
| CPP_087 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/72b3d5257e3a46ca8daabf2dead74dc1/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/72b3d5257e3a46ca8daabf2dead74dc1/summary.json) |
| CPP_088 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/6daed05e6c564e78881c9727c4fca9e7/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/6daed05e6c564e78881c9727c4fca9e7/summary.json) |
| CPP_089 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/573acd53c7b04fb783023e87aaa110a9/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/573acd53c7b04fb783023e87aaa110a9/summary.json) |
| CPP_090 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/3fdfce58ea3d439e89ec7a831eec0065/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/3fdfce58ea3d439e89ec7a831eec0065/summary.json) |
| CPP_091 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/bcf662187a3241299aca2ccaaa7728fa/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/bcf662187a3241299aca2ccaaa7728fa/summary.json) |
| CPP_092 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/cfa794080cb3480ea4e7ecc849dc259f/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/cfa794080cb3480ea4e7ecc849dc259f/summary.json) |
| CPP_093 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/62566b7270d7491595415cba2aa85075/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/62566b7270d7491595415cba2aa85075/summary.json) |
| CPP_094 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/2e576d395d4e43beaaedef638749873a/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/2e576d395d4e43beaaedef638749873a/summary.json) |
| CPP_095 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/df72e60f6fe24df68c32f5256f4911d3/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/df72e60f6fe24df68c32f5256f4911d3/summary.json) |
| CPP_096 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/3d647bb12f294ddbaeb1ab77ec811d6f/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/3d647bb12f294ddbaeb1ab77ec811d6f/summary.json) |
| CPP_097 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/59486f863bdd446fa07fee73caee693e/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/59486f863bdd446fa07fee73caee693e/summary.json) |
| CPP_098 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/ac1e50dd42be4358a1daf470ea0b164b/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/ac1e50dd42be4358a1daf470ea0b164b/summary.json) |
| CPP_099 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/2892f050a95d49c49eaff4ad3e4b1d48/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/2892f050a95d49c49eaff4ad3e4b1d48/summary.json) |
| CPP_100 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/e11393f2bc9e4b9bbdedc8878b1ec8e5/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/e11393f2bc9e4b9bbdedc8878b1ec8e5/summary.json) |
| CPP_101 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/5846e1403bfb4da1b04a9da1ba776549/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/5846e1403bfb4da1b04a9da1ba776549/summary.json) |
| CPP_102 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/e00c3d317eb34676be22234b8793151b/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/e00c3d317eb34676be22234b8793151b/summary.json) |
| CPP_103 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/c0ed257c65aa4d2db649119974448302/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/c0ed257c65aa4d2db649119974448302/summary.json) |
| CPP_104 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/6826dd137e514c30b3795d8d32b31374/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/6826dd137e514c30b3795d8d32b31374/summary.json) |
| CPP_105 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/804e8c1ac32d4dcf8f4b7cf7b6c3a17a/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/804e8c1ac32d4dcf8f4b7cf7b6c3a17a/summary.json) |
| CPP_106 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/b9923df41bc84948b55560cb898bc0bd/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/b9923df41bc84948b55560cb898bc0bd/summary.json) |
| CPP_107 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/3a5983e460c3486aa08749236c03783d/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/3a5983e460c3486aa08749236c03783d/summary.json) |
| CPP_108 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/acdb2a5142194d7a80fb4180cf380a89/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/acdb2a5142194d7a80fb4180cf380a89/summary.json) |
| CPP_109 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/4212529ee72e46dbac77d4df326d72f7/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/4212529ee72e46dbac77d4df326d72f7/summary.json) |
| CPP_110 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/49d65b906c47478980f8d922343409fc/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/49d65b906c47478980f8d922343409fc/summary.json) |
| CPP_111 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/94eaf2df78a4474499d27516ce8d0f0a/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/94eaf2df78a4474499d27516ce8d0f0a/summary.json) |
| CPP_112 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/a0ad77d656f44a03893a7bb592aedfca/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/a0ad77d656f44a03893a7bb592aedfca/summary.json) |
| CPP_113 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/a15ff540c7d947368ce774cee3f83ae4/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/a15ff540c7d947368ce774cee3f83ae4/summary.json) |
| CPP_114 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/16f89f9e1ab34b43b8d8c218bdb6c428/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/16f89f9e1ab34b43b8d8c218bdb6c428/summary.json) |
| CPP_115 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/cb17ea6d1d4c4c7389db964bdb63230f/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/cb17ea6d1d4c4c7389db964bdb63230f/summary.json) |
| CPP_116 | 通过 | 未通过 | 停止（待澄清） | 未完整通过 | [查看](/home/henry/project/CodeGuard/artifacts/944bdbfba9c4434d830faa40aa5aacff/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/944bdbfba9c4434d830faa40aa5aacff/summary.json) |
| CPP_117 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/538cb1e8d2a043acbdfb13071915df70/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/538cb1e8d2a043acbdfb13071915df70/summary.json) |
| CPP_118 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/dc776b767c04477c8fce3ab0109df931/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/dc776b767c04477c8fce3ab0109df931/summary.json) |
| CPP_119 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/c8c500e219864b1185c226c3a2967316/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/c8c500e219864b1185c226c3a2967316/summary.json) |
| CPP_120 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/93abe1347452458faa2fd2a639b3d5ee/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/93abe1347452458faa2fd2a639b3d5ee/summary.json) |
| CPP_121 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/8520f3e936fb41929ccf3ccb5accda1e/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/8520f3e936fb41929ccf3ccb5accda1e/summary.json) |
| CPP_122 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/082c6d1a3ef94c49bd41639a288d118c/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/082c6d1a3ef94c49bd41639a288d118c/summary.json) |
| CPP_123 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/0caa8bcee94a4a8282e91e47bd748d55/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/0caa8bcee94a4a8282e91e47bd748d55/summary.json) |
| CPP_124 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/7f73e47380064c038223ba3054342c94/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/7f73e47380064c038223ba3054342c94/summary.json) |
| CPP_125 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/922bbe9504b448ae83cbe4dede4457d9/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/922bbe9504b448ae83cbe4dede4457d9/summary.json) |
| CPP_126 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/942d06a651164cebb46eda9e24ce8470/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/942d06a651164cebb46eda9e24ce8470/summary.json) |
| CPP_127 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/aef39645061c4987ab8a0f156962cb10/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/aef39645061c4987ab8a0f156962cb10/summary.json) |
| CPP_128 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/7ca063e4a1a54dcfb52a2bcaff6cb250/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/7ca063e4a1a54dcfb52a2bcaff6cb250/summary.json) |
| CPP_129 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/632364b7ffd74233b43d8dc836cef029/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/632364b7ffd74233b43d8dc836cef029/summary.json) |
| CPP_130 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/1c3ce846428549a3a48ae5f7281bb329/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/1c3ce846428549a3a48ae5f7281bb329/summary.json) |
| CPP_131 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/1f6a508be352498aa48efaede21d236e/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/1f6a508be352498aa48efaede21d236e/summary.json) |
| CPP_132 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/50fb65701e4945528cdcd6bdf1d43dc3/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/50fb65701e4945528cdcd6bdf1d43dc3/summary.json) |
| CPP_133 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/925598f54b724b2f994ee65bcabf19e7/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/925598f54b724b2f994ee65bcabf19e7/summary.json) |
| CPP_134 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/938df8d5ca794a968ba391a5516a1f9b/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/938df8d5ca794a968ba391a5516a1f9b/summary.json) |
| CPP_135 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/1e534c17b02f44cdad6f53cb3132f33e/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/1e534c17b02f44cdad6f53cb3132f33e/summary.json) |
| CPP_136 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/cd3945f2964b45f387375e675196d824/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/cd3945f2964b45f387375e675196d824/summary.json) |
| CPP_137 | 通过 | 未通过 | 完成 | 未完整通过 | [查看](/home/henry/project/CodeGuard/artifacts/baa854f047d1477f91bb25723b7df276/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/baa854f047d1477f91bb25723b7df276/summary.json) |
| CPP_138 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/35de2b90e30547f2828f33df92c36b75/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/35de2b90e30547f2828f33df92c36b75/summary.json) |
| CPP_139 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/2d497049ffe747a88627a296fbd56d02/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/2d497049ffe747a88627a296fbd56d02/summary.json) |
| CPP_140 | 通过 | 通过 | 停止（报告无效） | 未完整通过 | 无有效报告 | [查看](/home/henry/project/CodeGuard/artifacts/1e6e1956e330453088645018398365d2/summary.json) |
| CPP_141 | 通过 | 通过 | 停止（报告无效） | 未完整通过 | 无有效报告 | [查看](/home/henry/project/CodeGuard/artifacts/ed949d0464cb4f34aa47629837188044/summary.json) |
| CPP_142 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/29ec87581c9740d2b21523fe3d68b2cf/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/29ec87581c9740d2b21523fe3d68b2cf/summary.json) |
| CPP_143 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/174e5d006fbf466fb879016f6b162a49/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/174e5d006fbf466fb879016f6b162a49/summary.json) |
| CPP_144 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/9448bf4ab9754bf0ad3cec1c1f692478/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/9448bf4ab9754bf0ad3cec1c1f692478/summary.json) |
| CPP_145 | 通过 | 未通过 | 失败（连接错误） | 未完整通过 | 无有效报告 | [查看](/home/henry/project/CodeGuard/artifacts/4e2b5be2d3ff4c2daf676e01e722b556/summary.json) |
| CPP_146 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/442fe50ca25e4d59a9d6eb4f3e0f72a7/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/442fe50ca25e4d59a9d6eb4f3e0f72a7/summary.json) |
| CPP_147 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/65e3121798a64515bf685a51b1b4fe7a/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/65e3121798a64515bf685a51b1b4fe7a/summary.json) |
| CPP_148 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/0a32f943eca141fa8964dfc1d80826d5/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/0a32f943eca141fa8964dfc1d80826d5/summary.json) |
| CPP_149 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/63e7cfee6a52430780b894dd879c6173/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/63e7cfee6a52430780b894dd879c6173/summary.json) |
| CPP_150 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/1682d05e5802478497b46dfd6cb2c36a/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/1682d05e5802478497b46dfd6cb2c36a/summary.json) |
| CPP_151 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/25dc9fd7ba4242a283392f1c2ddd396c/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/25dc9fd7ba4242a283392f1c2ddd396c/summary.json) |
| CPP_152 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/18fbc3211ac9480c8f64ec6d2624b696/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/18fbc3211ac9480c8f64ec6d2624b696/summary.json) |
| CPP_153 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/982c4bb796c64554b43e92febac57231/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/982c4bb796c64554b43e92febac57231/summary.json) |
| CPP_154 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/a79aee2e5d9d4769a86e967c9e3c3c54/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/a79aee2e5d9d4769a86e967c9e3c3c54/summary.json) |
| CPP_155 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/4947baa7bb2c4349a94c2c091fb39414/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/4947baa7bb2c4349a94c2c091fb39414/summary.json) |
| CPP_156 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/f17342c19c224d37a05fcf786486c4d3/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/f17342c19c224d37a05fcf786486c4d3/summary.json) |
| CPP_157 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/960b65528cd14c7d9f5cbe58af7f8bd7/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/960b65528cd14c7d9f5cbe58af7f8bd7/summary.json) |
| CPP_158 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/0657177e1645403b9431dc17bfa22d67/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/0657177e1645403b9431dc17bfa22d67/summary.json) |
| CPP_159 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/76ee90e62b7845f9a89d016dc5d80a63/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/76ee90e62b7845f9a89d016dc5d80a63/summary.json) |
| CPP_160 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/1cf7ab1659c9410daa79f22026fb960e/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/1cf7ab1659c9410daa79f22026fb960e/summary.json) |
| CPP_161 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/ee258150e6844635abac929538e72248/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/ee258150e6844635abac929538e72248/summary.json) |
| CPP_162 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/f770301dc8874560b52f0b84220e016c/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/f770301dc8874560b52f0b84220e016c/summary.json) |
| CPP_163 | 通过 | 通过 | 完成 | 通过 | [查看](/home/henry/project/CodeGuard/artifacts/654def9328a440d793ac34bda4851793/original-requirements.md) | [查看](/home/henry/project/CodeGuard/artifacts/654def9328a440d793ac34bda4851793/summary.json) |
