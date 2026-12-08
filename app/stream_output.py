"""只展示 CodeGuard 的结构化进度；不解释或打印 OpenCode 原始正文。"""

import argparse
import json
import sys

import httpx


class Output:
    # 输入无；保存已显示的当前操作及终态，终端退出码区分检测结果与交付失败。
    def __init__(self, answer_question=None):
        self.answer_question = answer_question
        self.last_operation = None
        self.failed = False
        self.done = False

    # 输入平台事件和完整数据；输出简短中文阶段、操作、变更与最终结果，忽略未知原始事件。
    def show(self, kind, event):
        data = event.get('data', {})
        if kind == 'task_status':
            print(data.get('message', data['status']), flush=True)
        elif kind == 'interaction_requested':
            print('等待用户回答：' + data['interaction_id'], flush=True)
            for question in data['questions']:
                print(question['question'], flush=True)
                for index, option in enumerate(question['options'], 1):
                    print(f"  {index}. {option['label']} — {option.get('description', '')}", flush=True)
                if question['allow_custom']:
                    print('  自定义：输入 c，再输入完整文本', flush=True)
            if self.answer_question:
                self.answer_question(data)
            else:
                print('请通过任务回答 API 提交答案。', flush=True)
        elif kind == 'interaction_resolved':
            print('答案已回传，继续执行。', flush=True)
        elif kind == 'phase_changed':
            labels = {'running': '进行中', 'completed': '完成', 'failed': '失败', 'skipped': '未执行'}
            suffix = f" · 第 {data['round']} 轮" if data.get('round') else ''
            print(f"[{labels.get(data['status'], data['status'])}] {data['label']}{suffix}", flush=True)
        elif kind == 'tool_started':
            display = data.get('display', '正在执行操作')
            if display != self.last_operation:
                print('  ' + display, flush=True)
                self.last_operation = display
        elif kind == 'tool_finished':
            if data.get('status') == 'error':
                print('  本次操作失败，OpenCode 将根据上下文继续处理', flush=True)
            self.last_operation = None
        elif kind == 'file_changed':
            label = {'added': '新增', 'modified': '修改', 'deleted': '删除', 'restored': '已恢复原样'}[data['change']]
            print(f"  文件{label}：{data['file']}", flush=True)
        elif kind == 'finding_updated':
            findings = data['findings']
            print(f"  缺陷记录：{len(findings)} 项，详情见任务快照和报告", flush=True)
        elif kind == 'validation_result':
            print(f"  环境：{data['environment']}；静态检查：{data['static']}；测试：{data['tests']}", flush=True)
        elif kind == 'delivery_updated':
            print(f"  Git 交付：{data['status']}；分支：{data.get('pushed_branch', data.get('branch', ''))}", flush=True)
        elif kind == 'task_completed':
            self.done = True
            attention = data.get('attention') or {}
            self.failed = data['status'] != 'completed' or attention.get('required', False)
            print(f"任务结束：{data['status']}（{data.get('reason', '')}）", flush=True)
            if attention.get('required'):
                print('需要处理：' + attention.get('message', attention.get('reason', '请检查报告')), flush=True)
            summary_url = data.get('summary_markdown_url') or data.get('summary_url')
            if summary_url:
                print('简洁报告：' + summary_url, flush=True)
            if data.get('report_url'):
                print(('完整报告：' if summary_url else '报告：') + data['report_url'], flush=True)
            if not data.get('detection_current', True):
                print('当前候选尚未完成复检。', flush=True)


# 输入公开问题；从控制终端读取答案，SSE 的 stdin 保留给事件流；无终端时仍可从 API 回答。
def terminal_answer(base_url, task_id, interaction):
    try:
        terminal = open('/dev/tty')  # noqa: SIM115 — 下方 with 负责关闭；这里只捕获打开失败。
    except OSError:
        print('当前没有交互终端，请通过回答 API 提交答案。', flush=True)
        return
    answers = []
    with terminal:
        for question in interaction['questions']:
            while True:
                sys.stderr.write(question['question'] + '\n请选择编号' + ('，或 c 自定义' if question['allow_custom'] else '') + '：')
                sys.stderr.flush()
                line = terminal.readline()
                if not line:
                    return
                choice = line.strip()
                if choice.lower() == 'c' and question['allow_custom']:
                    sys.stderr.write('输入自定义答案（单行）：')
                    sys.stderr.flush()
                    text = terminal.readline().strip()
                    if 0 < len(text) <= 20000:
                        answers.append({'custom_text': text})
                        break
                elif choice.isdigit() and 1 <= int(choice) <= len(question['options']):
                    answers.append({'option_id': int(choice) - 1})
                    break
                sys.stderr.write('输入无效，请重新输入。\n')
    try:
        with httpx.Client(base_url=base_url, trust_env=False, timeout=30) as client:
            response = client.post(f"/tasks/{task_id}/interactions/{interaction['interaction_id']}/reply",
                                   json={'answers': answers})
            response.raise_for_status()
    except httpx.HTTPError as exc:
        print(f'答案提交失败，请查询任务后通过 API 重试：{exc}', file=sys.stderr)


# 输入 SSE 行迭代器；解析完整帧并交给展示器，支持 stdin 和 HTTP 重连共用。
def consume(lines, output):
    kind, data_lines = '', []
    for line in lines:
        line = line.rstrip('\r\n')
        if line.startswith('event:'):
            kind = line[6:].strip()
        elif line.startswith('data:'):
            data_lines.append(line[5:].lstrip())
        elif not line and data_lines:
            output.show(kind, json.loads('\n'.join(data_lines)))
            kind, data_lines = '', []
        elif line and not line.startswith((':', 'id:', 'retry:')):
            print('服务返回：' + line, flush=True)


# 输入 CLI 参数与 stdin SSE；可选 HTTP 重连先恢复待答问题，再从快照版本订阅。
def main(argv=()):
    parser = argparse.ArgumentParser()
    parser.add_argument('--interactive', action='store_true')
    parser.add_argument('--base-url', default='http://127.0.0.1:8001')
    parser.add_argument('--task-id')
    parser.add_argument('--follow', action='store_true', help='恢复快照并继续订阅已有任务')
    args = parser.parse_args(argv)
    if (args.interactive or args.follow) and not args.task_id:
        parser.error('--interactive / --follow 需要 --task-id')
    output = Output((lambda data: terminal_answer(args.base_url, args.task_id, data)) if args.interactive else None)
    if args.follow:
        with httpx.Client(base_url=args.base_url, trust_env=False, timeout=httpx.Timeout(30, read=None)) as client:
            response = client.get('/tasks/' + args.task_id)
            response.raise_for_status()
            current = response.json()
            for item in current.get('interactions', {}).values():
                if item['status'] == 'pending':
                    output.show('interaction_requested', {'data': item})
            if current.get('result'):
                output.show('task_completed', {'data': current['result']})
            else:
                with client.stream('GET', f'/tasks/{args.task_id}/events', params={'after': current['version']}) as events:
                    events.raise_for_status()
                    consume(events.iter_lines(), output)
    else:
        consume(sys.stdin, output)
    if not output.done:
        print('订阅已断开；后台任务不会因此取消。可通过 task_id 查询或重新订阅。', file=sys.stderr)
    return 0 if output.done and not output.failed else 1


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
