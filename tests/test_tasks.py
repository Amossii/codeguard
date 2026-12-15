"""自主工作流契约：同会话续跑、报告纠正、取消及产物收集。"""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from app.state import StateStore
from app.workflow.tasks import TaskRunner
from app.workspace.source import SourceCollectionError


# 输入最终检查状态；输出符合统一协议的 Agent 报告。
def assessment(passed=True, external=False):
    return {'status': 'completed' if passed else 'blocked' if external else 'partial', 'reason': 'done' if passed else 'test failed',
            'needs_external_input': external, 'detection_current': True, 'environment_status': 'ready',
            'static_checks': {'status': 'not_run', 'reason': 'not needed', 'commands': []},
            'tests': {'status': 'passed' if passed else 'failed', 'reason': 'test', 'commands': ['test-runner']},
            'issues': [{'file': 'main.cc', 'line': 1, 'title': 'bug', 'type': 'logic',
                        'status': 'fixed' if passed else 'unresolved', 'explanation': 'agent assessment'}],
            'required_checks': [{'name': 'regression', 'status': 'passed' if passed else 'failed', 'reason': 'verify fix'}],
            'coverage_gaps': [], 'changes': 'fixed code', 'requirement_checks': [
                {'requirement_id': 'R1', 'quote': 'fix', 'expected_behavior': 'works',
                 'status': 'implemented', 'explanation': 'Agent reviewed'}]}


class WorkflowTests(unittest.IsolatedAsyncioTestCase):
    # 输入模拟报告序列；输出保存的最终报告及每次调用上下文，不调用真实模型。
    async def exercise(self, values, collect_failure=False, cleanup_failure=False, timeout=False, remote=False,
                       delivery_failure=False, original_requirements='', collection_policy_error=False):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'input'
            source.mkdir()
            (source / 'main.cc').write_text('before')
            store = StateStore(root / 'state')
            store.register('p', 'project')
            store.update('p', container_id='container')
            manager = AsyncMock()
            manager.store = store
            manager.connect.return_value = object()
            manager.prepare_code.return_value = ('/workspace/tasks/task', {'main.cc': b'before'})
            manager.collect.return_value = {'main.cc': b'after', 'new.cc': b'new source'}
            if collect_failure:
                manager.collect.side_effect = RuntimeError('collection unavailable')
            if collection_policy_error:
                manager.collect.side_effect = [SourceCollectionError('不接收链接目录：source'),
                                               {'main.cc': b'after', 'new.cc': b'new source'},
                                               {'main.cc': b'after', 'new.cc': b'new source'}]
            if cleanup_failure:
                manager.stop.side_effect = RuntimeError('stop unavailable')
            async def monitor(*args):
                await asyncio.Event().wait()
            manager.watch_disk.side_effect = monitor
            contexts = []
            async def agent(adapter, path, context, result):
                contexts.append(context)
                result['session_id'] = 'ses_shared'
                if timeout:
                    await asyncio.sleep(1)
                value = values[min(len(contexts) - 1, len(values) - 1)]
                result['final_text'] = value if isinstance(value, str) else json.dumps(value)
                if False:
                    yield ''
            git_info = {'workdir': str(source), 'status': 'prepared', 'branch': 'codeguard/task'}
            async def deliver(info, baseline, candidate, delivery):
                if delivery_failure:
                    raise RuntimeError('push rejected')
                info['status'] = 'pushed'
            workspace = SimpleNamespace(prepare=AsyncMock(return_value=git_info), deliver=AsyncMock(side_effect=deliver))
            runner = TaskRunner(manager)
            with patch('app.workflow.tasks.GitWorkspace', return_value=workspace), patch('app.workflow.tasks.ARTIFACTS', root / 'artifacts'), patch.object(TaskRunner, 'agent', agent):
                frames = [frame async for frame in runner.run('task', source, requirement='fix', original_requirements=original_requirements, project_id='p', timeout_seconds=0.02 if timeout else 10,
                                                                           repository_url='https://example.com/repo.git' if remote else None)]
            folder = root / 'artifacts/task'
            report = json.loads((folder / 'results/report.json').read_text())
            self.assertIn('task_completed', frames[-1])
            with store.connect() as db:
                self.assertEqual(db.execute('SELECT state FROM tasks WHERE task_id=?', ('task',)).fetchone()[0], report['state'])
            self.assertTrue((folder / 'results/summary.json').exists())
            self.assertEqual({p.name for p in folder.iterdir()},
                             {'README.md', 'results', 'requirements', 'workspace', 'execution'})
            self.assertIn('不代表后端独立验收', (folder / 'README.md').read_text())
            with store.connect() as db:
                self.assertEqual(db.execute('SELECT report FROM tasks WHERE task_id=?', ('task',)).fetchone()[0],
                                 str(folder / 'results/report.json'))
            self.assertTrue((folder / 'results/summary.md').exists())
            if report.get('agent_report'):
                self.assertIn('必需检查', (folder / 'results/summary.md').read_text())
            self.assertTrue((folder / 'results/report.md').exists())
            if original_requirements and report.get('original_requirement_checks'):
                original = (folder / 'requirements/original-requirements.md').read_text()
                self.assertIn('修改前', original)
                self.assertIn('未实现', original)
            elif not original_requirements:
                self.assertFalse((folder / 'requirements/original-requirements.md').exists())
            if not collect_failure:
                self.assertTrue((folder / 'workspace/candidate/new.cc').exists())
            return report, contexts

    async def test_unresolved_continues_same_session(self):
        report, contexts = await self.exercise([assessment(False), assessment()])
        self.assertEqual(report['state'], 'completed')
        self.assertIsNone(contexts[0]['session_id'])
        self.assertEqual(contexts[1]['session_id'], 'ses_shared')
        self.assertEqual(report['assessment_source'], 'opencode')
        self.assertFalse(contexts[0]['interactive'])

    # 链接拒收由原会话纠正，不能跟随链接或因可修正的交付问题直接丢弃修复。
    async def test_source_policy_error_returns_to_same_session(self):
        value = assessment()
        value['requirement_checks'] = [{'requirement_id': 'R1', 'quote': '支持取消',
            'expected_behavior': '支持取消', 'status': 'implemented', 'explanation': '已实现',
            'baseline_status': 'missing', 'baseline_explanation': '缺失', 'baseline_evidence': [],
            'evidence': [{'file': 'main.cc', 'line': 1, 'explanation': '已实现'}]}]
        report, contexts = await self.exercise([value], original_requirements='支持取消', collection_policy_error=True)
        self.assertEqual(report['state'], 'completed')
        self.assertEqual(len(contexts), 2)
        self.assertEqual(contexts[1]['session_id'], 'ses_shared')
        self.assertIn('交付文件检查失败', contexts[1]['feedback'])
        self.assertIn('source', contexts[1]['feedback'])

    async def test_optional_gaps_do_not_trigger_another_turn(self):
        value = assessment()
        value['coverage_gaps'] = ['ASan and fuzzing not run']
        report, contexts = await self.exercise([value])
        self.assertEqual(report['state'], 'completed')
        self.assertEqual(len(contexts), 1)
        self.assertEqual(report['agent_report']['coverage_gaps'], value['coverage_gaps'])

    async def test_required_failure_continues_even_if_overall_claims_completed(self):
        value = assessment()
        value['required_checks'][0]['status'] = 'failed'
        report, contexts = await self.exercise([value, assessment()])
        self.assertEqual(report['state'], 'completed')
        self.assertEqual(len(contexts), 2)
        self.assertEqual(contexts[1]['session_id'], 'ses_shared')

    async def test_static_only_scope_can_finish_with_test_limit(self):
        value = assessment()
        value['tests']['status'] = 'not_run'
        value['environment_status'] = 'failed'
        value['issues'] = []
        value['required_checks'] = [{'name': 'source review', 'status': 'passed', 'reason': 'static-only scope'}]
        value['coverage_gaps'] = ['dynamic environment unavailable']
        report, contexts = await self.exercise([value])
        self.assertEqual(report['state'], 'completed')
        self.assertEqual(len(contexts), 1)
        self.assertEqual(report['tests']['status'], 'not_run')

    async def test_invalid_report_corrected_in_same_session(self):
        report, contexts = await self.exercise(['invalid JSON', assessment()])
        self.assertEqual(report['state'], 'completed')
        self.assertEqual(contexts[1]['session_id'], 'ses_shared')
        self.assertIn('报告格式错误', contexts[1]['feedback'])

    async def test_remote_delivery_uses_agent_completion(self):
        report, _ = await self.exercise([assessment()], remote=True)
        self.assertTrue(report['published'])
        self.assertEqual(report['git']['status'], 'pushed')
        report, _ = await self.exercise([assessment(False, external=True)], remote=True)
        self.assertFalse(report['published'])
        self.assertEqual(report['git']['status'], 'skipped')

    async def test_external_blocker_does_not_loop(self):
        report, contexts = await self.exercise([assessment(False, external=True)])
        self.assertEqual(report['stop_reason'], 'external_input_required')
        self.assertEqual(len(contexts), 1)

    async def test_stagnation_is_bounded(self):
        report, contexts = await self.exercise([assessment(False)])
        self.assertEqual(report['stop_reason'], 'no_progress')
        self.assertEqual(len(contexts), 3)

    async def test_bad_format_is_bounded(self):
        report, contexts = await self.exercise(['{}'])
        self.assertEqual(report['stop_reason'], 'invalid_report')
        self.assertEqual(len(contexts), 3)

    async def test_timeout_saves_candidate(self):
        report, _ = await self.exercise([assessment()], timeout=True)
        self.assertEqual(report['stop_reason'], 'timeout')
        self.assertFalse(report['detection_current'])

    async def test_cleanup_failure_keeps_agent_report(self):
        report, _ = await self.exercise([assessment()], cleanup_failure=True)
        self.assertEqual(report['state'], 'completed')
        self.assertIn('cleanup_error', report)

    async def test_collection_failure_keeps_agent_report(self):
        report, _ = await self.exercise([assessment()], collect_failure=True)
        self.assertIn('collection_error', report)
        self.assertEqual(report['state'], 'failed')
        self.assertEqual(report['stop_reason'], 'collection_failed')
        self.assertEqual(report['agent_report']['tests']['status'], 'passed')

    # Git 交付失败必须进入失败终态，保留模型判断且不宣称已发布。
    async def test_delivery_failure_is_not_completed(self):
        report, _ = await self.exercise([assessment()], remote=True, delivery_failure=True)
        self.assertEqual(report['state'], 'failed')
        self.assertEqual(report['stop_reason'], 'delivery_failed')
        self.assertFalse(report['published'])
        self.assertEqual(report['git']['status'], 'failed')

    # 用户取消应传播取消信号，同时保存终态、候选和报告。
    async def test_cancelled_task_saves_terminal_report(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'source'
            source.mkdir()
            (source / 'a.py').write_text('pass')
            manager = AsyncMock()
            manager.store = StateStore(root / 'state')
            manager.store.register('p', 'project')
            manager.prepare_code.return_value = ('/workspace/tasks/task', {'a.py': b'pass'})
            manager.collect.return_value = {'a.py': b'pass'}
            entered = asyncio.Event()
            async def wait_forever(*args):
                await asyncio.Event().wait()
            manager.watch_disk.side_effect = wait_forever
            async def agent(adapter, path, context, result):
                result['session_id'] = 'ses_cancel'
                entered.set()
                await asyncio.Event().wait()
                if False:
                    yield ''
            runner = TaskRunner(manager)
            async def consume():
                async for _ in runner.run('task', source, project_id='p'):
                    pass
            with patch('app.workflow.tasks.ARTIFACTS', root / 'artifacts'), patch.object(TaskRunner, 'agent', agent):
                job = asyncio.create_task(consume())
                await asyncio.wait_for(entered.wait(), 3)
                job.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await job
            report = json.loads((root / 'artifacts/task/results/report.json').read_text())
            self.assertEqual(report['state'], 'cancelled')
            self.assertEqual(manager.store.progress('task')['status'], 'cancelled')
            self.assertTrue((root / 'artifacts/task/workspace/candidate/a.py').exists())


    # 同会话修复需求缺口；初始未完成证据冻结，最终状态统一进入问题摘要。
    async def test_original_requirement_repaired_in_existing_loop(self):
        first, final = assessment(False), assessment()
        row = {'requirement_id': 'R1', 'quote': '支持取消', 'expected_behavior': '支持取消',
               'status': 'missing', 'explanation': '尚无取消逻辑', 'baseline_status': 'missing',
               'baseline_explanation': '原始代码缺少取消逻辑', 'baseline_evidence': [], 'evidence': []}
        first['requirement_checks'] = [row]
        final['requirement_checks'] = [dict(row, status='implemented', explanation='实现并通过回归测试',
            evidence=[{'file': 'main.cc', 'line': 1, 'explanation': '取消处理'}])]
        report, contexts = await self.exercise([first, final], original_requirements='支持取消')
        self.assertEqual(report['state'], 'completed')
        self.assertEqual(len(contexts), 2)
        self.assertEqual(contexts[1]['original_requirement_checks'][0]['status'], 'missing')
        self.assertEqual(report['original_requirement_checks'][0]['status'], 'missing')
        from app.reports.summary_report import build_summary
        issue = next(item for item in build_summary(report)['issues'] if item.get('requirement_id') == 'R1')
        self.assertTrue(issue['fixed'])
        self.assertEqual(issue['file'], 'main.cc')

    # 报告漏掉原始需求时先纠正，重复漏报不能被当作完成。
    async def test_empty_original_requirement_checks_cannot_complete(self):
        value = assessment()
        value['requirement_checks'] = []
        report, contexts = await self.exercise([value], original_requirements='支持取消')
        self.assertEqual(report['stop_reason'], 'invalid_report')
        self.assertEqual(len(contexts), 3)
