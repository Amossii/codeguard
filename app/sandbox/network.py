"""内部 Docker 网络的 HTTP 代理：只放行配置的下载/模型域名，拒绝私网与任意端口。"""

import asyncio
import base64
import fnmatch
import ipaddress
import os
import socket
from urllib.parse import urlsplit

DEFAULT_HOSTS = "api.deepseek.com,api.openai.com,api.anthropic.com,generativelanguage.googleapis.com,*.ubuntu.com,*.debian.org,pypi.org,files.pythonhosted.org,registry.npmjs.org,nodejs.org,github.com,*.githubusercontent.com,*.githubassets.com,repo.maven.apache.org,services.gradle.org,downloads.gradle.org,static.rust-lang.org,index.crates.io,static.crates.io"


class EgressProxy:
    # 输入监听网关地址和允许域名；状态是受控代理监听器及活动连接。
    def __init__(self, host, allowed=None):
        self.host = host
        self.allowed = (allowed or os.environ.get("CODEGUARD_EGRESS_HOSTS", DEFAULT_HOSTS)).split(',')
        self.upstream_proxy = os.environ.get("CODEGUARD_UPSTREAM_PROXY", os.environ.get("HTTPS_PROXY", os.environ.get("https_proxy", "")))
        self.server = None
        self.connections = set()

    # 输入目标域名和端口；输出经过白名单和 DNS/IP 校验的地址，防止 DNS 指向私网。
    async def resolve(self, host, port):
        if port not in (80, 443) or not any(fnmatch.fnmatchcase(host.lower(), pattern.strip().lower()) for pattern in self.allowed):
            raise ValueError("网络目标不在允许列表")
        addresses = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
        if not addresses:
            raise ValueError('网络目标无法解析')
        for item in addresses:
            address = item[4][0]
            if not ipaddress.ip_address(address).is_global:
                raise ValueError("禁止代理访问本机/私网地址")
        return addresses[0][4][0]

    # 输入无；输出代理 URL，绑定 Docker 专用网关而非公网地址。
    async def start(self):
        self.server = await asyncio.start_server(self.handle, self.host, 0, limit=65536)
        return f"http://{self.host}:{self.server.sockets[0].getsockname()[1]}"

    # 输入已校验域名/IP；输出受控连接，可经宿主机配置的企业代理转发，容器不能修改上游。
    async def open_upstream(self, host, address, port):
        if not self.upstream_proxy:
            return await asyncio.wait_for(asyncio.open_connection(address, port), 15)
        proxy = urlsplit(self.upstream_proxy)
        if proxy.scheme != 'http' or not proxy.hostname:
            raise ValueError('上游仅支持 HTTP CONNECT 代理')
        reader, writer = await asyncio.wait_for(asyncio.open_connection(proxy.hostname, proxy.port or 80), 15)
        try:
            auth = ''
            if proxy.username:
                token = base64.b64encode((proxy.username + ':' + (proxy.password or '')).encode()).decode()
                auth = 'Proxy-Authorization: Basic ' + token + '\r\n'
            writer.write((f'CONNECT {host}:{port} HTTP/1.1\r\nHost: {host}:{port}\r\n' + auth + '\r\n').encode())
            await writer.drain()
            response = await asyncio.wait_for(reader.readuntil(b'\r\n\r\n'), 15)
            if response.split(b' ', 2)[1] != b'200':
                raise ValueError('上游代理拒绝连接')
            return reader, writer
        except BaseException:
            writer.close()
            raise

    # 输入连接；作用是转发 CONNECT 或绝对 HTTP 请求，连接有空闲超时和头大小限制。
    async def handle(self, reader, writer):
        self.connections.add(writer)
        upstream = None
        try:
            header = await asyncio.wait_for(reader.readuntil(b'\r\n\r\n'), 15)
            first, *headers = header.decode('latin1').split('\r\n')
            method, target, version = first.split(' ', 2)
            if method == 'CONNECT':
                host, port_text = target.rsplit(':', 1)
                port = int(port_text)
            else:
                parsed = urlsplit(target)
                if parsed.scheme != 'http' or parsed.username or parsed.password:
                    raise ValueError('仅支持 HTTP 或 HTTPS CONNECT')
                host, port = parsed.hostname, parsed.port or 80
            address = await self.resolve(host, port)
            remote, upstream = await self.open_upstream(host, address, port)
            if method == 'CONNECT':
                writer.write(b'HTTP/1.1 200 Connection Established\r\n\r\n')
            else:
                clean = [line for line in headers if line and not line.lower().startswith(('proxy-', 'connection:'))]
                path = parsed.path or '/'
                if parsed.query:
                    path += '?' + parsed.query
                upstream.write((f'{method} {path} {version}\r\n' + '\r\n'.join(clean) + '\r\nConnection: close\r\n\r\n').encode('latin1'))
                await upstream.drain()
            await writer.drain()

            # 输入读端与写端；作用是以有界缓冲转发，空闲连接自动结束。
            async def pipe(source, destination):
                while data := await asyncio.wait_for(source.read(65536), 180):
                    destination.write(data)
                    await destination.drain()
                destination.close()
            await asyncio.gather(pipe(reader, upstream), pipe(remote, writer))
        except (ValueError, OSError, TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            if not writer.is_closing():
                writer.write(b'HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n')
        finally:
            writer.close()
            if upstream:
                upstream.close()
            self.connections.discard(writer)

    # 输入无；作用是退出时关闭代理和活动连接，容器磁盘不受影响。
    async def close(self):
        if self.server:
            self.server.close()
            await self.server.wait_closed()
        for writer in list(self.connections):
            writer.close()
