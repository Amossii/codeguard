#!/usr/bin/python3
"""Agent 系统包安装客户端，仅向 root 管理的本地 broker 提交包名。"""
import json
import socket
import sys


# 输入包名；输出实际安装日志和退出码，不提供 root shell。
def main():
    with socket.socket(socket.AF_UNIX) as client:
        client.connect('/run/codeguard/install.sock')
        client.sendall(json.dumps(sys.argv[1:]).encode() + b'\n')
        output = b''
        while chunk := client.recv(65536):
            output += chunk
        result = json.loads(output)
        print(result['output'])
        raise SystemExit(result['exit_code'])

if __name__ == '__main__':
    main()
