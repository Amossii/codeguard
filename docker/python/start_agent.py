"""启动受管 OpenCode；只复制授权模型凭据到容器临时目录，不输出凭据。"""
import os
from pathlib import Path
import shutil

for name in ("HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME"):
    Path(os.environ[name]).mkdir(parents=True, exist_ok=True)
auth = Path("/run/credentials/auth.json")
if auth.exists():
    target = Path(os.environ["XDG_DATA_HOME"]) / "opencode" / "auth.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(auth, target)
    target.chmod(0o600)
os.execv("/usr/local/bin/opencode", ["opencode", "serve", "--hostname", "0.0.0.0", "--port", "4096"])
