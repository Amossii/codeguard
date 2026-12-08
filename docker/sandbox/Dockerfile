FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8 \
    HOME=/home/agent XDG_CONFIG_HOME=/home/agent/.cache/codeguard-config XDG_DATA_HOME=/run/codeguard/data XDG_STATE_HOME=/run/codeguard/state \
    XDG_CACHE_HOME=/home/agent/.cache PATH=/opt/environment/bin:/home/agent/.local/bin:/usr/local/bin:/usr/bin:/bin
# Python 仅承载可信启动/结果收集工具；不包含 Python 专用测试框架或检查流程。
# 所有项目共用此镜像；预装 C/C++ 基础工具链，避免任务预算消耗在重复安装上。
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates git curl bash tar gzip xz-utils unzip python3 procps libstdc++6 zlib1g \
    build-essential cmake ninja-build pkg-config libreadline-dev \
    && rm -rf /var/lib/apt/lists/* \
    && ( /usr/sbin/userdel ubuntu 2>/dev/null || true ) \
    && /usr/sbin/useradd --create-home --uid 1000 --shell /bin/bash agent \
    && mkdir -p /workspace /opt/environment /run/codeguard \
    && chown agent:agent /opt/environment
COPY opencode /usr/local/bin/opencode
COPY runtime /opt/codeguard
RUN chmod 755 /opt/codeguard/install.py \
    && ln -s /opt/codeguard/install.py /usr/local/bin/codeguard-install
WORKDIR /workspace
USER agent
CMD ["sleep", "infinity"]
