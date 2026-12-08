"""收集 OpenCode 的真实 Shell 工具结果；不在后端执行项目命令。"""

import json


# 输入原始工具帧及调用映射；更新已完成 bash 调用，退出码来自工具元数据而非模型最终文本。
def collect_command(frame, calls):
    if not frame.startswith('event: message.part.updated\n'):
        return
    event = json.loads(frame.split('data: ', 1)[1])
    part = event.get('properties', {}).get('part', {})
    state = part.get('state') or {}
    if part.get('type') != 'tool' or part.get('tool') != 'bash' or state.get('status') not in ('completed', 'error'):
        return
    identifier = part.get('callID') or part.get('id')
    inputs, metadata = state.get('input') or {}, state.get('metadata') or {}
    if not identifier or not isinstance(inputs.get('command'), str):
        return
    exit_code = metadata.get('exit')
    if not isinstance(exit_code, int) or isinstance(exit_code, bool):
        exit_code = None
    output = str(state.get('output') or metadata.get('output') or state.get('error') or '')
    calls[identifier] = {'call_id': identifier, 'command': inputs['command'], 'cwd': inputs.get('workdir'),
                         'exit_code': exit_code, 'output': output[:262144],
                         'output_truncated': bool(metadata.get('truncated')) or len(output) > 262144,
                         'tool_status': state['status']}
