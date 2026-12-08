"""连接容器内 OpenCode，通过 Session API 转发任务 SSE；不在宿主机启动 Agent。"""

import asyncio
import json
from contextlib import suppress
from pathlib import Path

import anyio
import httpx

WORKSPACE_ROOT = Path(__file__).resolve().parents[2] / "opencode_tmp"
PROJECT_ROOT = WORKSPACE_ROOT.parent
# OpenCode 1.19.5 默认另限 32000；使用很高的客户端上限，由模型能力上限裁剪。
DEFAULT_OUTPUT_TOKEN_MAX = "2147483647"


# 输入：事件名和 JSON 数据；输出：一个完整 SSE 帧。
def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


# 输入：角色原始结果；输出：最终 JSON；严格读取单个 JSON 对象，格式错误交回原会话补正。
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
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("角色最终回复必须为 JSON 对象")  # noqa: TRY004 — JSON 合法但结构不满足报告协议。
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
    """持有单个项目容器的 HTTP 客户端；独立 Session 转发事件。"""

    # 输入：无；初始化尚未启动的状态。
    def __init__(self):
        self.client = None
        self.url = None

    # 输入远端 URL 与临时密码；输出已就绪 HTTP 客户端，不创建宿主机进程。
    async def connect(self, url, password):
        self.url = url
        self.client = httpx.AsyncClient(base_url=url, auth=("opencode", password), trust_env=False,
                                       limits=httpx.Limits(max_connections=None), timeout=httpx.Timeout(30, read=None))
        for _ in range(150):
            try:
                response = await self.client.get("/global/health", timeout=1)
                if response.status_code == 200:
                    return url
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.2)
        raise RuntimeError("容器内 OpenCode 未在 30 秒内就绪")

    # 输入无；作用是关闭后端连接；容器生命周期由 SandboxManager 管理。
    async def stop(self):
        if self.client:
            await self.client.aclose()
            self.client = None

    # 输入：目录、需求；输出：SSE 帧；先订阅事件，再异步提交，直到任务空闲或错误。
    async def run(self, path: Path, prompt: str, *, interactive=False, session_id=None):
        client = self.client
        params = {"directory": str(path)}
        finished = False
        try:
            if session_id is None:
                location = await client.get('/path', params=params)
                location.raise_for_status()
                worktree = Path(location.json()['worktree'])
                relative = path.relative_to(worktree).as_posix()
                body = {'title': prompt[:80], 'permission': [
                    {'permission': 'edit', 'pattern': '*', 'action': 'deny'},
                    {'permission': 'read', 'pattern': '*', 'action': 'allow'},
                    {'permission': 'question', 'pattern': '*', 'action': 'allow' if interactive else 'deny'},
                    {'permission': 'edit', 'pattern': '*' if relative == '.' else relative + '/*', 'action': 'allow'}]}
                response = await client.post("/session", params=params, json=body)
                response.raise_for_status()
                session_id = response.json()["id"]
            yield sse("session", {"session_id": session_id, "directory": str(path)})
            async with client.stream("GET", "/event", params=params) as events:
                events.raise_for_status()
                # /event 返回响应头时订阅已建立，之后再提交，避免漏掉开头的增量。
                prompt_body = {"parts": [{"type": "text", "text": prompt}]}
                prompt_body["agent"] = "codeguard"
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
                        owner = (properties.get("sessionID") or properties.get("part", {}).get("sessionID")
                                 or properties.get("info", {}).get("sessionID"))
                        if owner != session_id:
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
