"""受控 CLI 调用；宿主机仅执行 Git 管理，项目构建与测试在 Docker 中执行。"""

import asyncio
from time import monotonic


# 输入固定 argv、可选 stdin 和超时；输出真实退出码与有界日志；取消时杀死 CLI。
async def command(argv, data=None, timeout=60, limit=4 * 1024 * 1024):
    started = monotonic()
    process = await asyncio.create_subprocess_exec(*argv, stdin=asyncio.subprocess.PIPE if data is not None else asyncio.subprocess.DEVNULL,
                                                   stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    # 输入流；输出有界字节，超出预算立即停止而非耗尽后端内存。
    async def read(stream):
        chunks, total = [], 0
        while chunk := await stream.read(65536):
            total += len(chunk)
            if total > limit:
                raise RuntimeError("命令输出超出日志预算")
            chunks.append(chunk)
        return b''.join(chunks)
    # 输入 stdin 字节；作用是异步传输源码/配置，不将秘密放入命令行。
    async def feed():
        if data is not None:
            process.stdin.write(data)
            await process.stdin.drain()
            process.stdin.close()
    try:
        async with asyncio.timeout(timeout):
            stdout, stderr, _ = await asyncio.gather(read(process.stdout), read(process.stderr), feed())
            await process.wait()
    except BaseException:
        if process.returncode is None:
            process.kill()
        await process.wait()
        raise
    return {"exit_code": process.returncode, "stdout": stdout.decode(errors='replace'),
            "stderr": stderr.decode(errors='replace'), "duration_seconds": round(monotonic() - started, 6)}


# 输入 Docker argv 和执行参数；输出成功结果，失败保留诊断，不暴露 stdin 凭据。
async def docker(*args, **kwargs):
    result = await command(['docker', *map(str, args)], **kwargs)
    if result['exit_code']:
        raise RuntimeError(f"Docker {args[0]} 失败：{result['stderr'][-2000:]}")
    return result
