"""进程内独立任务执行器；订阅者断开不会取消任务，退出服务时明确中断。"""

import asyncio
from contextlib import aclosing

from app.state import TERMINAL_STATUSES


class TaskService:
    # 输入工作流和持久存储；内部保留强引用与项目锁，任务终态后统一释放准入资源。
    def __init__(self, runner, store):
        self.runner, self.store = runner, store
        self.jobs = {}
        self.closing = False

    # 输入已经取得的项目锁和任务参数；输出初始状态，真正执行由独立 asyncio Task 驱动。
    def start(self, task_id, project_id, lock, path, **kwargs):
        if self.closing:
            raise RuntimeError('服务正在关闭')
        self.store.task(task_id, project_id, 'running')
        self.store.create_progress(task_id, project_id, model=(kwargs.get('model_runtime') or {}).get('settings'))
        self.store.publish(task_id, 'task_status', {'status': 'accepted', 'message': '任务已接收'})
        job = asyncio.create_task(self.execute(task_id, project_id, path, **kwargs), name='codeguard-' + task_id)
        self.jobs[task_id] = job

        # 输入完成的 Task；输出持久化终态及资源释放；覆盖刚创建便被取消、生成器尚未启动的窗口。
        def finished(completed):
            try:
                current = self.store.progress(task_id)
                if current['status'] not in TERMINAL_STATUSES:
                    error = None if completed.cancelled() else completed.exception()
                    status = ('interrupted' if self.closing else 'cancelled') if completed.cancelled() else 'failed'
                    self.store.publish(task_id, 'task_completed', {
                        'status': status, 'reason': 'service_shutdown' if self.closing else 'cancelled' if completed.cancelled() else 'execution_error',
                        'attention': {'required': status in ('failed', 'interrupted'),
                                      'reason': str(error) if error else '任务未正常完成，请检查已有产物'}})
                else:
                    # 读取异常，避免取消清理期间的错误变成未检索的 Task exception。
                    if not completed.cancelled():
                        completed.exception()
                self.store.task(task_id, project_id, self.store.progress(task_id)['status'])
            finally:
                self.runner.registry.release(task_id)
                lock.__exit__(None, None, None)
                self.jobs.pop(task_id, None)
        job.add_done_callback(finished)
        return self.store.progress(task_id)

    # 输入工作流参数；持续消费工作流输出。事件已由工作流落盘，不依赖 HTTP 客户端消费速度。
    async def execute(self, task_id, project_id, path, **kwargs):
        async with aclosing(self.runner.run(task_id, path, project_id=project_id, **kwargs)) as stream:
            async for _ in stream:
                pass

    # 输入任务 ID；只取消本服务持有的任务，重复取消不会打断首次取消后的报告收集。
    def cancel(self, task_id):
        job = self.jobs.get(task_id)
        if job and not job.done() and not job.cancelling():
            job.cancel()
        return self.store.progress(task_id)

    # 输入无；取消并等待全部执行/清理完成，再由应用关闭容器和 OpenCode 客户端。
    async def close(self):
        self.closing = True
        self.runner.shutting_down = True
        jobs = list(self.jobs.values())
        for job in jobs:
            if not job.cancelling():
                job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)
        # done callback 在任务完成后调度，给它一次释放锁及写终态的机会。
        await asyncio.sleep(0)
