"""任务准入的容量、路径冲突和并行竞争测试，不调用模型。"""

import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from app.workflow.scheduling import AdmissionError, TaskRegistry


class SchedulingTests(unittest.TestCase):
    # 输入：测试环境；状态：独立目录，避免依赖真实仓库或全局占位。
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    # 输入：无；作用：清理路径别名和临时目录。
    def tearDown(self):
        self.temp.cleanup()

    # 自定义上限高于默认 8，名额耗尽后明确拒绝，释放一个只补回一个。
    def test_configured_capacity_and_idempotent_release(self):
        with patch.dict(os.environ, {"CODEGUARD_MAX_CONCURRENT_TASKS": "12"}):
            registry = TaskRegistry()
        ids = [registry.reserve(self.root / str(i)) for i in range(12)]
        self.assertEqual(len(set(ids)), 12)
        with self.assertRaises(AdmissionError) as error:
            registry.reserve(self.root / "extra")
        self.assertEqual(error.exception.status_code, 429)
        self.assertEqual(error.exception.code, "capacity_full")
        registry.release(ids[0])
        registry.release(ids[0])
        registry.reserve(self.root / "extra")
        self.assertEqual(registry.status()["active_count"], 12)
        registry.release("unknown")
        self.assertEqual(registry.status()["available_slots"], 0)

    # 同路径、父子路径、.. 与符号链接别名均冲突，名字相似的兄弟目录可以并发。
    def test_overlapping_real_paths(self):
        registry = TaskRegistry(8)
        project = self.root / "repo"
        project.mkdir()
        alias = self.root / "alias"
        alias.symlink_to(project, target_is_directory=True)
        task_id = registry.reserve(project)
        for path in [project, project / "src", self.root, alias, project / "src/.."]:
            with self.subTest(path=path), self.assertRaises(AdmissionError) as error:
                registry.reserve(path)
            self.assertEqual(error.exception.code, "project_busy")
            self.assertIn(task_id, str(error.exception))
        registry.reserve(self.root / "repo-other", "generate")
        registry.release(task_id)
        registry.reserve(project / "src")
        with self.assertRaises(AdmissionError):
            registry.reserve(project)

    # 多线程同时抢占不超卖，状态接口返回副本而不是内部可变记录。
    def test_atomic_admission_under_contention(self):
        registry = TaskRegistry(16)
        def admit(index):
            try:
                return registry.reserve(self.root / str(index))
            except AdmissionError:
                return None
        with ThreadPoolExecutor(max_workers=32) as workers:
            admitted = list(workers.map(admit, range(100)))
        self.assertEqual(sum(task is not None for task in admitted), 16)
        status = registry.status()
        status["tasks"][0]["directory"] = "/tampered"
        self.assertNotEqual(registry.status()["tasks"][0]["directory"], "/tampered")

    # 非法配置不静默回落默认值；直接构造和环境变量两条入口一致。
    def test_invalid_configuration(self):
        for value in [0, -1, True, 1.5]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                TaskRegistry(value)
        for value in ["0", "-2", "abc", "1.5", ""]:
            with patch.dict(os.environ, {"CODEGUARD_MAX_CONCURRENT_TASKS": value}), self.assertRaises(ValueError):
                TaskRegistry()
