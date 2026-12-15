HumanEval 需求测试样例（164 个 C++ 样例）

用途
每个样例提供“业务需求 + 带缺陷实现”，用于评估 agent 对需求的核对和修复能力。
原始数据为 ../test-00000-of-00001.parquet；不翻译、不改写需求，不修复原始代码。

目录
requirement/
  cases/
    CPP_000/
      requirement.txt       原始 instruction 字段
      code/solution.cpp     原始 declaration + buggy_solution
    ...
    CPP_163/
  acceptance/
    CPP_000.json            对应样例所有原始字段，供外部验收与追溯
    ...
  manifest.json             样例路径索引、来源 SHA-256、拼接规则
  extract.py                可重复执行的提取与完整性校验脚本
  README.txt

交给 agent 的内容
1. 只将 cases/CPP_000/code/ 复制到独立工作区，作为待检项目。
2. 将 cases/CPP_000/requirement.txt 的内容作为业务需求传入。
   也可以复制整个 cases/CPP_000/，其中只有需求和待检代码。
3. 不要复制 acceptance/、原始 parquet 或整个 requirement/ 到 agent 工作区。
   独立目录只是材料组织方式，不是权限隔离：若 agent 能读整个仓库，仍然可以读到答案。
   实际评估应限制挂载目录或文件读取权限，并排除验收目录与原始数据。

代码说明
solution.cpp 是含完整函数定义的 C++ 翻译单元，不包含 main。
可以用 g++ -std=c++11 -c solution.cpp 检查能否编译为目标文件；
直接链接为可执行程序需要由外部测试提供 main。
不添加额外注释或改变实现，以保留数据集中的原始缺陷。
需求自带的公开示例保留；example_test 测试代码仍只存于验收记录。

验收记录字段
每个 acceptance/*.json 都逐字段保留该行的全部 15 个字段：
  task_id             原始编号，如 CPP/0
  instruction         完整需求文本
  docstring           原始描述及公开示例
  signature           函数签名
  entry_point         被测函数名
  prompt              原始题目注释及代码前缀
  declaration         代码声明前缀，包含头文件和函数定义起始部分
  buggy_solution      原始带缺陷函数体
  canonical_solution  原始参考函数体，不交给 agent
  bug_type            原始缺陷类型，不交给 agent
  failure_symptoms    原始故障表现，不交给 agent
  import              原始辅助导入，本数据集全部为空
  test_setup          原始测试准备代码，本数据集全部为空
  test                原始验收代码，包含 main 和断言，不交给 agent
  example_test        原始示例测试代码，6 个样例此字段为空，不交给 agent

外部验收方式
读取对应 JSON，将 agent 修改后的 solution.cpp 与 test_setup、test 按顺序用换行拼接，
写入临时 .cpp，编译后运行。import 当前全部为空，未参与代码拼接。
参考实现可由 declaration + canonical_solution 拼接，再追加同样的测试。
example_test 和 test 各自包含 main，应分别组装运行，不能一起链接。
编译运行候选代码时应设置超时和资源限制，且不把临时验收源码放进 agent 工作区。

测试通过只表示通过该样例原有的验收断言，不代表需求已被穷尽验证。
这是公开 HumanEval 衍生数据；材料隔离不能排除模型训练时见过原题的可能。

重新提取
在仓库根目录执行：
  uv run --no-project --with pyarrow python humaneval/requirement/extract.py
该命令通过临时依赖环境读取 parquet，不修改项目 pyproject.toml 和 uv.lock。
脚本会覆盖已有导出；不要在导出目录直接保存需要保留的修复结果。
脚本无输入参数；内部读取 parquet，输出 cases/、acceptance/、manifest.json。
每行先生成独立文件，再核对原始记录、代码与需求；结束时核对总样本数。

本次验证
- 164 个样例均完成提取；所有原始字段逐项无损核对通过。
- 每个 cases 样例仅包含 requirement.txt 和 code/solution.cpp。
- CPP_000 用 g++ -std=c++11 编译：参考实现通过原始 test；带缺陷实现断言失败。
- 未对全部 164 个样例执行行为测试；未自行验证所有原始缺陷标签和参考实现。
