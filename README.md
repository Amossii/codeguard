# CodeGuard

使用 uv 管理依赖的 FastAPI 代码检测与修复实验项目，使用 Python 3.12。

项目将逐步实现“用户需求 + 代码仓库 → 漏洞检测 → 修复 → 验证”。
系统职责、状态流转和分阶段实施清单见 [设计与实施计划](docs/design.md)。
当前 v0.2 已接入 Prompt、检测/修复 Agent、Bandit 扫描与固定 SQL 样例验收。
完整改动、执行流程和验证结果见 [v0.2 说明](docs/v0.2.md)。

## 检测与修复实验

先在一个终端运行 `./start.sh`，等待服务就绪；另一个终端执行：

```bash
./prepare_demo.sh sql-demo
./check.sh sql-demo '只查询当前用户的订单，名称允许引号，任何输入不能读取他人订单。' repair sql-demo
```

脚本持续显示检测、代码修改和验收结果，最终报告位于 `artifacts/<task_id>/`。
只检测时将 `repair` 换成 `detect`。准备脚本不会覆盖已有目录；再次实验可使用新目录名。
最后一个 `sql-demo` 是专用验收配置，仅适用于示例的函数契约。
其他可信 Python 仓库省略该参数，候选问题会保留为未验证，不自动修复。

## 一键启动

```bash
./start.sh
```

脚本自动同步依赖、启动 FastAPI 并启动 OpenCode Server，按 `Ctrl+C` 停止两者。
默认地址为 http://127.0.0.1:8000，使用 `PORT=8001 ./start.sh` 可更换端口。
启动后在另一个终端提交需求并查看实时事件：

```bash
./request.sh                           # 默认生成二分查找示例
./request.sh binary-search '给已有二分查找函数增加类型注解'
```

第一个参数是 `opencode_tmp/` 下的相对工作目录，第二个参数是需求。
脚本将原始事件转换为中文进度、AI 文字和文件修改内容，并持续即时输出。
`event: session.status` 等协议字段不会直接显示；API 仍返回原始 SSE。
不传参数时使用默认示例。若启动时指定了端口，请使用相同端口：

```bash
PORT=8001 ./request.sh binary-search '实现二分查找'
```

## 安装与启动

在项目根目录执行：

```bash
uv sync --locked
uv run uvicorn app.main:app --reload
```

`uv sync` 在项目内创建 `.venv`，按 `uv.lock` 安装依赖。
`uv run` 使用该环境执行命令，无需手动激活虚拟环境。
`--reload` 用于本地开发，在代码修改后自动重启。

## 接口

- `GET /`：返回欢迎信息。
- `GET /health`：返回 `{"status": "ok"}`，仅表示 HTTP 服务存活。
- `/docs`：交互式 API 文档。
- `/openapi.json`：OpenAPI 接口定义。

启动后访问 http://127.0.0.1:8000/docs，或执行：

```bash
curl http://127.0.0.1:8000/health
```

## 结构与设计

```text
app/
  __init__.py
  main.py          # FastAPI 实例和路由
  opencode.py      # Server、Session 和权限适配
  tasks.py         # 检测、修复、验证和证据保存
  checks.py        # 扫描和固定验收工具
  stream_output.py # 终端实时输出
pyproject.toml     # 项目元数据和直接依赖
uv.lock            # 锁定直接及间接依赖版本，应提交版本控制
.python-version    # Python 版本选择
```

Uvicorn 接收 HTTP 请求，交给 FastAPI 根据路径调用函数，
FastAPI 将普通路由返回的字典序列化为 JSON，生成与检测路由使用 SSE。
`/` 和 `/health` 不保存业务状态；任务流程保存当前占用状态，并将报告写入证据目录。

## 依赖管理

```bash
uv add 包名              # 添加运行依赖，同时更新锁文件和虚拟环境
uv add --dev 包名        # 添加开发依赖
uv remove 包名           # 移除依赖
```

## OpenCode 代码生成（最小验证版）

前提：机器已安装 `opencode`，并配置好可用的模型及凭据。
服务沿用用户配置，单独限制此子进程的工具权限，不改用户配置文件。

先按上文启动 FastAPI，然后启动由本项目管理的 OpenCode Server：

```bash
curl -X POST http://127.0.0.1:8000/opencode/start
```

重复调用复用同一个 Server；应用退出时自动停止它。
OpenCode 从 `opencode_tmp/` 启动，监听本地动态端口。

提交需求并在当前连接持续接收 SSE 事件：

```bash
curl -N --fail-with-body http://127.0.0.1:8000/opencode/run \
  -H 'Content-Type: application/json' \
  -d '{"directory":"binary-search","prompt":"请创建 binary_search.py，实现 Python 二分查找，找到返回索引，否则返回 -1。直接使用文件编辑工具。"}'
```

`-N` 禁用 curl 输出缓冲。实际文件写入 `opencode_tmp/binary-search/`。
再次传入同一个 `directory` 时保留原文件，在原项目上继续修改；
每次请求创建新 Session，不继承上次对话。目录必须是根目录下的相对路径，
绝对路径和越界路径返回 400。未启动 Server 时返回 409。

事件按照发生顺序立即转发：

- `session`：本次 Session ID 和实际目录。
- `message.part.delta`：文字增量，内容在 `properties.delta`。
- `message.part.updated`：文字或工具状态；工具的输入和结果在 `properties.part.state`，可看到写入内容或编辑参数。
- `session.diff`：OpenCode 发布的代码差异。
- `session.status`：运行状态。
- `done`：本轮执行结束，连接随后关闭。
- `session.error` 或 `error`：执行错误，连接随后关闭。

除 `session`、`done` 和 `error` 外，`data` 保留 OpenCode 原始事件 JSON。
这是运行过程的实时事件，不保证每次文件写入都逐字符输出；工具参数、
文件修改和文本会随 OpenCode 发布事件而返回。`done` 表示本轮结束，
是否成功完成需求还需查看工具结果和生成的文件。

### 设计与状态

`app/main.py` 负责请求校验和流式响应；`app/opencode.py` 负责子进程、
工作目录和 OpenCode HTTP 接口。

输入为 `directory` 和 `prompt`；管理器保存 Server 进程和 HTTP 客户端。
每次运行创建 Session，先订阅 SSE，再异步提交需求，过滤并转发该 Session
的事件，直到空闲或错误。客户端断开时请求终止任务；已写入文件不会回滚。
下一次调用复用 Server 和目录文件，但创建新的对话。

当前允许文件读取、搜索和编辑，禁止 shell、子任务、外部目录及其他工具，
因此模型不能自行运行测试命令。工作目录与工具权限不是操作系统沙箱。
验证版只在本机、单个 Uvicorn worker 下使用；不提供重连回放或任务队列。
同一进程一次运行一个生成或检测任务，重复提交返回 409。
任务执行期间修改项目源码触发 `--reload` 会中止 Server 和任务。

接口参考：https://opencode.ai/docs/server/ 。

### 验证

```bash
uv run python -m unittest discover -s tests -v
```

自动化测试使用模拟模型/HTTP 上游与真实扫描和验收工具，覆盖事件转发、
权限参数、检测修复状态与失败场景，不调用真实模型。
