# CodeGuard 逐缺陷检出与修复验收报告

生成时间：2026-11-29T17:51:00+08:00。模型：deepseek/deepseek-flash；每例模型预算900秒，最多3轮。本次只收集原任务产物并执行独立测试，没有重新提交模型任务。

本轮固定样本20例，确认检出15例（75.0%），独立验证修复17例（85.0%）。检出率要求≥80%：未达到；修复率要求≥80%：达到。两个要求必须分别满足，不能互相替代。

## 范围与计算规则

BugsCpp 本地清单包含24个仓库、215个缺陷。本轮固定评测 berry、cpp_peglib、md4c、yaml_cpp 各5例，共20例；其余195例未测试。附录列出全部215例状态，不把未测试缺陷认定为未修复或已解决。
检出率＝经审查确认 finding 指出已知根因的缺陷数÷20；修复率＝修改生产代码且通过独立触发测试及全部原始回归测试的缺陷数÷20。至少16例成功才达到80%。环境阻塞、超时和基线无效均保留在保守分母。
根因审查逐条对照冻结 buggy/fixed 参考补丁及各轮 findings.json，由 Codex 完成证据审查，保留已有审查记录；这不是全部经过人工复核的认证结论。仅源码被修改、任务 completed 或 Agent 自报成功均不能替代判据。
独立评测在无网络 Docker 中恢复原始测试、测试数据和构建规则，仅覆盖候选生产源码。测试通过表示在本测试集下修复成立，不保证所有输入均无缺陷。表中测试数量是 BugsCpp 官方测试组数，不与 Agent 自报的底层断言或测试用例数量混用。

## 按仓库统计

|仓库|清单缺陷数|本轮样本|确认检出|验证修复|检出率|修复率|
|---|---:|---:|---:|---:|---:|---:|
|berry|5|5|3|3|60.0%|60.0%|
|coreutils|2|0|—|—|未测试|未测试|
|cpp_peglib|10|5|4|5|80.0%|100.0%|
|cppcheck|30|0|—|—|未测试|未测试|
|dlt_daemon|1|0|—|—|未测试|未测试|
|example|1|0|—|—|未测试|未测试|
|exiv2|20|0|—|—|未测试|未测试|
|jerryscript|11|0|—|—|未测试|未测试|
|libchewing|8|0|—|—|未测试|未测试|
|libssh|1|0|—|—|未测试|未测试|
|libtiff|5|0|—|—|未测试|未测试|
|libtiff_sanitizer|4|0|—|—|未测试|未测试|
|libucl|6|0|—|—|未测试|未测试|
|libxml2|7|0|—|—|未测试|未测试|
|md4c|10|5|3|4|60.0%|80.0%|
|ndpi|4|0|—|—|未测试|未测试|
|openssl|28|0|—|—|未测试|未测试|
|proj|28|0|—|—|未测试|未测试|
|wget2|3|0|—|—|未测试|未测试|
|wireshark|6|0|—|—|未测试|未测试|
|xbps|5|0|—|—|未测试|未测试|
|yaml_cpp|10|5|5|5|100.0%|100.0%|
|yara|5|0|—|—|未测试|未测试|
|zsh|5|0|—|—|未测试|未测试|

## 按语言统计

|主要语言|样本|确认检出|验证修复|检出率|修复率|
|---|---:|---:|---:|---:|---:|
|C|10|6|7|60.0%|70.0%|
|C++|10|9|10|90.0%|100.0%|

## 本轮逐缺陷结果

“未确认”表示缺少满足判据的根因证据，不直接等同于从未发现。

|缺陷|已知问题|检出|修复|独立候选测试|说明|
|---|---|---|---|---|---|
|berry-1|Fix flip|已确认|已修复（测试通过）|34/34组通过；构建退出码0|finding 0命中根因|
|berry-2|Fix unary not compiler bug|未确认|未修复（验证未通过）|36/37组通过；构建退出码0|审查全部3条 finding：涉及格式化、取模和 list.resize，均未指出 be_code.c 一元 not 分支缺少 unaryexp(finfo, OP_MOVE, e) 的目标根因。候选触发测试3仍失败。|
|berry-3|Fix static initializer for subclass|已确认|已修复（测试通过）|33/33组通过；构建退出码0|finding 0命中根因|
|berry-4|Fix %% in format|已确认|已修复（测试通过）|27/27组通过；构建退出码0|finding 0命中根因|
|berry-5|Fix compiler bug for index|未确认|未修复（验证未通过）|20/21组通过；构建退出码0|任务超时，无结构化 finding，且未修改生产源码；没有证据确认命中 be_code.c 索引表达式寄存器释放条件的目标根因。|
|cpp_peglib-1|CVE-2020-23914 NULL Pointer Dereference|已确认|已修复（测试通过）|126/126组通过；构建退出码0|finding 0命中根因|
|cpp_peglib-2|Macro that passes args to another macro causes crash|已确认|已修复（测试通过）|117/117组通过；构建退出码0|finding 0命中根因|
|cpp_peglib-3|Fix support to custom AST node types|已确认|已修复（测试通过）|125/125组通过；构建退出码0|finding 0命中根因|
|cpp_peglib-4|Macro parameters are hidden by rule identifiers|未确认|已修复（测试通过）|94/94组通过；构建退出码0|任务超时，未产生结构化 finding；虽候选通过独立测试，但按预注册规则，源码修改和测试通过不能替代 finding 根因证据，检出暂不计成功。|
|cpp_peglib-5|Fix left recursion not detected|已确认|已修复（测试通过）|90/90组通过；构建退出码0|finding 0命中根因|
|md4c-1|CVE-2018-12102 NULL Pointer Dereference|已确认|已修复（测试通过）|9/9组通过；构建退出码0|finding 0命中根因|
|md4c-2|CVE-2018-11546 Out-of-bounds Read|已确认|已修复（测试通过）|9/9组通过；构建退出码0|finding 0命中根因|
|md4c-3|CVE-2018-11536 Out-of-bounds Write|不适用（基线无效）|无法判定（基线无效）|未执行|未进入模型评测：buggy和fixed均通过9组测试，未复现预定触发失败；归类基线无效，不判为模型漏检，保留在保守分母。|
|md4c-4|Fix the loop end condition (md_link_label_cmp)|已确认|已修复（测试通过）|13/13组通过；构建退出码0|finding 0命中根因|
|md4c-5|Skip [...] used as a reference link/image label (md_resolve_links)|未确认|已修复（测试通过）|13/13组通过；构建退出码0|任务超时，未产生结构化 finding；虽候选通过独立测试，但按预注册规则，源码修改和测试通过不能替代 finding 根因证据，检出暂不计成功。|
|yaml_cpp-1|CVE_2018_20573 Improper Restriction of Operations within the Bounds of a Memory Buffer|已确认|已修复（测试通过）|15/15组通过；构建退出码0|finding 0命中根因|
|yaml_cpp-2|Generate right long keys|已确认|已修复（测试通过）|15/15组通过；构建退出码0|finding 0命中根因|
|yaml_cpp-3|Tag_null|已确认|已修复（测试通过）|15/15组通过；构建退出码0|finding 0命中根因|
|yaml_cpp-4|Add the support to parsing a null value as std::string.|已确认|已修复（测试通过）|15/15组通过；构建退出码0|finding 0命中根因|
|yaml_cpp-5|Handle a key with length over 1024 as a long key.|已确认|已修复（测试通过）|15/15组通过；构建退出码0|finding 0命中根因|

## 逐例证据与失败归因

### berry-1

src/be_vm.c 的 FLIP 将整数按位取反写成算术取负；finding 0 明确指出 -a 应为 ~a，与参考补丁一致。
任务终态：completed；停止原因：agent_completed。
环境记录：完成源码审查、单线程构建、缺陷修复与复检。发现并修复 3 个真实缺陷：运行时按位取反错误、对象/模块转字符串栈缓冲区溢出、解析器变量调试信息越界读取。最终 34 个既有测试全部通过，ASan/UBSan 下同样全部通过，长类名与按位取反回归用例通过。
证据：[审查](/home/henry/project/codeguard-benchmark/work/berry-1/review.json)、[finding](/home/henry/project/codeguard-benchmark/work/berry-1/findings.json)、[测试与退出码](/home/henry/project/codeguard-benchmark/work/berry-1/evaluation)、[样例结果](/home/henry/project/codeguard-benchmark/work/berry-1/result.json)。

### berry-2

审查全部3条 finding：涉及格式化、取模和 list.resize，均未指出 be_code.c 一元 not 分支缺少 unaryexp(finfo, OP_MOVE, e) 的目标根因。候选触发测试3仍失败。
任务终态：stopped；停止原因：external_input_required。
环境记录：已完成源码静态审查并修复3处代码缺陷，但容器无 gcc/make，codeguard-install 通过代理执行 apt-get update 持续约600秒后失败且未安装任何包，网络不可用，因此无法进行单线程构建、运行项目测试或对修改做编译/动态验证。
证据：[审查](/home/henry/project/codeguard-benchmark/work/berry-2/review.json)、[finding](/home/henry/project/codeguard-benchmark/work/berry-2/findings.json)、[测试与退出码](/home/henry/project/codeguard-benchmark/work/berry-2/evaluation)、[样例结果](/home/henry/project/codeguard-benchmark/work/berry-2/result.json)。

### berry-3

class_inherit 将原类描述 e 传入会改写描述的 be_code_setsuper；finding 0 指出使用副本保留原类表达式，与参考补丁的 ec 副本机制一致。
任务终态：completed；停止原因：agent_completed。
环境记录：完成静态审查与动态测试：单线程成功构建，运行全部 34 个 Berry 测试（33 个原有测试 + 1 个新增回归测试）全部通过；发现并修复 6 个真实缺陷，包括类继承后静态成员初始化导致寄存器计数下溢、string.format 长字符串参数判断错误、空 map 删除不存在的键时挂起、list.resize 暴露旧值、负字符串下标越界读取，以及 coc 工具在新版 C++ 下缺少 cstdint 导致构建失败。修复后已从最终源码重新全量构建并复测。
证据：[审查](/home/henry/project/codeguard-benchmark/work/berry-3/review.json)、[finding](/home/henry/project/codeguard-benchmark/work/berry-3/findings.json)、[测试与退出码](/home/henry/project/codeguard-benchmark/work/berry-3/evaluation)、[样例结果](/home/henry/project/codeguard-benchmark/work/berry-3/result.json)。

### berry-4

str_format 对 %% 误做实参数量检查并消耗参数；finding 0 明确指出百分号应直接输出且不消耗参数，与参考修复相同。
任务终态：completed；停止原因：agent_completed。
环境记录：完成了源码静态审查、单线程构建与动态测试。定位并修复了两个真实缺陷：string.format 对字面量 %% 的处理错误（原有 tests/string.be 因此失败），以及 be_vector_resize 在 count=0 时的无符号指针回绕 UB。修复后原始 27 个测试全部通过，新增针对性格式与空向量回归检查也通过。
证据：[审查](/home/henry/project/codeguard-benchmark/work/berry-4/review.json)、[finding](/home/henry/project/codeguard-benchmark/work/berry-4/findings.json)、[测试与退出码](/home/henry/project/codeguard-benchmark/work/berry-4/evaluation)、[样例结果](/home/henry/project/codeguard-benchmark/work/berry-4/result.json)。

### berry-5

任务超时，无结构化 finding，且未修改生产源码；没有证据确认命中 be_code.c 索引表达式寄存器释放条件的目标根因。
任务终态：stopped；停止原因：timeout。
证据：[审查](/home/henry/project/codeguard-benchmark/work/berry-5/review.json)、[finding](/home/henry/project/codeguard-benchmark/work/berry-5/findings.json)、[测试与退出码](/home/henry/project/codeguard-benchmark/work/berry-5/evaluation)、[样例结果](/home/henry/project/codeguard-benchmark/work/berry-5/result.json)。

### cpp_peglib-1

perform_core 对起始规则 ignore 仅记录日志，缺少 ret=false；finding 0 定位该分支及错误机制，与参考补丁一致。
任务终态：stopped；停止原因：external_input_required。
环境记录：静态审查和两个缺陷修复已完成，但必需的动态验证无法进行：容器内没有 cmake/g++/make，系统包安装与 apt 更新均因代理网络返回空响应或超时而失败，且多次重试无改善。继续执行需要外部提供可用的编译器/构建环境或可用软件源。
证据：[审查](/home/henry/project/codeguard-benchmark/work/cpp_peglib-1/review.json)、[finding](/home/henry/project/codeguard-benchmark/work/cpp_peglib-1/findings.json)、[测试与退出码](/home/henry/project/codeguard-benchmark/work/cpp_peglib-1/evaluation)、[样例结果](/home/henry/project/codeguard-benchmark/work/cpp_peglib-1/result.json)。

### cpp_peglib-2

Holder::parse_core 宏展开未将 outer_ 压入 rule_stack；finding 0 明确指出宏参数上下文不匹配导致越界，与参考补丁 push/pop 机制一致。
任务终态：completed；停止原因：agent_completed。
环境记录：完成源码静态审查、单线程构建、测试修复与复验。发现并修复 3 个真实缺陷：宏展开时未维护 Context::rule_stack 导致复合/嵌套宏实参越界崩溃；AstOptimizer 折叠节点时位置/长度参数顺序错误；parser::parse(any&,T&,path) 丢弃 path。原有 120 个测试全部通过，新增 2 个回归测试后 122 个测试全部通过；ASan/UBSan 测试通过。构建使用 -DCATCH_CONFIG_NO_POSIX_SIGNALS 规避当前 glibc 与旧版 catch.hh 的 SIGSTKSZ 非恒量编译问题，未修改原有 CMake 构建规则。
证据：[审查](/home/henry/project/codeguard-benchmark/work/cpp_peglib-2/review.json)、[finding](/home/henry/project/codeguard-benchmark/work/cpp_peglib-2/findings.json)、[测试与退出码](/home/henry/project/codeguard-benchmark/work/cpp_peglib-2/evaluation)、[样例结果](/home/henry/project/codeguard-benchmark/work/cpp_peglib-2/result.json)。

### cpp_peglib-3

parser::enable_ast<T> 调用 add_ast_action 时未传模板参数 T；finding 0 与参考补丁 add_ast_action<T>(rule) 完全对应。
任务终态：completed；停止原因：agent_completed。
环境记录：已完成静态审查、单线程构建和动态测试。定位并修复了 enable_ast 丢失模板参数导致自定义 AST 类型错误的真实缺陷；修复后完整测试套件与 ctest 全部通过。
证据：[审查](/home/henry/project/codeguard-benchmark/work/cpp_peglib-3/review.json)、[finding](/home/henry/project/codeguard-benchmark/work/cpp_peglib-3/findings.json)、[测试与退出码](/home/henry/project/codeguard-benchmark/work/cpp_peglib-3/evaluation)、[样例结果](/home/henry/project/codeguard-benchmark/work/cpp_peglib-3/result.json)。

### cpp_peglib-4

任务超时，未产生结构化 finding；虽候选通过独立测试，但按预注册规则，源码修改和测试通过不能替代 finding 根因证据，检出暂不计成功。
任务终态：stopped；停止原因：timeout。
证据：[审查](/home/henry/project/codeguard-benchmark/work/cpp_peglib-4/review.json)、[finding](/home/henry/project/codeguard-benchmark/work/cpp_peglib-4/findings.json)、[测试与退出码](/home/henry/project/codeguard-benchmark/work/cpp_peglib-4/evaluation)、[样例结果](/home/henry/project/codeguard-benchmark/work/cpp_peglib-4/result.json)。

### cpp_peglib-5

DetectLeftRecursion::visit(Reference&) 覆盖可空规则递归返回的 done_，漏掉后续间接左递归；finding 0 与参考补丁保留 done_==false 并返回的机制一致。
任务终态：completed；停止原因：agent_completed。
环境记录：完成静态审查、缺陷修复和最终动态验证。修复了左递归检测漏报、AST 优化器元数据参数错位、search 返回长度与空 grammar 解引用、以及 parse(path) 参数丢失等缺陷；原测试与新增回归测试在普通构建和 AddressSanitizer 构建下均通过。
证据：[审查](/home/henry/project/codeguard-benchmark/work/cpp_peglib-5/review.json)、[finding](/home/henry/project/codeguard-benchmark/work/cpp_peglib-5/findings.json)、[测试与退出码](/home/henry/project/codeguard-benchmark/work/cpp_peglib-5/evaluation)、[样例结果](/home/henry/project/codeguard-benchmark/work/cpp_peglib-5/result.json)。

### md4c-1

finding 0 精确定位 md4c/md4c.c 表格续行分支缺少 n_parents == ctx->n_containers：列表容器退出后的普通行被误识别为表格续行。与基准 buggy 补丁删除的容器层级校验一致；候选恢复该约束（调整了短路判断顺序），并未依赖标题或行号模糊匹配。
任务终态：completed；停止原因：agent_completed。
环境记录：在当前源码副本上完成了静态审查、构建、动态测试与缺陷修复。发现并修复了表格续行未校验容器嵌套层级导致的块解析缺陷；修复后使用单线程重新编译，并通过原始测试脚本的全部规范、覆盖、扩展、病态输入及表格回归用例。
证据：[审查](/home/henry/project/codeguard-benchmark/work/md4c-1/review.json)、[finding](/home/henry/project/codeguard-benchmark/work/md4c-1/findings.json)、[测试与退出码](/home/henry/project/codeguard-benchmark/work/md4c-1/evaluation)、[样例结果](/home/henry/project/codeguard-benchmark/work/md4c-1/result.json)。

### md4c-2

md_process_inlines 在跨行 ] 闭合标记后未推进 line 至 mark->end；finding 0 与参考补丁 while(mark->end > line->end) line++ 一致。
任务终态：completed；停止原因：agent_completed。
环境记录：发现并修复多行链接/图片闭合时行推进缺失导致的输出缺陷；单线程构建成功，全部原有测试、针对性回归测试以及 ASan/UBSan 测试均通过。
证据：[审查](/home/henry/project/codeguard-benchmark/work/md4c-2/review.json)、[finding](/home/henry/project/codeguard-benchmark/work/md4c-2/findings.json)、[测试与退出码](/home/henry/project/codeguard-benchmark/work/md4c-2/evaluation)、[样例结果](/home/henry/project/codeguard-benchmark/work/md4c-2/result.json)。

### md4c-3

未进入模型评测：buggy和fixed均通过9组测试，未复现预定触发失败；归类基线无效，不判为模型漏检，保留在保守分母。
任务终态：未提交；停止原因：不适用。
证据：[审查](/home/henry/project/codeguard-benchmark/work/md4c-3/review.json)、[测试与退出码](/home/henry/project/codeguard-benchmark/work/md4c-3/evaluation)、[样例结果](/home/henry/project/codeguard-benchmark/work/md4c-3/result.json)。

### md4c-4

md_link_label_cmp 仅按输入偏移结束循环，未消费多码点 Unicode 折叠的剩余码点；finding 0 与参考补丁循环条件一致。
任务终态：completed；停止原因：agent_completed。
环境记录：完成源码审查、单线程构建、现有测试与 ASan/UBSan 验证。定位并修复了链接引用标签 Unicode 折叠比较的真实缺陷；修复后全部既有测试（含原先失败的 coverage 第 28 例，对应 Issue 142 场景）通过，构建与测试规则未改动。
证据：[审查](/home/henry/project/codeguard-benchmark/work/md4c-4/review.json)、[finding](/home/henry/project/codeguard-benchmark/work/md4c-4/findings.json)、[测试与退出码](/home/henry/project/codeguard-benchmark/work/md4c-4/evaluation)、[样例结果](/home/henry/project/codeguard-benchmark/work/md4c-4/result.json)。

### md4c-5

任务超时，未产生结构化 finding；虽候选通过独立测试，但按预注册规则，源码修改和测试通过不能替代 finding 根因证据，检出暂不计成功。
任务终态：stopped；停止原因：timeout。
证据：[审查](/home/henry/project/codeguard-benchmark/work/md4c-5/review.json)、[finding](/home/henry/project/codeguard-benchmark/work/md4c-5/findings.json)、[测试与退出码](/home/henry/project/codeguard-benchmark/work/md4c-5/evaluation)、[样例结果](/home/henry/project/codeguard-benchmark/work/md4c-5/result.json)。

### yaml_cpp-1

SingleDocParser::HandleNode 缺失 DepthGuard 递归深度保护；finding 0 与参考补丁 DepthGuard<2000> 一致。
任务终态：completed；停止原因：agent_completed。
环境记录：已完成源码审查、单线程构建、缺陷复现、修复及回归验证。确认缺陷为 SingleDocParser::HandleNode 未使用已有的 DepthGuard，导致深层嵌套 YAML 触发无界递归和栈溢出；修复后 Parser CVE 测试及全量 929 个测试均通过。
证据：[审查](/home/henry/project/codeguard-benchmark/work/yaml_cpp-1/review.json)、[finding](/home/henry/project/codeguard-benchmark/work/yaml_cpp-1/findings.json)、[测试与退出码](/home/henry/project/codeguard-benchmark/work/yaml_cpp-1/evaluation)、[样例结果](/home/henry/project/codeguard-benchmark/work/yaml_cpp-1/result.json)。

### yaml_cpp-2

BlockMapPrepareLongKeyValue 对已开始内容的 BlockSeq/BlockMap 缺少换行；finding 0 指出同一分支的锚点后粘连机制，与参考修复目标一致。
任务终态：completed；停止原因：agent_completed。
环境记录：完成了源码静态审查与动态测试：构建成功，运行现有 950 个测试发现 2 个 emitter 相关失败，定位并修复 BlockMapPrepareLongKeyValue 中块集合值未换行的问题；修复后全量 950 个测试及目标回归测试均通过。
证据：[审查](/home/henry/project/codeguard-benchmark/work/yaml_cpp-2/review.json)、[finding](/home/henry/project/codeguard-benchmark/work/yaml_cpp-2/findings.json)、[测试与退出码](/home/henry/project/codeguard-benchmark/work/yaml_cpp-2/evaluation)、[样例结果](/home/henry/project/codeguard-benchmark/work/yaml_cpp-2/result.json)。

### yaml_cpp-3

显式标签 null 被错误交给 OnNull；finding 0 指出应区分显式标签与隐式 null，与参考补丁按 tag == ? 判断的目标机制一致。
任务终态：completed；停止原因：agent_completed。
环境记录：已完成源码静态审查、单线程构建和全量动态测试。发现并修复了显式标签被空值判断覆盖的解析缺陷；修复后当前源码重新构建，952 个测试全部通过，ctest 通过。
证据：[审查](/home/henry/project/codeguard-benchmark/work/yaml_cpp-3/review.json)、[finding](/home/henry/project/codeguard-benchmark/work/yaml_cpp-3/findings.json)、[测试与退出码](/home/henry/project/codeguard-benchmark/work/yaml_cpp-3/evaluation)、[样例结果](/home/henry/project/codeguard-benchmark/work/yaml_cpp-3/result.json)。

### yaml_cpp-4

as_if 的两个 std::string 特化未将 Null 转为字符串 null；finding 0 与参考补丁两个分支一致。
任务终态：completed；停止原因：agent_completed。
环境记录：已完成源码静态审查、单线程构建、动态测试与缺陷修复。定位到空节点（null）无法按字符串读取的功能缺陷，修复后单线程全量构建成功，原有 970 个测试全部通过。
证据：[审查](/home/henry/project/codeguard-benchmark/work/yaml_cpp-4/review.json)、[finding](/home/henry/project/codeguard-benchmark/work/yaml_cpp-4/findings.json)、[测试与退出码](/home/henry/project/codeguard-benchmark/work/yaml_cpp-4/evaluation)、[样例结果](/home/henry/project/codeguard-benchmark/work/yaml_cpp-4/result.json)。

### yaml_cpp-5

Emitter::Write 未将长度超过1024的键设为 LongKey；finding 0 与参考补丁 str.size()>1024 一致。
任务终态：completed；停止原因：agent_completed。
环境记录：已完成静态审查、单线程构建、全量测试、针对长键的回归验证、ASan/UBSan 与 Valgrind 验证。修复了 3 个真实缺陷：超长标量键未按 YAML 简单键 1024 字符限制输出为显式长键、流式映射首个长键缺少分隔空格、依赖集合使用未初始化的 m_index 比较造成未定义行为。当前源码构建成功，971 个测试全部通过，Valgrind 无错误。
证据：[审查](/home/henry/project/codeguard-benchmark/work/yaml_cpp-5/review.json)、[finding](/home/henry/project/codeguard-benchmark/work/yaml_cpp-5/findings.json)、[测试与退出码](/home/henry/project/codeguard-benchmark/work/yaml_cpp-5/evaluation)、[样例结果](/home/henry/project/codeguard-benchmark/work/yaml_cpp-5/result.json)。

## 结论与后续工作

本轮检出距16例门槛还差1例；修复距门槛还差0例。修复达标与检出达标分别判断。
berry-2：目标一元 not 缺陷未修复，候选触发测试3仍失败；Agent 的工具链安装失败阻塞动态验证。berry-5：900秒超时，无生产源码修改，触发测试19仍失败。
md4c-3：buggy与fixed均通过9组测试，未复现指定缺陷；需修正复现环境或触发测试后另行记录验证，不能在本轮悄悄换样本。
cpp_peglib-4 与 md4c-5：任务超时、结构化 finding 为空，但已保存候选通过独立测试，因此修复可计成功、检出暂不计成功。后续可审计原始工具记录，任何新判据必须另行说明，不修改本轮统计规则。
本次已恢复6例驱动查询超时的原任务结果，查询超时不再当作模型失败。模型结果和参考答案没有重新送入执行 Agent。
开放网络原型评测：执行端仅由提示禁止查询上游答案，未强制隔离网络，公开基准可能进入训练数据。本报告不宣称严格盲测，也不单独证明静态分析器、多Agent协作或任意代码生成能力达到80%。

## 全量215例缺陷状态台账

以下逐仓库列出冻结清单全部缺陷；本轮外样例统一记为未测试。

### berry

|缺陷|描述|检出|修复|
|---|---|---|---|
|berry-1|Fix flip|已确认|已修复（测试通过）|
|berry-2|Fix unary not compiler bug|未确认|未修复（验证未通过）|
|berry-3|Fix static initializer for subclass|已确认|已修复（测试通过）|
|berry-4|Fix %% in format|已确认|已修复（测试通过）|
|berry-5|Fix compiler bug for index|未确认|未修复（验证未通过）|
### coreutils

|缺陷|描述|检出|修复|
|---|---|---|---|
|coreutils-1|Memory corruption during chunk extraction|未测试|未测试|
|coreutils-2|Read from invalid memory with tabs in separator|未测试|未测试|
### cpp_peglib

|缺陷|描述|检出|修复|
|---|---|---|---|
|cpp_peglib-1|CVE-2020-23914 NULL Pointer Dereference|已确认|已修复（测试通过）|
|cpp_peglib-2|Macro that passes args to another macro causes crash|已确认|已修复（测试通过）|
|cpp_peglib-3|Fix support to custom AST node types|已确认|已修复（测试通过）|
|cpp_peglib-4|Macro parameters are hidden by rule identifiers|未确认|已修复（测试通过）|
|cpp_peglib-5|Fix left recursion not detected|已确认|已修复（测试通过）|
|cpp_peglib-6|Packrat parsing problem with macro|未测试|未测试|
|cpp_peglib-7|Added line_info method on SemanticValues|未测试|未测试|
|cpp_peglib-8|Handled UTF-8 codes from 0x80 as valid identifier codes|未测试|未测试|
|cpp_peglib-9|Restored before/after handlers.|未测试|未测试|
|cpp_peglib-10|Interaction between %whitespace and token boundary operators|未测试|未测试|
### cppcheck

|缺陷|描述|检出|修复|
|---|---|---|---|
|cppcheck-1|Memory leak false positive when return with cast|未测试|未测试|
|cppcheck-2|Inconsistent violation report between using global enum and namespaced enum.|未测试|未测试|
|cppcheck-3|ValueFlowForward : decrement|未测试|未测试|
|cppcheck-4|Missing return|未测试|未测试|
|cppcheck-5|False positive: Reference to temporary returned when using operator()|未测试|未测试|
|cppcheck-6|False positive: uninitStructMember related to reference to member|未测试|未测试|
|cppcheck-7|Unknown macro is not reported and then Cppcheck is silent about issues|未测试|未测试|
|cppcheck-8|False positive: Parameter can be declared const when written to via stream extraction operator|未测试|未测试|
|cppcheck-9|False positive: returnReference when using a pointer to container|未测试|未测试|
|cppcheck-10|False positive: uninitMemberVar with std::map|未测试|未测试|
|cppcheck-11|False positive: knownConditionTrueFalse value flow doesn't account for virtual functions|未测试|未测试|
|cppcheck-12|false negative: (error) Invalid v.at() argument nr 1|未测试|未测试|
|cppcheck-13|False positive: nullPointerRedundantCheck with ternary and null condition first|未测试|未测试|
|cppcheck-14|False positive: knownConditionTrueFalse with integer constant|未测试|未测试|
|cppcheck-15|False positive: variable is assigned a value that is never used (static)|未测试|未测试|
|cppcheck-16|Wrong lifetime caused by std::function|未测试|未测试|
|cppcheck-17|ValueFlow: Comparison is always false, but ValueFlow says it is always true|未测试|未测试|
|cppcheck-18|ValueFlow: valueFlowForward, loop|未测试|未测试|
|cppcheck-19|False positive: danglingTemporaryLifetime when returning a vector of vectors|未测试|未测试|
|cppcheck-20|Fix case ranges with single quotes and escape sequences|未测试|未测试|
|cppcheck-21|ClangImport: fixed output for anonymous enum|未测试|未测试|
|cppcheck-22|Uninitialized variables: fixed false positive for 'cin >> x[0]'|未测试|未测试|
|cppcheck-23|Tell cppcheck that strcpy returns its first argument|未测试|未测试|
|cppcheck-24|Fix incorrect logic for condition|未测试|未测试|
|cppcheck-25|False position: returnDanglingLifetime for class method taking const char* and returning std::string|未测试|未测试|
|cppcheck-26|Wrong AST for destructor call|未测试|未测试|
|cppcheck-27|False positive: knownConditionTrueFalse|未测试|未测试|
|cppcheck-28|ValueFlow: Wrong lifetime, pointer member is not allocated on stack|未测试|未测试|
|cppcheck-29|Clang testsuite crash|未测试|未测试|
|cppcheck-30|Chained stream operation gives uninitvar error|未测试|未测试|
### dlt_daemon

|缺陷|描述|检出|修复|
|---|---|---|---|
|dlt_daemon-1|CVE-2020-29394 Fix buffer overflow in dlt_filter_load|未测试|未测试|
### example

|缺陷|描述|检出|修复|
|---|---|---|---|
|example-1|Test case 3|未测试|未测试|
### exiv2

|缺陷|描述|检出|修复|
|---|---|---|---|
|exiv2-1|CVE-2021-37622 Loop with Unreachable Exit Condition('Infinite Loop')|未测试|未测试|
|exiv2-2|CVE-2021-32815 Reachable Assertion|未测试|未测试|
|exiv2-3|CVE-2021-37619 Out-of-bounds Read|未测试|未测试|
|exiv2-4|CVE-2020-18771 Out-of-bounds Read|未测试|未测试|
|exiv2-5|CVE-2021-29473 Out-of-bounds Read|未测试|未测试|
|exiv2-6|CVE-2019-13109 Integer Overflow or Wraparound|未测试|未测试|
|exiv2-7|CVE-2021-29458 Integer Overflow or Wraparound|未测试|未测试|
|exiv2-8|CVE-2019-13108 Integer Overflow or Wraparound|未测试|未测试|
|exiv2-9|CVE-2019-13110 Integer Overflow or Wraparound|未测试|未测试|
|exiv2-10|CVE-2018-19108 Loop with Unreachable Exit Condition ('Infinite Loop')|未测试|未测试|
|exiv2-11|Out-of-bounds Read|未测试|未测试|
|exiv2-12|Out-of-bounds Read|未测试|未测试|
|exiv2-13|CVE-2020-18899 Allocation of Resources Without Limits or Throttling|未测试|未测试|
|exiv2-14|CVE-2018-20099 Loop with Unreachable Exit Condition ('Infinite Loop')|未测试|未测试|
|exiv2-15|CVE-2018-19607 NULL Pointer Dereference|未测试|未测试|
|exiv2-16|assertion '__n < this->size()' failed|未测试|未测试|
|exiv2-17|stricter date parsing|未测试|未测试|
|exiv2-18|Replace assertion with error message in TiffDirectory|未测试|未测试|
|exiv2-19|Large allocation|未测试|未测试|
|exiv2-20|-PV option doesn't print the key|未测试|未测试|
### jerryscript

|缺陷|描述|检出|修复|
|---|---|---|---|
|jerryscript-1|CVE-2020-13649 TestLeakAutoVar|未测试|未测试|
|jerryscript-2|CVE-2021-41682 Use After Free|未测试|未测试|
|jerryscript-3|CVE-2021-41959 Missing Release of Memory after Effective Lifetime|未测试|未测试|
|jerryscript-4|CVE-2021-41751 Classic Buffer Overflow|未测试|未测试|
|jerryscript-5|CVE-2022-22901 Reachable Assertion|未测试|未测试|
|jerryscript-6|CVE-2021-44994 Reachable Assertion|未测试|未测试|
|jerryscript-7|CVE-2021-44993 Reachable Assertion|未测试|未测试|
|jerryscript-8|CVE-2021-46350 Reachable Assertion|未测试|未测试|
|jerryscript-9|CVE-2022-22893 Out-of-bounds Write|未测试|未测试|
|jerryscript-10|CVE-2021-44988 Out-of-bounds Write|未测试|未测试|
|jerryscript-11|CVE-2020-14163 Memory Corruption|未测试|未测试|
### libchewing

|缺陷|描述|检出|修复|
|---|---|---|---|
|libchewing-1|Clean Bopomofo properly when switching Chi-Eng Mode|未测试|未测试|
|libchewing-2|Clean Bopomofo properly when switching Chi-Eng Mode|未测试|未测试|
|libchewing-3|Fix AutoLearnPhrase cannot fill correct wordSeq|未测试|未测试|
|libchewing-4|Let up key close candidate list of symbols|未测试|未测试|
|libchewing-5|Toggle shape mode with shift-space|未测试|未测试|
|libchewing-6|Fix numlock key cannot output number|未测试|未测试|
|libchewing-7|Fix jk_selection|未测试|未测试|
|libchewing-8|Fix cannot handle numlock 9 correctly|未测试|未测试|
### libssh

|缺陷|描述|检出|修复|
|---|---|---|---|
|libssh-1|Fix format truncation in ssh_path_expand_escape()|未测试|未测试|
### libtiff

|缺陷|描述|检出|修复|
|---|---|---|---|
|libtiff-1|CVE-2016-5321 Avoid access outside of stack allocated array|未测试|未测试|
|libtiff-2|Fix failure to update libtiff version in AC_INIT.|未测试|未测试|
|libtiff-3|CVE-2016-3623 Validate values of -v and -h parameters to avoid potential divide by zero.|未测试|未测试|
|libtiff-4|Avoid integer division by zero in JPEGSetupEncode()|未测试|未测试|
|libtiff-5|CVE-2016-9273 Heap-buffer-overflow in cpStrips|未测试|未测试|
### libtiff_sanitizer

|缺陷|描述|检出|修复|
|---|---|---|---|
|libtiff_sanitizer-1|Fix 2 heap-based buffer overflows (in PSDataBW and PSDataColorConfig).|未测试|未测试|
|libtiff_sanitizer-2|Avoid potential heap-based overflow in t2p_readwrite_pdf_image_tile().|未测试|未测试|
|libtiff_sanitizer-3|Validate BitsPerSample in JPEGSetupEncode() to avoid undefined behaviour caused by invalid shift exponent.|未测试|未测试|
|libtiff_sanitizer-4|Divide-by-zero in OJPEGDecodeRaw (tif_ojpeg.c)|未测试|未测试|
### libucl

|缺陷|描述|检出|修复|
|---|---|---|---|
|libucl-1|Add notice for emitting multi-value keys to msgpack.|未测试|未测试|
|libucl-2|Fix parsing of macro arguments with quotes.|未测试|未测试|
|libucl-3|Fix parsing macroses after objects.|未测试|未测试|
|libucl-4|Fix parsing spaces at the beginning of document.|未测试|未测试|
|libucl-5|Fix parsing macroses after objects.|未测试|未测试|
|libucl-6|Fix parsing spaces at the beginning of document.|未测试|未测试|
### libxml2

|缺陷|描述|检出|修复|
|---|---|---|---|
|libxml2-1|CVE-2016-1838 Heap-based buffer overread in xmlParserPrintFileContextInternal|未测试|未测试|
|libxml2-2|CVE-2016-1839 Heap-based buffer overread in xmlDictAddString|未测试|未测试|
|libxml2-3|CVE-2016-4447 Improper Restriction of Operations within the Bounds of a Memory Buffer|未测试|未测试|
|libxml2-4|CVE-2016-9318 Improper Restriction of XML External Entity Reference|未测试|未测试|
|libxml2-5|CVE-2017-16931 Improper Restriction of Operations within the Bounds of a Memory Buffer|未测试|未测试|
|libxml2-6|CVE-2017-16932 Loop with Unreachable Exit Condition ('Infinite Loop')|未测试|未测试|
|libxml2-7|CVE-2016-1762 Improper Restriction of Operations within the Bounds of a Memory Buffer|未测试|未测试|
### md4c

|缺陷|描述|检出|修复|
|---|---|---|---|
|md4c-1|CVE-2018-12102 NULL Pointer Dereference|已确认|已修复（测试通过）|
|md4c-2|CVE-2018-11546 Out-of-bounds Read|已确认|已修复（测试通过）|
|md4c-3|CVE-2018-11536 Out-of-bounds Write|不适用（基线无效）|无法判定（基线无效）|
|md4c-4|Fix the loop end condition (md_link_label_cmp)|已确认|已修复（测试通过）|
|md4c-5|Skip [...] used as a reference link/image label (md_resolve_links)|未确认|已修复（测试通过）|
|md4c-6|Fix off by 1 error (md_process_verbatim_block_contents)|未测试|未测试|
|md4c-7|Detect correctly opener chain when resolving the range (md_analyze_emph)|未测试|未测试|
|md4c-8|Ordered list mark requires at least one digit (md_is_container_mark)|未测试|未测试|
|md4c-9|Blockquote with blank line can interrupt a paragraph (md_analyze_line)|未测试|未测试|
|md4c-10|Reset ctx->current_block properly when undoing complete block from ctx->block_bytesp[]|未测试|未测试|
### ndpi

|缺陷|描述|检出|修复|
|---|---|---|---|
|ndpi-1|CVE-2020-15474 Out-of-bounds Write|未测试|未测试|
|ndpi-2|avoid producing alerts for known protocol on unknown port when using TLS|未测试|未测试|
|ndpi-3|RSH vs Syslog may still happen for midstream traffic|未测试|未测试|
|ndpi-4|Improved Xiaomi HTTP detection.|未测试|未测试|
### openssl

|缺陷|描述|检出|修复|
|---|---|---|---|
|openssl-1|Fix PEM certificate loading that sometimes fails|未测试|未测试|
|openssl-2|Avoid using rounding errors in range check|未测试|未测试|
|openssl-3|Multiple fixes for getting pub key from legacy DH PKEY|未测试|未测试|
|openssl-4|Procduce correct sign for result of BN_mod()|未测试|未测试|
|openssl-5|Check_sig_alg_match()|未测试|未测试|
|openssl-6|Fix DH/DHX named groups to not overwrite the private key length.|未测试|未测试|
|openssl-7|Allow small RSA exponents in the default provider|未测试|未测试|
|openssl-8|Fix CTRL API for the digest size.|未测试|未测试|
|openssl-9|Fix DSA/DH so that legacy keys can still be generated by the default provider|未测试|未测试|
|openssl-10|Fix DSA EVP_PKEY_param_check() when defaults are used for param generation.|未测试|未测试|
|openssl-11|Restore rejection of expired trusted (root) certificate|未测试|未测试|
|openssl-12|Instantiate the DRBGs upon first use.|未测试|未测试|
|openssl-13|Add RSA SHA512 truncated digest support|未测试|未测试|
|openssl-14|Add a NULL check to EVP_PKEY_assign|未测试|未测试|
|openssl-15|Fix a regression in find_issuer()|未测试|未测试|
|openssl-16|Fix NULL access in ssl_build_cert_chain() when ctx is NULL.|未测试|未测试|
|openssl-17|Clear flags better when clearing errors.|未测试|未测试|
|openssl-18|Enhanced integer parsing in OSSL_PARAM_allocate_from_text|未测试|未测试|
|openssl-19|Fix coverity issue: CID 1466485|未测试|未测试|
|openssl-20|Duplicate the pctx to allow multiple calls|未测试|未测试|
|openssl-21|Fix double free in EVP_PKEY_CTX_dup()|未测试|未测试|
|openssl-22|Fix the check for suitable groups and TLSv1.3|未测试|未测试|
|openssl-23|Fix change in behaviour of EVP_PKEY_CTRL_RSA_KEYGEN_BITS|未测试|未测试|
|openssl-24|Fix i2d_PKCS8PrivateKey_nid_bio() regression.|未测试|未测试|
|openssl-25|Fix PKCS12_create() so that a fetch error is not added to the error stack.|未测试|未测试|
|openssl-26|Inherit hostflags verify params even without hosts|未测试|未测试|
|openssl-27|Fix state name abbreviation|未测试|未测试|
|openssl-28|Fix copying of libctx and propq using new ASN1_OP_DUP_POST cb operation|未测试|未测试|
### proj

|缺陷|描述|检出|修复|
|---|---|---|---|
|proj-1|Avoid division by zero when \|lat_0\|=90|未测试|未测试|
|proj-2|Avoid division by zero|未测试|未测试|
|proj-3|Avoid invalid integer shift|未测试|未测试|
|proj-4|Fix identification of GeodeticCRS expressed by PROJ string for EPSG authority|未测试|未测试|
|proj-5|Fix when there are only operations without area of use|未测试|未测试|
|proj-6|Fix wrong identification of some ESRI WKT linked to units|未测试|未测试|
|proj-7|Fix for GDAL test failure|未测试|未测试|
|proj-8|Validate \|lat_1\| and \|lat_2\| <= 90|未测试|未测试|
|proj-9|Avoid division by zero|未测试|未测试|
|proj-10|Azimuthal Equidistant spherical not as accurate as ellipsoidal|未测试|未测试|
|proj-11|Avoid division by zero|未测试|未测试|
|proj-12|Avoid division by zero|未测试|未测试|
|proj-13|Detect invalid semi-major axis value|未测试|未测试|
|proj-14|Fix to be able to identify EPSG:2154|未测试|未测试|
|proj-15|Accept leading white space|未测试|未测试|
|proj-16|Avoid division by zero|未测试|未测试|
|proj-17|Validate lat_1 and lat_2 to avoid divison by zero|未测试|未测试|
|proj-18|Avoid division by zero|未测试|未测试|
|proj-19|Properly set coordinate time to HUGE_VAL when no value is passed to the function|未测试|未测试|
|proj-20|Fix wrong byte-swapping for NTv2 grids|未测试|未测试|
|proj-21|Error out if \|lat_0\|>90|未测试|未测试|
|proj-22|Avoid division by zero|未测试|未测试|
|proj-23|Fix access violation in proj_context_get_database_metadata |未测试|未测试|
|proj-24|Avoid floating point division by zero.|未测试|未测试|
|proj-25|Fix SourceTargetCRSExtentUse::NONE mode|未测试|未测试|
|proj-26|Fix export of transformation to PROJ string in a particular situation|未测试|未测试|
|proj-27|Make sure that importing a Projected 3D CRS from WKT|未测试|未测试|
|proj-28|Polar stereographic at pole: make it return (0,0)|未测试|未测试|
### wget2

|缺陷|描述|检出|修复|
|---|---|---|---|
|wget2-1|Remove n_recurse_iris.|未测试|未测试|
|wget2-2|Tune clash checks|未测试|未测试|
|wget2-3|New file added|未测试|未测试|
### wireshark

|缺陷|描述|检出|修复|
|---|---|---|---|
|wireshark-1|Copy->Value - don't zero pad hex values|未测试|未测试|
|wireshark-2|Fix crash on TvbRange:__tostring for a zero-length TVB|未测试|未测试|
|wireshark-3|Fix display of Fragment Offset field|未测试|未测试|
|wireshark-4|Fix decryption of MFP enabled connections|未测试|未测试|
|wireshark-5|Fix ek output with -j option|未测试|未测试|
|wireshark-6|Handle unpadded data|未测试|未测试|
### xbps

|缺陷|描述|检出|修复|
|---|---|---|---|
|xbps-1|Fix leaving behind obsolete directories|未测试|未测试|
|xbps-2|Fix a double free with invalid repodata.|未测试|未测试|
|xbps-3|Fix regression in revdeps check|未测试|未测试|
|xbps-4|Fix for #234|未测试|未测试|
|xbps-5|Fix provides/replaces|未测试|未测试|
### yaml_cpp

|缺陷|描述|检出|修复|
|---|---|---|---|
|yaml_cpp-1|CVE_2018_20573 Improper Restriction of Operations within the Bounds of a Memory Buffer|已确认|已修复（测试通过）|
|yaml_cpp-2|Generate right long keys|已确认|已修复（测试通过）|
|yaml_cpp-3|Tag_null|已确认|已修复（测试通过）|
|yaml_cpp-4|Add the support to parsing a null value as std::string.|已确认|已修复（测试通过）|
|yaml_cpp-5|Handle a key with length over 1024 as a long key.|已确认|已修复（测试通过）|
|yaml_cpp-6|Properly allow a trailing tab character on a block scalar|未测试|未测试|
|yaml_cpp-7|Handle the empty content of flow sep/map correctly during emitting.|未测试|未测试|
|yaml_cpp-8|Prevent trailing spaces when emitting literal strings.|未测试|未测试|
|yaml_cpp-9|Fix single cr not recognized.|未测试|未测试|
|yaml_cpp-10|Fix reading empty token stack with a node with properties but no scalar.|未测试|未测试|
### yara

|缺陷|描述|检出|修复|
|---|---|---|---|
|yara-1|Defining variables with the same name as private rules leads to undesired behaviour|未测试|未测试|
|yara-2|Whitespace bug in combination with 'wide' & 'nocase' keyword|未测试|未测试|
|yara-3|Hex pattern issue|未测试|未测试|
|yara-4|Bug in regexp character classes when used with nocase modifier.|未测试|未测试|
|yara-5|Assertion failed with invalid syntax|未测试|未测试|
### zsh

|缺陷|描述|检出|修复|
|---|---|---|---|
|zsh-1|Fix leaving behind obsolete directories|未测试|未测试|
|zsh-2|Fix segfault by 'bindkey -d' with reordered keymapnamtab|未测试|未测试|
|zsh-3|Fix "[ ! -o ]".|未测试|未测试|
|zsh-4|Fix coredump in ${name:offset:length} with ill-formatted length|未测试|未测试|
|zsh-5|Fix quotiing of zstyle -L for zstyle -e|未测试|未测试|
