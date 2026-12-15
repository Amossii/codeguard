"""从已有检测和验证记录生成问题清单，不携带命令日志或模型原文。"""

import html
import re


# 输入自主会话报告；输出 Agent 的问题状态，候选未复检时已修复项显示待验证。
def build_summary(report):
    labels = {'fixed': ('已修复', True), 'unresolved': ('未修复', False), 'unverified': ('待验证', None)}
    issues = []
    for item in report.get('agent_report', {}).get('issues', []):
        status, fixed = labels[item['status']]
        if not report.get('detection_current') and fixed:
            status, fixed = '待验证', None
        issues.append({key: item[key] for key in ('file', 'line', 'title')} | {'status': status, 'fixed': fixed}
                      | ({'requirement_id': item['requirement_id']} if item.get('requirement_id') else {}))
    return {'task_id': report.get('task_id'), 'assessment_source': 'opencode',
            'state': report.get('state'), 'stop_reason': report.get('stop_reason'),
            'collection_error': report.get('collection_error'), 'delivery': report.get('git'),
            'detection_current': report.get('detection_current', False), 'issues': issues,
            'validation': {'environment': report['environment']['status'],
                           'static': report.get('static_checks', {}).get('status', 'not_run'),
                           'tests': report['tests']['status']}, 'coverage_gaps': report.get('coverage_gaps', []),
            'required_checks': report.get('agent_report', {}).get('required_checks', []),
            'requirement_provided': report.get('requirement_provided', False),
            'requirements_current': report.get('requirements_current', False),
            'requirement_checks': report.get('requirement_checks', [])}


# 输入简洁 JSON；输出可直接阅读的 Markdown，仅含问题表，转义不可信文件名/标题避免破坏表格。
def summary_markdown(summary):
    # 输入单元格内容；输出单行纯文本，屏蔽表格分隔符、HTML 和 Markdown 链接/强调语法。
    def cell(value):
        value = html.escape(' '.join(str(value).split()), quote=False)
        return re.sub(r'([\\`*_\[\]|])', r'\\\1', value)

    lines = ['# 问题与修复结果', '', '任务：' + cell(summary.get('task_id') or ''), '']
    lines.extend(['工程结论（需求、修复状态和测试结果解释）由 OpenCode 评估；后端记录任务状态、收集源码并生成报告，不代表独立验收。', ''])
    if summary.get('collection_error'):
        lines.extend(['候选导出失败，尚无完整可交付候选：' + cell(summary['collection_error']), ''])
    elif summary.get('stop_reason') == 'delivery_failed':
        lines.extend(['Git 交付失败：' + cell((summary.get('delivery') or {}).get('error', '请查看任务报告')), ''])
    validation = summary.get('validation')
    if validation:
        lines.extend(['环境：' + cell(validation['environment']) + '；静态检查：' + cell(validation['static'])
                      + '；测试：' + cell(validation['tests']), ''])
        if validation['environment'] != 'ready' or validation['tests'] != 'passed':
            lines.extend(['验证不完整：源码审查结果不代表测试通过。', ''])
    if summary.get('required_checks'):
        lines.extend(['必需检查：', '', '| 检查 | 状态 | 依据 |', '| --- | --- | --- |'])
        for check in summary['required_checks']:
            lines.append('| ' + ' | '.join(cell(check[key]) for key in ('name', 'status', 'reason')) + ' |')
        lines.append('')
    for gap in summary.get('coverage_gaps', []):
        lines.extend(['覆盖限制：' + cell(gap.get('tool', '')) + ' — ' + cell(gap.get('reason', '')), ''])
    if not summary['issues']:
        lines.append('暂无问题记录。' if summary['detection_current'] else '检测未完成，暂无问题记录。')
    else:
        lines.extend(['| 文件 | 行号 | 问题 | 修复状态 |', '| --- | --- | --- | --- |'])
        for issue in summary['issues']:
            lines.append('| ' + ' | '.join(cell(issue[key]) if issue.get(key) is not None else '—'
                                           for key in ('file', 'line', 'title', 'status')) + ' |')
    requirements = requirements_markdown(summary)
    if requirements:
        lines.extend(['', requirements])
    return '\n'.join(lines) + '\n'


STATUS_LABELS = {'implemented': '已实现', 'partial': '部分实现', 'missing': '未实现',
                 'incorrect': '实现不符', 'needs_clarification': '待澄清', 'insufficient_evidence': '证据不足'}


# 输入完整报告；输出可嵌入简洁或完整 Markdown 的需求表，标记陈旧结果并转义不可信文本。
def requirements_markdown(report):
    import html
    import re

    # 输入任意单元格；输出不含换行、HTML 或 Markdown 控制字符的文字。
    def cell(value):
        return re.sub(r'([\\`*_\[\]|])', r'\\\1', html.escape(' '.join(str(value).split()), quote=False))

    if not report.get('requirement_provided'):
        return ''
    rows = report.get('requirement_checks', [])
    lines = ['## 需求校核', '', '以下结论由 OpenCode 评估。', '']
    if not report.get('requirements_current'):
        lines.extend(['当前候选尚未完成有效校核，以下已有结论仅对应上次审查版本。', ''])
    if not rows:
        lines.append('尚未获得有效需求清单。')
    else:
        lines.extend(['| ID | 需求原文 / 预期 | 结果 | 依据 |', '| --- | --- | --- | --- |'])
        for row in rows:
            basis = row['explanation']
            for evidence in row.get('evidence', []):
                basis += f"；{evidence['file']}:{evidence['line']} — {evidence['explanation']}"
            lines.append('| ' + ' | '.join(cell(value) for value in (
                row['requirement_id'], row['quote'] + ' / ' + row['expected_behavior'], STATUS_LABELS[row['status']], basis)) + ' |')
    return '\n'.join(lines)


# 输入冻结的原始评估；输出唯一新增需求文档，不混入修复后结果或检测指令。
def original_requirements_markdown(report):
    initial = dict(report, requirement_checks=report['original_requirement_checks'], requirements_current=True)
    text = requirements_markdown(initial).replace('## 需求校核', '# 原始需求检查结果', 1)
    return text + '\n\n以上状态针对修改前的 baseline；最终修复情况见 ../results/summary.json / ../results/summary.md 的 issues。\n'
