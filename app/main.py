"""FastAPI 应用入口和最小路由。"""

from contextlib import aclosing, asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.background import BackgroundTask

from app.opencode import OpenCode, workspace
from app.scheduling import AdmissionError
from app.tasks import DEFAULT_TIMEOUT_SECONDS, MAX_TIMEOUT_SECONDS, TaskRunner, snapshot

opencode = OpenCode()
tasks = TaskRunner(opencode)


# 输入：应用实例；作用：应用退出时回收它启动的 OpenCode Server。
@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        yield
    finally:
        await opencode.stop()

app = FastAPI(title="CodeGuard", version="0.6.0", lifespan=lifespan)


class CodeRequest(BaseModel):
    directory: str = Field(min_length=1, max_length=200)
    prompt: str = Field(min_length=1, max_length=20000)


class TaskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    directory: str = Field(min_length=1, max_length=200)
    requirement: str | None = Field(default="", max_length=20000)
    max_rounds: int = Field(default=3, ge=1, le=10)
    timeout_seconds: int = Field(default=DEFAULT_TIMEOUT_SECONDS, ge=1, le=MAX_TIMEOUT_SECONDS)

    # 输入：可省略的需求；输出：统一空串或去首尾空白的文本；其他类型交给模型校验拒绝。
    @field_validator("requirement", mode="before")
    @classmethod
    def normalize_requirement(cls, value):
        if value is None:
            return ""
        return value.strip() if isinstance(value, str) else value


# 输入：可信多语言仓库、需求与预算；输出：检测到验证的实时事件，按项目互斥并限制总并发。
@app.post("/tasks/run")
async def run_task(request: TaskRequest):
    if opencode.client is None or opencode.process is None or opencode.process.returncode is not None:
        raise HTTPException(status_code=409, detail="请先调用 POST /opencode/start")
    try:
        path = workspace(request.directory)
        snapshot(path)
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        task_id = tasks.reserve(path)
    except AdmissionError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": str(exc)},
                            headers={"Retry-After": "5"} if exc.status_code == 429 else None) from exc
    return StreamingResponse(
        tasks.run(task_id, path, request.requirement, request.max_rounds, request.timeout_seconds),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        background=BackgroundTask(tasks.release, task_id),
    )


# 输入：无；输出：进程访问地址；重复调用复用当前 Server。
@app.post("/opencode/start")
async def start_opencode() -> dict[str, str]:
    try:
        return {"url": await opencode.start()}
    except (OSError, RuntimeError, TimeoutError, ValueError, httpx.HTTPError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


# 输入：相对工作目录和代码需求；输出：实时 SSE 事件，不等待完整代码生成。
@app.post("/opencode/run")
async def run_opencode(request: CodeRequest):
    try:
        path = workspace(request.directory)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if opencode.client is None or opencode.process is None or opencode.process.returncode is not None:
        raise HTTPException(status_code=409, detail="请先调用 POST /opencode/start")
    try:
        task_id = tasks.reserve(path, "generate")
    except AdmissionError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": str(exc)},
                            headers={"Retry-After": "5"} if exc.status_code == 429 else None) from exc

    # 旧生成入口与检测任务共享容量和目录锁；关闭时同步回收底层流。
    async def stream():
        try:
            async with aclosing(opencode.run(path, request.prompt)) as frames:
                async for frame in frames:
                    yield frame
        finally:
            await tasks.release(task_id)

    return StreamingResponse(
        stream(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        background=BackgroundTask(tasks.release, task_id),
    )


# 输入：无；输出：当前服务进程的并发配置、活动任务及剩余容量。
@app.get("/tasks")
async def task_status() -> dict:
    return tasks.registry.status()


# 输入：无；输出：服务名称；作用：验证 API 可以访问。
@app.get("/")
async def root() -> dict[str, str]:
    return {"message": "Hello from CodeGuard!"}


# 输入：无；输出：进程存活状态；作用：供调用方执行基础存活检查。
@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
