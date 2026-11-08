FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    HOME=/tmp/home XDG_CONFIG_HOME=/tmp/config XDG_DATA_HOME=/tmp/data XDG_CACHE_HOME=/tmp/cache \
    PATH=/opt/venv/bin:/usr/local/bin:/usr/bin:/bin
RUN apt-get update && apt-get install -y --no-install-recommends \
    python3 python3-venv ca-certificates git libstdc++6 zlib1g \
    && rm -rf /var/lib/apt/lists/* && python3 -m venv /opt/venv
COPY requirements.txt /opt/codeguard/requirements.txt
RUN /opt/venv/bin/pip install --no-cache-dir -r /opt/codeguard/requirements.txt
COPY opencode /usr/local/bin/opencode
COPY app /opt/codeguard/app
COPY runtime /opt/codeguard
RUN mkdir -p /workspace/project /workspace/tests /deps /results /run/credentials /control /workspace/empty-tests \
    && chmod 555 /workspace /workspace/project /workspace/tests \
    && ln -s /opt/codeguard/run_test_command.py /usr/local/bin/codeguard-test \
    && chmod 555 /opt/codeguard/run_test_command.py
WORKDIR /workspace
USER 1000:1000
CMD ["/opt/venv/bin/python", "-I", "/opt/codeguard/start_agent.py"]
