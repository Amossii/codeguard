#!/opt/venv/bin/python -I
"""固定测试入口：通过专用 Unix socket 请求 CodeGuard，不接受 shell/路径/命令参数。"""
import http.client
import json
import os
import socket
import sys

if len(sys.argv) != 1:
    raise SystemExit("codeguard-test 不接受参数")
connection = http.client.HTTPConnection("localhost", timeout=120)
connection.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
connection.sock.settimeout(120)
connection.sock.connect("/control/test.sock")
connection.request("POST", "/run-tests", headers={"Authorization": "Bearer " + os.environ["CODEGUARD_TEST_TOKEN"],
                                               "Content-Length": "0"})
response = connection.getresponse()
data = json.loads(response.read())
print(json.dumps(data, ensure_ascii=False, indent=2))
connection.close()
if response.status != 200:
    raise SystemExit(2)
