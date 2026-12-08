"""项目身份、容器映射和任务记录；SQLite 落盘，文件锁覆盖整个任务生命周期。"""

import fcntl
import hashlib
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from app.agent.interactions import validate_answers
from app.agent.opencode import PROJECT_ROOT
from app.workflow.scheduling import AdmissionError

TERMINAL_STATUSES = {'completed', 'stopped', 'failed', 'cancelled', 'interrupted'}

STATE_ROOT = Path(os.environ.get("CODEGUARD_STATE_DIR", PROJECT_ROOT / ".codeguard"))


# 输入无；输出 UTC 时间字符串，用于持久化生命周期事件。
def now():
    return datetime.now(UTC).isoformat()


# 输入仓库地址或本地稳定标识；输出稳定项目 ID，不以临时工作副本目录命名。
def project_identity(repository_url=None, project_key=None, directory=None):
    identity = repository_url.rstrip("/").removesuffix(".git") if repository_url else project_key or str(Path(directory).resolve())
    return hashlib.sha256(identity.encode()).hexdigest()[:32], identity


class StateStore:
    # 输入状态目录；输出 SQLite 项目表和任务表，保存历史而非内存缓存。
    def __init__(self, root=STATE_ROOT):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "locks").mkdir(exist_ok=True)
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS task_progress (task_id TEXT PRIMARY KEY, snapshot TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS task_events (
                    task_id TEXT NOT NULL, sequence INTEGER NOT NULL, event TEXT NOT NULL,
                    PRIMARY KEY(task_id, sequence));
                CREATE TABLE IF NOT EXISTS projects (
                    project_id TEXT PRIMARY KEY, identity TEXT NOT NULL, repository_url TEXT,
                    container_id TEXT, container_name TEXT, status TEXT NOT NULL DEFAULT 'new',
                    environment_status TEXT NOT NULL DEFAULT 'unknown', last_task TEXT,
                    last_used TEXT, generation INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS recoveries (project_id TEXT, container_id TEXT, reason TEXT, time TEXT);
                CREATE TABLE IF NOT EXISTS tasks (
                    task_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, state TEXT NOT NULL,
                    report TEXT, started TEXT NOT NULL, finished TEXT);
            """)

    # 输入无；输出独立连接，避免跨线程共享连接及事务。
    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.root / "projects.sqlite3", timeout=20)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    # 输入无；输出非敏感模型设置，None 表示继承宿主机 OpenCode 配置。
    def model_settings(self):
        with self.connect() as db:
            row = db.execute("SELECT value FROM settings WHERE name='model'").fetchone()
        return json.loads(row[0]) if row else None

    # 输入非敏感设置或 None；原子替换默认选择，None 清除覆盖。
    def set_model_settings(self, value):
        with self.connect() as db:
            if value is None:
                db.execute("DELETE FROM settings WHERE name='model'")
            else:
                db.execute("INSERT INTO settings VALUES('model',?) ON CONFLICT(name) DO UPDATE SET value=excluded.value",
                           (json.dumps(value, ensure_ascii=False),))

    # 输入项目身份；输出现有或新增的持久化项目记录。
    def register(self, project_id, identity, repository_url=None):
        with self.connect() as db:
            db.execute("INSERT OR IGNORE INTO projects(project_id,identity,repository_url) VALUES(?,?,?)",
                       (project_id, identity, repository_url))
        return self.get(project_id)

    # 输入项目 ID；输出项目记录，未知项目返回 None。
    def get(self, project_id):
        with self.connect() as db:
            row = db.execute("SELECT * FROM projects WHERE project_id=?", (project_id,)).fetchone()
        return dict(row) if row else None

    # 输入无；输出全部项目，不含凭据。
    def projects(self):
        with self.connect() as db:
            return [dict(row) for row in db.execute("SELECT * FROM projects ORDER BY last_used DESC")]

    # 输入项目 ID 和生命周期字段；作用是显式持久化状态变化。
    def update(self, project_id, **fields):
        allowed = {"container_id", "container_name", "status", "environment_status", "last_task", "last_used", "generation"}
        if not fields or not fields.keys() <= allowed:
            raise ValueError("非法项目状态字段")
        with self.connect() as db:
            db.execute("UPDATE projects SET " + ",".join(key + "=?" for key in fields) + " WHERE project_id=?",
                       [*fields.values(), project_id])

    # 输入项目 ID；输出任务 ID，包含创建后尚未进入工作流的快照。
    def project_tasks(self, project_id):
        with self.connect() as db:
            return [row[0] for row in db.execute(
                "SELECT task_id FROM tasks WHERE project_id=? UNION "
                "SELECT task_id FROM task_progress WHERE json_extract(snapshot, '$.project_id')=?",
                (project_id, project_id))]

    # 输入项目 ID；作用是事务内删除项目、任务、快照、事件和恢复记录；调用方持有项目锁。
    def delete_project(self, project_id):
        task_ids = self.project_tasks(project_id)
        with self.connect() as db:
            for task_id in task_ids:
                db.execute('DELETE FROM task_events WHERE task_id=?', (task_id,))
                db.execute('DELETE FROM task_progress WHERE task_id=?', (task_id,))
            db.execute('DELETE FROM tasks WHERE project_id=?', (project_id,))
            db.execute('DELETE FROM recoveries WHERE project_id=?', (project_id,))
            db.execute('DELETE FROM projects WHERE project_id=?', (project_id,))

    # 输入任务、状态和可选报告位置；未提供报告时保留已有路径，避免状态兜底写入清空产物。
    def task(self, task_id, project_id, state, report=None):
        with self.connect() as db:
            db.execute("""INSERT INTO tasks VALUES(?,?,?,?,?,?) ON CONFLICT(task_id) DO UPDATE SET
                          state=excluded.state,report=COALESCE(excluded.report,tasks.report),finished=excluded.finished""",
                       (task_id, project_id, state, report, now(), None if state == "running" else now()))
        self.update(project_id, last_task=task_id, last_used=now())

    # 输入项目 ID；输出跨进程非阻塞锁；进程退出由内核释放，不依赖过期时间猜测。
    @contextmanager
    def lock(self, project_id):
        with (self.root / "locks" / (project_id + ".lock")).open("a") as file:
            try:
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise AdmissionError("project_busy", 409, "该项目正在执行任务或生命周期操作") from exc
            try:
                yield
            finally:
                fcntl.flock(file, fcntl.LOCK_UN)

    # 输入项目 ID；作用是在取得项目锁后把崩溃服务遗留的 running 标记为 interrupted。
    def interrupt_stale_tasks(self, project_id):
        with self.connect() as db:
            rows = db.execute("SELECT task_id FROM tasks WHERE project_id=? AND state='running'", (project_id,)).fetchall()
        for row in rows:
            current = self.progress(row['task_id'])
            status = current['status'] if current and current['status'] in TERMINAL_STATUSES else 'interrupted'
            if current and current['status'] not in TERMINAL_STATUSES:
                self.publish(row['task_id'], 'task_completed', {
                    'status': 'interrupted', 'reason': 'service_restarted',
                    'attention': {'required': True, 'reason': '服务重启，任务已中断；请检查已有产物后重新提交'}})
            with self.connect() as db:
                db.execute('UPDATE tasks SET state=?,finished=? WHERE task_id=?', (status, now(), row['task_id']))

    # 输入任务身份；输出初始快照；与事件表共同持久化任务进度。
    def create_progress(self, task_id, project_id, model=None):
        value = {'task_id': task_id, 'project_id': project_id, 'status': 'accepted', 'phase': None,
                 'round': 0, 'version': 0, 'phases': [], 'active_operations': {}, 'changed_files': {},
                 'findings': [], 'verification': {}, 'delivery': {}, 'attention': None,
                 'result': None, 'interactions': {}, 'updated_at': now(), 'model': model}
        with self.connect() as db:
            db.execute('INSERT OR IGNORE INTO task_progress VALUES(?,?)',
                       (task_id, json.dumps(value, ensure_ascii=False)))
        return self.progress(task_id)

    # 输入任务 ID；输出持久化快照，未知任务为 None，HTTP 查询不依赖活跃进程内存。
    def progress(self, task_id):
        with self.connect() as db:
            row = db.execute('SELECT snapshot FROM task_progress WHERE task_id=?', (task_id,)).fetchone()
        return json.loads(row['snapshot']) if row else None

    # 输入标准事件；输出带单调序号的事件；事件和快照在同一写事务内更新，落盘先于通知。
    def publish(self, task_id, kind, data):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT snapshot FROM task_progress WHERE task_id=?', (task_id,)).fetchone()
            if row is None:
                raise ValueError('任务状态不存在')
            value = json.loads(row['snapshot'])
            # 终态一经发布就冻结，禁止晚到的工具事件把完成任务恢复为运行中。
            if value['status'] in TERMINAL_STATUSES:
                raise ValueError('任务已结束')
            interactions = value.setdefault('interactions', {})
            if kind == 'interaction_requested':
                identifier = data['interaction_id']
                if identifier in interactions:
                    raise ValueError('问题已存在')
                interactions[identifier] = {**data, 'status': 'pending'}
                value['status'] = 'waiting_input'
            elif kind == 'interaction_answered':
                interaction = interactions.get(data['interaction_id'])
                if not interaction or interaction['status'] != 'pending':
                    raise ValueError('问题不存在或已回答')
                data = {**data, 'answers': validate_answers(interaction, data['answers'])}
                interaction.update(status='answered', answers=data['answers'])
            elif kind in ('interaction_resolved', 'interaction_interrupted'):
                interaction = interactions[data['interaction_id']]
                if kind == 'interaction_resolved' and interaction['status'] != 'answered':
                    raise ValueError('问题尚未回答')
                interaction['status'] = 'resolved' if kind == 'interaction_resolved' else 'interrupted'
                if all(item['status'] in ('resolved', 'interrupted') for item in interactions.values()):
                    value['status'] = 'running'
            version = value['version'] + 1
            event = {'type': kind, 'task_id': task_id, 'sequence': version, 'time': now(), 'data': data}
            value.update(version=version, updated_at=event['time'])
            if kind == 'task_status':
                value['status'] = data['status']
            elif kind == 'phase_changed':
                key = (data['phase'], data.get('round', 0), data.get('attempt', 0))
                phases = value['phases']
                index = next((i for i, item in enumerate(phases)
                              if (item['phase'], item.get('round', 0), item.get('attempt', 0)) == key), None)
                if index is None:
                    phases.append(data)
                else:
                    phases[index] = data
                value.update(phase=data['phase'], round=data.get('round', 0))
            elif kind == 'tool_started':
                value['active_operations'][data['operation_id']] = data
            elif kind == 'tool_finished':
                value['active_operations'].pop(data['operation_id'], None)
            elif kind == 'file_changed':
                if data['change'] == 'restored':
                    value['changed_files'].pop(data['file'], None)
                else:
                    value['changed_files'][data['file']] = data
            elif kind == 'finding_updated':
                value['findings'] = data['findings']
            elif kind == 'validation_result':
                value['verification'] = data
            elif kind == 'delivery_updated':
                value['delivery'] = data
            elif kind == 'attention_required':
                value['attention'] = data
            elif kind == 'task_completed':
                value.update(status=data['status'], result=data, active_operations={})
                for interaction in interactions.values():
                    if interaction['status'] in ('pending', 'answered'):
                        interaction['status'] = 'interrupted'
                if data.get('attention'):
                    value['attention'] = data['attention']
                for phase in value['phases']:
                    if phase['status'] == 'running':
                        phase['status'] = 'completed' if data['status'] == 'completed' else data['status']
            db.execute('INSERT INTO task_events VALUES(?,?,?)',
                       (task_id, version, json.dumps(event, ensure_ascii=False)))
            db.execute('UPDATE task_progress SET snapshot=? WHERE task_id=?',
                       (json.dumps(value, ensure_ascii=False), task_id))
        return event

    # 输入任务和已消费序号；输出有界、有序事件页，可用于 SSE 重连，不读取原始模型日志。
    def events(self, task_id, after=0, limit=200):
        with self.connect() as db:
            rows = db.execute('SELECT event FROM task_events WHERE task_id=? AND sequence>? ORDER BY sequence LIMIT ?',
                              (task_id, after, limit)).fetchall()
        return [json.loads(row['event']) for row in rows]
