"""自主 Agent 报告展示：保留判断来源、失效提示与 Markdown 转义。"""
import unittest

from app.reports.summary_report import build_summary, summary_markdown


class SummaryReportTests(unittest.TestCase):
    # 模型报告完成但候选无法导出时，阅读摘要也必须能看到交付失败。
    def test_collection_failure_is_visible(self):
        report = self.report()
        report.update(state='failed', stop_reason='collection_failed', collection_error='too large')
        self.assertIn('候选导出失败', summary_markdown(build_summary(report)))

    # 输入 Agent 问题状态和候选时效；输出新报告结构，不构造旧编排证据。
    def report(self, current=True):
        return {'task_id': 'task', 'detection_current': current, 'environment': {'status': 'ready'},
                'tests': {'status': 'passed'}, 'static_checks': {'status': 'passed'},
                'agent_report': {'issues': [{'file': 'main.cc', 'line': index, 'title': status, 'status': status}
                                          for index, status in enumerate(('fixed', 'unresolved', 'unverified'), 1)]}}

    def test_agent_statuses_are_displayed_without_backend_verdict(self):
        report = self.report()
        report['tests']['status'] = 'failed'
        summary = build_summary(report)
        self.assertEqual([item['fixed'] for item in summary['issues']], [True, False, None])
        self.assertEqual(summary['assessment_source'], 'opencode')
        self.assertIn('工程结论由 OpenCode', summary_markdown(summary))

    def test_stale_candidate_is_not_shown_as_fixed(self):
        summary = build_summary(self.report(current=False))
        self.assertIsNone(summary['issues'][0]['fixed'])
        self.assertFalse(summary['detection_current'])

    def test_incomplete_report_keeps_coverage_gaps(self):
        report = self.report()
        report['tests']['status'] = 'not_run'
        report['coverage_gaps'] = [{'tool': 'opencode', 'reason': 'missing compiler'}]
        text = summary_markdown(build_summary(report))
        self.assertIn('验证不完整', text)
        self.assertIn('missing compiler', text)

    def test_markdown_escapes_cells_and_displays_requirements(self):
        report = self.report()
        report['agent_report']['issues'][0]['title'] = 'bug | <script>\n[link](url)'
        report.update(requirement_provided=True, requirements_current=True, requirement_checks=[{
            'requirement_id': 'R1', 'quote': 'add', 'expected_behavior': 'sum', 'status': 'implemented',
            'explanation': 'Agent explanation'}])
        text = summary_markdown(build_summary(report))
        self.assertNotIn('<script>', text)
        self.assertIn('bug \\| &lt;script&gt;', text)
        self.assertIn('Agent explanation', text)

    def test_empty_report_is_incomplete(self):
        report = self.report(current=False)
        report.pop('agent_report')
        self.assertIn('检测未完成', summary_markdown(build_summary(report)))
