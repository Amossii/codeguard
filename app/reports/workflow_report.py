"""统一 Agent 的报告协议；只校验结构，不裁决代码与测试的工程结论。"""
from pathlib import PurePosixPath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class CheckResult(BaseModel):
    model_config = ConfigDict(extra='forbid')
    status: Literal['passed', 'failed', 'not_run']
    reason: str
    commands: list[str]


class Issue(BaseModel):
    model_config = ConfigDict(extra='forbid')
    file: str
    line: int = Field(ge=1)
    title: str
    type: str
    status: Literal['fixed', 'unresolved', 'unverified']
    explanation: str


class CodeEvidence(BaseModel):
    """输入仓库相对路径、行号和说明；用于定位需求实现证据。"""

    model_config = ConfigDict(extra='forbid')
    file: str
    line: int = Field(ge=1)
    explanation: str


class RequirementAssessment(BaseModel):
    model_config = ConfigDict(extra='forbid')
    requirement_id: str
    quote: str
    expected_behavior: str
    status: Literal['implemented', 'partial', 'missing', 'incorrect', 'needs_clarification', 'insufficient_evidence']
    explanation: str
    baseline_status: Literal['implemented', 'partial', 'missing', 'incorrect', 'needs_clarification', 'insufficient_evidence'] | None = None
    baseline_explanation: str = ''
    baseline_evidence: list[CodeEvidence] = Field(default_factory=list)
    evidence: list[CodeEvidence] = Field(default_factory=list)


# 输入 Agent 报告、任务及原始快照；校验需求记录结构和位置，冻结首次原始评估，不裁决语义。
def validate_requirements(value, report, baseline, candidate=None):
    if not report['requirement_provided']:
        value.requirement_checks = []
        return
    rows = value.requirement_checks
    if not rows or len({row.requirement_id for row in rows}) != len(rows):
        raise ValueError('原始需求必须有非空且 ID 唯一的逐项检查清单')
    initial = []
    for row in rows:
        if not row.requirement_id.strip() or not row.quote.strip() or row.quote not in report['original_requirements']:
            raise ValueError('需求 ID 不得为空，quote 必须引用原始需求原文，不得引用检测指令')
        if row.baseline_status is None or not row.baseline_explanation.strip():
            raise ValueError('必须记录修改前 baseline_status 和 baseline_explanation')
        if row.baseline_status == 'implemented' and not row.baseline_evidence:
            raise ValueError('原始已完成需求必须提供文件和行号证据')
        if row.status == 'implemented' and not row.evidence:
            raise ValueError('当前已完成需求必须提供文件和行号证据')
        for evidence in row.baseline_evidence:
            name = PurePosixPath(evidence.file)
            content = baseline.get(evidence.file)
            if name.is_absolute() or '..' in name.parts or content is None or evidence.line > len(content.splitlines()):
                raise ValueError('原始需求证据必须指向 baseline 中存在的文件和行号')
        for evidence in row.evidence:
            name = PurePosixPath(evidence.file)
            if name.is_absolute() or '..' in name.parts:
                raise ValueError('候选需求证据必须使用仓库相对路径')
            if candidate is not None:
                content = candidate.get(evidence.file)
                if content is None or evidence.line > len(content.splitlines()):
                    raise ValueError('候选需求证据必须指向当前源码中存在的文件和行号')
        initial.append({'requirement_id': row.requirement_id, 'quote': row.quote,
                        'expected_behavior': row.expected_behavior, 'status': row.baseline_status,
                        'explanation': row.baseline_explanation,
                        'evidence': [item.model_dump() for item in row.baseline_evidence]})
    previous = report.get('original_requirement_checks')
    if previous is not None and {r['requirement_id']: r for r in initial} != {r['requirement_id']: r for r in previous}:
        raise ValueError('不得删除需求或改写已保存的原始需求检查；只能更新修复后状态和证据')
    report['original_requirement_checks'] = previous if previous is not None else initial


class RequiredCheck(BaseModel):
    """Agent 根据本次需求和修复范围声明的必需检查，后端只读取其结果。"""

    model_config = ConfigDict(extra='forbid')
    name: str = Field(min_length=1)
    status: Literal['passed', 'failed', 'not_run']
    reason: str = Field(min_length=1)


class AgentReport(BaseModel):
    model_config = ConfigDict(extra='forbid')
    status: Literal['completed', 'partial', 'blocked']
    reason: str
    needs_external_input: bool
    detection_current: bool
    environment_status: Literal['ready', 'failed', 'not_run']
    static_checks: CheckResult
    tests: CheckResult
    issues: list[Issue]
    required_checks: list[RequiredCheck]
    coverage_gaps: list[str]
    changes: str
    requirement_checks: list[RequirementAssessment] = Field(default_factory=list)


# 输入合法报告；输出是否有 Agent 声明的未解决项，不对代码和覆盖范围重新判断。
def unresolved(value):
    return (value.needs_external_input or not value.detection_current or value.status != 'completed'
            or any(item.status != 'fixed' for item in value.issues)
            or any(item.status != 'passed' for item in value.required_checks)
            or any(item.status != 'implemented' for item in value.requirement_checks))


# 输入 Agent 报告及任务记录；更新任务展示字段，工程判断来源始终标明为 OpenCode。
def apply_report(report, value):
    report['agent_report'] = value.model_dump()
    report['assessment_source'] = 'opencode'
    report['detection_current'] = value.detection_current
    report['environment'] = {'status': value.environment_status, 'reason': value.reason}
    report['static_checks'] = value.static_checks.model_dump()
    report['tests'] = value.tests.model_dump()
    report['coverage_gaps'] = [{'tool': 'opencode', 'reason': gap} for gap in value.coverage_gaps]
    report['requirement_checks'] = [item.model_dump() for item in value.requirement_checks]
    report['requirements_current'] = value.detection_current and report['requirement_provided']
    merge_requirement_issues(report)


# 输入已更新任务报告；将原始需求缺口并入同一问题列表，状态随候选检查更新。
def merge_requirement_issues(report):
    value = report['agent_report']
    for row in report['requirement_checks']:
        if row.get('baseline_status') == 'implemented':
            continue
        location = (row.get('evidence') or row.get('baseline_evidence') or [{}])[0]
        value['issues'].append({'file': location.get('file'), 'line': location.get('line'),
            'title': f"需求 {row['requirement_id']}：{row['expected_behavior']}",
            'type': 'requirement', 'requirement_id': row['requirement_id'],
            'status': 'fixed' if row['status'] == 'implemented' else 'unverified'
                      if row['status'] == 'insufficient_evidence' else 'unresolved',
            'explanation': row['explanation']})
