"""托管自主 OpenCode 会话；后端管理生命周期、续跑和报告产物。"""

import asyncio
import json
from contextlib import aclosing, suppress
from pathlib import Path
from time import monotonic

import anyio

from app.agent.interactions import handle_question, question_properties
from app.agent.opencode import PROJECT_ROOT, structured_result
from app.reports.artifacts import artifact_path
from app.reports.summary_report import (
    build_summary,
    original_requirements_markdown,
    summary_markdown,
)
from app.reports.tool_log import collect_command
from app.reports.workflow_report import (
    AgentReport,
    apply_report,
    unresolved,
    validate_requirements,
)
from app.workflow.scheduling import TaskRegistry
from app.workflow.task_events import TaskProgress
from app.workspace.file_policy import delivery_files
from app.workspace.git_workspace import GitWorkspace
from app.workspace.patches import write_patch
from app.workspace.source import SourceCollectionError, hashes, snapshot, write_snapshot

ARTIFACTS = PROJECT_ROOT / 'artifacts'
DEFAULT_TIMEOUT_SECONDS = 7200
MAX_TIMEOUT_SECONDS = 86400


# 输入路径及数据；作用是保存报告和原始证据，不以模型文字替代实际执行结果。
def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')


class TaskRunner:
    # 输入沙箱管理器与并发上限；项目跨进程锁由 API 保持，登记表限制本进程任务容量。
    def __init__(self, manager, max_concurrent=None):
        self.manager = manager
        self.registry = TaskRegistry(max_concurrent)
        self.opencode = None
        self.shutting_down = False
        self.interactive = False

    # 输入项目标识路径；输出任务 ID，在 SSE 开始前完成准入。
    def reserve(self, path, kind='repair'):
        return self.registry.reserve(path, kind)

    # 输入任务 ID；作用是幂等释放容量。
    async def release(self, task_id):
        self.registry.release(task_id)

    # 输入上下文与目录；输出 OpenCode 帧，结果文本保存在传入的字典中。
    async def agent(self, path, context, result):
        texts, roles, part_types, part_messages = {}, {}, {}, {}
        final_message = None
        completed = False
        last_assistant = {}
        stream = self.opencode.run(path, json.dumps(context, ensure_ascii=False),
                                   interactive=self.interactive, session_id=context.get('session_id'))
        try:
            # 角色调用共用外层任务总预算，避免大仓库审查被固定单次时限截断。
            async for frame in stream:
                kind = frame.splitlines()[0][7:]
                data = json.loads(frame.split("data: ", 1)[1])
                props = data.get("properties", {})
                if kind == "session":
                    result['session_id'] = data['session_id']
                if kind in ("error", "session.error"):
                    yield frame
                    raise RuntimeError("OpenCode 执行失败")
                if kind == "message.updated":
                    info = props.get("info", {})
                    roles[info.get("id")] = info.get("role")
                    if info.get("role") == "assistant":
                        last_assistant = info
                        if info.get("finish") == "stop":
                            final_message = info.get("id")
                elif kind == "message.part.updated":
                    part = props.get("part", {})
                    part_types[part.get("id")] = part.get("type")
                    part_messages[part.get("id")] = part.get("messageID")
                    if part.get("type") == "text" and roles.get(part.get("messageID")) == "assistant":
                        texts[part["id"]] = part.get("text", "")
                elif (kind == "message.part.delta" and props.get("field") == "text"
                      and roles.get(props.get("messageID")) == "assistant"
                      and part_types.get(props.get("partID")) == "text"):
                    key = props["partID"]
                    texts[key] = texts.get(key, "") + props.get("delta", "")
                if kind == "done":
                    completed = True
                    break  # 角色结束不代表整个任务结束。
                yield frame
        finally:
            await stream.aclose()
        if not completed:
            raise RuntimeError("OpenCode 没有结束事件")
        # 会话空闲不保证模型正常完成；保留结束原因供结构化结果校验和故障诊断。
        result["finish_reason"] = last_assistant.get("finish")
        result["tokens"] = last_assistant.get("tokens", {})
        result["model_error"] = last_assistant.get("error")
        result["text"] = "\n".join(text for text in texts.values() if text)
        result["final_text"] = "\n".join(text for key, text in texts.items() if part_messages.get(key) == final_message) if final_message else result["text"]

    # 输入任务与预算；在同一 OpenCode 会话续跑，后端只管生命周期、报告格式及产物。
    async def run(self, task_id, path, requirement='', max_rounds=3, timeout_seconds=7200, *, project_id,
                  repository_url=None, base_branch=None, delivery='branch', interactive=False, model_runtime=None, original_requirements=''):
        folder = ARTIFACTS / task_id
        folder.mkdir(parents=True)
        manager, started = self.manager, monotonic()
        report = {'task_id': task_id, 'project_id': project_id, 'state': 'preparing', 'stop_reason': None,
                  'directory': str(path) if path else None, 'repository_url': repository_url,
                  'model': (model_runtime or {}).get('settings'), 'delivery': delivery if repository_url else None,
                  'execution': 'opencode-autonomous', 'assessment_source': 'opencode',
                  'coverage_gaps': [], 'detection_current': False, 'published': False,
                  'environment': {'status': 'not_run'}, 'tests': {'status': 'not_run'},
                  'requirement_provided': bool(original_requirements.strip()), 'original_requirements': original_requirements, 'requirement_checks': [], 'requirements_current': False}
        progress = TaskProgress(manager.store, task_id, project_id, folder)
        root, baseline, monitor, git_info = None, None, None, None
        session_id, previous, invalid_reports, stagnant = None, None, 0, 0
        connection_failures = 0
        calls = {}
        manager.store.task(task_id, project_id, 'running', str(artifact_path(folder, 'report.json')))

        # 输入辅助收尾动作；失败独立记录，不阻止其他产物和终态保存。
        def record_error(name, exc):
            report.setdefault('lifecycle_errors', []).append({'operation': name, 'error': f'{type(exc).__name__}: {exc}'})

        try:
            if not 1 <= max_rounds <= 10 or not 0 < timeout_seconds <= MAX_TIMEOUT_SECONDS:
                raise ValueError('非法修复轮数或总时间预算')
            async with asyncio.timeout(timeout_seconds):
                yield progress.emit('task_status', {'status': 'running', 'message': '任务开始执行'})
                yield progress.set_phase('source')
                if repository_url:
                    git_info = await GitWorkspace().prepare(repository_url, project_id, task_id, base_branch)
                    report['git'] = git_info
                    path = Path(git_info['workdir'])
                client = await manager.connect(project_id, **({'model_runtime': model_runtime} if model_runtime is not None else {}))
                report['container_id'] = manager.store.get(project_id)['container_id']
                root, baseline = await manager.prepare_code(project_id, task_id, snapshot(path))
                report['container_workdir'], progress.root = root, root
                write_snapshot(baseline, artifact_path(folder, 'baseline'))
                save(artifact_path(folder, 'request.json'), {'requirement': requirement, 'original_requirements': original_requirements, 'max_rounds': max_rounds,
                     'timeout_seconds': timeout_seconds, 'interactive': interactive,
                     'repository_url': repository_url, 'baseline': hashes(baseline)})
                await manager.autonomous_permissions(project_id, root)
                await manager.installation(project_id, True)
                monitor = asyncio.create_task(manager.watch_disk(project_id))
                yield progress.set_phase('source', 'completed')
                yield progress.set_phase('execution')
                adapter = TaskRunner(manager)
                adapter.opencode, adapter.interactive = client, interactive
                feedback = '自主完成检测、修复和最终验证，返回约定 JSON 报告。'
                while True:
                    progress.round += 1
                    result = {}
                    context = {'requirement': requirement, 'original_requirements': original_requirements,
                               'original_requirement_checks': report.get('original_requirement_checks'), 'source': root + '/source', 'build': root + '/build',
                               'session_id': session_id, 'feedback': feedback, 'interactive': interactive,
                               'max_repair_rounds': max_rounds,
                               'remaining_budget_seconds': max(0, timeout_seconds - (monotonic() - started))}
                    connection_error = None
                    try:
                        async with aclosing(adapter.agent(Path(root + '/source'), context, result)) as stream:
                            async for frame in stream:
                                if result.get('session_id'):
                                    session_id = result['session_id']
                                    report['session_id'] = session_id
                                if monitor.done():
                                    monitor.result()
                                properties = question_properties(frame)
                                if properties is not None:
                                    progress.raw(frame)
                                    if not interactive:
                                        raise RuntimeError('非交互任务收到用户提问')
                                    await handle_question(progress, properties, client, root + '/source')
                                    continue
                                collect_command(frame, calls)
                                for public_frame in progress.adapt(frame):
                                    yield public_frame
                    except (RuntimeError, OSError) as exc:
                        if monitor.done():
                            monitor.result()
                        connection_error = str(exc)
                    finally:
                        session_id = result.get('session_id', session_id)
                        if session_id:
                            report['session_id'] = session_id
                        progress.finish_turn()
                        save(artifact_path(folder, f'agent-turn-{progress.round}.json'), result)
                        save(artifact_path(folder, 'tool-calls.json'), list(calls.values()))
                    if connection_error is not None:
                        connection_failures += 1
                        if connection_failures >= 3 or session_id is None:
                            raise RuntimeError(connection_error)
                        feedback = '上次调用异常，请在当前会话确认执行状态并继续：' + connection_error
                        await asyncio.sleep(1)
                        continue
                    connection_failures = 0
                    try:
                        value = AgentReport.model_validate(structured_result(result))
                        candidate_check = await manager.collect(project_id, root + '/source') if report['requirement_provided'] else None
                        validate_requirements(value, report, baseline, candidate_check)
                        if report['requirement_provided']:
                            artifact_path(folder, 'original-requirements.md').write_text(original_requirements_markdown(report))
                    except ValueError as exc:
                        invalid_reports += 1
                        if invalid_reports >= 3:
                            report.update(state='stopped', stop_reason='invalid_report', error=str(exc))
                            break
                        feedback = ('交付文件检查失败，请在当前会话修正，使用普通文件和目录，不得绕过收集规则；修正后重新验证：'
                                    if isinstance(exc, SourceCollectionError) else
                                    '报告格式错误，请在当前会话补正，保留已有结果：') + str(exc)
                        continue
                    invalid_reports = 0
                    apply_report(report, value)
                    manager.store.update(project_id, environment_status=value.environment_status)
                    yield progress.emit('finding_updated', {'findings': report['agent_report']['issues'], 'round': progress.round})
                    yield progress.emit('validation_result', {'environment': value.environment_status,
                        'static': value.static_checks.status, 'tests': value.tests.status, 'round': progress.round})
                    save(artifact_path(folder, 'report.json'), report)
                    if not unresolved(value):
                        report.update(state='completed', stop_reason='agent_completed')
                        break
                    if value.needs_external_input:
                        report.update(state='stopped', stop_reason='external_input_required')
                        break
                    # 报告与源码同时不变才视为无进展；不分析修复质量或代码语义。
                    current = await manager.collect(project_id, root + '/source')
                    marker = (value.model_dump(), hashes(current))
                    stagnant = stagnant + 1 if marker == previous else 0
                    previous = marker
                    if stagnant >= 2:
                        report.update(state='stopped', stop_reason='no_progress')
                        break
                    feedback = '请继续处理 required_checks 中未通过的必需检查、未解决问题或需求，并完成当前候选审查。coverage_gaps 仅作限制说明，不要求补齐可选检查；无法自行解决请说明外部阻塞。剩余预算见上下文。'
                yield progress.set_phase('execution', 'completed' if report['state'] == 'completed' else 'skipped')
                if git_info:
                    git_info['status'] = 'skipped'
                    if delivery != 'patch' and report['state'] == 'completed':
                        yield progress.set_phase('delivery')
                        try:
                            candidate = await manager.collect(project_id, root + '/source')
                            await GitWorkspace().deliver(git_info, baseline, candidate, delivery)
                            report['published'] = git_info['status'] == 'pushed'
                        except (RuntimeError, ValueError, OSError, TimeoutError) as exc:
                            git_info.update(status='failed', error=str(exc))
                            report.update(state='failed', stop_reason='delivery_failed')
                        yield progress.set_phase('delivery', 'failed' if git_info['status'] == 'failed' else 'completed')
        except (asyncio.CancelledError, GeneratorExit):
            report.update(state='interrupted' if self.shutting_down else 'cancelled',
                          stop_reason='service_shutdown' if self.shutting_down else 'cancelled')
            raise
        except TimeoutError:
            report.update(state='stopped', stop_reason='timeout')
        except Exception as exc:  # noqa: BLE001 — 生命周期边界必须独立保留结果
            report.update(state='failed', stop_reason='error', error=f'{type(exc).__name__}: {exc}')
        finally:
            with anyio.CancelScope(shield=True):
                if monitor:
                    monitor.cancel()
                    with suppress(asyncio.CancelledError, Exception):
                        await monitor
                # 终止会话后再收集候选；异常/超时期间旧报告不代表当前候选。
                if report['stop_reason'] in ('timeout', 'error', 'cancelled', 'service_shutdown', 'invalid_report'):
                    report['detection_current'] = report['requirements_current'] = False
                if root:
                    try:
                        await manager.installation(project_id, False)
                        await manager.freeze_source(project_id, root)
                    except Exception as exc:  # noqa: BLE001 — 生命周期边界必须独立保留结果
                        record_error('freeze', exc)
                    try:
                        candidate = await manager.collect(project_id, root + '/source')
                        candidate = delivery_files(baseline, candidate)
                        progress.reconcile(baseline, candidate)
                        write_snapshot(candidate, artifact_path(folder, 'candidate'))
                        write_patch(baseline, candidate, artifact_path(folder, 'changes.diff'))
                        changed = sorted(name for name in baseline.keys() | candidate.keys()
                                         if baseline.get(name) != candidate.get(name))
                        save(artifact_path(folder, 'delivery-files.json'), {'files': changed,
                             'bytes': sum(len(candidate.get(name, b'')) for name in changed)})
                    except Exception as exc:  # noqa: BLE001 — 生命周期边界必须独立保留结果
                        report['collection_error'] = str(exc)
                        record_error('collect', exc)
                        if report['state'] == 'completed':
                            report.update(state='failed', stop_reason='collection_failed')
                try:
                    await manager.stop(project_id)
                except Exception as exc:  # noqa: BLE001 — 生命周期边界必须独立保留结果
                    report['cleanup_error'] = str(exc)
                    record_error('stop', exc)
                report['duration_seconds'] = round(monotonic() - started, 6)
                # 每个产物独立保存，单份 Markdown 或摘要失败不阻止完整 JSON 与终态。
                for name, data in [('report.json', report),
                                   ('requirement-checks.json', {'current': report['requirements_current'], 'checks': report['requirement_checks']})]:
                    try:
                        save(artifact_path(folder, name), data)
                    except Exception as exc:  # noqa: BLE001 — 生命周期边界必须独立保留结果
                        record_error(name, exc)
                try:
                    summary = build_summary(report)
                    save(artifact_path(folder, 'summary.json'), summary)
                    artifact_path(folder, 'summary.md').write_text(summary_markdown(summary))
                    artifact_path(folder, 'report.md').write_text(summary_markdown(summary) + '\n' + report.get('agent_report', {}).get('changes', '')
                                                    + '\n' + report.get('error', report.get('agent_report', {}).get('reason', '')))
                except Exception as exc:  # noqa: BLE001 — 生命周期边界必须独立保留结果
                    record_error('markdown', exc)
                with suppress(Exception):
                    save(artifact_path(folder, 'report.json'), report)
                manager.store.task(task_id, project_id, report['state'], str(artifact_path(folder, 'report.json')))
                attention = None
                if report['state'] != 'completed' or report.get('lifecycle_errors') or (git_info and git_info['status'] == 'failed'):
                    attention = {'required': True, 'reason': report['stop_reason'],
                                 'message': report.get('error') or report.get('agent_report', {}).get('reason') or report['stop_reason']}
                if git_info:
                    progress.emit('delivery_updated', {key: value for key, value in git_info.items() if key not in ('workdir', 'error')})
                final = progress.emit('task_completed', {'status': report['state'], 'reason': report['stop_reason'],
                    'attention': attention, 'detection_current': report['detection_current'], 'published': report['published'],
                    **({'original_requirements_url': f'/tasks/{task_id}/original-requirements.md'}
                       if report.get('original_requirement_checks') else {}),
                    **{key: f'/tasks/{task_id}/{name}' for key, name in [('report_url', 'report.json'),
                       ('report_markdown_url', 'report.md'), ('summary_url', 'summary.json'),
                       ('summary_markdown_url', 'summary.md'), ('diff_url', 'changes.diff')]}})
                await self.release(task_id)
        yield final
