# CodeGuard

基于 OpenCode 的多语言代码检测与修复服务。每个项目绑定一个持久化 Docker 容器；OpenCode 在容器中探索项目、准备最小运行环境、定位缺陷和修复候选。同一个 OpenCode 会话自主控制环境准备、审查、测试设计、修复与复检，并负责工程结论。后端只负责项目身份、互斥、容器、预算、取消、按报告续跑、工具日志留档及报告与 Diff。

设计思想、检测修复流程与主要模块见 [技术概述](docs/technical-overview.md)。 应用代码按职责分组，目录与各模块用途见 [app/README.md](app/README.md)。

目录用途、已删除的旧工具链与实验中间产物见[项目清理记录](docs/project-cleanup-2026-12-08.md)。

源码仓库不包含本地 `verification/`、`humaneval/`、`sample/`、`docs/` 和个人测试入口。下文涉及这些路径的演示或实验命令，需要另行准备对应文件；默认单元测试不依赖它们。

## 启动

宿主机需要 Linux、Docker Engine、uv、可执行的 OpenCode 和已配置的模型。当前用户需能访问 Docker daemon。模型配置默认读取 `~/.config/opencode/opencode.jsonc`，认证默认读取 `~/.local/share/opencode/auth.json`；不启动宿主机 OpenCode Server。

```bash
./start.sh                 # 同步后端依赖、构建通用镜像、启动 FastAPI
./start.sh --background    # 准备依赖和镜像，确认就绪后转入后台
./start.sh --install-only  # 只准备依赖和镜像
./stop.sh                  # 在另一终端正常关闭服务
# PORT=8002 ./stop.sh       # 自定义端口时与启动配置一致
```

后台启动日志追加到 `.codeguard/logs/server-<端口>.log`，例如 `tail -f .codeguard/logs/server-8001.log`；关闭终端后服务继续运行，使用 `./stop.sh` 正常停止。启动失败返回非零并提示日志位置。`--background` 与 `--install-only` 不能同时使用；后台模式不提供开机自启或崩溃自动重启。

本机专用的启动环境变量可以放入 `.codeguard/start.env`，`start.sh` 会在启动前加载。该文件是本机可信的 Shell 配置，已被 Git 忽略；共享仓库不写死个人 SSH key 路径。也可直接在启动前导出 `CODEGUARD_SSH_KEY` 等变量。

默认监听 `127.0.0.1:8001`，接口文档 http://127.0.0.1:8001/docs 。按 Ctrl+C 或运行 `./stop.sh` 停止服务；项目容器及其磁盘保留。启动脚本在同步依赖和构建镜像前检查端口占用，并显示 Docker 容器/监听信息；端口冲突时可用 `PORT=8002 ./start.sh`，关闭也使用 `PORT=8002 ./stop.sh`。关闭脚本只匹配当前项目目录和指定端口的服务，发送 SIGTERM 并默认等待 60 秒，触发任务中断、产物保存及容器清理；可用 `./stop.sh --timeout 120` 延长等待，超时不强杀。所有语言项目共用一个通用镜像，不按语言识别和分配镜像。镜像包含 Ubuntu、OpenCode、Git、Shell、下载解包工具、用于可信控制脚本的 Python，以及 C/C++ 基础开发依赖：`build-essential`（GCC、G++、make 和基础开发头文件）、`cmake`、`ninja-build`、`pkg-config`、`libreadline-dev`。不预装语言专用测试框架；其他运行时和项目特有依赖仍由 Agent 按需准备。

修改镜像后可运行 `./scripts/build-sandbox.sh` 单独重建，默认标签仍为 `codeguard-sandbox:1`。新建项目容器使用新镜像；已有持久化项目容器继续使用创建时的环境，停止后重启也不会自动更新。验证新镜像时应使用新的项目身份，避免复用旧容器。

## 本地项目

```bash
./check.sh ./sample/shop-demo
./check.sh /absolute/path/to/project '描述需求和业务约束' 2 600
```

第一个参数仅表示实际路径，相对于调用时的当前目录解析；不存在则报错，不自动查找工作区同名目录。脚本每次复制到 `opencode_tmp/<name>-run-<随机后缀>/`，并用原始目录的真实路径作为 `project_key`，所以新的代码副本仍复用同一项目容器。原始目录保持不变。

默认最多修复 3 次，总预算 7200 秒。本地输入只输出独立候选与补丁，不自动覆盖原工程；二进制差异明确标注，精确字节保存在 candidate 中；副本、任务分支、Diff 和报告均保留。

## API

本地输入使用工作区内的相对目录，并建议提供稳定 `project_key`；省略时以该工作区目录的真实路径生成身份。

```bash
curl http://127.0.0.1:8001/tasks \
  -H 'Content-Type: application/json' \
  -d '{"directory":"my-copy","project_key":"my-project","requirement":"保留已有接口","max_rounds":2,"timeout_seconds":600}'
```

远程仓库支持 SSH key 认证，也兼容公开 HTTPS 地址。Git 操作在宿主机执行，检测、依赖安装和测试在 Docker 中执行，SSH key 不传入容器。

先为运行服务的用户配置 SSH key，并通过可信渠道核验 Git 服务器指纹、加入 `~/.ssh/known_hosts`。服务使用非交互模式且严格校验主机指纹；加密私钥需要预先加载到服务可用的 ssh-agent。

```bash
export CODEGUARD_REPOS_DIR=/home/henry/codeguard-repos
export CODEGUARD_SSH_KEY=/home/henry/.ssh/id_ed25519
./start.sh
```

目录由服务自动创建，每个项目存放在 `<CODEGUARD_REPOS_DIR>/<project_id>/`。未配置根目录时使用 `~/codeguard-repos`；未指定 key 时使用宿主机 SSH 默认配置/agent。需要宿主机安装 Git 和 SSH 客户端，并具有目标仓库写权限。

```bash
curl http://127.0.0.1:8001/tasks \
  -H 'Content-Type: application/json' \
  -d '{"repository_url":"git@github.com:owner/repository.git","base_branch":"master","delivery":"branch"}'
```

也可以直接使用 `check.sh`，脚本只发送请求，clone/fetch 由后端完成：

```bash
./check.sh git@github.com:owner/repository.git
./check.sh git@github.com:owner/repository.git --base-branch master --delivery main
./check.sh git@github.com:owner/repository.git '修复订单问题' 2 600 --delivery branch
./check.sh git@github.com:owner/repository.git --delivery patch
```

`directory` 与 `repository_url` 必须且只能提供一个。`base_branch` 可省略，省略时识别远程默认分支，并非固定假设为 master。支持 `git@host:owner/repo.git`、`ssh://git@host:2222/owner/repo.git` 和无嵌入凭据的 HTTPS 地址。

| delivery | 行为 |
| --- | --- |
| `branch`（默认） | 验证通过后 commit，push 到 `codeguard/<task_id>` |
| `main` | 验证通过后 commit，快进合并到 `base_branch`，push 该分支 |
| `patch` | 只保留候选、Diff 和报告，不写回宿主机源码、不提交推送 |

首次 clone，后续 fetch；每次从远程目标分支最新提交新建修复分支，历史修复分支保留。同仓库任务串行；已有未提交修改时拒绝任务，不 reset/clean。每次只从远程目标分支开始，不自动接续上一次未合并的修复分支。

OpenCode 返回结构化报告；后端仅校验格式并读取状态，不独立判断修复质量、检查覆盖率或需求实现。工程结论来自 OpenCode，真实工具调用另存 `tool-calls.json`，供人工追溯，后端不将两者自动关联为验证证明。

报告包含整体结果、环境与静态/测试状态、所有问题（含已修复项）、覆盖限制、需求检查及修改说明。Agent 在 `required_checks` 中声明本次必需检查；存在未通过的必需检查、未完成审查或未解决问题/需求，且仍有预算时，后端在**同一个 session**追加消息继续；`coverage_gaps` 只展示覆盖限制，不自动要求追加 Sanitizer、模糊测试等可选工作；环境和测试汇总状态不独立触发续跑。明确需要外部介入则停止。同报告和源码连续两次无变化则以 `no_progress` 停止，格式连续三次错误以 `invalid_report` 停止。`max_rounds` 作为会话内修复轮数约束传给 Agent；后端不再逐轮计算修复次数，硬上限是任务总秒数。

远程交付沿用 `branch/main/patch`。仅报告无未解决项且任务 completed 时，后端执行配置的交付；这是依据 Agent 报告的门槛，不是后端对代码正确性的保证。推送失败记录在 `git.status`，不会覆盖 Agent 报告。原仓库脏工作区拒绝覆盖，目标分支变化拒绝自动合并或强推。

本次源码副本允许 OpenCode 新增、删除或修改源码、配置和测试，不再按阶段冻结测试或限制为已定位文件。Agent 必须解释测试修改、不得弱化断言来伪造通过，最终修改后重新验证。此规则由提示词约束，后端不审核测试语义；原始本地目录保持不变。输入和候选仍受普通文件、路径及传输大小边界限制，容器网络、权限和预算仍由后端控制。

任务创建立即返回 `202` 和 `task_id`、`status_url`、`events_url`。任务由后端独立执行，关闭网页、断开 SSE 或停止 `check.sh` 的订阅都不会取消任务。

```bash
# 将下面 ID 替换为 POST /tasks 返回的 task_id
task_id=0123456789abcdef0123456789abcdef
curl "http://127.0.0.1:8001/tasks/$task_id"
curl -N "http://127.0.0.1:8001/tasks/$task_id/events"
# 先获取快照，再从快照 version 后补发；也支持 Last-Event-ID 请求头
curl -N "http://127.0.0.1:8001/tasks/$task_id/events?after=12"
# 只有显式取消才停止后台任务
curl -X POST "http://127.0.0.1:8001/tasks/$task_id/cancel"
```

- `POST /tasks`：创建独立后台任务；容量满返回 429，同项目忙返回 409，第一版不设置排队队列。
- `GET /tasks`：当前进程活跃任务/容量。
- `GET /tasks/{task_id}`：持久化快照，包含阶段、轮次、当前操作集合、已修改文件、缺陷、验证、Git 交付、人工处理提示和版本号。
- `GET /tasks/{task_id}/events`：仅发送平台结构化事件，支持 `after` / `Last-Event-ID`，SSE `id` 与快照版本同源。负数或超过当前版本的位置返回 400，应重新获取快照。
- `POST /tasks/{task_id}/cancel`：幂等请求取消，清理完成后进入 cancelled；重复取消不会打断产物收集。
- `GET /projects`、`GET /projects/{project_id}`：持久化项目、真实容器状态、OpenCode 状态、环境状态、最近任务和使用时间。
- `POST /projects/{project_id}/start`、`.../stop`：启动/停止原容器；任务期间拒绝生命周期操作。
- `DELETE /projects/{project_id}`：永久删除项目及其全部任务记录、快照、事件、报告、补丁等 `artifacts/<task_id>` 产物、宿主机托管 Git 副本，以及所有带该项目标签的容器（包括历史恢复容器）和匿名卷。容器中的源码、依赖、缓存与中间结果随之删除。保留共用镜像、网络、用户传入的本地源码目录（包括脚本准备的输入副本）及远程仓库；已推送的分支不受影响。项目忙碌时返回 `409`，不存在时返回 `404`；清理失败返回 `500`，保留数据库记录供重试，已经删除的资源不会恢复。成功返回 `200` 和删除的容器 ID、任务数量。项目锁文件保留以保证并发锁始终使用同一 inode。

```bash
curl -X DELETE http://127.0.0.1:8000/projects/<project_id>
```

- `GET /tasks/{task_id}/report.json`、`report.md`、`summary.json`、`summary.md`、`changes.diff`：获取已保存产物。

简洁报告用于日常查看，只列文件、行号、问题标题和修复状态：

```text
GET /tasks/<task_id>/summary.md     简洁 Markdown 报告
GET /tasks/<task_id>/summary.json   简洁 JSON 报告
```

状态为“已修复 / 未修复 / 待验证”。只有当前源码复检与实际验证通过，并有修改或回归证据才标已修复；尚未修复或当前仍发现的问题标未修复；已尝试修复但验证不足标待验证。JSON 的 `fixed` 分别为 true / false / null，`detection_current` 表示当前候选是否完成检测。跨轮次的同一位置、类型和标题去重，不合并不同位置的问题；空列表在检测未完成时不表示检查通过。

修复状态描述候选代码，不代表 Git 已推送；提交、推送和错误详情仍看完整报告。新任务会保存两份简洁报告，终端优先显示简洁报告链接并保留完整报告入口。

旧 `POST /tasks/run` 已删除，调用方需迁移至创建任务与订阅两个步骤。`check.sh` 已迁移，打印任务 ID 和查询地址，只显示阶段、当前操作、文件变化与结果。

对外事件包括 `task_status`、`phase_changed`、`tool_started`、`tool_finished`、`file_changed`、`finding_updated`、`validation_result`、`delivery_updated`、`task_completed`。所有终态均使用 `task_completed`，具体状态为 completed/stopped/failed/cancelled/interrupted；不能把工具完成或 OpenCode 会话 idle 当成任务成功。执行命令通过 command 字段及 display 展示，包含环境、检测、修复和验证 Agent 的实际 bash 命令；文件编辑正文、工具输出、模型正文和 Diff 不进入状态事件。

后端只展示源码准备、自主执行、交付等生命周期阶段，不推测 Agent 当前业务阶段。工具状态来自真实事件；最终收集时依据快照差异更新文件列表，恢复原样的文件从变更列表移除。

SQLite 在同一事务里保存事件和最新快照，先落盘再供订阅读取。重连可获取版本 V 的快照后订阅 `after=V`，无需依赖 OpenCode 自身事件重放。慢订阅不会阻塞后台工作流，空闲连接有 SSE 心跳。

正常关闭服务会停止任务并保留产物，状态为 interrupted；异常退出后启动对账将遗留任务标记 interrupted，不自动续跑。需要人工处理时显示 attention 原因，处理后重新提交；默认自动模式不等待输入；开启 `interactive` 后支持业务提问与回答后继续执行（见下文）。原始 OpenCode 日志仅保存在后台 `raw-opencode.jsonl`，每任务最多约 32MiB，超限写入截断标记；默认订阅不提供原始日志。

旧 `/opencode/start`、`/opencode/run` 和 Python 专用 Docker 路径已删除。

## 执行与报告

```text
项目身份 → 项目锁 → 创建/恢复持久容器 → 源码副本
  → 同一 OpenCode 会话自主检测、准备环境、测试、修改与复检
  → 结构化报告：格式错误则要求补正，未解决项则在预算内同会话续跑
  → 按最终报告执行远程交付 → 保存候选、Diff 和报告 → 停止并保留容器
```

统一行为约定见 `prompts/workflow.md`。环境失败时由 OpenCode 自主尝试恢复、选择可运行的静态检查并说明无法验证的范围，后端不固定执行顺序。终端显示真实工具活动和整体执行状态，不把模型描述的业务阶段当作后端已验证的阶段。

`report.json` 中 `assessment_source=opencode`，`agent_report` 保存最新合法报告；`summary.json/md` 直接展示 Agent 的问题状态。会话超时、取消或执行异常时，旧报告保留，但 `detection_current=false`，已修复项在摘要中显示待验证。`completed` 表示 Agent 报告满足完成条件，不保证代码没有其他缺陷。

结果位于 `artifacts/<task_id>/`：`baseline/`、`candidate/`、`changes.diff`、`agent-turn-*.json`、`tool-calls.json`、`events.jsonl`、`raw-opencode.jsonl`、`report.json/md`、`summary.json/md`。不再转换旧版报告；已保存产物仍可直接下载。

磁盘统计失败最多连续重试 5 次；恢复后清零计数，真实超限或持续无法监管时停止容器。收集候选、冻结目录、停止容器和生成报告分别记录异常，尽量保留其他产物。总预算耗尽或取消会终止当前 OpenCode 调用；服务重启仍将未完成任务标记 interrupted，不自动恢复会话。

## 持久化与恢复

`.codeguard/projects.sqlite3` 保存项目/容器映射、环境状态、任务历史与恢复记录；`.codeguard/locks/` 使用 Linux 文件锁。同项目跨进程互斥，进程崩溃由内核释放锁。服务启动会对账 Docker inspect，取得空闲项目锁后停止上次遗留进程、标记中断任务。停止容器下次重新启动，正常任务不删除容器；消失的容器重建；无法启动或 Dead 的旧容器保留，创建新一代容器并记录恢复信息。

依赖安装在容器可写层，容器被外部删除后不能自动恢复这些依赖，Agent 会重新准备。请备份状态目录，并避免手动删除仍需复用的项目容器。不同项目不共享依赖目录。


## 模型配置接口

`GET /settings/model` 会展开继承的 OpenCode 模型、API 地址和凭据可用标记；不再将未设置覆盖配置等同于没有模型。

新增 `POST /settings/model/test` 用一次小型生成请求测试当前默认模型；可传入与 `PUT /settings/model` 相同的 JSON 临时测试其他配置，不保存、不创建修复任务。每次调用可能产生少量模型费用，不用于周期性存活探测。

```bash
curl -s -X POST http://127.0.0.1:8001/settings/model/test-current
```

`POST /settings/model/test-current` 不接受请求体，适合在 Swagger 中直接测试当前模型。使用 `/settings/model/test` 测试当前配置时应清空请求体，不能提交 Swagger 自动生成的 `"string"` 示例；测试临时配置时须填写真实地址和模型名。

返回 `source`、`model_name`、`base_url`、`api_type`、`reachable`、`available`、`http_status`、`latency_ms`、`error`。`reachable=true` 表示收到 HTTP 响应（也可能来自网关），`available=true` 还要求成功状态和非空模型文本；401、402、429 等分别返回认证、余额、限流错误码，不透传上游正文或凭据。测试失败的结果仍返回 HTTP 200，调用方应检查这两个布尔字段；配置无法解析返回 400，受控出口未就绪返回 503。

测试从后端经过现有受控出口执行，限制公网及 80/443、禁止跟随重定向，总时限 30 秒。它验证模型文本请求，不验证容器内 OpenCode SDK、流式输出或工具调用。继承 OpenCode 配置时支持显式模型和可解析的 API Key Provider；无法确定模型、未知协议或 OAuth 凭据时明确报错，不猜测当前模型。`/health` 仍仅用于后端存活检查。


通过 `GET /settings/model` 查看默认配置，`PUT /settings/model` 修改，`DELETE /settings/model` 清除覆盖并恢复继承宿主机 OpenCode 配置。设置保存在 `.codeguard/projects.sqlite3`，重启后保留；数据库只保存环境变量名，不保存密钥。

先把密钥放进**启动后端服务的环境**，再启动服务。服务已启动后，在另一个终端执行 `export` 不会改变现有后端进程的环境。

```bash
export RELAY_API_KEY='你的密钥'
./start.sh
```

配置官方服务或第三方中转，例如：

```bash
curl -X PUT http://127.0.0.1:8000/settings/model \
  -H 'Content-Type: application/json' \
  -d '{"base_url":"https://relay.example.com/v1","model_name":"your-model-name","env_key":"RELAY_API_KEY","api_type":"openai-compatible"}'
```

- `base_url` 是服务 API 根地址，不是完整的 `/chat/completions` 或 `/responses` 地址；是否包含 `/v1` 以服务商说明为准。
- `model_name` 必须与服务商支持的名称一致，允许包含 `/`。内部 Provider 标识由后端生成。
- `env_key` 是后端环境变量名，不是密钥值；不存在或为空时配置保存及任务提交返回 `400`。
- `api_type` 默认 `openai-compatible`（Chat Completions），还支持 `openai-responses`（Responses）和 `anthropic`（Messages）。协议选择错误时即使模型名称正确也无法调用。
- 中转域名在容器连接时加入当前服务进程的出口允许列表；仍限制公网目标和 80/443 端口，当前不支持直接访问内网、自部署 localhost 服务或其他端口。不要使用容器内的 `localhost` 指代宿主机。

`GET`/`PUT` 返回 `source`、`settings` 和 `credential_configured`；后者仅说明变量存在，不代表连接、额度、流式响应或工具调用已验证。配置保存不会调用付费模型或检查远端可用性。接口不返回密钥。

`POST /tasks` 可通过可选的 `model` 对象提供相同四个字段，只覆盖本次任务。优先级为：任务配置 → CodeGuard 默认配置 → 宿主机 OpenCode 配置。未配置默认覆盖时保留原有行为。

任务接收时固定一份配置和凭据快照，后续阶段及重连使用同一份；修改默认配置只影响后续任务。自定义配置的主模型、辅助模型均使用指定模型。任务状态和报告的 `model` 字段记录非敏感的选择配置；该字段表示请求选择，并非远端实际执行模型的证明。凭据快照只保留在执行进程内存和容器 tmpfs 中。

服务默认地址为 `127.0.0.1:8000`；若自定义端口，请替换示例中的端口。接口可在 `/docs` 中查看和调用。

协议映射遵循 [OpenCode V1 自定义 Provider 文档](https://opencode.ai/v1/docs/providers/)。可运行 `uv run python -m verification.model_protocol_probe`，用当前已安装的 OpenCode 和本地拒绝服务检查三种协议的实际请求路径、模型名和虚构认证。探测故意返回 400，不调用付费模型，也不代表远端生成、流式响应或工具调用已通过验收。


## 隔离与配置

Agent 默认 UID 1000，无 privileged、无宿主机目录挂载、无 Docker Socket。少量能力仅供后端通过 `docker exec --user 0` 运行可信管理脚本；普通 Agent 不拥有 root shell。可信 root 管理命令使用固定系统 PATH、禁用用户 Python 导入路径和 Git 全局配置，防止用户安装的同名工具进入管理链路。

系统包仅通过 `codeguard-install 包名...` 请求 root 安装服务，服务验证包名、使用固定 apt 仓库和参数，每任务最多 6 次请求，整个自主会话执行期间开放，任务收尾关闭。需要特殊系统配置时应提供可信定制镜像，而不是给 Agent 放开任意 root 命令。

Docker 使用 internal 网络；后端通过专用网桥 IP 连接 OpenCode，不发布公网端口。外网 HTTP/HTTPS 下载经后端代理，按域名白名单及端口 80/443 放行，拒绝私网 DNS 结果。自定义模型服务或下载源需显式配置允许域名；内网模型端点目前被拒绝。

模型配置、服务密码和认证文件只注入 `/run/codeguard` 的 tmpfs，容器停止即消失，不写入 Docker 环境配置或项目 SQLite。配置只选择模型/provider 相关字段，关闭仓库级配置与外部指令自动加载；OpenCode 相关设置参见[官方 CLI 文档](https://opencode.ai/v1/docs/cli/)。OpenCode 自身 SDK 缓存留在容器磁盘，后端注入的模型配置和认证仍仅保存在临时文件/进程环境中。同一 Agent 进程必须能使用模型凭据，因此这不是面向恶意代码的凭据隔离边界。

| 环境变量 | 默认值/作用 |
| --- | --- |
| `PORT` | `8001` |
| `CODEGUARD_MAX_CONCURRENT_TASKS` | `8`，单服务进程容量，超额返回 429，同项目返回 409 |
| `CODEGUARD_REPOS_DIR` | `~/codeguard-repos`，宿主机目标仓库根目录 |
| `CODEGUARD_SSH_KEY` | 可选宿主机 SSH 私钥路径；不设置则使用 SSH 默认配置/agent |
| `CODEGUARD_STATE_DIR` | `.codeguard`，映射与锁目录 |
| `CODEGUARD_SANDBOX_IMAGE` | `codeguard-sandbox:1` |
| `CODEGUARD_NETWORK` | `codeguard-internal`，必须为受管理 internal 网络 |
| `CODEGUARD_CPUS` / `CODEGUARD_MEMORY` / `CODEGUARD_PIDS` | `2` / `2g` / `256` |
| `CODEGUARD_CONTROL_TMPFS_MB` | `128`，凭据与临时会话内存目录容量；OpenCode SDK 包缓存另存容器磁盘，不含后端注入凭据 |
| `CODEGUARD_DISK_LIMIT_MB` | `8192`，每 2 秒检查可写层，超限停止容器 |
| `CODEGUARD_STORAGE_SIZE` | 可选存储驱动硬配额；驱动不支持时创建失败，不静默忽略 |
| `CODEGUARD_VALIDATION_ATTEMPTS` | `2`，范围 1–5；OpenCode 验证遇到环境/工具证据问题时的尝试次数，仍受任务总预算约束 |
| `CODEGUARD_ENV_ATTEMPTS` | `2`，范围 1–5；另受环境超时与任务总预算限制 |
| `CODEGUARD_UPSTREAM_PROXY` | 可选 HTTP CONNECT 上游代理，默认沿用宿主机 HTTPS_PROXY；仍执行域名/IP 白名单校验 |
| `CODEGUARD_ENV_TIMEOUT_SECONDS` | `600`；实际单次上限取该值与总预算的 40% / 尝试次数中的较小值，为失败降级留出预算 |
| `CODEGUARD_EGRESS_HOSTS` | 完整替换默认域名列表，逗号分隔，支持 `*.example.org`；默认见 `app/sandbox/network.py` |
| `OPENCODE_CONFIG` / `OPENCODE_CONFIG_CONTENT` | 模型/provider 配置文件 / JSON 内联配置 |

磁盘周期监控不是硬配额，有瞬时超限窗口；单文件另限 1GiB，临时目录 256MiB，模型凭据/临时会话 tmpfs 默认 128MiB，日志有界。任务日志/文件采集也有限额。没有宿主机防火墙规则时，internal 桥接仍不能完全隔绝宿主机网桥服务；面向不可信租户部署需独立 VM/更强网络策略。API 默认仅供本地使用，无多租户认证。

## 验证

```bash
uv run python -m unittest discover -s tests -v
uv run python -m verification.autonomous_e2e   # 真实 Docker + 已配置模型，产生模型调用费用
uv run python -m verification.api_e2e       # 实际 Uvicorn 重启与 HTTP API
```

单元测试使用明确替身验证流程，不代表真实安装成功。真实验收结果保存于 `artifacts/project-e2e.json`、`extended-e2e.json`、`api-e2e.json`、`fallback-e2e.json`、`remote-e2e.json` 与 `git-update-e2e.json`，逐任务退出码、日志和补丁均可检查。架构与状态变化见 [docs/design.md](docs/design.md)。

完整修改清单、真实验收证据及限制见 [重构验收记录](docs/refactor-validation.md)。


### 交互式业务提问（第一版）

通过 `./check.sh ./sample/shop-demo --interactive` 开启；API 创建任务时传 `"interactive": true`。
默认关闭。遇到会改变已有接口、输出、参数或错误码的需求冲突时，交互模式要求 Agent 调用 OpenCode 原生 question 工具，说明冲突依据、选项及后果，收到回答后才改变争议行为；不会每次运行都固定提问。当前支持每题单选、自定义答案，也支持一次请求包含多题。非交互模式保留争议行为，先完成其他不依赖选择的修复，再报告 `needs_clarification` 与所需外部决定，不自行替用户改变契约。冲突识别仍依赖模型判断，提问桥接本身不保证模型找全所有冲突。

终端会显示类似：

```text
等待用户回答：que_...
重复元素返回哪个位置？
  1. 任意位置 — 返回任意匹配
  2. 第一个位置 — 返回左边界
  自定义：输入 c，再输入完整文本
```

输入 `1` / `2` 选择；输入 `c` 后另起一行填写自定义规则，例如“返回最后一个匹配位置，找不到返回 -1”。选项编号只用于终端展示，API 的 `option_id` 从 **0** 开始。自定义文本当前在终端输入单行，API 可提交含换行的字符串，最多 20000 字符。

任务快照新增 `interactions`，问题出现时 `status=waiting_input`；问题状态依次为 `pending → answered → resolved`。回答先落盘，再由所属工作流回传给 OpenCode，成功后任务恢复 `running`。已确认的问题和答案会传入后续角色上下文。新增 SSE 事件：`interaction_requested`、`interaction_answered`、`interaction_resolved`、`interaction_interrupted`。

回答接口（逐题按顺序提交，单题必须且只能选择一种答案）：

```http
POST /tasks/<task_id>/interactions/<interaction_id>/reply
Content-Type: application/json

{"answers": [{"option_id": 1}]}
```

自定义答案使用 `{"answers": [{"custom_text": "返回最后一个匹配位置"}]}`。成功返回 202，仅表示已接收并保存；以 `interaction_resolved` 确认已回传。重复回答、越界选项、不允许的自定义文本和已结束任务会被拒绝。

订阅断开不会取消待答任务。用以下命令恢复快照中的待答问题，并继续订阅：

```bash
.venv/bin/python -m app.stream_output --follow --interactive --task-id <task_id>
# 非默认端口时再加 --base-url http://127.0.0.1:8002
```

无控制终端时只展示问题，由调用方通过 API 回答。等待输入仍计入任务总超时；取消、超时、角色失败会使未完成交互失效。服务重启后任务标记 interrupted，需要重新提交，不承诺进程重启后续跑。

本版仅增加业务提问；工具权限继续按现有规则预配置，用户答案不会授予工具权限。

验证：`pytest tests/test_interactions.py tests/test_api.py tests/test_stream_output.py tests/test_check_script.py`。
`python -m verification.interaction_e2e` 额外启动本机真实 OpenCode 1.19.5 与确定性的本地模型替身，验证 question 事件、选项/自定义答案回传和会话继续；不会调用付费模型，也不代表真实模型的需求理解能力测试。协议参考 [OpenCode 1.19.5 问题定义](https://github.com/anomalyco/opencode/blob/v1.19.5/packages/schema/src/v1/question.ts) 与 [回答接口](https://github.com/anomalyco/opencode/blob/v1.19.5/packages/sdk/js/src/v2/gen/sdk.gen.ts)。

## 需求校核

候选导出与 Git 交付共用 `app/workspace/file_policy.py` 的文件规则。任务在 Agent 不可写的根目录保存原始文件清单；原有测试资源继续保留，新增源码、回归测试、测试数据和必要配置可以交付。新增的 `tmp/`、`temp/`、日志、缓存及常见编译产物会过滤，不会为了缩小候选而删除原始测试数据。该规则按路径和文件类型工作，不代替对测试及修复内容的审查。

`artifacts/<task_id>/delivery-files.json` 记录最终变化文件及其候选字节总量（删除文件计 0 字节）。完整候选仍保留原始工程；Git 只暂存差异。收集失败以 `collection_failed`、Git 交付失败以 `delivery_failed` 标记失败，保留 Agent 原始判断及错误详情。旧任务缺少可信原始文件清单时会明确拒绝收集，需要单独迁移清单；不会自动改变历史实验成绩。

提供非空 `requirement` 时，OpenCode 自主拆解需求并返回逐项 `requirement_checks`。后端不再校验源码片段或冻结需求清单；是否实现及证据充分性由 OpenCode 评估，报告展示原始结论。

需求的拆解、证据与修复判断由 OpenCode 完成。报告保存 `requirement_checks` 和 `requirements_current`；后端只检查结构，不冻结清单、校验源码片段或建立命令与需求的证明关系。

### 原始业务需求检查

检测指令和原始业务需求分别输入。现有 `requirement` 字段（`check.sh` 的第二个位置参数）继续作为检测/修复指令；新增可选 `original_requirements` 字段表示被检代码应当实现的业务需求。例如：

```bash
./check.sh ./sample '使用单线程构建，保留原有测试' --original-requirements '支持取消排队任务；取消后释放占用资源。'
```

API 请求示例：

```json
{
  "directory": "demo",
  "requirement": "使用单线程构建，保留原有测试",
  "original_requirements": "支持取消排队任务；取消后释放占用资源。"
}
```

需求核对由同一个 Agent 在修改代码前完成，沿用现有修复、验证和续跑循环。仅新增一份 `original-requirements.md`，按点记录修改前的完成状态、依据及源码文件/行号；首次有效评估保存后不得被后续修复覆盖。报告中的 `original_requirement_checks` 保留对应结构化记录。已完成需求必须有文件、行号证据，后端校验位置存在，但不代替语义判断，也不能保证模型没有漏拆需求。

原始未完成的需求自动合并到 `summary.json` 的 `issues`，以 `requirement_id` 关联，最终状态与代码缺陷统一显示为已修复、未修复或待验证。完全缺失的功能可能没有可定位代码，此时 `file`、`line` 为 `null`，不编造位置。最终实现证据也保存在 `requirement_checks` 中。`requirements_current` 表示检查结果是否针对当前候选，不等于全部需求已经实现。

不提供 `original_requirements` 时跳过业务需求检查，不生成新文档，继续正常缺陷检测。旧报告不会被自动重写。上述结果仍由 Agent 评估，语义正确性和测试覆盖不能仅凭状态字段保证。

同一 Agent 会话在修改前核对具体接口、Usage 和基线测试，修改后分别验证目标缺陷、兼容性与交付内容；沿用 `required_checks`、`changes`、需求检查和交互记录，不新增阶段文档。源码交付拒收符号链接、链接目录和特殊文件；工具链/依赖目录不受这一交付规则扩大限制。有原始需求的任务在报告校验时收集候选，可信收集器报告的可纠正文件违规会回到同一会话，沿用现有最多三次报告补正预算；基础设施故障和缺少可信清单不伪装为可修正的源码问题。Agent 仍须在提交前自行检查可交付内容，无原始需求任务的最终收集规则保持严格拒收。
