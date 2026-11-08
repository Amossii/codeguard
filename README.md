# CodeGuard

使用 uv 管理依赖的 FastAPI 代码检测与修复实验项目，使用 Python 3.12。

当前 v0.6 支持可配置的多项目并发，以及仅提交仓库、自动检测并修复。先分析项目，再按语言调度静态检查，随后执行 LLM 需求、逻辑与安全审查，
并自动进行“检测 → 修复 → 复检”，直到未发现问题、达到预算或修复无变化。
纯 Python 项目现在会由容器 OpenCode 编写并执行 pytest，冻结测试后修复源码，最终验收通过才回写。
C/C++、JavaScript/TypeScript 与混合项目继续静态流程；其他已识别语言保留 LLM 审查并标记静态工具缺口。
并发配置与边界见 [v0.6 说明](docs/v0.6.md)。需求可选的变更见 [v0.5.1 说明](docs/v0.5.1.md)。新流程与权限、验证记录见 [v0.5 说明](docs/v0.5.md)，多语言静态检查设计见 [v0.4 说明](docs/v0.4.md)。

| 项目类型 | Agent 前的静态检查 |
| --- | --- |
| Python | 容器 AST/编译语法检查、Ruff、Bandit；随后生成并运行 pytest |
| C/C++ | Clang、clang-tidy，优先使用编译数据库 |
| JavaScript/TypeScript | 已安装的 ESLint/tsc 与项目配置 |

缺工具、缺构建上下文或文件被配置排除时会记录覆盖缺口，不将其视为完整通过。
配置文件只读。启动脚本会安装 CodeGuard 自己的工具，不自动安装目标项目依赖或执行其构建脚本。

## 自动检测与修复

先在一个终端运行 `./start.sh`，等待服务就绪；另一个终端执行：

```bash
# 将自己的可信项目放在 opencode_tmp/my-project/ 后执行
# 只提供仓库，依据仓库证据检查和修复
./check.sh my-project

# 也可以补充需求与业务约束
./check.sh my-project '描述项目需求和需要遵守的业务约束'

# 可选：最多修复 2 次，总执行预算 300 秒
./check.sh my-project '描述项目需求' 2 300
# 无需求时设置预算
./check.sh my-project '' 2 300
```

Agent 调用共用任务总预算，不另设固定 180 秒限制。测试阶段默认最多修复 3 次、执行预算 7200 秒（2 小时）；每次修改后重新执行完整检测，最多检测 4 次。
终端持续显示轮次、发现和代码修改，报告位于 `artifacts/<task_id>/`。
无变化、预算耗尽或存在未覆盖检查会停止，并返回非零终端退出码。
Python 容器流程失败时原项目不变，候选和生成测试保留在 artifacts；通过后回写源码并导出回归测试。
其他语言的静态流程仍直接修改原项目，不自动回滚。
静态无发现不等于业务测试通过；Python 测试通过也只覆盖实际运行的用例。

也可以直接请求 API（需先启动 OpenCode Server）：

```bash
curl -N --fail-with-body http://127.0.0.1:8000/tasks/run \
  -H 'Content-Type: application/json' \
  -d '{"directory":"my-project","requirement":"描述项目需求","max_rounds":3,"timeout_seconds":7200}'
```

旧参数 `mode`、`verification_profile` 已移除，传入会返回 422，避免静默忽略。
源码与只读配置不再设文件数量或总字节数硬上限；报告记录实际范围统计，文件不会按阈值截断。
继续排除依赖/构建目录并拒绝符号链接。输入范围与工具拆批行为见 [输入范围说明](docs/input-scope.md)。
Clang、clang-tidy、ESLint、tsc 由一键启动脚本准备；目标项目仍需提供有效编译上下文、配置和自身依赖。
当前先支持普通 Python pytest/unittest 项目的容器回归，复杂插件、数据资源与其他语言运行测试尚未通用支持。
仍只处理允许交给模型服务的本地项目，Docker 不等于完整的恶意代码执行防护。
SQL 样例与 `verification/sql_demo.py` 只保留为测试夹具，不由任务流程调用。

## 一键启动

```bash
./start.sh
```

首次执行自动同步 Python 依赖、下载缺失的 Clang/clang-tidy、安装锁定版本的 ESLint/TypeScript；
Node/npm 缺失或过旧时也会自动下载兼容 Node。工具安装在项目内，无需 sudo。
随后构建或复用 Python Docker 镜像；需预先安装 Docker Engine，并让当前用户可以访问 daemon。
后续启动复用已安装工具，验证就绪后启动 FastAPI 和 OpenCode Server，按 `Ctrl+C` 停止两者。

只安装和检查，不启动服务：

```bash
./start.sh --install-only
```

自动安装支持当前 Ubuntu/Debian 环境；仍需预先安装 uv、OpenCode、Docker Engine。
版本、目录、系统前提和真实验证结果见 [工具链安装说明](docs/toolchain.md)。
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
./start.sh --install-only
uv run uvicorn app.main:app --reload
```

安装流程中的 `uv sync --locked` 在项目内创建 `.venv`，按 `uv.lock` 安装 Python 依赖。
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
  tasks.py         # 路由到 Python 容器或多语言静态流程
  python_workflow.py # 生成测试、冻结、修复、验收和回写
  sandbox.py       # Docker 生命周期、固定测试入口与结果判定
  project.py       # 项目、语言、配置与文件范围分析
  detection.py     # 语言工具调度、统一发现与覆盖状态
  native_checks.py # Clang/clang-tidy 与编译上下文
  checks.py        # Python 语法、Bandit 与进程管理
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
因此该旧生成接口不能自行运行测试命令。Python Docker 任务则通过固定 codeguard-test 入口执行测试。
旧接口的工作目录与工具权限不是操作系统沙箱。
验证版只在本机、单个 Uvicorn worker 下使用；不提供重连回放或任务队列。
同一进程一次运行一个生成或检测任务，重复提交返回 409。
任务执行期间修改项目源码触发 `--reload` 会中止 Server 和任务。

接口参考：https://opencode.ai/docs/server/ 。

### 验证

```bash
uv run python -m unittest discover -s tests -v
```

自动化测试使用模拟模型/HTTP 上游、真实 Python 工具、真实 Docker 和多语言诊断，覆盖项目分析、
工具调度、冻结测试、断网与只读挂载、自动循环、回写保护和取消。Docker 测试缺镜像时明确跳过。
自动化测试不调用模型 API；真实 OpenCode 端到端实验单独记录在 v0.5 文档。SQL 固定验收仅在夹具测试中运行。

`requirement` 不是必填项：API 可省略该字段，或传 `null`、空字符串、纯空白；均按无需求处理。有需求时会去掉首尾空白。无需求时使用已有测试、README 和接口契约等仓库证据，修复明确问题，对不确定的业务规则保留说明。README 作为只读审查上下文。

测试阶段时间预算上限为 86400 秒（24 小时）。例如 `./check.sh tqdm '' 3 14400` 为总任务设置 4 小时。OpenCode 的 `OPENCODE_EXPERIMENTAL_OUTPUT_TOKEN_MAX` 默认设为 `2147483647`，解除客户端默认 32000 token 限制；OpenCode 仍按模型声明的输出能力裁剪，模型服务端也可能另有硬上限。可在启动前用同名环境变量覆盖。此设置同时传给宿主和 Docker 中的 Agent，不代表无限 token。

并发默认 8 个任务，可用 `CODEGUARD_MAX_CONCURRENT_TASKS=16 ./start.sh` 调整。多个终端的 `check.sh` 可处理不同项目；同目录或父子目录冲突返回 409，容量满返回 429，均不排队。`GET /tasks` 查看活动任务和剩余容量。并发调度限单服务进程，不能通过多个 Uvicorn worker 或多个实例绕过项目锁。
