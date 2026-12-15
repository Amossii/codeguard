"""FastAPI 项目任务及容器生命周期 API；所有 Agent/项目执行均在 Docker 内。"""

import asyncio
import logging
import re
import shutil
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.agent.interactions import InteractionReply
from app.agent.model_probe import allow_probe_host, probe_model, resolve_probe
from app.agent.model_settings import ModelSettings, capture_runtime
from app.agent.opencode import sse, workspace
from app.reports.artifacts import existing_artifact
from app.sandbox.containers import SandboxManager
from app.state import TERMINAL_STATUSES, StateStore, project_identity
from app.workflow.scheduling import AdmissionError
from app.workflow.task_service import TaskService
from app.workflow.tasks import ARTIFACTS, TaskRunner
from app.workspace.git_workspace import GitWorkspace, validate_repository_url
from app.workspace.source import snapshot

store = StateStore()
manager = SandboxManager(store)
tasks = TaskRunner(manager)
service = TaskService(tasks, store)


# 输入应用；作用是启动时对账 Docker 状态，退出时停止本服务容器但不删除。
@asynccontextmanager
async def lifespan(app):
    await manager.initialize()
    try:
        yield
    finally:
        await service.close()
        await manager.close()

app = FastAPI(title='CodeGuard', version='1.0.0', lifespan=lifespan)


class TaskRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    directory: str | None = Field(default=None, min_length=1, max_length=200)
    repository_url: str | None = Field(default=None, max_length=2000)
    base_branch: str | None = Field(default=None, min_length=1, max_length=200)
    delivery: Literal['patch', 'branch', 'main'] = 'branch'
    project_key: str | None = Field(default=None, min_length=1, max_length=2000)
    requirement: str | None = Field(default='', max_length=20000)
    original_requirements: str | None = Field(default='', max_length=20000)
    model: ModelSettings | None = None
    interactive: bool = False
    max_rounds: int = Field(default=3, ge=1, le=10)
    timeout_seconds: int = Field(default=7200, ge=1, le=86400)

    # 输入可选需求；输出规范空串，避免把空白当作业务需求。
    @field_validator('requirement', 'original_requirements', mode='before')
    @classmethod
    def requirement_text(cls, value):
        return value.strip() if isinstance(value, str) else '' if value is None else value

    # 输入项目来源；输出唯一来源，远程支持 HTTPS/SSH，认证由宿主机管理。
    @model_validator(mode='after')
    def source(self):
        if bool(self.directory) == bool(self.repository_url):
            raise ValueError('directory 与 repository_url 必须且只能提供一个')
        if self.repository_url:
            validate_repository_url(self.repository_url)
        elif self.base_branch is not None or self.delivery != 'branch':
            raise ValueError('base_branch 和 delivery 仅用于远程仓库任务')
        return self


# 输入无；展开实际默认模型配置，只返回公开字段和凭据可用标记。
@app.get('/settings/model')
async def get_model_settings():
    configured = store.model_settings()
    try:
        settings, key = resolve_probe(configured, require_credential=False)
        return {'source': 'codeguard' if configured else 'opencode', 'settings': settings,
                'credential_configured': bool(key.strip())}
    except (ValueError, OSError):
        return {'source': 'codeguard' if configured else 'opencode', 'settings': configured,
                'credential_configured': None, 'error': 'model_configuration_unresolved'}


# 输入模型地址、名称、环境变量引用和协议；验证后持久化，仅影响后续任务。
@app.put('/settings/model')
async def put_model_settings(request: ModelSettings):
    try:
        request.credential()
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    store.set_model_settings(request.model_dump())
    return await get_model_settings()


# 输入可选临时模型配置；输出真实模型请求结果，不修改默认配置或创建修复任务。
@app.post('/settings/model/test')
async def test_model_connection(request: ModelSettings | None = None):
    try:
        settings, key = resolve_probe(request.model_dump() if request else store.model_settings())
    except (ValueError, OSError):
        raise HTTPException(400, '模型配置或凭据无法解析，请检查后端配置，或显式传入模型配置') from None
    if not manager.proxy or not manager.proxy_url:
        raise HTTPException(503, '受控网络出口尚未就绪')
    allow_probe_host(settings, manager.proxy)
    result = await probe_model(settings, key, manager.proxy_url)
    return {'source': 'request' if request else 'codeguard' if store.model_settings() else 'opencode', **result}


# 输入无；专门测试当前模型，Swagger 不生成需要用户填写的示例请求体。
@app.post('/settings/model/test-current')
async def test_current_model_connection():
    return await test_model_connection()


# 输入无；清除默认覆盖，后续任务恢复继承宿主机 OpenCode 配置。
@app.delete('/settings/model')
async def clear_model_settings():
    store.set_model_settings(None)
    return await get_model_settings()


# 输入任务请求；取得项目锁和容量后启动独立任务，返回身份与订阅地址。
@app.post('/tasks', status_code=202)
async def run_task(request: TaskRequest):
    lock, task_id, acquired = None, None, False
    try:
        selected = request.model.model_dump() if request.model else store.model_settings()
        model_runtime = capture_runtime(selected)
        path = workspace(request.directory) if request.directory else None
        if path:
            snapshot(path)
        project_id, identity = project_identity(request.repository_url, request.project_key, path)
        lock = store.lock(project_id)
        lock.__enter__()
        acquired = True
        store.register(project_id, identity, request.repository_url)
        task_id = tasks.reserve(Path('/projects') / project_id)
        store.interrupt_stale_tasks(project_id)
    except AdmissionError as exc:
        if task_id:
            await tasks.release(task_id)
        if acquired:
            lock.__exit__(None, None, None)
        raise HTTPException(exc.status_code, detail={'code': exc.code, 'message': str(exc)}) from exc
    except (ValueError, OSError) as exc:
        if task_id:
            await tasks.release(task_id)
        if acquired:
            lock.__exit__(None, None, None)
        raise HTTPException(400, detail=str(exc)) from exc
    except BaseException:
        if task_id:
            await tasks.release(task_id)
        if acquired:
            lock.__exit__(None, None, None)
        raise
    try:
        current = service.start(task_id, project_id, lock, path, requirement=request.requirement, original_requirements=request.original_requirements,
                                max_rounds=request.max_rounds, timeout_seconds=request.timeout_seconds,
                                repository_url=request.repository_url, base_branch=request.base_branch,
                                delivery=request.delivery, interactive=request.interactive, model_runtime=model_runtime)
    except BaseException:
        await tasks.release(task_id)
        lock.__exit__(None, None, None)
        raise
    return {'task_id': task_id, 'status': current['status'], 'status_url': f'/tasks/{task_id}',
            'events_url': f'/tasks/{task_id}/events'}


# 输入任务 ID；输出持久化快照，不查询原始模型会话。
@app.get('/tasks/{task_id}')
async def task_snapshot(task_id: str):
    current = store.progress(task_id)
    if current is None:
        raise HTTPException(404, '任务不存在')
    return current


# 输入消费位置；输出已持久化的后续事件，断连只关闭订阅。心跳不改变快照版本。
@app.get('/tasks/{task_id}/events')
async def task_events(task_id: str, after: int = Query(default=0, ge=0),
                      last_event_id: str | None = Header(default=None, alias='Last-Event-ID')):
    current = store.progress(task_id)
    if current is None:
        raise HTTPException(404, '任务不存在')
    try:
        previous = int(last_event_id) if last_event_id is not None else 0
        if previous < 0:
            raise ValueError('negative cursor')
        cursor = max(after, previous)
    except ValueError as exc:
        raise HTTPException(400, 'Last-Event-ID 必须为非负整数') from exc
    if cursor < 0 or cursor > current['version']:
        raise HTTPException(400, '事件位置超出任务版本范围，请重新获取快照')

    # 输入无；按页从 SQLite 回放，慢客户端只影响自己的连接，不积压内存队列。
    async def stream():
        nonlocal cursor
        idle = 0
        while True:
            rows = store.events(task_id, cursor)
            for row in rows:
                cursor = row['sequence']
                yield f'id: {cursor}\n' + sse(row['type'], row)
            current = store.progress(task_id)
            if current is None:
                return
            if current['status'] in TERMINAL_STATUSES and cursor >= current['version']:
                return
            if rows:
                idle = 0
                continue
            idle += 1
            if idle >= 40:
                yield ': heartbeat\n\n'
                idle = 0
            await asyncio.sleep(0.25)
    return StreamingResponse(stream(), media_type='text/event-stream',
                             headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})


# 输入任务、问题和逐题答案；事务内验证并落盘，工作流负责回传，避免重复恢复会话。
@app.post('/tasks/{task_id}/interactions/{interaction_id}/reply', status_code=202)
async def reply_interaction(task_id: str, interaction_id: str, request: InteractionReply):
    current = store.progress(task_id)
    if current is None:
        raise HTTPException(404, '任务不存在')
    if interaction_id not in current.get('interactions', {}):
        raise HTTPException(404, '问题不存在')
    if current['status'] in TERMINAL_STATUSES or task_id not in service.jobs or service.jobs[task_id].cancelling():
        raise HTTPException(409, '任务已结束、正在取消或当前进程不持有该任务')
    try:
        return store.publish(task_id, 'interaction_answered', {
            'interaction_id': interaction_id, 'answers': request.model_dump()['answers']})
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


# 输入任务 ID；请求取消而非关闭订阅；终态任务重复调用保持幂等。
@app.post('/tasks/{task_id}/cancel', status_code=202)
async def cancel_task(task_id: str):
    current = store.progress(task_id)
    if current is None:
        raise HTTPException(404, '任务不存在')
    if current['status'] in TERMINAL_STATUSES:
        return current
    if task_id not in service.jobs:
        raise HTTPException(409, '当前进程不持有该任务，请检查服务恢复状态')
    return service.cancel(task_id)


# 输入无；输出当前进程的任务占用情况；项目互斥另由跨进程文件锁保证。
@app.get('/tasks')
async def task_status():
    return tasks.registry.status()


# 输入无；输出全部持久化项目及实际容器状态。
@app.get('/projects')
async def projects():
    return [await manager.status(row['project_id']) for row in store.projects()]


# 输入项目 ID；输出真实 Docker/OpenCode 状态。
@app.get('/projects/{project_id}')
async def project_status(project_id: str):
    try:
        return await manager.status(project_id)
    except KeyError as exc:
        raise HTTPException(404, '项目不存在') from exc


# 输入受管理的目录路径；作用是删除目录或链接本身，禁止沿符号链接删除外部源码。
def remove_managed_directory(path):
    if path.is_symlink():
        path.unlink()
    elif path.exists():
        shutil.rmtree(path)


# 输入项目 ID；删除容器、托管副本和任务产物，最后提交数据库删除；失败保留记录供重试。
@app.delete('/projects/{project_id}')
async def delete_project(project_id: str):
    if not re.fullmatch('[a-f0-9]{32}', project_id) or not store.get(project_id):
        raise HTTPException(404, '项目不存在')
    try:
        with store.lock(project_id):
            if not store.get(project_id):
                raise HTTPException(404, '项目不存在')
            task_ids = store.project_tasks(project_id)
            if any(not re.fullmatch('[a-f0-9]{32}', identity) for identity in task_ids):
                raise RuntimeError('任务 ID 非法，拒绝删除目录')
            containers = await manager.remove_project(project_id)
            remove_managed_directory(GitWorkspace().root / project_id)
            for task_id in task_ids:
                remove_managed_directory(ARTIFACTS / task_id)
            store.delete_project(project_id)
            return {'project_id': project_id, 'status': 'deleted',
                    'deleted_containers': containers, 'deleted_tasks': len(task_ids)}
    except AdmissionError as exc:
        raise HTTPException(409, str(exc)) from exc
    except (OSError, RuntimeError, TimeoutError) as exc:
        logging.getLogger(__name__).exception('项目 %s 清理失败', project_id)
        raise HTTPException(500, '项目清理未完成，记录已保留，请检查服务日志后重试') from exc


# 输入项目 ID 和操作；作用是显式启动/停止持久化容器，活跃任务期间拒绝操作。
@app.post('/projects/{project_id}/{action}')
async def project_lifecycle(project_id: str, action: str):
    if not store.get(project_id):
        raise HTTPException(404, '项目不存在')
    if action not in ('start', 'stop'):
        raise HTTPException(404, '仅支持 start/stop')
    try:
        with store.lock(project_id):
            if action == 'start':
                await manager.connect(project_id)
            else:
                await manager.stop(project_id)
            return await manager.status(project_id)
    except AdmissionError as exc:
        raise HTTPException(409, str(exc)) from exc


# 输入任务 ID 和已知产物名；输出报告/补丁文件，禁止任意路径读取。
@app.get('/tasks/{task_id}/{artifact}')
async def artifact_file(task_id: str, artifact: str):
    if not re.fullmatch('[a-f0-9]{32}', task_id) or artifact not in ('report.json', 'report.md', 'summary.json', 'summary.md', 'changes.diff', 'delivery-files.json', 'original-requirements.md'):
        raise HTTPException(404, '产物不存在')
    file = existing_artifact(ARTIFACTS / task_id, artifact)
    if not file.is_file():
        raise HTTPException(404, '产物不存在')
    return FileResponse(file)


# 输入无；输出进程存活状态，Docker 就绪由应用启动及项目状态接口检查。
@app.get('/health')
async def health():
    return {'status': 'ok'}


@app.get('/')
async def root():
    return {'message': 'CodeGuard project sandboxes', 'docs': '/docs'}
