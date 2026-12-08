"""原始业务需求的快照、证据定位和最终问题关联契约。"""
import copy
import unittest

from app.reports.summary_report import build_summary, original_requirements_markdown
from app.reports.workflow_report import AgentReport, apply_report, validate_requirements
from tests.test_tasks import assessment


class RequirementTests(unittest.TestCase):
    # 输入初始状态和当前状态；输出含真实位置证据的需求报告。
    def value(self, initial='missing', current='missing'):
        value = assessment()
        evidence = [{'file': 'main.cc', 'line': 1, 'explanation': '取消处理'}]
        value['requirement_checks'] = [{'requirement_id': 'R1', 'quote': '支持取消',
            'expected_behavior': '支持取消', 'status': current, 'explanation': '当前判断',
            'baseline_status': initial, 'baseline_explanation': '原始判断',
            'baseline_evidence': evidence if initial == 'implemented' else [],
            'evidence': evidence if current == 'implemented' else []}]
        return AgentReport.model_validate(value)

    # 输入原始需求；输出最小任务状态，检测指令刻意与业务需求不同。
    def report(self):
        return {'requirement_provided': True, 'original_requirements': '支持取消',
                'environment': {'status': 'ready'}, 'tests': {'status': 'passed'}}

    def test_initial_snapshot_is_immutable(self):
        report = self.report()
        value = self.value()
        validate_requirements(value, report, {'main.cc': b'before'})
        saved = copy.deepcopy(report['original_requirement_checks'])
        value.requirement_checks[0].baseline_status = 'implemented'
        value.requirement_checks[0].baseline_evidence = self.value('implemented').requirement_checks[0].baseline_evidence
        with self.assertRaisesRegex(ValueError, '不得删除需求'):
            validate_requirements(value, report, {'main.cc': b'before'})
        self.assertEqual(saved, report['original_requirement_checks'])

    def test_implemented_requires_real_baseline_location(self):
        value = self.value('implemented', 'implemented')
        value.requirement_checks[0].baseline_evidence[0].line = 20
        with self.assertRaisesRegex(ValueError, 'baseline'):
            validate_requirements(value, self.report(), {'main.cc': b'before'})

    def test_candidate_evidence_cannot_reference_missing_file(self):
        with self.assertRaisesRegex(ValueError, '当前源码'):
            validate_requirements(self.value(current='implemented'), self.report(), {'main.cc': b'before'}, {})

    def test_execution_instructions_are_not_business_requirements(self):
        value = self.value()
        value.requirement_checks[0].quote = '单线程构建'
        with self.assertRaisesRegex(ValueError, '原始需求原文'):
            validate_requirements(value, self.report(), {'main.cc': b'before'})

    def test_absent_requirement_skips_checks(self):
        value = self.value()
        validate_requirements(value, {'requirement_provided': False}, {})
        self.assertEqual(value.requirement_checks, [])

    def test_missing_requirement_is_issue_without_invented_location(self):
        report, value = self.report(), self.value()
        validate_requirements(value, report, {'main.cc': b'before'})
        apply_report(report, value)
        issue = build_summary(report)['issues'][-1]
        self.assertFalse(issue['fixed'])
        self.assertIsNone(issue['file'])
        self.assertIsNone(issue['line'])
        self.assertIn('未实现', original_requirements_markdown(report))

    def test_already_implemented_requirement_is_not_new_issue(self):
        report, value = self.report(), self.value('implemented', 'implemented')
        validate_requirements(value, report, {'main.cc': b'before'})
        apply_report(report, value)
        self.assertEqual(len(build_summary(report)['issues']), 1)
        self.assertIn('main.cc:1', original_requirements_markdown(report))


    def test_api_keeps_input_meanings_separate(self):
        from app.main import TaskRequest
        request = TaskRequest(directory='demo', requirement='单线程构建', original_requirements='  支持取消  ')
        self.assertEqual(request.requirement, '单线程构建')
        self.assertEqual(request.original_requirements, '支持取消')
        self.assertEqual(TaskRequest(directory='demo', original_requirements=None).original_requirements, '')

    def test_missing_implemented_evidence_is_rejected(self):
        value = self.value(current='implemented')
        value.requirement_checks[0].evidence = []
        with self.assertRaisesRegex(ValueError, '当前已完成需求必须'):
            validate_requirements(value, self.report(), {'main.cc': b'before'})
