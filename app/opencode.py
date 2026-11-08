"""管理一个本地 OpenCode 子进程，并转发单次任务的 SSE 事件。"""

import asyncio
import json
import os
from pathlib import Path
import re
from contextlib import suppress

import httpx
import anyio

WORKSPACE_ROOT = Path(__file__).resolve().parents[1] / "opencode_tmp"
PROJECT_ROOT = WORKSPACE_ROOT.parent
# OpenCode 1.19.5 默认另限 32000；使用很高的客户端上限，由模型能力上限裁剪。
DEFAULT_OUTPUT_TOKEN_MAX = "2147483647"


# 输入：事件名和 JSON 数据；输出：一个完整 SSE 帧。
def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


# 输入：角色原始结果；输出：最终 JSON；兼容单个 JSON 围栏，但拒绝模糊的多个结果。
def structured_result(result: dict) -> dict:
    finish = result.get("finish_reason")
    if finish == "length":
        raise ValueError("模型达到输出 token 上限，审查结果不完整；请调整模型输出/推理预算或缩小单次审查范围")
    if result.get("model_error"):
        raise ValueError(f"模型执行失败：{result['model_error']}")
    if finish not in (None, "stop"):
        raise ValueError(f"模型未正常完成回复：finish={finish}")
    text = result.get("final_text", result.get("text", "")).strip()
    if not text:
        raise ValueError("模型没有返回最终 JSON 正文，不能判定审查或测试设计通过")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        blocks = re.findall(r"```(?:json)?\s*\n(.*?)```", text, re.DOTALL)
        if len(blocks) != 1:
            raise
        data = json.loads(blocks[0])
    if not isinstance(data, dict):
        raise ValueError("角色最终回复必须为 JSON 对象")
    return data


# 输入：相对目录；输出：任务目录；拒绝绝对路径、越界路径及指向外部的符号链接。
def workspace(directory: str) -> Path:
    root = WORKSPACE_ROOT.resolve()
    path = (root / directory).resolve()
    if Path(directory).is_absolute() or path == root or not path.is_relative_to(root):
        raise ValueError("directory 必须是 opencode_tmp 下的相对目录，例如 binary-search")
    path.mkdir(parents=True, exist_ok=True)
    return path


class OpenCode:
    """持有进程、HTTP 客户端和启动锁；同一 FastAPI 进程复用一个 Server。"""

    # 输入：无；初始化尚未启动的状态。
    def __init__(self):
        self.process = None
        self.client = None
        self.url = None
        self.lock = asyncio.Lock()
        self.allow_test_command = False

    # 输入：无；输出：Server URL；重复调用复用仍在运行的进程。
    async def start(self) -> str:
        async with self.lock:
            if self.process is not None and self.process.returncode is None:
                return self.url
            await self.stop()
            WORKSPACE_ROOT.mkdir(parents=True, exist_ok=True)
            env = os.environ.copy()
            env.setdefault("OPENCODE_EXPERIMENTAL_OUTPUT_TOKEN_MAX", DEFAULT_OUTPUT_TOKEN_MAX)
            # 仅覆盖本子进程的权限配置，保留用户的模型及凭据配置。
            config = json.loads(env.get("OPENCODE_CONFIG_CONTENT", "{}"))
            config["permission"] = {
                "*": "deny", "read": "allow", "edit": "allow",
                "glob": "allow", "grep": "allow", "list": "allow",
                "todowrite": "allow", "external_directory": "deny",
            }
            # 专用角色与任务源码分开维护；不覆盖用户的模型和 provider 配置。
            config.setdefault("agent", {})
            for name, template, edit in [
                ("security-reviewer", "detect.md", "deny"),
                ("security-fixer", "repair.md", "allow"),
            ]:
                config["agent"][name] = {
                    "description": f"CodeGuard {name}", "mode": "primary",
                    "prompt": (PROJECT_ROOT / "prompts" / template).read_text(),
                    "permission": {**config["permission"], "edit": edit, "glob": "deny", "grep": "deny"},
                }
            env["OPENCODE_CONFIG_CONTENT"] = json.dumps(config)
            self.process = await asyncio.create_subprocess_exec(
                "opencode", "serve", "--hostname", "127.0.0.1", "--port", "0",
                cwd=WORKSPACE_ROOT, env=env,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            )
            try:
                async with asyncio.timeout(30):
                    while line := await self.process.stdout.readline():
                        match = re.search(rb"http://127\.0\.0\.1:\d+", line)
                        if match:
                            self.url = match[0].decode()
                            break
                    else:
                        raise RuntimeError("OpenCode 启动失败，请检查本机 OpenCode 配置")
                password = env.get("OPENCODE_SERVER_PASSWORD")
                auth = (env.get("OPENCODE_SERVER_USERNAME", "opencode"), password) if password else None
                self.client = httpx.AsyncClient(
                    base_url=self.url, auth=auth, trust_env=False,
                    # 每个并发会话长期占用事件连接，容量由任务准入控制。
                    limits=httpx.Limits(max_connections=None, max_keepalive_connections=20),
                    timeout=httpx.Timeout(30, read=None),
                )
                response = await self.client.get("/global/health")
                response.raise_for_status()
                return self.url
            except BaseException:
                await self.stop()
                raise

    # 输入：无；输出：无；应用退出时关闭连接并回收子进程。
    async def stop(self):
        if self.client is not None:
            await self.client.aclose()
            self.client = None
        if self.process is not None and self.process.returncode is None:
            self.process.terminate()
            try:
                await asyncio.wait_for(self.process.wait(), timeout=5)
            except TimeoutError:
                self.process.kill()
                await self.process.wait()
        self.process = None
        self.url = None

    # 输入：目录、需求；输出：SSE 帧；先订阅事件，再异步提交，直到任务空闲或错误。
    async def run(self, path: Path, prompt: str, agent: str | None = None,
                  edit_files: list[str] | None = None, read_files: list[str] | None = None):
        client = self.client
        params = {"directory": str(path)}
        session_id = None
        finished = False
        try:
            body = {"title": prompt[:80]}
            if agent:
                location = await client.get("/path", params=params)
                location.raise_for_status()
                worktree = location.json()["worktree"]
                relative = os.path.relpath(path, worktree)
                body["agent"] = agent
                # Session 再次收紧权限：reviewer 不可写；fixer 仅可改本轮发现涉及的文件。
                body["permission"] = [{"permission": "edit", "pattern": "*", "action": "deny"}]
                # 本机 1.19.5 的文件权限按 worktree 相对路径匹配，而不是绝对路径。
                body["permission"].append({"permission": "read", "pattern": "*", "action": "deny"})
                # 任务流程显式传入快照文件，嵌套目录也使用准确的 worktree 相对路径。
                patterns = ([os.path.relpath(path / file, worktree) for file in read_files]
                            if read_files is not None else [relative, f"{relative}/*.py"])
                body["permission"] += [
                    {"permission": "read", "pattern": pattern, "action": "allow"} for pattern in patterns
                ]
                if agent == "security-fixer" or agent == "test-writer":
                    body["permission"] += [
                        {"permission": "edit", "pattern": os.path.relpath(path / file, worktree), "action": "allow"}
                        for file in (edit_files or [])
                    ]
                if self.allow_test_command and agent in {"test-writer", "security-fixer"}:
                    body["permission"].append({"permission": "bash", "pattern": "codeguard-test", "action": "allow"})
            response = await client.post("/session", params=params, json=body)
            response.raise_for_status()
            session_id = response.json()["id"]
            yield sse("session", {"session_id": session_id, "directory": str(path)})
            async with client.stream("GET", "/event", params=params) as events:
                events.raise_for_status()
                # /event 返回响应头时订阅已建立，之后再提交，避免漏掉开头的增量。
                prompt_body = {"parts": [{"type": "text", "text": prompt}]}
                if agent:
                    prompt_body["agent"] = agent
                response = await client.post(
                    f"/session/{session_id}/prompt_async", params=params,
                    json=prompt_body,
                )
                response.raise_for_status()
                data_lines = []
                async for line in events.aiter_lines():
                    if line.startswith("data:"):
                        data_lines.append(line[5:].lstrip())
                    elif not line and data_lines:
                        event = json.loads("\n".join(data_lines))
                        data_lines.clear()
                        properties = event.get("properties", {})
                        if properties.get("sessionID") != session_id:
                            continue
                        kind = event["type"]
                        yield sse(kind, event)
                        if kind == "session.error":
                            return
                        if kind == "session.idle" or (
                            kind == "session.status" and properties["status"]["type"] == "idle"
                        ):
                            finished = True
                            yield sse("done", {"session_id": session_id})
                            return
                yield sse("error", {"message": "OpenCode 事件连接提前关闭"})
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            yield sse("error", {"message": str(exc)})
        finally:
            if session_id and not finished:
                # 断开连接或发生异常时，不让任务继续在后台修改文件。
                with anyio.CancelScope(shield=True):
                    with suppress(httpx.HTTPError, TimeoutError):
                        async with asyncio.timeout(5):
                            await client.post(f"/session/{session_id}/abort", params=params)
