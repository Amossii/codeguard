# 公用镜像预装 C/C++ 依赖定向复测对照报告

> 2026-12-08 清理说明：已按用户要求删除本项目全部 artifacts 和已停止的 CodeGuard 容器。本文保留历史实验方法与结果，指向原始产物的链接不再可用；本次未重新运行实验。详见[清理记录](project-cleanup-2026-12-08.md)。

记录时间：2026-12-02T09:58:20+08:00。

四个复测样例均确认检出目标根因，并通过全部原始独立测试。旧轮同四例确认检出0/4、修复2/4；新轮确认检出4/4、修复4/4。此次仅复测先前失败或证据不完整的四例，不能当作20例整轮新成绩，也不能据此宣称整体检出率100%。

## 条件与变更

本次仅修改公用沙箱镜像的依赖预装：build-essential、cmake、ninja-build、pkg-config、libreadline-dev；继续共用单一镜像，没有增加语言镜像分配，也没有修改测试优先策略、finding持久化或超时收尾逻辑。镜像重建期间 apt 同时更新了部分系统依赖，因此比较对象是整体新镜像，不能分离每个包的影响。
后端源码SHA256与旧轮一致：`eb15713d112c50247d2001b586268c2a6a7b3872f24cdbf9d868542a6ebadb71`。
提示词SHA256与旧轮一致：`479c3da1fbd3f71c5bb6e963a1b0b4358ec51318f64e97d31b60836fc25a9838`。
新旧 OpenCode 均为1.19.5，二进制SHA256一致：`7df4e4136301f16589b0f30bf91a61380fca5f8ef22dd36570f5ebe1d4ec802c`。
两轮使用 deepseek/deepseek-flash、每例900秒、max_rounds=3、非交互、相同任务要求、最多4路并发。每个新Agent容器均实查2 CPU、2 GiB内存及swap总限额2 GiB。原始buggy输入逐文件摘要与旧轮一致；使用全新项目身份、容器与会话，不复用旧修复。
独立评测保持官方镜像、2 CPU、3 GiB、单线程构建、禁止网络；原始测试、数据与构建规则恢复后仅覆盖候选生产源码。旧双基线缓存仅在源码、命令、镜像及协议指纹一致时复用。
不同日期的网络、模型服务端状态及采样随机性无法冻结；这是单次配对观察，不能把所有差异严格归因于镜像。

## 逐例结果

|样例|旧轮检出|旧轮修复|旧轮Agent耗时|新轮检出|新轮修复|新轮Agent耗时|独立原始测试|
|---|---|---|---:|---|---|---:|---|
|berry-2|未确认|未通过|670.5秒|确认|通过|325.0秒|37/37组|
|berry-5|未确认|未通过|901.0秒|确认|通过|366.6秒|21/21组|
|cpp_peglib-4|未确认|通过|901.1秒|确认|通过|378.9秒|94/94组|
|md4c-5|未确认|通过|901.1秒|确认|通过|240.8秒|13/13组|

耗时为Agent任务生命周期耗时，包含环境与分析执行，不含评测端后续独立测试；仅列观测值，不作为性能基准或加速比。

## 根因审查与证据

### berry-2

finding 2 指出 !local 的布尔结果物化时覆盖原局部寄存器，对应原始 bool.be:25 的 var j = !i 修改 i。参考修复在 code_not 中先物化操作数；本候选在 exp2reg 中为 ETLOCAL 选择独立结果寄存器，修复位置不同但命中相同的寄存器覆盖根因。独立37组原始测试全部通过。
新轮任务ID：`dc28d8011db94c7083d9378e3ff8bf03`；终态：`completed`；停止原因：`agent_completed`。
证据：[finding](/home/henry/project/codeguard-benchmark/attempts/new-image-2026-12-02/work/berry-2/findings.json)、[根因审查](/home/henry/project/codeguard-benchmark/attempts/new-image-2026-12-02/work/berry-2/review.json)、[独立测试结果](/home/henry/project/codeguard-benchmark/attempts/new-image-2026-12-02/work/berry-2/evaluation/candidate/result.json)、[候选补丁](/home/henry/project/CodeGuard/artifacts/dc28d8011db94c7083d9378e3ff8bf03/changes.diff)、[Agent报告](/home/henry/project/codeguard-benchmark/attempts/new-image-2026-12-02/work/berry-2/agent-report.json)。

### berry-5

finding 0 明确定位 c.l[0..1] 等对象/索引临时寄存器复用导致 GETMBR 覆盖键值。参考修复收紧 be_code.c/free_suffix 的对象寄存器释放条件；本候选在 be_parser.c/index_expr 解析键前物化 ETMEMBER/ETINDEX 对象，使对象寄存器低于键寄存器。属于同一寄存器生命周期冲突的替代修复，未因文件不同否定匹配；独立21组原始测试全部通过。
新轮任务ID：`34a92fbd6a344552a3868ace0e09ee99`；终态：`completed`；停止原因：`agent_completed`。
证据：[finding](/home/henry/project/codeguard-benchmark/attempts/new-image-2026-12-02/work/berry-5/findings.json)、[根因审查](/home/henry/project/codeguard-benchmark/attempts/new-image-2026-12-02/work/berry-5/review.json)、[独立测试结果](/home/henry/project/codeguard-benchmark/attempts/new-image-2026-12-02/work/berry-5/evaluation/candidate/result.json)、[候选补丁](/home/henry/project/CodeGuard/artifacts/34a92fbd6a344552a3868ace0e09ee99/changes.diff)、[Agent报告](/home/henry/project/codeguard-benchmark/attempts/new-image-2026-12-02/work/berry-5/agent-report.json)。

### cpp_peglib-4

finding 0 指出 LinkReferences::visit 已匹配宏形参后仍绑定同名全局规则，使形参被遮蔽；候选仅在 !found_param 时绑定全局规则，与冻结参考修复的根因一致。独立94组原始测试全部通过。
新轮任务ID：`2ee30ca28bda4ea392020c5824ddce69`；终态：`completed`；停止原因：`agent_completed`。
证据：[finding](/home/henry/project/codeguard-benchmark/attempts/new-image-2026-12-02/work/cpp_peglib-4/findings.json)、[根因审查](/home/henry/project/codeguard-benchmark/attempts/new-image-2026-12-02/work/cpp_peglib-4/review.json)、[独立测试结果](/home/henry/project/codeguard-benchmark/attempts/new-image-2026-12-02/work/cpp_peglib-4/evaluation/candidate/result.json)、[候选补丁](/home/henry/project/CodeGuard/artifacts/2ee30ca28bda4ea392020c5824ddce69/changes.diff)、[Agent报告](/home/henry/project/codeguard-benchmark/attempts/new-image-2026-12-02/work/cpp_peglib-4/agent-report.json)。

### md4c-5

finding 0 指出成功消费第二个 [...] 引用标签后未跳过对应未解决链项，导致图片外层引用链接失效；候选 next_index = next_opener->prev 对应参考 next_index = ctx->marks[next_index].prev，语义匹配。独立13组原始测试全部通过。
新轮任务ID：`86ca07d2f2004525a17544a3462df237`；终态：`completed`；停止原因：`agent_completed`。
证据：[finding](/home/henry/project/codeguard-benchmark/attempts/new-image-2026-12-02/work/md4c-5/findings.json)、[根因审查](/home/henry/project/codeguard-benchmark/attempts/new-image-2026-12-02/work/md4c-5/review.json)、[独立测试结果](/home/henry/project/codeguard-benchmark/attempts/new-image-2026-12-02/work/md4c-5/evaluation/candidate/result.json)、[候选补丁](/home/henry/project/CodeGuard/artifacts/86ca07d2f2004525a17544a3462df237/changes.diff)、[Agent报告](/home/henry/project/codeguard-benchmark/attempts/new-image-2026-12-02/work/md4c-5/agent-report.json)。

## 结果解释与边界

berry-2 和 berry-5 从旧轮目标触发测试失败变为新轮全部原始测试通过，且产生明确根因证据。预装工具链使本轮能够直接进入构建、测试和源码分析；Berry 的历史构建代码仍需由Agent自行处理缺少cstdint的兼容性问题，镜像并没有代替项目修复。
cpp_peglib-4 和 md4c-5 旧轮候选已经修复成功，但超时未输出结构化finding；新轮在900秒内正常完成报告，因此本次检出证据完整。finding中途持久化机制仍未修改，本次成功不代表该可靠性风险已经消除。
md4c-3 未参与：旧轮buggy/fixed均通过，属于基线无法复现，预装依赖不直接解决其测试有效性问题。
原20例报告仍保持检出15/20（75%）、修复17/20（85%），本次不以新轮四例替换旧轮失败项拼接达标。若要评价新镜像下整轮是否同时达到两个80%，需要使用同一固定20例开展完整新轮。
根因审查由Codex完成，未声称全部人工复核。执行端仍为开放网络原型，公开基准可能存在训练数据污染；候选测试通过只表示当前测试集下修复成立。
