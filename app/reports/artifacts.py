"""任务产物布局与导航；新任务分类保存，旧任务只读兼容。"""

import re
from pathlib import Path

GROUPS = {
    'results': ('summary.json', 'summary.md', 'report.json', 'report.md', 'changes.diff'),
    'requirements': ('original-requirements.md', 'requirement-checks.json'),
    'workspace': ('request.json', 'baseline', 'candidate', 'delivery-files.json'),
    'execution': ('tool-calls.json', 'events.jsonl', 'raw-opencode.jsonl'),
}


# 输入任务根目录和内部产物名；输出分类路径，拒绝未知名称及任意路径。
def artifact_path(folder: Path, name: str) -> Path:
    for group, names in GROUPS.items():
        if name in names:
            return folder / group / name
    if re.fullmatch(r'agent-turn-[1-9][0-9]*\.json', name):
        return folder / 'execution' / name
    raise ValueError('未知任务产物：' + name)


# 输入任务根目录和已允许的产物名；优先新布局，缺失时读取旧布局，不移动历史文件。
def existing_artifact(folder: Path, name: str) -> Path:
    current = artifact_path(folder, name)
    return current if current.is_file() else folder / name


# 输入新任务根目录；建立分类目录并写入导航，不生成任何验收结论。
def initialize_artifacts(folder: Path):
    for group in GROUPS:
        (folder / group).mkdir(parents=True, exist_ok=True)
    (folder / 'README.md').write_text('''# 任务产物导航

优先阅读 [结果摘要](results/summary.md)；任务结束后可查看 [完整报告](results/report.json) 和 [代码补丁](results/changes.diff)。文件按执行进度生成，失败或跳过的步骤可能没有对应产物。

| 目录 | 内容 | 来源 |
| --- | --- | --- |
| results/ | 摘要、完整报告、补丁 | 后端整理；工程结论来自 Agent，补丁由源码差异计算 |
| requirements/ | 修改前需求检查、当前逐项结果 | Agent 评估，后端校验引用和证据位置并保存；无原始需求时跳过评估 |
| workspace/ | 请求参数、原始源码、候选源码、交付清单 | 用户输入与后端快照；候选包含 Agent 修改 |
| execution/ | Agent 各轮输出、工具记录、任务事件、原始事件 | 后端记录的执行过程，用于排错和核查 |

## 如何理解结论

- Agent 评估：缺陷、需求完成情况、修复状态、测试结果解释及覆盖限制。
- 后端记录或计算：任务状态、耗时、文件收集及交付结果、源码快照和差异。
- 工具执行证据：实际调用和输出；执行记录不等于需求已充分验证。
- summary 中 fixed=true 和 validation.tests=passed 来自 Agent 评估，不代表后端独立验收。
- report.json 的 agent_report 保存 Agent 报告，其余字段包含后端生命周期信息及报告派生内容。

现有下载 URL 保持不变；这些目录是磁盘存储布局，不是新增的公开下载接口。
''')
