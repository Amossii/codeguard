"""单服务进程内的任务准入：限制总并发，阻止重叠目录同时写入。"""

from datetime import datetime, timezone
import os
from pathlib import Path
from threading import Lock
from uuid import uuid4


class AdmissionError(RuntimeError):
    # 输入：拒绝类型、HTTP 状态和说明；输出：供 API 映射的明确准入错误。
    def __init__(self, code: str, status_code: int, message: str):
        super().__init__(message)
        self.code = code
        self.status_code = status_code


class TaskRegistry:
    # 输入：可选并发上限；状态：任务记录与互斥锁；非法配置在启动时明确失败。
    def __init__(self, max_concurrent: int | None = None):
        if max_concurrent is None:
            try:
                max_concurrent = int(os.environ.get("CODEGUARD_MAX_CONCURRENT_TASKS", "8"))
            except ValueError as exc:
                raise ValueError("CODEGUARD_MAX_CONCURRENT_TASKS 必须为正整数") from exc
        if isinstance(max_concurrent, bool) or not isinstance(max_concurrent, int) or max_concurrent < 1:
            raise ValueError("CODEGUARD_MAX_CONCURRENT_TASKS 必须为正整数")
        self.max_concurrent = max_concurrent
        self._tasks = {}
        self._lock = Lock()

    # 输入：项目目录和任务种类；输出：唯一任务 ID；目录校验与占位在同一临界区完成。
    def reserve(self, path: Path, kind: str = "repair") -> str:
        directory = path.resolve()
        with self._lock:
            for task in self._tasks.values():
                existing = Path(task["directory"])
                # 真实路径统一别名；父子目录也可能覆盖同一份源码，必须互斥。
                if directory.is_relative_to(existing) or existing.is_relative_to(directory):
                    raise AdmissionError("project_busy", 409,
                        f"项目目录与运行中的任务 {task['task_id']} 重叠：{existing}")
            if len(self._tasks) >= self.max_concurrent:
                raise AdmissionError("capacity_full", 429,
                    f"已达到并发任务上限 {self.max_concurrent}，请稍后重试")
            task_id = uuid4().hex
            self._tasks[task_id] = {"task_id": task_id, "directory": str(directory), "kind": kind,
                                   "accepted_at": datetime.now(timezone.utc).isoformat()}
            return task_id

    # 输入：任务 ID；输出：无；重复清理幂等，仅删除本任务，不影响其他任务。
    def release(self, task_id: str):
        with self._lock:
            self._tasks.pop(task_id, None)

    # 输入：无；输出：状态副本，调用者无法修改内部占位；不包含需求、代码或模型凭据。
    def status(self) -> dict:
        with self._lock:
            return {"max_concurrent": self.max_concurrent, "active_count": len(self._tasks),
                    "available_slots": self.max_concurrent - len(self._tasks),
                    "tasks": [dict(task) for task in self._tasks.values()]}
