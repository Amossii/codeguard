"""Python Docker 运行环境：模型进程联网，测试/静态检查独立断网，宿主机控制生命周期。"""

import asyncio
import csv
import hashlib
import hmac
import io
import json
import os
import re
from pathlib import Path
import secrets
import tempfile
from time import monotonic
import xml.etree.ElementTree as ET
from urllib.parse import urlsplit

from packaging.requirements import InvalidRequirement, Requirement

import anyio
import httpx

from app.checks import execute
from app.opencode import DEFAULT_OUTPUT_TOKEN_MAX, OpenCode, PROJECT_ROOT
from app.project import snapshot

IMAGE = os.environ.get("CODEGUARD_PYTHON_IMAGE", "codeguard-python:0.5")


# 输入：项目内相对文件；输出：是否为需要保护的已有测试/测试辅助文件。
def is_test(name: str) -> bool:
    file = Path(name)
    return (file.name.startswith("test_") or file.name.endswith("_test.py") or file.name == "conftest.py"
            or bool({"tests", "test"} & set(file.parts[:-1])))


# 输入：项目声明依赖；输出：仅 PEP 508 包名/版本或 wheel URL；阻止显式本地源码构建入口。
def wheel_requirements(text: str) -> list[str]:
    dependencies = []
    for line in text.splitlines():
        line = re.split(r"\s+#", line, maxsplit=1)[0].strip()
        if not line or line.startswith("#"):
            continue
        try:
            requirement = Requirement(line)
        except InvalidRequirement as exc:
            raise ValueError("容器依赖仅支持 PEP 508 声明，不支持 -e/-r、pip 选项或本地源码路径") from exc
        if requirement.url:
            url = urlsplit(requirement.url)
            if url.scheme != "https" or not url.path.endswith(".whl"):
                raise ValueError("直接依赖 URL 仅支持 HTTPS wheel；不执行 sdist/VCS/本地项目构建")
        dependencies.append(line)
    return dependencies


# 输入：字节快照与目标目录；作用：保存真实输入，不跟随符号链接。
def write_snapshot(files: dict[str, bytes], target: Path):
    target.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        file = target / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(content)


# 输入：生成测试目录；输出：仅包含 test_*.py 的快照；禁止用配置/链接绕过固定验收。
def test_snapshot(path: Path) -> dict[str, bytes]:
    files = {}
    for file in sorted(path.rglob("*")):
        if file.is_symlink():
            raise ValueError("生成测试中不允许符号链接")
        if file.is_file():
            if not file.name.startswith("test_") or file.suffix != ".py":
                raise ValueError("生成目录仅允许 test_*.py，不允许修改 pytest 配置或 conftest")
            files[file.relative_to(path).as_posix()] = file.read_bytes()
    return files


# 输入：真实退出码与 XML；输出：测试数量和分类，不把未收集、跳过或错误当通过。
def test_verdict(exit_code: int, xml: Path, mode: str) -> dict:
    if xml.is_symlink() or not xml.is_file():
        return {"passed": False, "status": "missing_report", "tests": 0, "cases": []}
    root = ET.fromstring(xml.read_bytes())
    cases = []
    for case in root.findall(".//testcase"):
        problem = case.find("failure")
        error = case.find("error")
        skipped = case.find("skipped")
        state = "failed" if problem is not None else "error" if error is not None else "skipped" if skipped is not None else "passed"
        node = problem if problem is not None else error if error is not None else skipped
        cases.append({"name": case.get("name"), "class": case.get("classname"), "state": state,
                      "detail": "" if node is None else "".join(node.itertext())})
    counts = {state: sum(case["state"] == state for case in cases) for state in ("passed", "failed", "error", "skipped")}
    absent = mode == "original" and exit_code == 5 and not cases
    passed = exit_code == 0 and bool(cases) and counts["passed"] == len(cases)
    return {"passed": passed, "status": "not_present" if absent else "passed" if passed else "failed",
            "tests": len(cases), "counts": counts, "cases": cases}


class PythonSandbox:
    # 输入：任务、证据目录、原始快照和 OpenCode；状态只属于当前任务，退出后回收全部容器。
    def __init__(self, task_id, folder, baseline, opencode):
        self.task_id, self.folder, self.opencode = task_id, folder, opencode
        self.root = folder / "sandbox"
        self.project = self.root / "project"
        self.draft = self.root / "draft-tests"
        self.frozen = self.root / "frozen-tests"
        self.deps = self.root / "deps"
        self.containers = set()
        self.image = IMAGE
        self.counter = 0
        self.tool_calls = 0
        self.test_files = None
        self.callback_tasks = set()
        self.test_lock = asyncio.Lock()
        self.token = secrets.token_urlsafe(32)
        self.control = tempfile.TemporaryDirectory(prefix="cg-tests-")
        self.socket = Path(self.control.name) / "test.sock"
        self.bridge = None
        self.config = None
        self.auth_file = Path.home() / ".local/share/opencode/auth.json"
        write_snapshot(baseline, self.project)
        for directory in (self.draft, self.frozen, self.deps):
            directory.mkdir(parents=True)

    # 输入：无；作用：确认镜像可用并建立仅支持固定测试动作的 Unix socket 服务。
    async def prepare(self):
        checked = await execute(["docker", "image", "inspect", IMAGE], PROJECT_ROOT)
        if checked["exit_code"]:
            raise RuntimeError("Docker 或 Python 沙箱镜像不可用，请先执行 ./start.sh --install-only：" + checked["stderr"][-1000:])
        image = json.loads(checked["stdout"])[0]
        self.image = image["Id"]
        self.save(self.root / "image.json", {key: image.get(key) for key in ("Id", "RepoTags", "Created")})
        self.bridge = await asyncio.start_unix_server(self._handle_test, str(self.socket), limit=8192)
        self.socket.chmod(0o600)
        requirements = self.project / "requirements.txt"
        if not requirements.exists():
            # 无 requirements 时仅提取声明式依赖，不执行 setup.py 或构建后端。
            import tomllib
            pyproject = self.project / "pyproject.toml"
            dependencies = tomllib.loads(pyproject.read_text()).get("project", {}).get("dependencies", []) if pyproject.exists() else []
            requirements = self.root / "requirements.txt"
            requirements.write_text("\n".join(dependencies) + "\n")
        dependencies = wheel_requirements(requirements.read_text())
        requirements = self.root / "wheel-requirements.txt"
        requirements.write_text("\n".join(dependencies) + "\n")
        if dependencies:
            result = await self.run("dependencies", ["/opt/venv/bin/python", "-I", "-m", "pip", "install",
                "--only-binary=:all:", "--no-compile", "--no-cache-dir", "--target", "/deps/site-packages", "-r", "/run/requirements.txt"],
                extra=[(requirements, "/run/requirements.txt", True)], network="bridge", deps_write=True, timeout=120)
            self.save(self.root / "dependencies.json", result)
            if result["exit_code"]:
                raise RuntimeError("容器依赖准备失败；未执行源码构建，请查看 sandbox/dependencies.json")

    # 输入：JSON 文件与数据；作用：保存本轮实际证据，不写凭据/模型配置。
    @staticmethod
    def save(path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")

    # 输入：宿主机路径、容器路径、只读标记；输出：正确转义逗号的 Docker bind mount。
    @staticmethod
    def mount(source, target, readonly):
        output = io.StringIO()
        csv.writer(output, lineterminator="").writerow(["type=bind", f"src={Path(source).resolve()}", f"dst={target}",
                                                     *(["readonly"] if readonly else [])])
        return output.getvalue()

    # 输入：阶段、命令与挂载；输出：容器名；所有容器使用普通 UID、资源限制和只读根文件系统。
    async def launch(self, phase, command, mounts, network="none", env=None, publish=False):
        self.counter += 1
        name = f"codeguard-{self.task_id[:16]}-{phase}-{self.counter}"
        args = ["docker", "run", "--detach", "--name", name, "--init", "--read-only", "--cap-drop=ALL",
                "--security-opt=no-new-privileges", "--pids-limit=256", "--cpus=2", "--memory=2g", "--memory-swap=2g",
                "--user", f"{os.getuid()}:{os.getgid()}", "--network", network,
                "--tmpfs", "/tmp:rw,nosuid,nodev,size=512m,mode=1777", "--log-driver=local",
                "--log-opt=max-size=10m", "--log-opt=max-file=1", "--log-opt=compress=false", "--env=PYTHONDONTWRITEBYTECODE=1",
                "--env=OMP_NUM_THREADS=1", "--env=OPENBLAS_NUM_THREADS=1"]
        for source, target, readonly in mounts:
            args += ["--mount", self.mount(source, target, readonly)]
        if publish:
            args += ["--publish", "127.0.0.1::4096"]
        for key, value in (env or {}).items():
            args += ["--env", f"{key}={value}"]
        self.containers.add(name)  # 即使 run 被取消，也按预分配名字清理。
        result = await execute([*args, self.image, *command], PROJECT_ROOT)
        if result["exit_code"]:
            raise RuntimeError(f"Docker 启动失败：{result['stderr'][:1500]}")
        return name

    # 输入：本任务容器名；作用：取消时也移除容器，不能只杀 docker CLI 而遗留测试进程。
    async def remove(self, name):
        with anyio.CancelScope(shield=True):
            removed = await execute(["docker", "rm", "--force", name], PROJECT_ROOT, timeout=10)
            if removed["exit_code"] and "No such container" not in removed.get("stderr", ""):
                raise RuntimeError("Docker 容器回收失败：" + name)
            self.containers.discard(name)

    # 输入：固定阶段命令；输出：实际进程状态、日志和 OOM 标记；测试不挂载模型凭据或控制 socket。
    async def run(self, phase, command, extra=None, network="none", deps_write=False, timeout=30, source=None):
        mounts = [(source or self.project, "/workspace/project", True), (self.deps, "/deps", not deps_write), *(extra or [])]
        started = monotonic()
        name = await self.launch(phase, command, mounts, network=network)
        try:
            waited = await execute(["docker", "wait", name], PROJECT_ROOT, timeout=timeout)
            if waited["exit_code"]:
                raise RuntimeError("等待容器失败：" + waited["stderr"])
            logs = await execute(["docker", "logs", name], PROJECT_ROOT)
            state = await execute(["docker", "inspect", "--format", "{{json .State}}", name], PROJECT_ROOT)
            info = json.loads(state["stdout"])
            return {"container": name, "image": self.image, "command": command, "network": network,
                    "exit_code": info["ExitCode"], "oom_killed": info["OOMKilled"],
                    "stdout": logs["stdout"], "stderr": logs["stderr"], "duration_seconds": monotonic() - started,
                    "logs_policy": "Docker local log rotation, max-size=10m, max-file=1, compress=false"}
        finally:
            await self.remove(name)

    # 输入：无；输出：在断网容器中运行原有静态工具的结构化结果。
    async def scan(self):
        raw = await self.run("scan", ["/opt/venv/bin/python", "-I", "/opt/codeguard/scan.py"])
        if raw["exit_code"]:
            raise RuntimeError(f"容器静态检查失败：{raw['stderr']}")
        result = json.loads(raw["stdout"])
        result["container_execution"] = {key: value for key, value in raw.items() if key not in {"stdout", "stderr"}}
        return result

    # 输入：测试目录和证据目录；输出：源代码固定快照上执行的生成测试与原有测试结果。
    async def run_tests(self, generated, evidence):
        async with self.test_lock:
            source = evidence / "project"
            write_snapshot(snapshot(self.project), source)
            tests = test_snapshot(generated)
            if self.test_files is not None and tests != self.test_files:
                raise RuntimeError("冻结测试与原始哈希基准不一致")
            frozen = evidence / "tests"
            frozen.mkdir(parents=True, exist_ok=True)
            write_snapshot(tests, frozen)
            results = {}
            for mode in ("generated", "original"):
                output = evidence / mode
                output.mkdir(parents=True, exist_ok=True)
                raw = await self.run("tests", ["/opt/venv/bin/python", "-I", "/opt/codeguard/run_tests.py", mode],
                    extra=[(frozen, "/workspace/tests", True), (output, "/results", False)], source=source)
                try:
                    verdict = test_verdict(raw["exit_code"], output / "junit.xml", mode)
                except (ET.ParseError, OSError) as exc:
                    verdict = {"passed": False, "status": "invalid_report", "error": str(exc), "tests": 0, "cases": []}
                if raw["oom_killed"]:
                    verdict.update(passed=False, status="oom")
                results[mode] = {**raw, **verdict}
                self.save(output / "result.json", results[mode])
            result = {"passed": results["generated"]["passed"] and
                      (results["original"]["passed"] or results["original"]["status"] == "not_present"),
                      "suites": results, "evidence": str(evidence.relative_to(self.folder)),
                      "test_hashes": {name: hashlib.sha256(content).hexdigest() for name, content in tests.items()}}
            self.save(evidence / "result.json", result)
            return result

    # 输入：无；作用：冻结测试，fixer 后续容器仅挂载这个目录，不挂载草稿目录。
    def freeze(self):
        self.test_files = test_snapshot(self.draft)
        if not self.test_files:
            raise ValueError("测试 Agent 没有生成 test_*.py")
        write_snapshot(self.test_files, self.frozen)

    # 输入：固定动作 HTTP-over-UDS 请求；输出：真实测试摘要；没有任意命令执行接口。
    async def _handle_test(self, reader, writer):
        task = asyncio.current_task()
        self.callback_tasks.add(task)
        status, data = 200, {}
        try:
            headers = (await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 5)).decode("ascii")
            lines = headers.split("\r\n")
            fields = dict(line.split(":", 1) for line in lines[1:] if ":" in line)
            fields = {key.lower(): value.strip() for key, value in fields.items()}
            if lines[0] != "POST /run-tests HTTP/1.1" or fields.get("content-length", "0") != "0":
                raise ValueError("仅接受无参数 POST /run-tests")
            if not hmac.compare_digest(fields.get("authorization", ""), "Bearer " + self.token):
                status, data = 403, {"error": "forbidden"}
            elif self.tool_calls >= 6:
                status, data = 429, {"error": "本任务测试命令调用预算耗尽"}
            else:
                self.tool_calls += 1
                result = await self.run_tests(self.frozen if self.test_files is not None else self.draft,
                                              self.root / "tool-runs" / str(self.tool_calls))
                data = {"passed": result["passed"], "evidence": result["evidence"],
                        "suites": {key: {field: value for field, value in suite.items()
                                  if field in {"exit_code", "status", "tests", "counts", "cases"}}
                                   for key, suite in result["suites"].items()}}
        except asyncio.CancelledError:
            writer.close()
            raise
        except Exception as exc:
            status, data = 400, {"error": f"{type(exc).__name__}: {exc}"}
        finally:
            self.callback_tasks.discard(task)
        try:
            payload = json.dumps(data, ensure_ascii=False).encode()
            writer.write(f"HTTP/1.1 {status} Result\r\nContent-Type: application/json\r\nContent-Length: {len(payload)}\r\nConnection: close\r\n\r\n".encode() + payload)
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    # 输入：角色；输出：容器 OpenCode 客户端；只有固定测试命令可执行，文件写权限由挂载约束。
    async def start_agent(self, role, allowed):
        if self.config is None:
            response = await self.opencode.client.get("/config")
            response.raise_for_status()
            effective = response.json()
            self.config = {key: value for key, value in effective.items()
                           if key in {"model", "small_model", "provider", "enabled_providers", "disabled_providers"}}
        config = dict(self.config)
        permissions = {"*": "deny", "read": "allow", "edit": "allow", "glob": "deny", "grep": "deny"}
        if role != "security-reviewer":
            permissions["bash"] = {"*": "deny", "codeguard-test": "allow"}
        template = {"security-reviewer": "docker-review.md", "test-writer": "docker-test.md", "security-fixer": "docker-fix.md"}[role]
        config.update({"snapshot": False, "plugin": [], "instructions": [], "permission": {"*": "deny"},
                       "agent": {role: {"mode": "primary", "prompt": (PROJECT_ROOT / "prompts" / template).read_text(),
                                        "permission": permissions}}})
        password = secrets.token_urlsafe(24)
        env = {"OPENCODE_CONFIG_CONTENT": json.dumps(config), "OPENCODE_SERVER_PASSWORD": password,
               "CODEGUARD_TEST_TOKEN": self.token,
               "OPENCODE_EXPERIMENTAL_OUTPUT_TOKEN_MAX": os.environ.get(
                   "OPENCODE_EXPERIMENTAL_OUTPUT_TOKEN_MAX", DEFAULT_OUTPUT_TOKEN_MAX)}
        for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GOOGLE_GENERATIVE_AI_API_KEY", "AZURE_OPENAI_API_KEY"):
            if name in os.environ:
                env[name] = os.environ[name]
        mounts = [(self.project, "/workspace/project", True), (self.deps, "/deps", True),
                  (self.socket, "/control/test.sock", True),
                  (self.draft if role == "test-writer" else self.frozen, "/workspace/tests", role != "test-writer")]
        if role == "security-fixer":
            mounts += [(self.project / name, f"/workspace/project/{name}", False) for name in allowed]
        auth = self.auth_file
        if auth is not None and auth.is_file():
            mounts.append((auth, "/run/credentials/auth.json", True))
        name = await self.launch("agent", ["/opt/venv/bin/python", "-I", "/opt/codeguard/start_agent.py"],
                                 mounts, network="bridge", env=env, publish=True)
        backend = OpenCode()
        backend.allow_test_command = True
        try:
            port = await execute(["docker", "port", name, "4096/tcp"], PROJECT_ROOT)
            url = "http://" + port["stdout"].strip()
            backend.client = httpx.AsyncClient(base_url=url, auth=("opencode", password), trust_env=False,
                                               timeout=httpx.Timeout(30, read=None))
            for _ in range(150):
                try:
                    health = await backend.client.get("/global/health", timeout=1)
                    if health.status_code == 200:
                        return name, backend
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(0.2)
            logs = await execute(["docker", "logs", "--tail", "30", name], PROJECT_ROOT)
            raise RuntimeError("容器 OpenCode 未就绪：" + logs["stderr"][-2000:])
        except BaseException:
            await backend.stop()
            await self.remove(name)
            raise

    # 输入：无；作用：关闭固定动作服务，取消未结束的回调，并回收本任务所有容器。
    async def close(self):
        with anyio.CancelScope(shield=True):
            if self.bridge:
                self.bridge.close()
                await self.bridge.wait_closed()
            tasks = list(self.callback_tasks)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            errors = []
            for name in list(self.containers):
                try:
                    await self.remove(name)
                except Exception as exc:
                    errors.append(str(exc))
            self.control.cleanup()
            if errors:
                raise RuntimeError("; ".join(errors))
