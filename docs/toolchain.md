# 一键安装与启动工具链

日期：2026-11-08。适用于当前 Ubuntu/Debian 开发环境。

## 使用

```bash
./start.sh                  # 准备依赖、检查工具、启动 FastAPI 和 OpenCode
./start.sh --install-only   # 只准备依赖和验证，不启动服务
```

从其他工作目录使用脚本绝对路径也可以。
仍需预先安装 uv、OpenCode 和 Docker Engine，配置好 OpenCode 模型并允许当前用户访问 Docker daemon；下载需要网络。
自动下载分支使用 Bash、curl、tar/xz、sha256sum、flock、APT 与 dpkg-deb。
Clang 默认选择发行版仓库中的 LLVM 18；仓库不提供时可在首次安装前设置：

```bash
CODEGUARD_LLVM_VERSION=19 ./start.sh --install-only
```

已有可用的 clang/clang++/clang-tidy 会复用，这个变量不强制升级已就绪的工具。
本版验证平台为 Ubuntu 24.04 x86_64。Node 自动下载支持 Linux x64/arm64；
原生工具下载要求 Debian/Ubuntu 的 APT 仓库和可用的软件包索引。
编译器依赖标准 C/C++ 开发头文件，安装结束会真实解析 stdio.h/cstddef；
检查不通过时停止启动，不把“能打印版本”当作全部就绪。

## 安装位置与版本

| 部分 | 管理方式 | 本次实际版本 |
| --- | --- | --- |
| Python/Bandit/Ruff | uv sync --locked、uv.lock | Python 3.12.3 / Bandit 1.9.4 / Ruff 0.17.4 |
| Node/npm | 复用兼容环境；缺失/过旧则下载官方归档，校验 SHA-256 | Node 22.22.2 |
| ESLint | tools/javascript/package.json + package-lock.json，npm ci | 10.14.0 |
| TypeScript | 同上，保留所需平台 optional 包，禁用安装脚本 | 7.0.2 |
| Clang/clang-tidy | APT 模拟依赖计划、下载 .deb、本地解包 | 18.1.3 |

这是 CodeGuard 自己的工具安装，不是在用户目标项目运行 npm install。
不使用 sudo，不修改系统软件包状态，不执行 .deb 安装脚本，不修改用户 shell 配置。
JS 根依赖精确固定版本，传递依赖由锁文件固定；APT 原生工具按系统仓库候选版本下载，
实际选中的包版本保存在 .tools/native/packages.txt，不承诺跨发行版字节级一致。

```text
scripts/install-tools.sh             安装、幂等检查、版本与标准头文件验证
scripts/toolchain-env.sh             仅为当前进程树设置 PATH
.tools/bin/                         工具包装器
.tools/node/                        缺 Node 时下载的受管 Node
.tools/native/                      Clang 软件包与本地运行库
.tools/javascript.sha256            JS manifest/锁文件签名
.tools/install.lock                 并行启动的安装互斥锁
tools/javascript/package.json       JS 工具的直接依赖
tools/javascript/package-lock.json  npm 完整依赖锁
tools/javascript/node_modules/      下载的 JS 工具
```

二进制、node_modules 和缓存已加入 gitignore；.tools 也被项目分析器排除。
应提交脚本、JS manifest 和锁文件，不提交本地下载产物。

## 启动与查找流程

```text
start.sh
  → install-tools.sh
      → uv 同步锁文件
      → 检查 Node/npm，必要时下载并校验
      → JS 锁文件变化或安装损坏时 npm ci
      → 缺少原生工具时解析 APT 模拟计划、下载、解包
      → 验证 C/C++ 标准头文件和所有工具版本
  → build-python-sandbox.sh 构建/复用 Python 运行镜像
  → 设置当前进程 PATH
  → 启动 FastAPI
  → 启动 OpenCode
```

安装脚本的内部状态是本地工具目录、JS 锁文件签名和实际工具可执行情况。
下一次执行复用已就绪安装，不重新下载；JS 依赖变化或工具损坏时重新安装。
安装锁防止两个启动进程同时覆盖工具目录。下载/检查失败时脚本返回非零，不继续启动 API。

app/toolchain.py 为运行时提供相同的工具定位：
JS 优先从项目/配置目录向祖先寻找 node_modules/.bin，然后选择 CodeGuard 包装器，最后系统 PATH。
Clang 优先 CodeGuard 包装器，最后系统 PATH；不会使用目标项目 node_modules 中同名 Clang。
因此直接 uv run uvicorn 启动 API 也能找到受管工具，不依赖父 shell 预先 source。
包装器仅为原生工具子进程设置本地动态库路径，不全局覆盖服务的 LD_LIBRARY_PATH。

## 工具安装与项目配置的区别

这套流程提供检测程序。目标项目仍需自己的构建/检测配置和业务依赖：

- C/C++ 构建项目需要有效 compile_commands.json、项目头文件、宏和 SDK。
- ESLint 需要目标项目配置，以及配置引用的插件/parser。
- TypeScript 需要 tsconfig/jsconfig 和项目依赖。

不会自动改写目标项目配置、安装目标依赖或执行项目构建脚本。
缺少这些条件仍按 v0.4 报告 coverage_incomplete，不能把工具安装成功等同于项目已经通过检查。

## 本次验证

实际执行了安装与以下验证：

- 完成项目内 Clang/clang-tidy、ESLint、TypeScript 安装。
- 在隐藏原有 Node/npm 的 PATH 下验证自动下载 Node 22.22.2，官方 SHA-256 校验通过。
- 从 /tmp 重复运行 start.sh --install-only，复用已有安装，无重新下载。
- 正常启动 FastAPI/OpenCode，健康接口返回 200，Ctrl+C 后服务正常退出。
- 真实 C++ 编译数据库与项目头文件覆盖测试，无对象文件产物。
- 真实 Clang 编译错误、clang-tidy 空指针诊断、ESLint no-undef、tsc TS2322 测试。

完整自动化测试 67 项全部通过（真实外部工具测试未跳过），Ruff 基础规则、bash -n 和 git diff --check 通过。
未调用真实模型分析项目，不宣称通用修复率或性能收益。

Python 自动生成测试、冻结验收和容器执行规则见 [v0.5 说明](v0.5.md)。
