"""把 API 的原始 SSE 流转换为终端中可读的进度与代码输出。"""

import difflib
import json
import sys


class Output:
    # 输入：无；状态用于识别 AI 消息、去重文字快照和重复工具状态。
    def __init__(self):
        self.roles = {}
        self.texts = {}
        self.part_types = {}
        self.tools = set()
        self.status = None
        self.failed = False
        self.done = False

    # 输入：SSE 事件名和数据；输出：即时打印中文进度、文字增量或工具修改内容。
    def show(self, kind, data):
        props = data.get("properties", {})
        if kind.startswith("task.") or kind in ("phase.started", "finding.created", "validation.result", "checks.completed", "tests.result"):
            payload = data.get("data", {})
            if kind == "finding.created":
                labels = {"confirmed": "已确认", "unverified": "待验证", "fixed": "已修复并验证",
                          "unresolved": "待修复或复检"}
                print(f"\n[{labels.get(payload['status'], payload['status'])}] "
                      f"{payload['file']}:{payload['line']} {payload['title']}", flush=True)
            elif kind == "tests.result":
                print(f"\n{payload['message']}：{'通过' if payload['result']['passed'] else '未通过'}", flush=True)
                for name, suite in payload["result"]["suites"].items():
                    print(f"  {name}：{suite['status']}；用例 {suite['tests']}；退出码 {suite['exit_code']}", flush=True)
            elif kind == "checks.completed":
                print(f"\n{payload['message']}", flush=True)
                for check in payload.get("checks", []):
                    print(f"  {check['tool']}：{check['status']} {check.get('reason', '')}", flush=True)
            elif kind == "validation.result":
                result = payload["result"]
                passed = sum(case["passed"] for case in result["cases"])
                print(f"\n{payload['message']}：{passed}/{len(result['cases'])} 项通过", flush=True)
                for case in result["cases"]:
                    if not case["passed"]:
                        print(f"  未通过：{case['name']}，实际结果：{case.get('actual', case.get('error'))}", flush=True)
            else:
                print(f"\n{payload.get('message', kind)}", flush=True)
                if payload.get("report_directory"):
                    print(f"证据目录：{payload['report_directory']}", flush=True)
                if kind == "task.completed":
                    labels = {"confirmed": "已确认，尚未修复", "unverified": "待验证",
                              "fixed": "已修复并验证", "unresolved": "待修复或复检"}
                    for item in payload.get("findings", []):
                        print(f"  {item['file']}:{item['line']} → {labels.get(item['status'], item['status'])}", flush=True)
                    print(f"报告：{payload['report']}", flush=True)
                    self.done = True
                elif kind in ("task.failed", "task.stopped"):
                    for gap in payload.get("coverage_gaps", []):
                        print(f"  未覆盖 {gap['tool']}：{gap['reason']}", flush=True)
                    if not payload.get("detection_current", True):
                        print("当前修改尚未完成复检，请查看逐轮证据。", flush=True)
                    print(f"报告：{payload['report']}", flush=True)
                    self.failed = True
        elif kind == "session":
            print(f"工作目录：{data['directory']}\n任务已提交，等待 OpenCode…", flush=True)
        elif kind == "message.updated":
            info = props.get("info", {})
            self.roles[info.get("id")] = info.get("role")
        elif kind == "session.status":
            status = props.get("status", {})
            if status != self.status:
                if status.get("type") == "busy" and self.status is None:
                    print("OpenCode 正在处理需求…", flush=True)
                elif status.get("type") == "retry":
                    print(f"\n正在重试：{status.get('message', '')}", flush=True)
                self.status = status
        elif kind == "message.part.delta" and props.get("field") == "text":
            key = props["partID"]
            delta = props.get("delta", "")
            if self.roles.get(props.get("messageID")) == "assistant" and self.part_types.get(key) == "text":
                self.texts[key] = self.texts.get(key, "") + delta
                print(delta, end="", flush=True)
        elif kind == "message.part.updated":
            part = props.get("part", {})
            self.part_types[part.get("id")] = part.get("type")
            if part.get("type") == "text" and self.roles.get(part.get("messageID")) == "assistant":
                key = part["id"]
                text = part.get("text", "")
                previous = self.texts.get(key, "")
                # 快照可能与之前的增量重复，只输出新增后缀。
                if text.startswith(previous):
                    print(text[len(previous):], end="", flush=True)
                self.texts[key] = text
            elif part.get("type") == "tool":
                self.tool(part)
        elif kind in ("error", "session.error"):
            error = data.get("message") or props.get("error", {})
            print(f"\n执行出错：{json.dumps(error, ensure_ascii=False)}", flush=True)
            self.failed = True
        elif kind == "done":
            print("\n\n本轮执行结束。生成的文件保存在上方工作目录。", flush=True)
            self.done = True

    # 输入：工具事件；输出：工具中文名称、路径、修改内容与执行结果，每个状态只显示一次。
    def tool(self, part):
        state = part.get("state", {})
        status = state.get("status")
        key = (part["id"], status)
        if status not in ("running", "completed", "error") or key in self.tools:
            return
        self.tools.add(key)
        name = part.get("tool", "")
        names = {"write": "写入文件", "edit": "修改文件", "read": "读取文件",
                 "apply_patch": "应用代码补丁", "glob": "查找文件", "grep": "搜索代码",
                 "todowrite": "更新任务清单", "bash": "运行测试命令"}
        inputs = state.get("input", {})
        path = inputs.get("filePath") or inputs.get("path") or ""
        if status == "running":
            print(f"\n\n正在{names.get(name, name)}：{path}", flush=True)
            if name == "bash":
                print(inputs.get("command", ""), flush=True)
            elif name == "write":
                print(inputs.get("content", ""), flush=True)
            elif name == "edit":
                diff = difflib.unified_diff(
                    inputs.get("oldString", "").splitlines(),
                    inputs.get("newString", "").splitlines(),
                    fromfile="修改前", tofile="修改后", lineterm="",
                )
                print("\n".join(diff), flush=True)
            elif name == "apply_patch":
                print(inputs.get("patchText", ""), flush=True)
        elif status == "completed":
            print(f"\n{names.get(name, name)}已完成。", flush=True)
        else:
            print(f"\n工具执行失败：{state.get('error', '')}", flush=True)


# 输入：标准输入中的 SSE 行；输出：可读终端内容；错误或未收到结束事件时返回非零状态。
def main():
    output = Output()
    kind, lines = "", []
    for line in sys.stdin:
        line = line.rstrip("\r\n")
        if line.startswith("event:"):
            kind = line[6:].strip()
        elif line.startswith("data:"):
            lines.append(line[5:].lstrip())
        elif not line and lines:
            output.show(kind, json.loads("\n".join(lines)))
            kind, lines = "", []
        elif line and not line.startswith(":"):
            # HTTP 校验错误可能直接返回 JSON，而不是 SSE。
            print(f"服务返回：{line}", flush=True)
    if not output.done and not output.failed:
        print("\n连接已结束，但未收到任务结束事件。请检查服务状态。", file=sys.stderr)
    return 0 if output.done and not output.failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
