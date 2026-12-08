"""从临时内存文件加载模型配置/凭据，不将秘密放入容器配置或持久化磁盘。"""
import json
import os
from pathlib import Path


# 输入 root 写入的临时配置；输出容器内 OpenCode 服务进程。
def main():
    runtime = json.loads(Path('/run/codeguard/runtime.json').read_text())
    env = os.environ.copy()
    env.update(runtime['env'])
    env['OPENCODE_CONFIG_CONTENT'] = json.dumps(runtime['config'])
    env['OPENCODE_SERVER_PASSWORD'] = runtime['password']
    env['OPENCODE_DISABLE_PROJECT_CONFIG'] = 'true'
    for key in ('HOME', 'XDG_CONFIG_HOME', 'XDG_DATA_HOME', 'XDG_CACHE_HOME', 'XDG_STATE_HOME'):
        Path(env[key]).mkdir(parents=True, exist_ok=True)
    auth = runtime.get('auth')
    if auth:
        target = Path(env['XDG_DATA_HOME']) / 'opencode/auth.json'
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(auth))
        target.chmod(0o600)
    os.execvpe('/usr/local/bin/opencode', ['opencode', 'serve', '--hostname', '0.0.0.0', '--port', '4096'], env)

if __name__ == '__main__':
    main()
