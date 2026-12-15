"""把工作流和 OpenCode 工具事件归一化；原始文本只进有界调试日志。"""

import json
from pathlib import PurePosixPath

from app.agent.opencode import sse
from app.reports.artifacts import artifact_path, initialize_artifacts

PHASE_LABELS = {'source': '获取代码', 'execution': 'OpenCode 自主检测修复', 'delivery': 'Git 交付'}


class TaskProgress:
    # 输入持久存储、任务身份和产物目录；状态用于工具去重、日志预算及已确认文件集合。
    def __init__(self, store, task_id, project_id, folder):
        self.store, self.task_id, self.folder = store, task_id, folder
        initialize_artifacts(folder)
        store.create_progress(task_id, project_id)
        self.tools = {}
        self.files = {}
        self.raw_size = 0
        self.raw_truncated = False
        self.root = None
        self.round = 0
        self.phase = None
        self.attempt = 0

    # 输入平台事件；输出 SSE 帧；先事务落盘，再由独立订阅接口读取。
    def emit(self, kind, data):
        row = self.store.publish(self.task_id, kind, data)
        with (artifact_path(self.folder, 'events.jsonl')).open('a') as file:
            file.write(json.dumps(row, ensure_ascii=False) + '\n')
        return sse(kind, row)

    # 输入工作流阶段和状态；输出阶段事件；轮次由后端控制，模型不能修改。
    def set_phase(self, phase, status='running', attempt=0):
        self.phase, self.attempt = phase, attempt
        return self.emit('phase_changed', {'phase': phase, 'label': PHASE_LABELS[phase], 'status': status,
                                           'round': self.round, 'attempt': attempt})

    # 输入角色原始 SSE；只写本地有界日志，不进入公开状态、事件序号或订阅流。
    def raw(self, frame):
        if self.raw_truncated:
            return
        data = (json.dumps({'role': 'codeguard', 'frame': frame}, ensure_ascii=False) + '\n').encode()
        if self.raw_size + len(data) <= 32 * 1024 * 1024:
            with (artifact_path(self.folder, 'raw-opencode.jsonl')).open('ab') as file:
                file.write(data)
            self.raw_size += len(data)
        else:
            self.raw_truncated = True
            with (artifact_path(self.folder, 'raw-opencode.jsonl')).open('ab') as file:
                file.write(b'{"truncated":true,"reason":"raw log budget exceeded"}\n')

    # 输入工具路径；输出 source/tests/build 下完整相对路径；不公开宿主机或容器绝对路径。
    def public_path(self, path):
        if not isinstance(path, str) or not self.root:
            return None
        value = PurePosixPath(path)
        if not value.is_absolute():
            value = PurePosixPath(self.root) / 'source' / value
        parts = []
        for part in value.parts:
            if part == '..':
                if parts:
                    parts.pop()
            elif part != '.':
                parts.append(part)
        value = PurePosixPath(*parts)
        try:
            relative = value.relative_to(self.root)
        except ValueError:
            return None
        if relative.parts and relative.parts[0] in ('source', 'tests', 'build'):
            return relative.as_posix()
        return None

    # 输入原始事件；输出平台工具状态及 bash 命令，文件编辑正文和工具输出不转发。
    def adapt(self, frame):
        self.raw(frame)
        kind = frame.splitlines()[0][7:]
        if kind != 'message.part.updated':
            return []
        event = json.loads(frame.split('data: ', 1)[1])
        part = event.get('properties', {}).get('part', {})
        if part.get('type') != 'tool':
            return []
        state = part.get('state', {})
        status = state.get('status')
        if status not in ('running', 'completed', 'error'):
            return []
        identifier = ':'.join(str(part.get(key, '')) for key in ('sessionID', 'messageID', 'callID', 'id'))
        if not identifier.strip(':') or self.tools.get(identifier) == status:
            return []
        # completed 后收到旧 running 快照也不能恢复已完成工具。
        if self.tools.get(identifier) in ('completed', 'error'):
            return []
        self.tools[identifier] = status
        name = part.get('tool', 'unknown')
        actions = {'read': ('reading', '读取文件'), 'edit': ('editing', '修改文件'),
                   'write': ('writing', '写入文件'), 'apply_patch': ('editing', '应用补丁'),
                   'bash': ('executing', '执行命令'), 'glob': ('searching', '查找文件'),
                   'grep': ('searching', '搜索代码'), 'todowrite': ('planning', '更新任务清单')}
        action, label = actions.get(name, ('working', '执行工具'))
        inputs = state.get('input') or {}
        path = self.public_path(inputs.get('filePath') or inputs.get('path'))
        data = {'operation_id': identifier, 'role': 'codeguard', 'tool': name, 'action': action,
                'file': path, 'status': status, 'display': ('正在' if status == 'running' else '') + label}
        if path:
            data['display'] += ' ' + path
        if name == 'bash' and isinstance(inputs.get('command'), str):
            data['command'] = inputs['command']
            data['display'] += '：' + data['command']
        return [self.emit('tool_started' if status == 'running' else 'tool_finished', data)]

    # 输入无；本次会话回复结束后关闭未完成操作与问题。
    def finish_turn(self):
        for identifier, item in self.store.progress(self.task_id).get('interactions', {}).items():
            if item['status'] in ('pending', 'answered'):
                self.emit('interaction_interrupted', {'interaction_id': identifier})
        for identifier in list(self.tools):
            if self.tools.get(identifier) == 'running':
                self.tools[identifier] = 'interrupted'
                self.emit('tool_finished', {'operation_id': identifier, 'role': 'codeguard', 'status': 'interrupted'})

    # 输入基线、实际候选和命名空间；输出经字节比较确认的变更，恢复原样时移出当前列表。
    def reconcile(self, before, after, namespace='source'):
        current = {}
        for name in sorted(before.keys() | after.keys()):
            if before.get(name) != after.get(name):
                change = 'added' if name not in before else 'deleted' if name not in after else 'modified'
                current[namespace + '/' + name] = change
        previous = {name: change for name, change in self.files.items() if name.startswith(namespace + '/')}
        for name in sorted(previous.keys() | current.keys()):
            if previous.get(name) != current.get(name):
                self.emit('file_changed', {'file': name, 'change': current.get(name, 'restored'), 'round': self.round})
        for name in previous:
            self.files.pop(name, None)
        self.files.update(current)
