"""确认终端过滤 reasoning，文本增量和完整快照不会重复输出。"""

from contextlib import redirect_stdout
from io import StringIO
import unittest

from app.stream_output import Output


class OutputTests(unittest.TestCase):
    # 输入：reasoning 与正常文字增量；输出：只含一份可读文字。
    def test_reasoning_is_not_printed_as_response_text(self):
        output = Output()
        stream = StringIO()
        with redirect_stdout(stream):
            output.show("message.updated", {"properties": {"info": {"id": "m", "role": "assistant"}}})
            for kind, key, delta in [("reasoning", "r", "hidden"), ("text", "t", "hello")]:
                output.show("message.part.updated", {"properties": {"part": {"id": key, "messageID": "m", "type": kind, "text": ""}}})
                output.show("message.part.delta", {"properties": {"partID": key, "messageID": "m", "field": "text", "delta": delta}})
                output.show("message.part.updated", {"properties": {"part": {"id": key, "messageID": "m", "type": kind, "text": delta}}})
        self.assertEqual(stream.getvalue(), "hello")
