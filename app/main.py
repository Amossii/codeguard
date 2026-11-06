"""FastAPI 应用入口和最小路由。"""

from contextlib import aclosing, asynccontextmanager
from typing import Literal

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from app.opencode import OpenCode, workspace
from app.tasks import TaskRunner, snapshot

opencode = OpenCode()
tasks = TaskRunner(opencode)


# 输入：应用实例；作用：应用退出时回收它启动的 OpenCode Server。
@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        yield
    finally:
        await opencode.stop()

app = FastAPI(title="CodeGuard", version="0.2.0", lifespan=lifespan)


class CodeRequest(BaseModel):
    directory: str = Field(min_length=1, max_length=200)
    prompt: str = Field(min_length=1, max_length=20000)


class TaskRequest(BaseModel):
    directory: str = Field(min_length=1, max_length=200)
    requirement: str = Field(min_length=1, max_length=20000)
    mode: Literal["detect", "repair"] = "detect"
    verification_profile: Literal["sql-demo"] | None = None


# 输入：可信 Python 仓库、需求、模式；输出：检测到验证的实时事件，实验版一次一个任务。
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
        task_id = tasks.reserve()
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return StreamingResponse(
        tasks.run(task_id, path, request.requirement, request.mode, request.verification_profile),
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
        task_id = tasks.reserve()
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    # 旧生成入口与检测任务共享占位，避免同时修改目录；关闭时同步回收底层流。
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


# 输入：无；输出：服务名称；作用：验证 API 可以访问。
@app.get("/")
async def root() -> dict[str, str]:
    return {"message": "Hello from CodeGuard!"}


# 输入：无；输出：进程存活状态；作用：供调用方执行基础存活检查。
@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
