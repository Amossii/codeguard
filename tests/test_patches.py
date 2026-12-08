"""补丁可应用性和发布冲突验证，不依赖模型。"""

import subprocess
import tempfile
import unittest
from pathlib import Path

from app.workspace.patches import write_patch


class PatchTests(unittest.TestCase):
    # 输入无末尾换行的文件；生成的补丁必须能被 git apply 解析并正确应用。
    def test_patch_without_final_newline(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "a.py").write_bytes(b"value = 1")
            write_patch({"a.py": b"value = 1"}, {"a.py": b"value = 2"}, root / "changes.diff")
            subprocess.run(["git", "apply", "changes.diff"], cwd=root, check=True, capture_output=True)
            self.assertEqual((root / "a.py").read_bytes(), b"value = 2")

    # 二进制差异不得输出经替换解码的伪文本补丁。
    def test_binary_patch_is_explicit(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'changes.diff'
            write_patch({'data.bin': b'\x00\xff'}, {'data.bin': b'\x00\xfe'}, output)
            self.assertEqual(output.read_text(), 'Binary files a/data.bin and b/data.bin differ\n')
