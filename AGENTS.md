# 凡人打字机 (fr-cli) — Agent 指南

> 本文档面向 AI 编码助手。假设读者对该项目一无所知，所有信息均基于实际代码与文件内容，不做臆测。

---

## 项目概览

**凡人打字机 (fr-cli)** 是一个基于智谱 AI（Zhipu AI / GLM）的交互式终端工具。它以 Python 3 编写，提供 REPL 式的命令行界面，让用户在终端中与 GLM 大模型对话，并集成了文件系统沙盒、网页搜索、邮件、网盘、定时任务、图片生成与视觉识别等扩展能力。

项目大量使用中文修仙/玄幻术语作为内部命名与注释风格（如“洞府”指目录、“法宝”指插件、“轮回”指会话、“结界”指定时任务）。

- **仓库路径**：`/Users/liangyj/workspace/fr-cli`
- **主包目录**：`fr_cli/`
- **PyPI 包名**：`fr-cli`
- **主要语言**：Python 3.13（兼容 Python 3.8+）
- **文档与注释主要语言**：中文

---

## 技术栈

| 层级 | 技术/依赖 |
|---|---|
| 运行时 | Python 3.13（虚拟环境 `.venv/` 已创建） |
| AI SDK | `zhipuai>=2.0.0`（智谱）, `openai>=1.0.0`（兼容 DeepSeek/Kimi/Qwen/StepFun/MiniMax/讯飞/豆包/小米MiMo） |
| 默认模型 | `glm-4-flash`（智谱）、`deepseek-chat`（DeepSeek）、`moonshot-v1-8k`（Kimi）等，支持 9 大道统 |
| 多模型支持 | zhipu / zhipu-coding / openai / deepseek / kimi / qwen / stepfun / stepfun-step-plan / minimax / minimax-token-plan / spark / doubao / mimo / mimo-token-plan |
| HTTP / 网页 | `requests` |
| 数据 / Excel | `pandas`、`openpyxl` |
| 数据库 | `pymysql`、`psycopg2-binary`、`pyodbc`、`oracledb` |
| 远程 SSH | `paramiko` |
| 爬虫 | `requests`、`selenium` |
| RAG 向量库 | `chromadb` |
| RAG 嵌入模型 | `sentence-transformers` (all-MiniLM-L6-v2) |
| 文件监控 | `watchdog` |
| 云存储 | `bypy`、`aligo`、`msal` |
| 邮件 | 标准库 `imaplib`、`smtplib`、`email` |
| 并发 | `threading.Timer`（定时任务）、后台守护线程（RAG 文件监控） |
| 配置持久化 | JSON 文件（用户主目录下） |
| 插件执行 | `subprocess.run`（子进程隔离，15 秒超时） |
| UI | ANSI 转义码、终端动画、颜色常量 |
| 打包 | `pyproject.toml` + `setuptools`（现代 Python 标准） |
| 测试 | `pytest`，473 个测试全部通过 |

---

## 项目结构

```
fr-cli/
├── pyproject.toml              # 现代 Python 打包配置
├── README.md                   # PyPI 展示用 README
├── MANIFEST.in                 # 打包数据文件清单
├── AGENTS.md                   # 本文档：Agent 指南
├── fr_cli/                     # 主应用包
│   ├── main.py                 # 核心入口：REPL 循环、AI 交互编排
│   ├── __init__.py             # 包初始化，含 __version__
│   ├── WEAPON.MD               # 法宝图谱：人类可读工具清单（不再参与程序逻辑）
│   ├── requirements.txt        # 依赖清单
│   ├── README.md               # 项目内部说明
│   ├── agent/                  # Agent 分身系统
│   │   ├── __init__.py         # Agent 目录常量
│   │   ├── manager.py          # Agent 生命周期管理（创建/删除/列出/读写 MD 设定）
│   │   ├── executor.py         # Agent 执行器（加载 persona/memory/skills 并调用 run）
│   │   ├── client.py           # 本地/远程/内置 Agent 统一调用入口
│   │   ├── remote.py           # 远程 Agent 注册表
│   │   ├── dispatch.py         # @name 前缀调度器
│   │   ├── workflow.py         # 工作流引擎（解析 workflow.md，步骤调度，模板变量）
│   │   ├── server.py           # HTTP 服务（将 Agent 发布为 REST API）
│   │   ├── master.py           # MasterAgent 主类骨架（mixin 组装 + 状态管理 toggle/is_enabled/status）
│   │   ├── master_storage.py   # MasterAgent 存储层（配置路径、默认值、文件 I/O、错误分类）
│   │   ├── master_prompt.py    # MasterAgent 默认 system prompt 模板（中文/英文/规划/反思）
│   │   ├── master_loop.py      # MasterAgent ReAct 主循环 mixin（handle/_extract_tool_calls/_execute_tool）
│   │   ├── master_prompt_builder.py  # MasterAgent Prompt 组装 mixin（_build_tools_desc/_build_system_prompt/_detect_artifacts）
│   │   ├── master_reflect.py   # MasterAgent 反思进化 mixin（_record_interaction/_reflect_and_evolve 等）
│   │   ├── generator.py        # AI 自动生成 Agent
│   │   ├── shell_mode.py       # Shell 模式
│   │   ├── hermes/             # Hermes 后台自治任务引擎（拆包）
│   │   │   ├── engine.py       #   HermesEngine 统一入口
│   │   │   ├── managers.py     #   PersistentTaskManager / PersistentGoalTracker / PersistentReviewQueue
│   │   │   ├── models.py       #   数据模型
│   │   │   └── scheduler.py    #   后台轮询调度器
│   │   ├── hermes_daemon.py         # Hermes 调度守护（449 行）
│   │   ├── hermes_manager.py        # Hermes 独立子进程管理
│   │   ├── hermes_daemon_process.py # Hermes 独立守护进程入口
│   │   ├── review_queue.py     # 后台产物审核队列（独立模块，被 Hermes 调用）
│   │   ├── artifact_detector.py # AI 回复产物检测器（插件/Agent 自动检测，支持交互/审核队列）
│   │   ├── swarm.py            # 蜂群统一调度引擎
│   │   ├── swarm_resolver.py   # 蜂群任务解析器
│   │   └── builtins/           # 内置 Agent（local/remote/db/spider/rag/stock）
│   │       └── spider/         #   @spider 智能爬虫（拆包：deps/analyzer/fetcher/crawler/evasion/memory）
│   ├── repl/
│   │   ├── router.py           # 输入路由与分发
│   │   ├── queue.py            # 对话队列与连续输入
│   │   ├── bootstrap.py        # 启动引导
│   │   ├── actions.py          # e/r/u 快捷键处理
│   │   ├── paste.py            # 多行粘贴降级（/paste：读到 EOF 整段作为一条消息）
│   │   └── commands/           # REPL 命令处理器（从 main.py 拆分，架构解耦）
│   │       ├── _common.py      #   公共工具与基类
│   │       ├── base.py / agent.py / cron.py / fs.py ...  # 各分类命令处理器
│   │       ├── config/         #   配置类（/model, /key, /lang, /autonomous 等，按职责拆为 key/model/misc 三个子模块）
│   │       └── system/         #   系统级（/status, /hermes, /agent_server, /autostart 等 7 个子模块）
│   ├── addon/
│   │   └── plugin.py           # 插件进化引擎：扫描、落盘、子进程隔离执行（runpy+json.dumps）
│   ├── breakthrough/
│   │   └── update.py           # 自动更新：查询远程版本、下载 ZIP、备份替换、重启
│   ├── dynamic_builder/        # 动态构建系统（按需安装依赖并生成工具）+ 子进程沙箱
│   └── gatekeeper/             # Gatekeeper 守护
│   ├── command/
│   │   ├── executor.py         # 命令执行引擎：解析 AI 调用标记并调度到注册表
│   │   ├── registry.py         # 统一工具注册表：装饰器注册、参数校验、安全中间件
│   │   ├── security.py         # 四阶安全确认管理器（封装 sconfirm/fconfirm）
│   │   ├── registered/         # 按类目拆分的工具注册文件
│   │   └── __init__.py
│   ├── conf/
│   │   ├── paths.py            # 路径常量 + 旧路径迁移
│   │   ├── config.py           # 配置读写与首次运行引导
│   │   └── wizard.py           # 邮件/云盘/M365 配置向导
│   ├── core/
│   │   ├── core.py             # AppState 全局状态容器（DI 容器）
│   │   ├── chat.py             # 传统流式对话编排
│   │   ├── intent.py           # 用户意图判定
│   │   ├── thinking.py         # 思维模式引擎（CoT/ToT/ReAct/Plan）
│   │   ├── plan.py             # 计划模式
│   │   ├── stream.py           # 流式输出与代码块高亮（LLM 调用的唯一漏斗：重试/降级/事件派发/function calling 都在这里）
│   │   ├── steering.py         # 流式期间交互：转向指令的暂存与取走（Ctrl+S）
│   │   ├── collapse.py         # 折叠内容登记表：被折叠的长内容可按 Ctrl+O 找回
│   │   ├── trace.py            # trace/span：一次调用链的关联 ID 与埋点
│   │   ├── llm.py              # 多模型客户端抽象
│   │   ├── llm/                # 多模型客户端实现（base / zhipu / openai_compat / mock ...）
│   │   │   ├── base.py           #   客户端基类（SUPPORTS_TOOLS、stream_chat 的 tools/tool_choice）
│   │   │   ├── resilience.py     #   错误分类 + 指数退避重试 + 备用模型降级
│   │   │   └── function_calling.py # 原生 tools 协议：分片归并、schema 导出、tool 消息回填
│   │   ├── model_factory.py    # 模型工厂
│   │   ├── result.py           # 统一返回风格容器
│   │   ├── store.py            # JsonStore 持久化抽象
│   │   ├── usage.py            # LLM 用量统计
│   │   ├── recommender.py      # 功能推荐引擎
│   │   └── sysmon.py           # 系统状态监控
│   ├── lang/
│   │   ├── i18n.py             # 国际化核心（T() 函数）
│   │   └── translations/       # 翻译数据（已模块化拆分）
│   │       ├── zh.py           # 中文翻译字典
│   │       └── en.py           # 英文翻译字典
│   ├── memory/
│   │   ├── history.py          # 会话历史保存、加载、删除、导出 Markdown
│   │   ├── session.py          # 按日期自动存档会话（增量写：snapshot + delta）
│   │   ├── incremental.py      # 会话增量持久化：增量写 + 周期全量快照 + 合并读取
│   │   └── context.py          # 上下文记忆：最近 5 轮摘要注入 system prompt
│   ├── security/
│   │   └── security.py         # 四阶安全确认引擎（Y/A/F/N）
│   ├── ui/
│   │   ├── ui.py               # 终端颜色常量、清屏、显示宽度计算、启动动画
│   │   ├── prompt/             # prompt_toolkit TUI 输入（拆包：status/completer/tui/fallback/keys）
│   │   ├── banner.py           # 启动 banner
│   │   ├── syntax.py           # 轻量代码语法高亮（零依赖，代码块着色）
│   │   ├── markdown_stream.py   # 流式 Markdown → ANSI 终端渲染器
│   │   └── tool_fold.py        # 工具调用折叠（长参数换摘要行，Ctrl+O 可展开）
│   └── weapon/                 # 武器库/扩展子系统
│       ├── cron.py             # 定时任务（CronManager 类，threading.Timer；默认管理器是唯一真相源，stop()/stop_all() 收计时器）
│       ├── disk.py             # 云盘适配器
│       ├── fs.py               # 虚拟文件系统 VFS（路径沙盒、防 ../ 逃逸）
│       ├── loader.py           # 工具加载器（从注册表动态生成，兼容旧 WEAPON.MD 格式）
│       ├── mail.py / m365.py   # IMAP/SMTP 邮件 / Microsoft 365
│       ├── vision.py           # 图片生成（CogView）与多模态消息构造（GLM-4V）
│       ├── web.py              # 百度搜索抓取与网页正文抽取
│       ├── network.py          # 网络探测
│       ├── remote.py           # 远程 SSH 客户端
│       ├── launcher.py         # 本地应用启动器（跨平台调用浏览器/办公/通讯等）
│       ├── dataframe.py        # 数据卷轴读取器（Excel / CSV 读取与分析）
│       ├── ocr.py              # OCR 文字识别
│       ├── charts.py           # 图表生成
│       └── mcp.py              # MCP 外部神通客户端（stdio/SSE 连接、工具发现与调用）
├── release/                    # 可分发包目录
│   ├── fr-cli-installer        # macOS 可执行安装程序
│   ├── fr-cli-install          # 跨平台 Python 安装脚本
│   ├── fr-cli-install.sh       # macOS/Linux 安装脚本
│   ├── fr-cli-install.bat      # Windows 安装脚本
│   ├── fr_cli-2.0.0-py3-none-any.whl
│   └── fr-cli-README.md
├── tests/
│   ├── test_a2a_and_providers.py   # StepFun 提供商测试（A2A 协议已移除）
│   ├── test_integration_real.py    # 集成测试（配置/LLM/Agent/工作流）
│   ├── test_master_prompt_fix.py   # MasterAgent Prompt 格式修复测试
│   ├── test_model_config.py        # 模型配置与 LLM 客户端测试
│   ├── test_new_features.py        # 新特性测试（图片/并行/工作流）
│   ├── test_new_providers.py       # 新提供商测试（MiniMax/Kimi）
│   └── run_live_demo.py
├── structure.py                # 打包脚本（旧版，与当前源码不同步）
└── .venv/                      # Python 3.13 虚拟环境
```

---

## 如何运行

### 命令名：`frcli`（`fr-cli` 保留为兼容别名）

v2.8.14 起启动命令改为 **`frcli`**（不带连字符）。

⚠️ **仓库里有一堆长得一样但含义完全不同的 `fr-cli`** —— 改之前必须分清：

| 名字 | 是什么 | 状态 |
|---|---|---|
| `frcli` | **启动命令**（console script） | ✅ 准 |
| `fr-cli` | 同一入口的**兼容别名** | ✅ 保留 —— 2.8.13 及更早的用户脚本里写的是它，别让它们突然 `command not found` |
| `fr-cli`（PyPI 包名） | `pip install fr-cli` | ✅ **不变** —— 改了会破坏所有老用户的升级路径，还要去 PyPI 抢新名字 |
| `.fr-cli/`（项目配置目录） | 项目级 persona / agents / config | ✅ **不变** —— 改了用户已有的项目目录就找不到了 |
| `--fr-cli-daemon-home` | 守护进程归属标记（**进程间协议**） | ✅ **不变** —— 改了新旧 daemon 无法互认，会起一堆孤儿进程 |

**只有「用户在终端敲的那个词」改了**。品牌名、PyPI 包名、协议 flag 是另外
三套东西 —— 动它们破坏的是兼容性，不只是改个显示。

涉及改动的地方：`pyproject.toml` 的 `[project.scripts]`（两个入口都注册）、
`main.py` 的 `prog=` / usage 文本 / 终端标题、`release/fr-cli-install.{sh,bat}`
生成的启动器（`frcli` 为主 + `fr-cli` 别名）。

### 开发模式

```bash
pip install -e .
frcli
```

### 批处理 / 非交互模式

```bash
# 执行单条 slash 命令后退出
frcli -c "/model current"
frcli -c "/ls"

# 单次 AI 对话后退出
frcli "请总结 README.md"
frcli -p "Python 如何读取 JSON？"

# 从文件或标准输入读取提示词
cat article.txt | frcli -s
frcli -f prompt.txt

# 静默模式（跳过启动 banner）
frcli -q -c "/model current"
```

### 测试

```bash
python -m pytest tests/ -v
```

### 独立运行更新模块

```bash
python fr_cli/breakthrough/update.py check
python fr_cli/breakthrough/update.py run
```

### Docker 部署

项目已内置 `docker/Dockerfile` 与 `docker/docker-compose.yml`，支持在容器环境中运行。
（注意这两个文件在 **`docker/` 目录下**，构建上下文必须是仓库根目录 —— Dockerfile 里的
`COPY pyproject.toml / fr_cli/` 是按根目录布局写的。）

```bash
# 构建镜像（-f 指定 Dockerfile，末尾的 "." 是构建上下文 = 仓库根）
docker build -t fr-cli -f docker/Dockerfile .

# 运行（交互式终端，需挂载配置卷以持久化数据）
docker run -it \
  -v ~/.fr_cli:/root/.fr_cli \
  -v $(pwd):/app/workspace \
  fr-cli

# 或使用 Docker Compose（推荐，compose 文件里的 context 已指向仓库根）
docker compose -f docker/docker-compose.yml up fr-cli
```

> 注意：首次运行需在交互中输入 Zhipu API Key，配置会自动写入挂载的配置文件。

---

## 代码组织与模块划分

### 架构模式：分层架构 + 统一注册表 + 依赖注入

```
┌─────────────────────────────────────────────┐
│  UI / REPL 层    (main.py)                   │  输入输出、启动动画、状态展示
├─────────────────────────────────────────────┤
│  编排 / 状态层   (core/core.py → AppState)   │  DI 容器、消息组装、AI 调用编排
├─────────────────────────────────────────────┤
│  命令调度层      (command/registry.py)       │  统一工具注册表、参数校验、安全中间件
├─────────────────────────────────────────────┤
│  解析与执行层    (command/executor.py)       │  AI 回复解析、调用标记提取、调度注册表
├─────────────────────────────────────────────┤
│  能力实现层      (weapon/ + addon/)          │  纯净业务逻辑，返回 Result（兼容 (result, error) 解包）
├─────────────────────────────────────────────┤
│  基础设施层      (conf/ + memory/ + security/ + core/store.py)│ 配置、持久化、安全、国际化
└─────────────────────────────────────────────┘
```

#### 核心模块职责

- **`command/registry.py`**：统一工具注册表 —— 单一真相源
  - `@register(name, description, params, security, aliases, triggers)` 装饰器注册工具
  - `dispatch()`：结构化调用（AI 生成的 `【调用：...】`）
  - `dispatch_cmd()`：命令字符串调用（用户输入的 `/cmd args`）
  - 自动参数校验、安全确认中间件、触发关键词管理
  - **新增一个内置工具只需在此文件注册一个 handler**

- **`command/executor.py`**：轻量解析与调度器（~150 行）
  - `invoke_tool(tool_name, kwargs)`→ 调用 `registry.dispatch()`
  - `execute(cmd_str)`→ 调用 `registry.dispatch_cmd()`
  - `process_ai_commands(ai_response)`：解析三种格式并执行

- **`core/core.py`**：`AppState` —— 本命元神 / DI 容器
  - 统一管理配置、子系统实例（ZhipuAI、VFS、MailClient、WebRaider、CloudDisk、SecurityManager）
  - 持有命令执行引擎 `executor` 与用量统计 `usage`
  - 提供状态变更方法（`update_model()`、`update_key()`、`save_cfg()` 等）
  - `main.py` 通过 `AppState` 访问所有运行时状态，不再使用局部变量

- **`core/store.py`**：`JsonStore` —— 统一 JSON 持久化抽象
  - 原子写、默认回退、文件权限控制、线程安全
  - 已用于 `usage.json`、`context.json`、Agent `progress.json`、`memory/history`、`memory/session`、`dynamic_builder/registry.json`（这些是运行时状态/数据，不是配置）
  - **配置类**数据已统一收敛到 `config.json` 的命名空间（见配置系统章节），用 `conf/config.py:load_namespace/save_namespace` 访问

- **`core/usage.py`**：`UsageTracker` —— LLM 调用用量统计

- **`core/result.py`**：`Result` —— 统一错误返回风格容器
  - 替代 `(result, error)` / `(success, message)` / 抛异常 / 静默返回 等多种风格
  - 新增代码优先使用 `Result.ok(data)` / `Result.fail(error)`，旧接口可用 `to_tuple()` / `from_tuple()` 兼容
  - `Result.fail(error, data=None, error_type=None)`：`data` 用于"整体失败但已成功部分要保留"
    （如 workflow 某步失败）；`error_type` 保留**异常类型名**（如 `FileNotFoundError`）——
    此前异常被压成纯字符串，错误账本只能靠事后字符串匹配分类，等于没有分类
  - `command/registry.py`、`command/executor.py`、VFS、网络/邮件/云盘/远程、Agent 执行链路（client/executor/workflow/dispatch）、更新模块（breakthrough/update.py）、Agent HTTP 服务（agent/server.py）等已迁移为 `Result` 风格
  - 自动记录 provider/model/tokens/cost
  - 持久化到 `~/.fr_cli/usage.json`，支持 `/usage [days]` 汇总查询

- **`weapon/loader.py`**：工具信息加载器
  - 从注册表动态生成 AI 可用的工具列表
  - 保持与旧 `WEAPON.MD` 格式的兼容性（`load_weapon_md()` 返回旧结构）
  - `WEAPON.MD` 本身仍保留为人类可读文档，但不再被程序解析

### 模块交互简图

```
main.py
├── core.core → AppState（DI 容器，聚合所有子系统）
├── core.usage → ~/.fr_cli/usage.json（LLM 用量统计）
├── core.store → JsonStore 统一 JSON 持久化
├── core.result → Result 统一错误返回风格
├── core.stream → 流式调用 ZhipuAI，代码高亮输出
├── core.recommender → 功能推荐
├── core.thinking → 思维模式引擎（CoT/ToT/ReAct）
├── command.executor → 解析 AI 回复，调度注册表（动态构建依赖）
├── repl.commands → 40 个命令处理器
├── memory.history → ~/.fr_cli/sessions/manual/ (JSON)
├── memory.context → ~/.fr_cli/context.json（会话摘要）
├── memory.session → ~/.fr_cli/sessions/auto/ (按日期自动存档)
├── addon.plugin → ~/.fr_cli/plugins/ (*.py)
├── weapon.loader → 从注册表生成工具描述
├── weapon.cron → CronManager（threading.Timer）
├── agent.master → ~/.fr_cli_master/ (记忆与进化)
└── breakthrough.update → 远程更新
```

### 关键数据流（一次普通对话）

1. `main.py` 通过 `AppState` 获取所有运行时状态。
2. 检查 `state.master_agent.enabled`：
   - 若启用 → 由 `MasterAgent.run()` 接管，进入 ReAct 循环
   - 若禁用 → 继续传统流式对话流程
3. 组装 `messages`（system prompt + 工具清单 + 上下文摘要 + 历史）。
4. 通过 `should_inject_tools()` 判定是否需要注入工具信息。
5. 调用 `stream_cnt()`→ 逐 token 输出到 stdout（思考与答案分离，见下节）。
6. 收到完整回复后，`executor.process_ai_commands()` 解析调用标记：
   - `【调用：tool_name({"参数": "值"})】`→ `registry.dispatch()`→ 执行 handler
   - `【命令：/command args】`→ `registry.dispatch_cmd()`→ 执行同一 handler
7. 自动执行提取的命令，打印结果，并将结果回写到 `messages`。
8. 再次调用 AI 生成最终回复（命令标记从显示文本中清除）。
9. 显示 token 统计，并将用量（provider/model/tokens/cost）持久化到 `~/.fr_cli/usage.json`；显示功能推荐；若检测到代码块则提示"是否祭炼为法宝"。
10. 提取最近 5 轮对话，生成摘要，持久化到 `~/.fr_cli/context.json`。
11. 自动存档：若首次输入则创建 `~/.fr_cli/sessions/auto/YYYY-MM-DD_NN.json`，否则增量更新。

### 推理模型：思考与答案分离

推理模型（stepfun step-5 / GLM thinking 系 / 火山方舟 thinking 系）在 OpenAI 兼容协议里
把**思考过程**下发到 `delta.reasoning_content`，把**最终答案**下发到 `delta.content`。
两者一旦被拼成同一段文本，思考就会：

- 被当成答案写进历史 / 记忆 / `context.json` 摘要 → 污染后续每一轮的上下文；
- 混进 `/build` 的代码抽取 → 散文被喂给 `exec()`。

当前实现（v2.8.7 第四阶段）：

| 位置 | 职责 |
|---|---|
| `core/llm/base.py::_yield_chunks` | `content` 语义**完全不变**（既有调用方与测试零影响）；仅当正文实际取自 `reasoning_content` 时追加 `reasoning: True` 标记。同包并存时以 `content` 为准（`content` 才是答案） |
| `core/stream.py::stream_cnt` | `reasoning=True` 的分片计入独立的 `reasoning_text`，**不计入返回的 `text`**（答案才进历史/记忆）；终端显示路径不变 —— 思考照常可见 |
| 同上，兜底 | 返回时若 `text` 为空而 `reasoning_text` 非空 → `text = reasoning_text`。保留「答案只在 `reasoning_content`」（火山方舟 coding endpoint）的行为，避免答非所问 |

> ⚠️ **诚实边界**：思考内容**仍在终端显示**，只是不再进入返回文本与历史/记忆。
> 想彻底不显示思考，需要 provider 侧支持关闭推理，或在上层过滤 `_emit`。
>
> 回归测试：`tests/test_reasoning_separation.py`。

### 推理模型：token 预算耗尽与截断可见性（v2.8.14）

思考与答案**共享** `max_tokens` 预算。预算不够时思考把额度用光，**答案通道一个字
都吐不出来**（实测 stepfun step-5：reasoning 7131 字符、content **0 字符**、
`finish_reason=length`）。旧实现无条件兜底 `text = reasoning_text` —— 把整段
**思考**当答案输出。

现在按**协议层信号**处理（`finish_reason` 是区分"思考"与"答案"的唯一可靠依据）：

| 位置 | 职责 |
|---|---|
| `core/llm/base.py::_yield_chunks` | 采集并透出 `finish_reason`（只在存在时加，chunk 形状不变） |
| `core/llm/completion.py::_with_budget_retry` | `length` → `max_tokens` 翻倍重试（`起始 → ×2 → ×2`，起始 4096 时即 4096 → 8192 → 16384；上限 32768） |
| `core/stream.py::stream_cnt` | 同上；重试时抑制重复显示思考 |

**三态返回契约**（`complete_text_ex` → `(内容, 错误, usage)`）：

| 内容 | 错误 | 含义 |
|---|---|---|
| 有 | None | 完全成功 |
| None | 有 | 彻底失败（没拿到任何内容） |
| **有** | **有** | **部分成功** —— 内容被截断，`内容` 是**不完整**的答案 |

> ⚠️ **调用方必须同时看内容与错误**：只看错误会丢掉已产出的内容，
> 只看内容会把半截答案当成完整答案交给用户。
> 团队聚合 / 蜂群汇总（`agent/team.py::_aggregate`、`agent/swarm.py`）已按此
> 适配：被截断的结果**保留内容并标注**"可能不完整"。

**流式路径的半截答案**：终端打一行黄色告警，返回文本末尾追加标注
（headless / bot 看不到终端告警）。**不重试** —— 内容已经打在屏幕上了，
重跑会把同一段再来一遍。

> 回归测试：`tests/test_reasoning_budget.py`、`tests/test_agent_team.py::TestTruncationVisibility`。

### 流式期间可交互（steering）

主循环是"输入 → 交给后台线程 → 立刻回到输入框"，所以**AI 生成期间输入框一直可用**。
在这个基础上区分三种"用户想说的话"：

| 用户动作 | 语义 | 落地 |
|---|---|---|
| Enter | **下一轮**独立对话 | 排进 `repl/queue.py` 的对话队列，当前轮结束后才开始 |
| **Shift+Enter** / **Ctrl+S** | **当前轮**的追加指令 | `core/steering.py` 暂存 → 本轮内注入历史 → 模型带着新指令再答一次 |
| Ctrl+C（生成中） | 只打断流式输出，**保留草稿** | `core/stream.py::request_interrupt()` |
| Ctrl+C（空闲） | 清空输入行 | `event.current_buffer.reset()` |

**为什么转向不打断当前生成**：kimi-cli 的 steering 语义是"把新指令插进正在跑的这一轮"，
模型下一次思考时能看到它 —— 打断会丢掉已经生成的内容，对"补充一条约束"是净损失。

**注入点覆盖两条执行路径**：
- 传统对话流水线：`core/chat/pipeline_respond.py::_run_steer_rounds`（首轮流结束后 drain，
  有则追加 user 消息并**在本轮内再跑一次 LLM**，最多 3 轮）
- MasterAgent ReAct 循环：`agent/master_loop.py::handle`（每轮 LLM 调用后 drain，
  有则把 assistant 回复与转向指令一起追加进历史并 `continue` —— **优先于工具执行**，
  新指令的优先级高于模型刚给出的行动方案）

**状态栏**（`ui/prompt/status.py`）实时显示 `队列 N` 与 `↯ 转向 N`，
由 `FanRenPrompt._sync_dynamic_status()` 从 `state._queue_mgr` 与 `core/steering.py` 读取，
底部状态栏的 toolbar 回调驱动（生成期间 spinner 每 0.1s 触发一次 invalidate）。

> ⚠️ **诚实边界**：steering 只在**当前轮**生效，不会打断已经开始的长时间工具执行
> （如正在跑的 shell 命令）；`MAX_STEER_ROUNDS` 封顶 3 轮，防止连续按转向键造成无限循环。

### 队列面板：排队中的问题看得见（v2.8.14）

用户在大模型思考/回答期间连续输入时，按 Enter 的问题会排进下一轮队列。
此前队列**内容完全不可见** —— 状态栏只有一个"队列 2"，用户不知道排了什么、排的是哪几条。

现在排队面板直接列在**输入框下方**（`FanRenPrompt._queue_panel()`，走 prompt_toolkit
的 `bottom_toolbar`，**多行**渲染）：

```
  ① 帮我把这个 Excel 转成 CSV
  ② 再查一下昨天那个商品的销量
/ │  zhipu/glm-4-flash  │  就绪  │ 队列 2  │ 11:25
```

- **灰底白字**（`class:queue-item` = `bg:#3a3a3a #ffffff noreverse`）；
- **序号**（①②③…，超过 10 用 `(11)`），**按提交顺序**排列；
- 最多显示 5 条，其余折叠成"… 还有 N 条排队中"。

> ⚠️ **`noreverse` 是必须的**：prompt_toolkit 默认给整个 `bottom-toolbar` 加反显
> （`"bottom-toolbar": "reverse"`），反显会把前景/背景**对调** —— 不写 `noreverse`
> 的话"灰底白字"会被渲染成"白底灰字"，正好反了。

### 文件变更摘要：改了哪个文件、加了几行（v2.8.14）

用户让 AI 改文件时，最想看到的一句话是**这次改动的量**。此前只有
"新建文件: xxx" / "覆盖文件: xxx" 这类**没有量**的提示 —— 用户得自己数 diff。

现在每次文件变更都有一行摘要（`weapon/fs_diff.py::render_change_summary`）：

```
新建 ~/work/a.py  +45
修改 ~/work/b.py  +12 -3
删除 ~/work/c.txt  -120
重命名 ~/work/d.py
```

- **增加用绿色 `+N`，减少用红色 `-N`**；零的行不显示（纯新增只有 `+45`）；
- 动作词按语义着色：新建/追加=绿、修改/重命名/替换=青、删除=红；
- 覆盖**新建 / 覆盖 / 追加 / 删除 / 重命名 / 文本替换**六个入口 ——
  `write_file`、`multi_edit`、`replace_text`、`delete_file` 等工具都走 VFS，
  自动覆盖；
- 行数用 `difflib.SequenceMatcher` 做**行级配对** —— 只有真正被替换的那几行
  才算"删 + 增"，**上下文行不计入**；
- **二进制文件没有"行"的概念** → 只报动作与文件，不报行数；
- **Result 里也带一份增删行数** —— 终端摘要只给用户看，**模型**看不到那行，
  但模型需要知道改动的影响面；
- 路径里的 home 目录缩成 `~`（绝对路径在终端里能省一大截）。

> ⚠️ **颜色常量在调用时查表**（`fs_diff._action_color`），不是存进常量字典 ——
> `ui.ui` 的颜色是**活引用**，存进字典就既跟不上全局关色、测试也 patch 不到。

> ⚠️ **行数统计必须关掉 `difflib` 的 `autojunk`**（`fs_diff._matcher_stats`）。
> autojunk 会把"出现次数超过 1%"的行从锚点表里剔掉，于是文件 ≥200 行且含
> 重复行时**找不到任何锚点** —— 整块内容被算成替换，明明只改了 1 行却报成
> **+250 -250**。**这个数字会经 Result 进入模型上下文**，模型会据此对用户
> 宣称"我改了 250 行"。
>
> 配套三件事（`fs_diff.py`）：
>
> | 做法 | 为什么 |
> |---|---|
> | `autojunk=False` | 锚点表不再剔除重复行 |
> | 先裁公共前后缀（留 3 行上下文） | "改一行 + 后面一大段重复行到文件尾"裁完只剩 1 行 —— 既算得对又快 |
> | `_too_expensive` 做 O(n) 成本预估 | 精确匹配在"两边共享大量重复行"时是 O(n²)，超预算降级到多重集口径 |
>
> ⚠️ **成本指标要用「单行最大配对数」，不能只用「配对总数」**：
> 5 万行**唯一**行的文件配对总数 5 万，实测只要 0.06 秒；而"两行交替重复"
> 的文件配对总数才 4 万，却要 0.4 秒 —— 真正的成本驱动是 difflib 会对**同一行**
> 的每个出现位置都试探延伸。两行交替重复时 max 是 4 万，唯一行时 max 是 1。
> 指标选错就会像本轮第一次那样：预算设在 100 万，对抗用例的工作量恰好落在
> 预算**内**（判断用了 `>`），于是走了慢路径 —— 测试直接挂住 27 秒。
>
> `line_stats` 与 `_format_diff` **共用同一个匹配器** —— 不会出现"摘要说改了
> 1 行、diff 却显示整个文件都变了"。最差用时从 70 秒降到 **0.0084 秒**。

> ⚠️ **行数口径要统一**：`count_text_lines` 与 `count_file_lines` 都按 `\n` 数。
> 不能用 `str.splitlines()` —— 它还把 `\x0b` / `\x0c` / `\u2028` 当换行，
> 同一个文件先建后删会报 `+6` / `-4`。

回归测试：`tests/test_change_summary.py`。

### Shift+Enter：给 prompt_toolkit 补一个键（v2.8.14）

"Shift+Enter" 与 "Enter" 在**大多数终端**里发的是同一串字节（`\r`），终端不告诉程序
"这次带没带 Shift" —— 所以 prompt_toolkit 3.0.52 的键表里根本没有 `s-enter`。

但有一批终端**能**报告修饰键：

| 终端 | 序列 |
|---|---|
| kitty / Ghostty / WezTerm（kitty 协议）/ 新版 VS Code | `ESC [ 13 ; 2 u`（CSI u） |
| iTerm2（需开 "Report modifiers for key presses"）/ xterm 系 | `ESC [ 27 ; 2 ; 13 ~`（modifyOtherKeys） |

`ui/prompt/keys.py::ensure_shift_enter()` 做了两件事：

1. 给 `prompt_toolkit.keys.Keys` 动态补一个 `ShiftEnter`（值 `s-enter`）——
   枚举建好后不能再加成员，只能按 prompt_toolkit 自己的结构补进
   `_member_map_` / `_value2member_map_`；
2. 把上面两种序列登记进 `ANSI_SEQUENCES`，并**清掉前缀缓存**
   （`_IsPrefixOfLongerMatchCache` 是"查过就记住"的字典，不清会把新序列拆成一堆单字符，
   屏幕上就是 `[13;2u` 乱码）。

TUI 里 `"s-enter"` 与 `"c-s"` 绑到**同一个处理器**（`FanRenPrompt._steer_current_input`）。

> ⚠️ **诚实边界**：终端**不**报告修饰键时（如 macOS 自带 Terminal.app），Shift+Enter
> 与 Enter 在字节层面无法区分 —— 那种终端下 Shift+Enter 等同于 Enter（排进下一轮队列）。
> 此时用 **Ctrl+S** 达到同样的"注入当前轮"效果。

### 安全确认的输入通道（v2.8.7 修假死）

工具执行跑在**后台线程**（`repl/queue.py` 的 worker），而 stdin 被**主线程**的
prompt_toolkit 占着（raw 模式）。安全确认若在后台线程直接 `input()`，两个读者抢
同一个 fd —— prompt_toolkit 的读取器先拿到按键，用户敲的 Y/A/F/N 全被吞进输入框，
`input()` 永远等不到 → 终端**完全没反应**（每按一次回车只是把一条空消息塞进队列）。

修法是「确认中转站」（`fr_cli/security/interactive.py`）：

| 角色 | 动作 |
|---|---|
| 后台线程（发起确认） | `BROKER.request(key, desc)` 阻塞等答案；超时（300s）→ 按拒绝 |
| 主线程（拥有 stdin） | 拿到用户输入后 `deliver_if_confirm(text)` 把 Y/A/F/N 送回去 |

关键边界：

- **只有非主线程发起的请求才走中转站** —— 主线程自己发起确认时（斜杠命令触发的高危
  操作）此刻没有 prompt_toolkit 在读 stdin，裸 `input()` 才是对的；走中转站会自己
  等自己（死锁）。
- **中转站默认关闭** —— 只有 `main.py` 检测到 prompt_toolkit 会话才 `enable()`；
  非 TTY / 批处理 / HTTP 服务 / bot 场景保持裸 `input()`，**零行为变化**。
- **fail-closed** —— 超时、退出（`/exit`）、Ctrl+D 一律 `cancel_all()` 按拒绝处理，
  不让后台线程死等把进程拖住。
- **不误判授权** —— 只有 `VALID_ANSWERS`（y/yes/a/f/n/no）算确认答案，其余输入
  一律当普通对话消息处理。

回归测试：`tests/test_confirm_broker.py`。

### 统一方向键选择（v2.8.15：全项目只有一种选法）

项目此前"让用户从固定选项里选"有**两套操作方式**并存：

- 四阶安全确认（后台线程）→ 方向键选择
- 其余二十来处（斜杠命令、配置向导、Agent 覆盖确认、OCR 引擎选择……）→ 裸 `input()`
  敲字母或编号（`[Y/n]` / `[1/2/3]` / `ID:`）

同一件事两种操作方式，用户得先记住该敲哪个键。v2.8.15 **统一成只有一种**：
**↑↓ 移动 + Enter 确认 + Esc / Ctrl+C / Ctrl+D 取消**。

唯一入口：`security/interactive.py::ask_choice(desc, choices, ...)`。
调用方不关心走的是哪条路，只拿到选项的 value。

| 位置 | 职责 |
|---|---|
| `security/interactive.py::ask_choice` | **唯一入口** —— 按运行上下文自动降级（见下表）；与四阶确认、是/否确认共用全局确认锁 |
| `ui/prompt/tui.py::FanRenPrompt.select_choice` | 主线程方向键选择器（复用主会话）；`confirm()` 是它的薄封装 |
| `ui/prompt/fallback.py::FallbackPrompt.select_choice` | 无 TTY 时的同名接口 —— **自动取消**，不读 stdin |
| `security/interactive.py::ask_yes_no` | 是/否确认 —— 委托 `ask_choice`，不再自己实现裸 `input()` 回退 |
| `security/security.py::ask` | 四阶确认的主线程路径也改走 `ask_choice`（默认项 = **拒绝**，高危操作不默认放行） |
| `security/interactive.py::set_active_prompt` | 进程级登记"当前 REPL 的 prompt 对象" —— 四阶确认拿不到 AppState，只能走这个指针 |

降级链（`ask_choice` 内部）：

| 场景 | 行为 |
|---|---|
| 后台线程 + 中转站可用 | 注册请求 → **主线程代读**（状态栏渲染选项，方向键选） |
| 主线程 + 有 REPL 的 prompt 会话 | **复用主会话**弹方向键选择器 |
| 没有主会话但确实是 TTY（bootstrap 阶段的首次启动向导） | **独立开一个 PromptSession**（此刻 stdin 无竞争读者） |
| 无方向键可按（批处理 / HTTP 服务 / bot / 非 TTY） | **自动取消**（fail-closed，**绝不读 stdin**、绝不阻塞终端） |

关键边界：

- **↑/↓/←/→ 必须双向可用**（v2.8.15 修）。
  ⚠️ 取键名**只能用** `ui/prompt/selector.py::key_name(event)` ——
  prompt_toolkit 3.0.52 的 `KeyPressEvent` **没有** `key` 属性（老版本才有），
  `KeyProcessor` 也没有 `.key`；唯一可靠的来源是 `event.key_sequence` 里的
  KeyPress（`.key` 是 `Keys` 枚举，`str` 子类，值就是 "up"/"down"/…）。
  **别直接拿 `event.key_sequence` 当字符串比** —— 它是 **KeyPress 实例的列表**，
  `kp in ("up", "left")` 恒为 False，于是**四个方向键全部被当成"下一个"**：
  按 ↑ 不会回到上一个，只会一路往下走到底再从头开始。
  同一个 bug 还波及**主输入框**：那里用 `key == "up"` 判断，恒为 False →
  四个方向键全落进最后的 else 分支 → 一律 `cursor_right()`，
  于是 **← 不往左走、↑↓ 永远翻不了历史**。
  实测（pty，3 个选项，生产代码）：修复前 `↑ → 索引 1`（本该回绕到 2）、
  `↓再↑ → 索引 2`（本该回到 0）；修复后 `↑ → 2`、`↓再↑ → 0`，双向回绕。
- **列表里不显示编号**（v2.8.15）。
  交互只有"方向键 + Enter"一种，摆一列 "❯ 1 QQ邮箱" 等于在暗示
  "还能敲编号" —— 两套机制并存只会让用户猜。所以：
  - 选项的**值**用有意义的 id（`qq` / `mysql` / 模型名），不用序号；
  - 渲染时**编号一律不显示**，多字符的值（内部数据）也不显示；
  - **单个字母**的快捷键要显示（安全确认的 Y/A/F/N）—— 那是"一下就能敲"的答案键；
  - 弹窗里敲入**不匹配任何选项**的内容 → 按**取消**处理（fail-closed），
    绝不静默落回高亮项（那等于替用户确认了默认项，默认项常是"是"）。
- **Esc / Ctrl+C / Ctrl+D 一律按取消处理**（fail-closed）。
  旧实现是**间接**兜底：选择器的键绑定里没有 `c-d`，靠 prompt_toolkit 的默认
  绑定让 Ctrl+D 抛 `EOFError`，再被 `except (EOFError, KeyboardInterrupt)`
  兜住。那种兜底依赖"默认绑定恰好抛异常"，prompt_toolkit 换版本就可能变；
  现在**显式接管** `c-d` / `c-c` / `escape`，语义明确。
- **`select_choice` 必须尊重用户键入的字母**（安全边界）。
  方向键交互是主路径，但用户在选择器里敲 `n` 回车时，意图明确是"拒绝"——
  若一律落回高亮项（默认常是"是"），等于**把用户的拒绝变成放行**。
- **`default_index` 必须一路传到底**（安全边界）。
  中转站路径（后台线程）此前**丢弃**了调用方声明的 `default_index`，
  索引恒为 0 ——「默认取消」被反转成「默认放行」，
  "覆盖已有 Agent""授权 autonomous 系统级操作"一路回车就会被放行。
  `ConfirmBroker.register()` 现在接受 `index` 参数。
- **后台线程不得驱动主线程的 PromptSession**（防假死）。
  `ask_choice` 第 2 档（复用主会话）**只允许主线程** —— 两个读者抢同一个
  stdin 就是 v2.8.7 那场"终端假死"。
- **`PromptSession.prompt(key_bindings=...)` 是直接改写 `session.key_bindings`，
  不是合并**（prompt_toolkit 源码：`self.key_bindings = key_bindings`）。
  所以选择器用完**必须还原**，否则主输入框的 Ctrl+S(转向) / Ctrl+O(展开) /
  ↑↓(补全/历史) / Enter(待确认投递) 绑定会被这一次选择**永久顶掉**。
- **主线程发起确认不能走中转站** —— 会自己等自己（死锁）。中转站只对后台线程开放
  （`broker_usable()` 是唯一判定源）。
- 选择行显示在状态栏（`bottom_toolbar` 是**单行**窗口），选项必须**排最左**。
- **同一 key 的多个绑定中最后注册的优先** —— Enter 绑定**不能**加 filter
  （filter 不满足时会导致"什么都不发生"），改为单绑定内分支处理。

回归测试：`tests/test_choice_unified.py`、`tests/test_confirm_broker.py`、
`tests/test_selector_arrow_keys.py`（方向键双向 + 列表不显示编号）。

**v2.8.14 收口**：审计全仓后又找出 5 处漏网的，已一并迁完：

| 位置 | 原来 | 现在 |
|---|---|---|
| `memory/resume.py::ask_resume_choice` | 裸 `input()` 敲 `[y/n/s]` | `ask_choice`（三项） |
| `ui/prompt/fallback.py::confirm` | 裸 `input()` 敲 `[Y/n]` | `ask_choice`（是/否） |
| `ui/prompt/tui.py::_select_choice_text` | 打印编号列表 + 读编号（**死代码**） | **删除** |
| `conf/model_wizard.py` 提示文案 | "输入编号选择,或按 q 取消" | "↑↓ 选择，Enter 确认（Esc 取消）" |
| `ui/prompt/selector.py`、`security/interactive.py` 注释 | 还写着"非 TTY 走裸 input() 分支" | 同步为"非交互一律自动取消" |

现在全仓**只剩一种选法**；剩下的 `input()` 全是**自由文本**输入
（API Key、路径、模型名、别名…）—— 那不是"从固定选项里选"。

### 输入框为空时 ↑↓ 调历史（v2.8.15）

此前 ↑↓ 在单行输入框里**什么也不做**（`cursor_up` 在单行里是空操作），
而"把上一条命令翻出来改"是高频需求。

| 按键 | 行为 |
|---|---|
| ↑（输入框为空） | 调出最近一条历史 |
| ↑（连按） | 连续往回翻 |
| ↓ | 往更新的方向走；走到最新端则**清空输入框** |
| 任意编辑 | 退出历史浏览（下次 ↑ 从最近一条重新开始） |
| ↑↓（输入框有内容） | **不接管** —— 那是补全与光标移动的领地 |

实现要点（`ui/prompt/tui.py`）：

- **"浏览态"要一直保持**（`_hist_idx is not None`）：翻出一条后输入框就有内容了，
  只看"输入框是否为空"会让"连按 ↑ 翻多条"用不了。
- **历史来源用 `history.load_history_strings()`**（每次重读文件），不用
  `get_strings()` —— 后者只返回**已加载**的部分，首次按 ↑ 会没反应。
  两者顺序相反（前者最新在前、后者最旧在前），别混用。
- **程序化写 buffer 要打标记**（`_hist_setting`）：否则自己写进去的文本会被
  `on_text_changed` 当成"用户编辑"，把浏览位置重置掉。
- 提交后（`get_input` 返回）要清 `_hist_idx` —— 否则下一轮 ↑ 会从上次的位置接着翻。
- 历史文件：`~/.fr_cli/history/input_history`（`FileHistory`，跨 session 持久化）。

回归测试：`tests/test_history_nav.py`。

### 韩立 ASCII 形象已彻底移除（v2.8.14）

用户先说「启动不再显示韩立的形象」，随后拍板「**彻底移除韩立形象**」。
移除范围（全部）：

| 对象 | 处理 |
|---|---|
| `fr_cli/ui/hanli.py` | **删除**（半块字符 + 真彩色渲染模块） |
| `fr_cli/assets/hanli_{bust,full}.{ansi,txt}` | **删除**（4 个素材） |
| `-logo` 命令行参数 | **删除**（`frcli -logo` → argparse 报未识别参数） |
| `-noart` 命令行参数 | **删除**（`frcli -noart` → argparse 报未识别参数） |
| `/hanli` REPL 命令 | **删除**（路由表 + 补全表一并清理） |
| `startup_art` 配置项 | 失效（已无任何读取点） |

`-noart` 一度被保留为兼容空参数 —— 但它描述的是**一个已不存在的东西**
（"启动时不显示韩立字符画"）。留着只会让人以为还有东西可关，
用户拍板连它一起删。

启动画面现在只有信息框 + 首次启动的快速上手卡片。

> ⚠️ **别再翻回去**：这条指令一度被**误读**成「韩立不显示了（故障）」，
> 于是做了**反向**操作 —— 把画像提到 `init_config()` 之前、让它更早更稳定地
> 出现。那恰好与指令相反，随后又升级成「彻底移除」。
>
> 回归测试：`tests/test_hanli_removed.py`（18 项）。

### 「是/否」型确认与长操作不假死（v2.8.15）

四阶确认（`security/security.py::ask`）之外，还有一类**是/否**确认
（装依赖、是否继续构建）。它们此前用裸 `input()`，而这些操作跑在 REPL 的
**后台 worker 线程**里 —— 与 prompt_toolkit 抢 stdin，用户敲的 Y 被输入框吞掉
（终端假死），两边同时重绘还会把提示切碎成
`确认安装? [Y/n?[93m需要安装依赖: python-pptx?[0m`。

| 位置 | 职责 |
|---|---|
| `security/interactive.py::ask_yes_no` | 是/否确认 —— 委托统一入口 `ask_choice`（方向键）；与四阶确认**共用全局确认锁**（`security/security.py::confirm_lock`） |
| `security/interactive.py::broker_usable` | 「能否走中转站」的**单一判定源**（中转站已启用 **且** 当前不是主线程）—— `security.py::_use_confirm_broker` 委托它，不再各写一份 |
| `dynamic_builder/dependency_manager.py` | 安装确认走 `ask_yes_no`；pip 用 `Popen` + **后台读线程**实时透传输出，超时杀进程 |

**长操作的三条准则**（凡是"要等外部进程"的工具都适用）：

1. **确认不要用裸 `input()`** —— 后台线程里一律走 `ask_yes_no`
2. **子进程输出要实时透传** —— `capture_output=True` 会让屏幕在等待期一片死寂
   （用户 perception 的"假死"多半来自这里，不是真的卡住）
3. **超时必须杀进程并如实报错** —— 不能无限等

> 回归测试：`tests/test_install_async.py`。

### 系统软件自动安装：告知之后直接装上（v2.8.14）

Python 包走 `dynamic_builder/dependency_manager.py`（pip）；**系统软件**
（brew / apt / dnf / yum / pacman）走 `core/dependency.py`。

| 位置 | 职责 |
|---|---|
| `core/dependency.py::announce` | **先告知**用户要装什么（用户有权看见正在往系统里装什么），返回同样的话便于塞进 Result |
| `core/dependency.py::ensure_system_binary` | 候选名按优先级试；已装好的直接返回，不重复装 |
| `core/dependency.py::_installer_cmd` | 挑本机可用的包管理器；Linux 非 root 用 `sudo -n`（**非交互**） |

> ⚠️ **安全边界**：`install_package` 工具本身声明了 `security="sec_exec"` ——
> AI 调用它仍然要走**四阶安全确认**（y/a/f/n）。本模块管的是"要不要再多问
> 一次'要装吗'"这一层，**不动安全层**。

> ⚠️ **`killpg` 与 `start_new_session=True` 必须成对**（`core/dependency.py`）：
> 没有 `start_new_session=True`，`os.getpgid(proc.pid)` 返回的是 **fr-cli 自己
> 的 pgid**，`os.killpg` 会把整个应用连人带进程一起干掉。brew / apt 装包时会
> spawn 孙进程（解压、configure、跑脚本），只 `proc.kill()` 杀直接子进程，
> 孙进程会被 reparent 到 init 继续跑。

> ⚠️ **超时判断必须在循环体顶部**：`for line in proc.stdout` 会阻塞到 EOF，
> 子进程活着但 stdout 不关时（brew/apt 卡在锁上、等着交互输入）**永远等不到
> EOF** —— 超时判断若放在读完之后，就等于没有超时，线程被永久挂住。
> 正确写法是「后台读线程 + 队列 + 循环体顶部判 deadline」（见
> `dependency_manager.py::_pip_install_streaming`）。

> 回归测试：`tests/test_system_dependency.py`（21 项，含"旧实现会挂死"的
> 实证：把实现退回旧写法，测试会卡住而不是通过）。

### 启动时自动检测 PyPI 新版本（v2.8.14）

启动时顺手查一下 PyPI 上有没有新版本，**有才问一句**，用户选「立即更新」才升。

| 位置 | 职责 |
|---|---|
| `core/update_check.py::fetch_latest_version` | 查 PyPI JSON API（`/pypi/fr-cli/json`），3 秒超时 |
| `core/update_check.py::check_update` | 比较版本号（复用 `breakthrough/update.py` 的三元组比较） |
| `core/update_check.py::should_check` | **节流**：默认 24 小时最多查一次；上次失败 1 小时后可重试；配置 `update_check: false` 可关；间隔设 `0` = 每次都查 |
| `core/update_check.py::maybe_prompt_update` | 检测 → 有新版才提示 → 用户选「立即更新」才升 |
| `repl/bootstrap.py::bootstrap` | 挂载点（横幅之后、REPL 之前） |

> ⚠️ **和 `breakthrough/update.py` 是两套机制**：那个查第三方服务
> （`up.seeknew.cn`）走"下载源码 ZIP → 覆盖安装目录"；这个查 **PyPI 官方
> JSON API**，走**标准 `pip install --upgrade`** —— 对 `pip install fr-cli`
> 装的用户来说这才是真正能用的那条路。

**六条边界**（每条都有回归测试）：

1. **已是最新版本时完全静默** —— 不提示、不输出（用户明确要求）；
2. **只提示，不偷偷更新** —— 用户不选就什么都不发生；
3. **默认停在「稍后再说」** —— 回车**不会**升级（fail-closed，与四阶确认同惯例）；
4. **非交互环境不提示、不联网** —— bot / 批处理 / CI 里没人能按方向键；
5. **网络失败静默跳过** —— 查不到更新不是错误，绝不让启动卡住；
6. **editable 安装不自动升级** —— 开发者的 `pip install -e .` 被 PyPI 正式包
   顶掉等于**丢掉他的本地改动**，改为提示用 git 更新。

> ⚠️ **重启是免费的**：提示发生在启动阶段（还没开始对话），所以更新成功后
> 用 `os.execv` 重启当前进程**不丢任何会话状态**。`os.execv` 直接替换进程
> 映像，不留孤儿进程。

> 回归测试：`tests/test_update_check.py`（37 项）。

### 显示层与交互（v2.8.7 重构）

| 能力 | 实现位置 | 要点 |
|---|---|---|
| 代码块语法高亮 | `ui/syntax.py` | 零依赖（不用 pygments）；关键字/字符串/注释/数字分色；关色时**原样返回** |
| 长回答折叠 | `ui/markdown_stream.py` | 阈值 60 行 → 「头部 + 折叠提示 + 尾部」；正常长度回答**流式体验零损失** |
| Ctrl+O 展开 | `core/collapse.py` + `ui/prompt/tui.py` | 折叠内容进登记表（最多 5 条），Ctrl+O 原样打印回来 |
| `@` 文件补全 | `ui/prompt/completer.py` | Agent 命中优先；否则补全单层文件/目录路径 |
| 状态栏分栏 | `ui/prompt/status.py` | 左右分栏 + **全局优先级**裁剪（模型/忙碌状态永不丢） |
| 上下文占用预警 | `ui/prompt/status.py` | ≥80% 黄、≥100% 红；分母是 `context_compress_threshold` |
| 工具参数展示 | `command/executor_dispatch.py` | `_report_tool_start/_report_tool_end` 上报工具名 + 关键参数摘要 |
| 工具来源与失败原因 | `command/executor_dispatch.py` + `ui/prompt/status.py` | 来源用 ContextVar 传递（`tool_source_scope`）；失败原因红色显示，保留到本轮结束 |
| 首次上手卡片 | `repl/bootstrap.py::print_onboarding_card` | 只出现一次（`onboarding_card_shown` 标志）；框线按显示宽度对齐并随终端宽度自适应；含一条可抄的示例 |
| 多行粘贴降级 | `repl/paste.py` + `main.py` | `/paste` 读到 EOF（Ctrl+D）或单独一行 `.` 为止，整段作为**一条消息**提交；现代终端靠 bracketed paste 自动生效，本命令是不支持该协议时的出路 |
| token 显示口径 | `core/usage.py::format_token_usage` | **唯一真相源**：状态栏与回答末尾同一格式（`↓in ↑out Σtotal`）、同一占比分母 |
| **语义色分层（v2.8.9）** | `ui/markdown_stream.py` + `core/stream.py` | 答案=绿、思考=暗色、**问句=青**（启发式：以问号结尾的行）；降级渲染路径（`markdown=False`）只做思考/答案色，**问句青色未覆盖**（chunk 级无行边界） |
| **工具结果回显（v2.8.9）** | `command/executor_dispatch.py::_echo_tool_result` | `✓ 工具名`（绿）/ `✗ 工具名: 原因`（红）；headless 与 `FR_CLI_NON_INTERACTIVE` 静默。此前工具结果**只回给模型不回显给用户** |
| **等待/失败状态色（v2.8.9）** | `ui/prompt/status.py` | 等待=黄、失败=红 —— spinner 不再占用红色 |
| **工具调用折叠（v2.8.14）** | `ui/tool_fold.py` + `ui/markdown_stream.py` | 工具参数里的换行是 **JSON 转义**过的 → 整个标记是**一行** → 行数折叠（60 行）根本不触发。渲染层识别四种标记形态（`【调用：】`/`【并行调用：】`/`【命令：】`/整行裸 JSON），超 120 字符换一行摘要，原文进 `core/collapse.py`（Ctrl+O 可展开）。**只折叠显示，不改 AI 原文** |
| **队列面板（v2.8.14）** | `ui/prompt/tui.py::_queue_panel` | 排队中的问题列在输入框下方：`bottom_toolbar` **多行**渲染，灰底白字 + ①②③ 序号，按提交顺序；最多 5 条，其余折叠成"… 还有 N 条" |
| **Shift+Enter（v2.8.14）** | `ui/prompt/keys.py::ensure_shift_enter` | 给 prompt_toolkit 补 `s-enter` 键 + 登记 kitty/xterm 的 Shift+Enter 序列；与 Ctrl+S 绑同一个处理器。终端不报告修饰键时不可用（见上文诚实边界） |
| **终端标题（v2.8.14）** | `ui/ui.py::set_terminal_title` | 发 OSC 序列把窗口/标签标题设成 `frcli`（默认是前台进程名 `Python`）；非 TTY 与批处理模式不写 |
| **文件变更摘要（v2.8.14）** | `weapon/fs_diff.py::render_change_summary` | 每次文件变更打印一行"动作 + 文件 + 绿 `+N` / 红 `-N`"；覆盖新建/修改/追加/删除/重命名/文本替换六个入口。行数用 `SequenceMatcher` 行级配对（上下文行不计入）；Result 里也带一份（**模型**看不到终端那行） |

> ⚠️ **工具调用折叠只动显示层**：`core/tool_protocol.py` 解析出来的原文不受影响，
> 工具执行与上下文回填照旧。改这条链路时别把"显示"与"执行"耦合在一起。

**颜色常量是"活引用"**（`ui/ui.py::_LiveColor`）：`from fr_cli.ui.ui import RED` 拿到的是
str 子类实例，取值时实时回读 `_COLOR_STATE`。所以运行时 `set_no_color(True)` 对
**所有**模块生效 —— 这在旧实现里做不到（按值 import 拿到的是 import 期的副本，
全局关色对 95 个模块无效）。`CYAN + BOLD` 这类组合返回的也是活引用。

> ⚠️ **不要**在别处再写 `from fr_cli.ui.ui import RED` 然后指望运行时改色 ——
> 现在虽然能工作，但正确姿势是 `from fr_cli.ui import ui as _ui` + `_ui.RED`
> （PEP 562 动态代理，见 `ui/markdown_stream.py`）。

---

## Agent 分身系统

### 设计目标

Agent 分身系统允许用户创建独立的 AI Agent（分身），每个 Agent 拥有独立的：
- **persona.md** —— 角色设定 / 系统提示词
- **memory.md** —— 长期记忆（可读写）
- **skills.md** —— 技能说明（供 AI 参考）
- **agent.py** —— 可选的自定义 Python 执行逻辑（必须实现 `run(context, **kwargs)`）
- **workflow.md** —— 可选的工作流定义（多步骤编排）
- **config.json** —— 可选的专属模型配置（provider / model / key），Agent 执行时自动切换为该模型

Agent 存储在 `~/.fr_cli/agents/<name>/` 目录下。

### 创建 Agent 的四种方式

1. **AI 自动生成**：`/agent_create <name> <description>` —— 调用大模型生成完整 Agent（persona + skills + code + workflow），创建完成后可通过 `/agent_run`、`@name` 或让大模型调用 `agent_call` 使用
2. **从已有代码铸造**：`/agent_forge <name>` —— 从历史消息中提取最近一段包含 `def run(context, **kwargs)` 的 Python 代码，直接保存为 Agent
3. **自动检测提示**：当 AI 回复中包含 `def run(context, **kwargs)` 和 `\`\`\`python` 代码块时，程序自动弹出提示，输入名称即可保存
4. **手动创建**：直接在 `~/.fr_cli/agents/<name>/` 目录下创建 `agent.py`（必须包含 `run(context, **kwargs)` 入口），可选补充 `persona.md`、`skills.md`、`workflow.md`

> **插件 vs Agent 分身的区分**：包含 `def run(args='')` 的代码会被识别为**插件**（保存到 `~/.fr_cli/plugins/`），包含 `def run(context, **kwargs)` 的代码会被识别为 **Agent 分身**（保存到 `~/.fr_cli/agents/`）。

### 模块职责

- **`agent/manager.py`** —— 分身掌管者
  - `create_agent_dir(name)`：开辟 Agent 洞府
  - `list_agents()`：列出所有分身
  - `delete_agent(name)`：抹除分身
  - `load_persona/memory/skills(name)`：读取设定
  - `save_persona/memory/skills(name, content)`：写入设定
  - `load_agent_config(name)` / `save_agent_config(name, data)`：读取/写入专属模型配置 `config.json`
  - `load_agent_module(name)`：动态加载 `agent.py`

- **`agent/executor.py`** —— 分身执行器
  - `run_agent(name, state, **kwargs)`：执行单个 Agent
  - `delegate_to_agent(name, state, pipeline_input, **kwargs)`：管道化委托（前一 Agent 输出作为后一输入）
  - `run_multi_agent(names, state, initial_input, **kwargs)`：多 Agent 流水线协作

- **`agent/dispatch.py`** —— `@agent_name` 调度器
  - `dispatch_agent_call(state, text)`：解析 `@name 任务` 并调用 `run_agent()` 执行
  - 在 REPL 主循环中拦截以 `@` 开头的输入，实现“@name 任务”一键召唤

- **`agent/workflow.py`** —— 工作流引擎
  - `load_workflow(name)` / `save_workflow(name, content)`：读写 workflow.md
  - `parse_workflow(text)`：解析 Markdown 格式工作流为步骤列表
  - `run_workflow(name, state, user_input, **kwargs)`：按步骤执行工作流
  - 支持模板变量：`{{step1.result}}`、`{{user_input}}`、`{{agent.persona}}` 等

- **`agent/server.py`** —— HTTP 服务（分身对外接口）
  - `AgentHTTPServer(state, host, port)`：HTTP 守护线程
  - 提供 REST API：`GET /agents`、`GET /agents/<name>`、`POST /agents/<name>/run`、`POST /agents/<name>/workflow`
  - 零额外依赖（标准库 `http.server`）

### Agent 模型绑定

每个独立 Agent 可配置专属大模型，执行时自动切换，不影响全局默认模型。配置持久化在 `~/.fr_cli/agents/<name>/config.json` 中。

**命令：**
```
>>> /agent_model my_agent                    # 查看当前配置
>>> /agent_model my_agent deepseek:deepseek-chat   # 设置专属模型
>>> /agent_model my_agent --key sk-own-key   # 设置独立 API Key（可选）
>>> /agent_model my_agent clear              # 清除配置，恢复全局默认
```

**config.json 格式：**
```json
{
    "provider": "deepseek",
    "model": "deepseek-chat",
    "key": ""
}
```

- `provider` + `model`：指定道统和模型（两者均非空时生效）
- `key`：可选的独立 API Key；若为空，回退到全局 `providers` 中对应道统的 Key
- Agent 代码中通过 `context["provider"]` 和 `context["model"]` 可感知当前绑定的道统

### 调用 Agent 分身的方式

创建 Agent 后，有三种调用方式：

1. **命令行调用**
   ```
   >>> /agent_run my_agent 请帮我总结 README.md
   ```

2. **@ 前缀快捷调用（REPL）**
   ```
   >>> @my_agent 请帮我总结 README.md
   正在召唤 Agent [my_agent]...
   ...
   ```
   主循环会拦截以 `@` 开头的输入，解析 Agent 名称和任务后直接进入 Agent 执行器，不会当作普通对话发送给大模型。

3. **让大模型作为工具调用**
   当用户请求适合交由某个 Agent 处理时，大模型会在 system prompt 的工具列表中看到可用的 Agent 列表，并输出：
   ```
   【调用：agent_call({"name": "my_agent", "user_input": "请帮我总结 README.md"})】
   ```
   系统自动执行该调用，并将结果回写给大模型生成最终回答。

### 蜂群协作（Swarm）

蜂群功能允许同时调用多个**任务单元**协作处理任务，支持三种模式。每个任务单元可以是：
- 自定义 Agent 分身
- 内置 Agent（`@local` / `@remote` / `@db` / `@spider` / `@RAG` / `@stock`）
- 注册表工具（`search_web` / `read_file` / `ocr_recognize` 等）
- 任意 `/` 命令
- MCP 外部工具
- 自定义插件

**任务名称格式：**
```
agent:myagent              # 自定义/远程 Agent
@local 或 builtin:local    # 内置 Agent
tool:search_web            # 注册表工具
cmd:/web 搜索词            # 命令字符串（/ 开头也可自动识别）
mcp:fs/read_file {"path": "/tmp/a.txt"}  # MCP 工具
plugin:myplugin            # 自定义插件
```

无显式前缀时自动推断优先级：Agent > 内置 Agent > 插件 > 工具 > 命令。

1. **并行模式（parallel）**
   多个任务同时独立处理同一任务，互不干扰。
   ```
   >>> /swarm parallel coder,reviewer 帮我检查这段代码
   >>> /swarm parallel @local,tool:search_web 分析项目并搜索相关资料
   ```

2. **议会模式（council）**
   多个任务分别给出结果，再由大模型综合汇总成最终结论。
   ```
   >>> /swarm council planner,coder,reviewer 设计一个用户登录模块
   >>> /swarm council @stock,@db 综合分析某只股票和相关财务数据
   ```

3. **流水线模式（pipeline）**
   多个任务串联执行，前一个任务的输出作为后一个任务的输入。
   ```
   >>> /swarm pipeline planner,coder 设计并实现一个快速排序
   >>> /swarm pipeline tool:search_web,cmd:/write report.md 搜索并保存报告
   ```

大模型调用方式：
```
【调用：swarm_run({"mode": "council", "names": ["planner", "coder"], "user_input": "设计登录模块"})】
```

### Agent Team 协作小组（v2.8.9）

蜂群是**用户手动点名** Agent 跑**同一个**任务；Agent Team 是**自动拆解**用户请求
→ 自动指派成员 → 自动聚合。三段式流水线：

| 阶段 | 实现 | 做什么 |
|---|---|---|
| 规划 Planner | `agent/team.py::TeamPlanner` | LLM 读用户请求 + 成员清单 → 输出子任务 JSON |
| 执行 Runner | `agent/team.py::AgentTeam._execute` | 子任务并行（`ThreadPoolExecutor` + 真实整体 deadline） |
| 聚合 Aggregator | `agent/team.py::AgentTeam._aggregate` | LLM 综合各成员产出，去重 / 补全 / 解决冲突 |

**成员模型**

- `main` —— **通用成员**：用全局 LLM 直接完成子任务，**零配置可用**
  （没有自建 Agent 也能开团队）。它是**纯文本**调用，**不调用工具**
  （不读写文件、不执行命令）—— 要干活的子任务得指派给具备工具的 Agent
- 具体 Agent 名 —— 本地分身 / 远程 Agent / 内置 Agent
  （`local` / `remote` / `spider` / `db` / `RAG` / `stock`），
  统一走 `agent/client.py::call_agent` 分发

**开关**

```bash
>>> /agent_team on        # 开启：普通对话自动走团队流程
>>> /agent_team off       # 关闭：恢复普通单模型对话
>>> /agent_team           # 查看状态 + 可用成员清单
>>> /agent_team run 任务   # 一次性跑一轮，不改变开关状态
```

开关写在 `config.json` 的 `agent_team_enabled`。**路由优先级**：团队模式
> 计划模式 > MasterAgent 主控 —— 团队是显式开关，不该被静默接管；
`/agent_team off` 即恢复原有顺序（`core/chat/pipeline.py::_route_mode`）。

大模型调用方式：

```
【调用：agent_team_run({"user_input": "评估这个产品的可行性"})】
```

**诚实边界**

- 拆解与聚合各额外消耗 1 次 LLM 调用；只有 1 个子任务时跳过聚合
- Python 无法强杀线程：超时的子任务线程会继续跑完，但不再阻塞返回
- 规划失败 → **如实降级**为"单成员 `main` 直接做整件事"，不返回空列表
- 规划器指派了不存在的成员 → 退回 `main`，**不编造成员名**

> 蜂群议会（council）汇总历史上一直失败：`_summarize_with_llm` 调的是
> `client.chat.completions.create`（OpenAI SDK **内部**对象），不是 fr-cli
> 客户端的公开接口。现在统一走 `core/llm/completion.py::complete_text`
> （内部用公开的 `stream_chat` + 韧性模块的重试/降级/思考-答案分离）。

### 动态构建（Dynamic Builder）

fr-cli 支持根据用户需求**自主安装依赖并动态生成工具**，生成后的工具立即注册到命令注册表，可供用户和 AI 调用。

**触发方式：**

```bash
# 手动触发
>>> /build 生成一个二维码识别工具
>>> /build 把图片转换成 ASCII 艺术
>>> /build 查询 Hacker News 热榜

# AI 自动触发
>>> 帮我生成一个二维码
【调用：dynamic_build({"requirement": "生成一个二维码识别工具"})】
```

**管理已构建工具：**

```bash
>>> /build list
>>> /build del qr_tool
```

**工作流程：**

1. **需求规划**：LLM 判断需求是否已被现有能力覆盖；若未覆盖，输出构建计划（工具名、依赖、参数、别名、触发词）。
2. **依赖安装**：自动检查并提示安装所需的 `pip` 包，默认需要用户确认。
3. **代码生成**：LLM 生成包含 `run(deps, **kwargs)` 入口的 Python 代码。
4. **持久化与注册**：代码保存到 `~/.fr_cli/dynamic_tools/<name>.py`，元数据写入 `registry.json`，并立即注册到 `ToolRegistry`。
5. **自动加载**：fr-cli 启动时自动加载所有已构建的工具。

**沙箱隔离（v2.8.7 / P0-1）：**

动态工具是 **LLM 生成的代码**。v2.8.6 及以前它直接在 fr-cli **主进程**里 `exec()` ——
无沙箱、无超时、无资源限制，bot 场景下构成完整的 RCE 链（平台消息 → prompt injection → 模型调 `/build` → 任意代码在主进程执行）。

v2.8.7 起改为 **父进程授权 + 子进程执行 + 能力 RPC 回代理**：

```
┌─ 父进程（fr-cli）────────────────┐        ┌─ 子进程（受限）───────────┐
│ 静态 AST 校验                    │  stdin │ 受限 builtins（无 open）  │
│ 安全确认 sec_exec（Y/A/F/N）       │ ─────→ │ 受限 import 守卫           │
│ 派生子进程 + 最小环境 + rlimit    │        │  ├ vfs   真实 VFS（路径沙盒）│
│ 宿主线程收 RPC → 用真实 deps 执行  │ ←rpc── │  ├ cfg   脱敏副本          │
│   并按 sec_* 再走一次确认         │ stdout │  ├ security 拒绝一切       │
└──────────────────────────────────┘        │  └ web_c/mail_c/…  ←代理───┘
                                            │      执行 run(deps, **kw)   │
                                            └────────────────────────────┘
```

- **静态校验**（`validate_dynamic_code`）：禁导入 `os`/`sys`/`subprocess`/`socket`/`requests`/`pathlib`/`pickle`/`fr_cli` 等；禁内置 `open`/`eval`/`exec`/`compile`/`input`；禁 `__class__`/`__globals__`/`__subclasses__` 等 dunder
- **运行时兜底**：子进程内置 `__import__` 守卫 + 受限 builtins 字典（`open` 直接不存在）；放行模块里夹带的黑名单模块属性会被清洗（如 `logging.os`）
- **凭证不出主进程**：`deps.cfg` 传的是脱敏副本（api key / secret / token / password 全部替换为 `***`）
- **网络与文件只走 deps**：`deps.web_c` / `deps.mail_c` / `deps.disk_c` / `deps.client` / `deps.mcp` 是 RPC 代理，实际调用回到父进程执行，并按 `sec_fetch_web` / `sec_send_mail` / `sec_write` / `sec_exec` / `sec_mcp_call` 走**真实**确认
- **超时与资源限额**：默认 30s（`meta["timeout"]` 可调），超时后杀掉整个进程组；子进程内设 `RLIMIT_CPU` / `RLIMIT_AS` / `RLIMIT_FSIZE` / `RLIMIT_NPROC`
- **每次调用都要确认**：动态工具注册时 `security="sec_exec"`，走正常 Y/A/F/N 流程

> ⚠️ **诚实边界**：子进程**不是**操作系统级沙箱。它仍能用自己的 Python 能力访问真实文件系统与网络（只要不写 `open()`），第三方 pip 依赖也能读写本机文件。本层提供的是 **崩溃隔离 + 超时 + 资源限额 + 凭证隔离 + 静态白名单 + import 守卫**。真正的内核级隔离需要 Landlock（Linux）/ Seatbelt（macOS），属独立议题。

**代码约定：**

- 动态工具必须包含 `def run(deps, **kwargs)` 函数（`run` 至少要能接收一个位置参数 `deps`）
- `deps` 包含：`vfs`, `mail_c`, `web_c`, `disk_c`, `plugins`, `lang`, `security`, `cfg`, `client`, `model_name`, `mcp`
- **沙箱内 `deps.security` 是一律拒绝的桩** —— 授权永远在父进程做，不要在工具里调用它
- **沙箱内 `deps.client.stream_chat(...)` 返回列表**（不是生成器），遍历取 `chunk["content"]`
- **沙箱内 `deps.cfg` 是脱敏副本**，凭证字段恒为 `***`
- 文件操作走 `deps.vfs`（`read`/`write`/`append`/`ls`/`cd`/`exists`/`list_dirs`/`grep_text`/`delete`，语言参数传 `deps.lang`）
- 网络访问走 `deps.web_c`（`search`/`fetch`），邮件走 `deps.mail_c`（`inbox`/`read`/`send`），云盘走 `deps.disk_c`（`ls`/`cd`/`up`/`down`）
- 返回 `Result`，其中 `Result.error` 为 `None` 或错误字符串（仍兼容 `(result, error)` 解包）
- `breakthrough/update.py` 与 `agent/server.py` 已加入 Result 化，HTTP 接口统一返回 `{"result": ..., "error": ...}`
- 第三方依赖缺失时，应在函数内部捕获 `ImportError` 并返回安装提示

**相关文件：**

- `fr_cli/dynamic_builder/planner.py` — 需求规划
- `fr_cli/dynamic_builder/dependency_manager.py` — 依赖检查/安装
- `fr_cli/dynamic_builder/code_generator.py` — 代码生成（prompt 含沙箱限制说明）
- `fr_cli/dynamic_builder/registry_manager.py` — 持久化与注册（注册时静态校验，调用时进沙箱）
- `fr_cli/dynamic_builder/sandbox.py` — 父进程侧沙箱（静态校验 / 协议编解码 / RPC 宿主 / 超时 / rlimit / 凭证脱敏）
- `fr_cli/dynamic_builder/sandbox_worker.py` — 子进程侧执行器（受限 builtins / import 守卫 / RPC 客户端）
- `fr_cli/dynamic_builder/runner.py` — 主流程编排
- `fr_cli/repl/commands/build.py` — `/build` 命令
- `fr_cli/command/registered/dynamic_build.py` — `dynamic_build` AI 工具

### 内置 Agent 使用指南

**@local — 本地系统操作**
```
>>> @local 查看当前目录下最大的10个文件
正在分析本地操作...
建议命令: find . -type f -exec ls -lh {} + | sort -k5 -rh | head -10
是否执行? [Y/n]: Y
```

**@remote — 远程 SSH 操作**
```
>>> @remote myserver 查看磁盘空间
正在为 [myserver](Linux) 生成远程命令...
建议命令 (myserver): df -h
是否执行? [Y/n]: Y
```
- 首次使用自动启动配置向导，配置文件：`~/.fr_cli/remote/hosts.json`

**@spider — 智能网页爬虫**
```
>>> @spider https://example.com 2
开始爬取: https://example.com | 深度: 2
爬取完成 | 成功: 15 个页面 | 保存目录: web_20240115/
```
- 依赖: `pip install requests selenium`

**@db — 数据库智能助手**
```
>>> @db mydb 查询最近7天注册用户
正在分析 Schema...
生成 SQL: SELECT COUNT(*) FROM users WHERE created_at >= DATE_SUB(NOW(), INTERVAL 7 DAY);
是否执行? [Y/n]: Y
返回 1 行: {'COUNT(*)': 342}
```
- 支持：MySQL / PostgreSQL / SQL Server / Oracle
- 配置文件：`~/.fr_cli/database.json`

**@RAG — 本地知识库问答**
```
>>> @RAG 项目的部署流程是什么
正在同步知识库...
正在检索知识库并生成回答...
```
- 向量库：ChromaDB（嵌入式 `PersistentClient`，自动启动，无需单独服务）

**@stock — 股票/量化交易助手**
```
>>> @stock 查询茅台股价
正在分析股票数据...
贵州茅台 当前价格 ...

>>> @stock 买入 600519 1500.00 100
模拟交易确认: 动作=BUY 代码=600519.SH 数量=100 价格=1500.00
是否执行? [y/N]: y
[OK] 模拟交易已记录
```
- 数据源：akshare（免 key）、麦蕊 API（需 token）、tushare（需 token）
- 交易能力：当前仅提供模拟交易记录，真实交易 API 需自行扩展
- 配置命令：
  - `/stock_config setup` — 交互式配置向导
  - `/stock_config source akshare|mairui|tushare|trade`
  - `/stock_config key mairui <key>` / `/stock_config token tushare <token>`
- 嵌入模型：all-MiniLM-L6-v2（向量检索，取 top-8 片段）
- 综合生成：将检索到的片段一次性交给大模型，由其综合回答并标注来源
- 配置命令：`/rag_dir <目录路径>` — 设置目录并首次同步
- 手动同步：`/rag_sync [路径]` — 立即向量化新文件/更新文件
- 独立守护进程：`/rag_watch start [目录] [--interval N]` — 启动持久化后台监控进程
  - `/rag_watch stop` — 停止守护进程
  - `/rag_watch status` — 查看守护进程状态
  - `/rag_watch log [--lines N]` — 查看守护进程日志
- 监控模式说明：
  - 内置模式（`/rag_dir` 后自动启动）：daemon 线程，fr-cli 退出后终止
  - 独立模式（`/rag_watch start`）：系统级子进程，脱离终端，日志写入 `~/.fr_cli/rag/watcher.log`

### MasterAgent 自我进化主控

**设计目标**：一个类似 OpenClaw 的中央控制器。启用后接管所有普通对话（`/` 命令、`!` shell、`@` 前缀仍保持原有逻辑），通过 ReAct 循环自主调用工具，每 10 次交互自动反思并进化 prompt。

**存储位置**：`~/.fr_cli/master/`

**配置文件体系（有漏即补）**：

| 文件 | 类型 | 说明 | 默认内容 |
|------|------|------|----------|
| `persona.md` | 文本 | 人设文件，用户可自定义系统人设，覆盖默认 prompt | 核心职责 + 执行原则 |
| `skills.md` | 文本 | 技能装备文件，描述特殊能力与高级用法 | 高级规划 + 自我进化 + 状态感知 |
| `memory.json` | JSON | 交互记忆，记录每次工具调用的成功/失败 | `{"interactions": []}` |
| `evolution.json` | JSON | 进化记录，prompt 追加 + 成功/失败模式统计 | `{"success": [], "failure": [], "prompt_addon": ""}` |
| `session.json` | JSON | 会话状态，当前任务 + 任务历史 + 上下文笔记 | `{"current_task": null, "task_history": [], "context_notes": ""}` |
| `status.json` | JSON | 状态文件，启用状态 + 统计 + 时间戳 | `{"enabled": false, "total_interactions": 0, "evolution_count": 0}` |

首次初始化时，`_ensure_all_master_files()` 会自动检查并补全缺失的默认配置文件。

**核心类**：`agent/master.py` 中的 `MasterAgent`（通过 mixin 组装，行为方法分布在三个独立 mixin 模块中）

**文件分布**：

| 文件 | 职责 |
|------|------|
| `master.py` | 主类骨架：`__init__`、状态管理 `toggle` / `is_enabled` / `status`、mixin 组装 |
| `master_storage.py` | 存储层：配置文件路径、默认值、文件 I/O、错误分类 `_classify_error`、`_ensure_all_master_files` |
| `master_prompt.py` | 默认 system prompt 模板（中文/英文/规划/反思） |
| `master_loop.py` | ReAct 主循环 mixin：`handle` / `_extract_tool_calls` / `_execute_tool` |
| `master_prompt_builder.py` | Prompt 组装 mixin：`_build_tools_desc` / `_build_system_prompt` / `_detect_artifacts` |
| `master_reflect.py` | 反思进化 mixin：`_record_interaction` / `_get_recent_memory` / `_get_failure_hint` / `_maybe_compress_messages` / `_reflect_and_evolve` |

| 方法（按 mixin 分布） | 说明 |
|------|------|
| `__init__` / `toggle` / `is_enabled` / `status` | 主类骨架（master.py） |
| `_ensure_all_master_files` / `_classify_error` | 存储层辅助（master_storage.py） |
| `handle(user_input, context_messages=None, background=False)` | ReAct 主循环（master_loop.py） |
| `_extract_tool_calls(text)` | 从 AI 回复中提取 ```tool 代码块 / 【调用：...】格式（master_loop.py） |
| `_execute_tool(tool_name, params)` | 通过注册表执行工具（master_loop.py） |
| `_build_tools_desc` / `_build_system_prompt(lang)` | Prompt 组装（master_prompt_builder.py） |
| `_detect_artifacts(txt, lang, background)` | 插件/Agent 自动产物检测（master_prompt_builder.py） |
| `_record_interaction` / `_get_recent_memory` / `_get_failure_hint` / `_maybe_compress_messages` | 记忆与压缩（master_reflect.py） |
| `_reflect_and_evolve(...)` | 每 10 次交互触发反思与 prompt 进化（master_reflect.py） |

**ReAct 循环伪代码**：
```python
for step in range(8):
    txt = call_llm(history)
    if "【最终答案】" in txt:
        return extract_final_answer(txt)
    actions = extract_tool_calls(txt)
    for action in actions:
        obs = execute_tool(action["tool"], action.get("params", {}))
        history.append({"role": "system", "content": f"Observation: {obs}"})
        record_interaction(action, obs)
```

**后台隔离执行**：`MasterAgent.handle(user_input, context_messages=None, background=False)` 支持传入独立的 `context_messages` 并标记 `background=True`。Hermes 后台任务使用该参数，避免后台执行污染用户主会话的 `state.messages`、上下文摘要和自动存档；同时禁用交互式产物检测，改为进入 `PersistentReviewQueue`。

---

### Hermes 后台自治任务引擎

**设计目标**：把 Hermes 从独立的 HTTP stub 升级为真正的后台自治任务引擎，拥有持久化任务队列、调度器、与 MasterAgent 联动的执行能力。

**存储位置**：`~/.fr_cli/hermes/`

| 文件 | 说明 |
|------|------|
| `tasks.json` | 持久化任务队列（状态、优先级、重试、结果） |
| `goals.json` | 持久化目标与里程碑 |
| `analytics.json` | 任务统计 |
| `hermes.log` | 运行日志 |
| `review_queue.json` | 后台产物审核队列（插件/Agent 代码） |
| `daemon.json` / `daemon.pid` / `daemon.stop` | 独立守护进程配置与生命周期标记 |

**核心类**：`agent/hermes.py`

| 类/方法 | 说明 |
|---|---|
| `PersistentTaskManager` | 基于 `JsonStore` 的持久化任务队列，支持优先级、重试、状态过滤 |
| `PersistentGoalTracker` | 持久化目标追踪 |
| `HermesScheduler` | 后台轮询调度器（daemon thread），每 5 秒执行 pending 任务 |
| `HermesEngine` | 统一入口，负责任务创建、调度、执行、HTTP daemon 管理 |
| `HermesEngine.create_task(...)` | 创建后台任务，默认 `execution_mode="sandbox"`；`autonomous` 任务默认 PAUSED |
| `HermesEngine.confirm_task(id)` | 显式确认 autonomous 任务，使其以 `full_auto` 执行 |
| `HermesEngine._execute_task(task)` | 设置环境变量 → 隔离 state.messages → 调用 MasterAgent → 记录结果 |
| `PersistentReviewQueue` | `agent/review_queue.py`，后台非交互产物审核队列 |
| `HermesManager` | `agent/hermes_manager.py`，管理独立 Hermes 子进程 |
| `hermes_daemon_process.py` | 独立守护进程入口，脱离 REPL 运行 HermesEngine + HTTP 服务 |

**安全执行模式**：

| 模式 | 说明 | 沙盒操作（读/写/搜索） | 系统操作（shell/exec/邮件/MCP） |
|---|---|---|---|
| `sandbox`（默认） | 后台任务默认模式 | 自动放行 | 非交互时默认拒绝 |
| `autonomous` | 完全信任该任务 | 自动放行 | 自动放行 |
| `interactive` | 不走后台，仅占位 | 按当前模式 | 按当前模式 |

**REPL 命令**：

```
/hermes start [port]                  # 启动独立 HTTP 守护进程（子进程）
/hermes stop                          # 停止守护进程
/hermes status                        # 查看守护进程与任务统计
/hermes task [--autonomous|-a] <描述>  # 创建后台任务（默认 sandbox 模式）
/hermes confirm <id>                  # 确认 autonomous 任务
/hermes list [status]                  # 列任务
/hermes log <id>                      # 查看任务结果/日志
/hermes cancel <id>                   # 暂停任务
/hermes review                        # 查看后台产物审核队列
/hermes review approve <id> [name]    # 批准并安装队列中的产物
/hermes review reject <id>            # 拒绝队列中的产物
```

**HTTP API**（默认 `127.0.0.1:8765`，写端点需 Bearer Token）：

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/health` | 健康检查 |
| GET | `/info` | 引擎状态 |
| GET | `/tasks` | 任务列表 |
| GET | `/tasks/<id>` | 单个任务 |
| POST | `/tasks/<id>/confirm` | 确认 autonomous 任务 |
| POST | `/task` | 创建任务；`execution_mode=autonomous` 返回 `needs_confirmation` |
| POST | `/execute` | 提交命令任务（不再直接 subprocess） |
| POST | `/chat` | 提交对话任务给 MasterAgent |
| POST | `/goal` | 创建目标 |
| GET | `/goals` | 目标列表 |
| GET | `/analytics` | 统计 |
| GET | `/review` | 审核队列列表 |
| POST | `/review/<id>/approve?name=xxx` | 批准并安装产物 |
| POST | `/review/<id>/reject` | 拒绝产物 |

**任务执行超时**：
- 单个 Hermes 任务默认最大执行时间为 300 秒。
- 可通过环境变量覆盖：`export FR_CLI_HERMES_TASK_TIMEOUT=600`。
- 超时后任务会按重试策略重试，达到最大重试次数后标记为 `FAILED`，错误信息包含“执行超时”。

---

### 全局控制命令

为方便用户，fr-cli 提供一键启停与全局状态查看命令。

#### `/autostart` — 一键启动所有后台服务

```text
/autostart                              # 使用默认端口启动所有服务
/autostart --agent-server 17890         # 指定 Agent HTTP 端口
/autostart --hermes 8765                # 指定 Hermes 端口
/autostart --agent-server 17890 --hermes 8765
```

启动项包括：
- 启用 MasterAgent（若未启用）
- Agent HTTP 服务（默认端口 17890）
- Hermes 独立 HTTP 守护进程（默认端口 8765）
- Gatekeeper 独立守护进程
- 同步 Cron 定时任务配置

每项服务的启动结果会单独显示；已运行的服务会显示“已在运行”而不重复启动。

#### `/status` — 查看 fr-cli 全局状态

```text
/status         # 人类可读面板
/status json    # 输出 JSON
```

展示内容包括：
- 当前 provider / model / API Key 是否已配置
- 自主模式（`manual` / `sandbox_auto` / `full_auto`）
- MasterAgent 是否启用及交互次数
- Agent HTTP 服务、Hermes 守护进程、Gatekeeper 运行状态
- Hermes 任务统计（pending / running / completed / failed / paused）
- 审核队列 pending 数量
- Cron 定时任务数量
- 已加载插件数量、Agent 分身数量
- RAG 监控状态（若配置了知识库）

---

### 按日期自动存档会话

**存储位置**：`~/.fr_cli/sessions/auto/YYYY-MM-DD_NN.json`

**核心模块**：`memory/session.py` + `memory/incremental.py`

| 函数 | 说明 |
|------|------|
| `create_session(msgs)` | 生成 `YYYY-MM-DD_NN.json`，NN 自动递增 |
| `update_session(path, msgs)` | **增量**写入：只追加新增消息到 `.delta`，累计到阈值做一次全量 snapshot |
| `list_sessions()` / `load_session(idx)` / `delete_session(idx)` | 管理接口 |

> **存储格式 v2（增量）**：`YYYY-MM-DD_NN.json`（snapshot，标 `"version": 2`）
> + `YYYY-MM-DD_NN.delta`（增量，每行一条消息）+ `YYYY-MM-DD_NN.meta`
> （增量计数 / 已持久化总数）。读时合并 snapshot + delta。
>
> 存量 v1 文件（messages 直接躺在 json 里）首次写入时**自动迁移**；
> `/undo` 截断历史后增量语义不成立 → **全量重写**。
> `update_session` 内部异常时退回旧的全量写路径，**保证不丢数据**。

**命令**：`/session_list`, `/session_load <idx>`, `/session_del <idx>`

---

### 工作流格式示例

```markdown
# 工作流：数据分析助手

## 步骤1：收集数据
- **action**: search_web
- **params**:
  - query: "{{user_input}}"

## 步骤2：整理内容
- **action**: ai_generate
- **params**:
  - prompt: "整理以下搜索结果：{{step1.result}}"

## 步骤3：保存报告
- **action**: invoke_tool
- **params**:
  - tool: write_file
  - path: report.md
  - content: "{{step2.result}}"
```

- 支持的步骤 action：`ai_generate`、`invoke_tool` / `tool`、`execute_cmd` / `cmd`、`agent_call`、`save_memory`
- `params` 中可指定 `timeout`（秒）为单步设置执行超时，如 `timeout: 30`
- `params` 中可指定 `retry_count` 为重试次数
- 执行前会自动检测 `{{stepN.result}}` / `{{stepN.error}}` 之间的循环依赖，发现环则直接返回错误

### HTTP API 示例

```bash
# 在 fr-cli 中启动服务
>>> /agent_server start 8080
Agent HTTP 服务已启动: http://0.0.0.0:8080

# 外部系统调用
curl http://localhost:8080/agents
curl http://localhost:8080/agents/my_agent
curl -X POST http://localhost:8080/agents/my_agent/run \
  -H "Content-Type: application/json" \
  -d '{"input": "请分析这个需求", "timeout": 120}'
curl -X POST http://localhost:8080/agents/my_agent/workflow \
  -H "Content-Type: application/json" \
  -d '{"input": "Python 最新特性", "timeout": 180}'
```

- `/run` 默认超时 120 秒，`/workflow` 默认 180 秒，可通过请求体 `timeout` 字段覆盖（最大 600 秒）
- 超时返回 HTTP 504，响应体包含 `{"result": null, "error": "...超时..."}`

### 蜂群协作（Swarm）

多个**任务单元**可组成**蜂群**，以并行、议会或流水线模式协同完成复杂任务。蜂群由 `fr_cli/agent/swarm.py` 中的 `SwarmEngine` 驱动，任务解析与执行统一收敛到 `fr_cli/agent/swarm_resolver.py` 的 `SwarmTaskResolver`。

任务单元支持：自定义 Agent、内置 Agent（`@local` / `@remote` / `@db` / `@spider` / `@RAG` / `@stock`）、注册表工具、`/` 命令、MCP 工具、自定义插件。

**协作模式**

| 模式 | 说明 | 适用场景 |
|---|---|---|
| `parallel` | 并发独立调用每个任务，返回各自结果 | 多角度并行分析、批量处理 |
| `council` | 先并行执行，再由大模型汇总为一致结论 | 评审、投票、共识生成 |
| `pipeline` | 串联执行，前一任务输出作为后一任务输入 | 分阶段加工（搜索→整理→保存） |

**任务名称格式**

```
agent:myagent              # 自定义/远程 Agent
@local 或 builtin:local    # 内置 Agent
tool:search_web            # 注册表工具
cmd:/web 搜索词            # 命令字符串（/ 开头也可自动识别）
mcp:fs/read_file {"path": "/tmp/a.txt"}  # MCP 工具
plugin:myplugin            # 自定义插件
```

**命令示例**

```
>>> /swarm parallel coder,reviewer 帮我review这段代码
>>> /swarm council researcher,writer 调研并总结 Python 3.13 新特性
>>> /swarm pipeline extractor,summarizer 从报告中提取关键点并生成摘要
>>> /swarm parallel @local,tool:search_web 分析项目并搜索资料
>>> /swarm pipeline tool:search_web,cmd:/write report.md 搜索并保存报告
```

**AI 调用示例**

```
【调用：swarm_run({"mode": "council", "names": ["coder", "reviewer"], "user_input": "帮我review这段代码"})】
```

- `names`：任务名称列表，逗号分隔
- `max_workers`：最大并发数，默认 5，上限 10
- 某个任务失败时仅记录 `error` 字段，不影响蜂群整体执行

---

## AI 调用格式

### 内置工具（结构化调用）

AI 使用 `【调用：tool_name({"参数": "值"})】` 格式，参数为标准 JSON。

| 工具名 | 参数示例 | 说明 |
|--------|----------|------|
| `write_file` | `{"path": "a.md", "content": "..."}` | 写入文件 |
| `read_file` | `{"path": "a.md"}` | 读取文件 |
| `list_files` | `{}` | 列出目录 |
| `change_dir` | `{"path": "dir"}` | 切换目录 |
| `append_file` | `{"path": "a.md", "content": "..."}` | 追加内容 |
| `delete_file` | `{"path": "a.md"}` | 删除文件 |
| `rename_file` | `{"old_path": "a.md", "new_path": "b.md"}` | 重命名文件 |
| `replace_text` | `{"path": "a.md", "old_text": "foo", "new_text": "bar", "use_regex": false}` | 文本替换（支持正则） |
| `grep_text` | `{"path": "a.md", "pattern": "regex", "use_regex": true}` | 正则/文本匹配 |
| `search_web` | `{"query": "搜索词"}` | 联网搜索 |
| `fetch_web` | `{"url": "https://..."}` | 抓取网页 |
| `ping_host` | `{"host": "example.com"}` | ping 探测 |
| `port_scan` | `{"host": "192.168.1.1", "ports": "22,80,443"}` | 端口扫描 |
| `ip_scan` | `{"network": "192.168.1.0/24"}` | IP 存活扫描 |
| `network_devices` | `{"network": "192.168.1.0/24"}` | 网络设备发现 |
| `ssh_command` | `{"host": "srv", "user": "root", "command": "uptime"}` | SSH 执行远程命令 |
| `scp_transfer` | `{"host": "srv", "user": "root", "local_path": "a.txt", "remote_path": "/tmp/a.txt", "direction": "up"}` | SCP/SFTP 文件传输 |
| `generate_image` | `{"prompt": "描述"}` | 生成图片 |
| `analyze_image` | `{"path": "img.jpg", "text": "问题"}` | 图片分析 |
| `mail_inbox` | `{}` | 查看收件箱 |
| `mail_read` | `{"id": "1"}` | 读取邮件 |
| `mail_send` | `{"to": "a@b.com", "subject": "主题", "body": "正文"}` | 发送邮件 |
| `cron_add` | `{"command": "/ls", "interval": 60}` | 添加定时任务 |
| `cron_list` | `{}` | 列出定时任务 |
| `cron_del` | `{"id": "1"}` | 删除定时任务 |
| `disk_ls` | `{}` | 列出云盘文件 |
| `disk_up` | `{"local": "a.txt", "remote": "/b.txt"}` | 上传文件 |
| `disk_down` | `{"remote": "/b.txt", "local": "a.txt"}` | 下载文件 |
| `save_session` | `{"name": "session1"}` | 保存会话 |
| `list_sessions` | `{}` | 列出会话 |
| `export_session` | `{}` | 导出为 Markdown |
| `set_model` | `{"name": "glm-4-flash"}` | 切换模型 |
| `set_key` | `{"key": "xxx"}` | 设置 API Key |
| `set_limit` | `{"limit": 4096}` | 设置 token 上限 |
| `set_lang` | `{"code": "zh"}` | 切换语言 |
| `generate_chart` | `{"type": "bar", "labels": ["A", "B", "C"], "values": [10, 20, 30], "title": "销售"}` | 生成控制台图表（bar/pie/line） |
| `swarm_run` | `{"mode": "council", "names": ["coder", "reviewer"], "user_input": "帮我review这段代码"}` | 蜂群协作：并行/议会/流水线多 Agent 协作 |
| `ocr_recognize` | `{"path": "invoice.pdf"}` | OCR 识别图片或 PDF 中的文字 |
| `mcp_call` | `{"server": "fs", "tool": "read_file", "arguments": {"path": "/tmp/a.txt"}}` | 调用 MCP 外部神通 |
| `mcp_list` | `{}` | 列出 MCP 服务器及工具 |

### MCP 外部神通

MCP (Model Context Protocol) 允许连接外部服务器，将其工具纳入 AI 调用范围。

**配置格式**（`~/.fr_cli/config.json`）：
```json
{
    "mcp": {
        "servers": [
            {
                "name": "fs",
                "transport": "stdio",
                "command": "npx",
                "args": ["-y", "@modelcontextprotocol/server-filesystem", "/tmp"],
                "env": {},
                "enabled": true
            }
        ]
    }
}
```

**管理命令**：`/mcp_list`, `/mcp_add`, `/mcp_del`, `/mcp_enable`, `/mcp_disable`, `/mcp_refresh`

### 多源信息融合框架

当用户请求涉及信息获取时，系统采用**双源回答与汇总**模式：

1. **第一轮（并行收集）**：
   - AI 先基于自身知识给出初步回答（直接输出在回复文本中）
   - 同时调用相应的外部工具（search_web、mcp_call、agent_call 等）获取补充信息

2. **第二轮（融合整理）**：
   - 系统将所有信息源结构化合并后再次提交给大模型
   - 大模型基于多源信息整理成完整、准确、结构清晰的最终答案
   - 若不同来源存在冲突，以最新/最权威来源为准，或明确标注不确定性

3. **保存意图检测**：
   - 若用户原始请求中包含"保存"关键词，第二轮会追加提示，强制 AI 调用 `write_file` 保存最终内容

### 自定义插件（命令方式）

插件保持传统命令格式：`【命令：/plugin_name 参数】`

---

## 配置系统

配置文件路径：`~/.fr_cli/config.json`

默认配置字典（由 `conf/config.py` 定义）：

```python
{
    "key": "",                  # Zhipu API Key
    "provider": "zhipu",         # 当前道统
    "model": "glm-4-flash",     # 默认模型
    "providers": {               # 各道统独立配置
        "deepseek": {"key": "", "model": "deepseek-chat"},
        "kimi": {"key": "", "model": "moonshot-v1-8k"}
        # 每个 provider 还可选配置：
        #   "base_url": "...",            # 自定义通用 API Base URL
        #   "token_plan_base_url": "...", # Token Plan / 订阅套餐专用 Base URL
        #   "is_token_plan": true         # 标记为 Token Plan 变体，将自动使用 token_plan_base_url
    },
    "limit": 20000,             # 最大 token 上限
    "allowed_dirs": [],         # VFS 允许的目录列表
    "lang": "zh",               # 界面语言 (zh / en)
    "aliases": {},              # 命令别名
    "auto_confirm_forever": False,  # 安全：永久放行
    "mail": {},                 # 邮件配置
    "disk": {},                 # 网盘配置
    "mcp": {"servers": []},     # MCP 外部神通服务器列表
    "ocr": {                    # OCR 文字识别配置
        "provider": "",         # 复用全局 providers 中的厂商（如 zhipu / deepseek / kimi）
        "model": "",            # OCR Vision 模型名（如 glm-4v）
        "key": "",              # 专属 API Key（可选，为空则使用全局厂商 key）
        "base_url": "",         # 自定义接口地址（provider 为空时使用）
        "prompt": ""            # 默认 OCR 提示词
    },
    "stock": {                  # 股票/量化交易配置
        "default_source": "akshare",
        "akshare": {"enabled": true},
        "mairui": {"enabled": false, "key": "", "base_url": "https://api.mairui.club"},
        "tushare": {"enabled": false, "token": ""},
        "trade": {"enabled": false, "api": "", "key": "", "secret": "", "base_url": ""},
        "portfolio": {}         # 模拟持仓
    },
    "usage_prices": {           # Token 费用估算表（单位：元/千 tokens）
        "deepseek": {
            "deepseek-chat": {"prompt": 1.5, "completion": 6.0}
        }
    },
    # ---- v2.8.7 新增 ----
    "llm_timeout": 0,           # LLM 单次请求超时秒数（0 → 用客户端默认 60）
    "swarm_timeout": 60,        # 蜂群整体超时秒数（到 deadline 立即返回，未完成任务按部分失败语义上报）
    "agent_team_timeout": 180,  # Agent Team 整体超时秒数（与 swarm_timeout 解耦；每个子任务都是一次完整 LLM 生成）
    "context_compress_threshold": 4000,  # 自动压缩阈值（0 = 关闭）
    "context_compress_keep_recent": 5,   # 压缩时保留最近几轮
    "context_compress_tiers": 3,         # 早期对话分层摘要的段数（1 = 单段合并的旧行为）
    "master": {                 # MasterAgent ReAct 循环的运行时预算
        "max_steps": 8,         # 单次任务最大工具调用步数
        "max_repeat_calls": 3, # 同一 tool+params 累计成功几次即判定死循环
        "step_retries": 1       # 单步工具失败后的重试次数（0 = 不重试）
    }
}
```

其他运行时数据目录：
- `~/.fr_cli/sessions/manual/` — 会话历史 JSON 文件
- `~/.fr_cli/plugins/` — 用户插件 `.py` 文件
- `~/.fr_cli/context.json` — 上下文记忆摘要
- `~/.fr_cli/usage.json` — LLM 调用用量统计（文件权限 0o600）
- `~/.fr_cli/agents/<name>/config.json` — Agent 专属模型配置
- `~/.fr_cli/agents/<name>/progress.json` — Agent 定时任务执行进度

> **配置统一收敛**：所有用户配置（cron / m365 / database / remote.hosts / gatekeeper / hermes.daemon）都已合并到 `~/.fr_cli/config.json` 的对应命名空间下（cron / m365 / databases / remote / gatekeeper / hermes.daemon）。`fr_cli/conf/config.py` 提供 `load_namespace(key, default, old_path)` / `save_namespace(key, value)` 工具函数，**支持点分路径**（如 `hermes.daemon`）和**老文件自动迁移**。
> 
> 旧独立文件（cron.json / m365.json / database.json / remote/hosts.json / daemon/config.json / hermes/daemon.json）在首次加载时会**自动迁移到主配置**，迁移成功后旧文件会被重命名为 `*.migrated`，作为一次性备份。
> 
> 仅 `~/.fr_cli/agents/<name>/config.json` 保留为独立文件 —— 因为每个 Agent 的配置是独立的、动态增删的，放在主配置会污染根命名空间。
> 
> **统一持久化抽象**：`fr_cli/core/store.py:JsonStore` 提供原子写、默认回退、权限控制与线程安全。目前用于 `usage.json`、`context.json`、Agent `progress.json`、Gatekeeper 进程 PID/Stop 文件等"运行时数据"类文件（这些不是配置而是状态）。

---

### OCR 文字识别配置

OCR 功能支持两种识别引擎：
- **vision**（默认）：通过 OpenAI 兼容的多模态 Vision API 识别，需配置模型与 Key。
- **paddle**：本地 PaddleOCR 引擎，离线识别，无需 API Key。

**配置方式：**

```bash
# 交互式配置向导
>>> /ocr_config setup

# 切换识别引擎
>>> /ocr_config engine paddle
>>> /ocr_config engine vision

# 直接设置字段（vision 引擎）
>>> /ocr_config provider zhipu
>>> /ocr_config model glm-4v
>>> /ocr_config key sk-xxx          # 可选，覆盖全局 key
>>> /ocr_config base_url https://... # 自定义接口时使用
>>> /ocr_config prompt "请提取所有发票字段"
```

**字段说明：**

| 字段 | 说明 |
|---|---|
| `engine` | 识别引擎：`vision`（默认）或 `paddle` |
| `provider` | 复用全局 `providers` 中的厂商；留空则使用 `base_url` + `key` 自定义接口 |
| `model` | Vision 模型名，如 `glm-4v`、`moonshot-v1-8k`、`deepseek-vl` 等 |
| `key` | 专属 API Key；为空且 `provider` 非空时，自动回退到该厂商全局 key |
| `base_url` | 自定义 OpenAI 兼容接口地址，仅在 `provider` 为空或未知时生效 |
| `prompt` | 默认 OCR 提示词，可引导模型输出表格、字段、翻译等 |

**使用示例：**

```bash
>>> /ocr screenshot.png
>>> /ocr invoice.pdf
>>> /ocr /path/to/scan.jpg
```

**依赖安装：**

PDF 识别依赖 `pymupdf`：

```bash
pip install pymupdf
```

PaddleOCR 引擎依赖 `paddleocr` 与 `paddlepaddle`：

```bash
pip install paddleocr paddlepaddle
```

---

## 代码风格指南

### 注释与命名

- **注释使用中文**，且大量使用修仙/玄幻隐喻。修改代码时应保持这一风格一致性。
- 示例术语映射：
  - 洞府 = 目录/工作区
  - 法宝 = 插件
  - 轮回 = 会话
  - 结界 = 定时任务
  - 神通 = 命令/能力
  - 本命元神 = 核心状态 (AppState)
  - 祭炼 = 保存/编译
  - 腾云驾雾 = 云盘
  - 卷轴 = 文件

### 导入风格

- 标准库导入放最前，常合并为一行：`import sys, os, re, subprocess`
- 第三方库次之：`from zhipuai import ZhipuAI`, `from openai import OpenAI`
- 多模型抽象层：`from fr_cli.core.llm import BaseLLMClient, ZhipuLLMClient, OpenAICompatibleClient`
- 内部模块使用绝对导入：
  ```python
  from fr_cli.conf.config import load_config, save_config, init_config
  from fr_cli.lang.i18n import T
  ```

### 静态检查

- 项目已配置 `ruff`，启用 `F` + `E` + `W`。
- 因历史风格保留部分忽略项：`E401`（多导入一行）、`E701/E702`（单行 if/return）、`E402`（可选依赖延迟导入）、`E501`（行长度）、`E741`（单字母变量）、`E731`（lambda 赋值）、`F403/F405`（star import）。
- 提交前运行：
  ```bash
  ruff check fr_cli tests        # 2026-11-25 起 tests/ 也纳入门禁（此前长期有 19 处报错）
  .venv/bin/python -m pytest tests/ -q
  ```
- ⚠️ **CI 目前只门禁 `ruff check fr_cli/`**（`.github/workflows/tests.yml`）——
  `tests/` 的 lint 靠人自觉。新增测试文件请自己跑一遍上面的命令。

---

## 测试说明

项目已有完整测试套件：

- `tests/test_a2a_and_providers.py` — 多提供商测试
- `tests/test_integration_real.py` — 集成测试（配置/LLM/Agent/工作流）
- `tests/test_master_prompt_fix.py` — MasterAgent Prompt 格式修复测试
- `tests/test_model_config.py` — 模型配置与 LLM 客户端测试
- `tests/test_workflow.py` — Agent 工作流引擎测试
- `tests/test_new_providers.py` — 新提供商测试（MiniMax/Kimi）
- `tests/test_ocr.py` — OCR 文字识别测试
- `tests/test_stock.py` — StockShareAgent 股票/量化助手测试
- `tests/test_swarm.py` — 蜂群多 Agent 协作测试
- `tests/test_plan.py` — 计划模式测试
- `tests/test_dynamic_builder.py` — 动态构建系统测试
- `tests/test_dynamic_sandbox.py` — 动态工具子进程沙箱回归测试（隔离 / 超时 / 参数传递 / import 守卫 / 凭证脱敏 / 进程回收）
- `tests/test_function_calling.py` — 原生 function calling（tools 透传 / 流式分片归并 / 拒绝回退 / tool 消息回填）
- `tests/test_steering.py` — 流式期间可交互（Ctrl+S 注入 / Ctrl+C 语义拆分 / 队列深度 / 状态栏）
- `tests/test_display_ux.py` — 显示层（颜色活引用 / 代码高亮 / 长回答折叠 + Ctrl+O / 状态栏分栏与裁剪 / @ 文件补全 / 首次上手卡片含框线对齐与"不丢配置"回归）
- `tests/test_ux_backlog.py` — UX 欠账（token 统一口径 / `/paste` 多行粘贴 / 模糊命令建议 / 原生 FC 并行 / 安全确认互斥 / 会话增量持久化）
- `tests/test_master_loop_limits.py` — MasterAgent ReAct 运行时预算（死循环检测 / 单步重试 / MAX_STEPS 可配）
- `tests/test_parallel_isolation.py` — 并行工具 msgs 隔离 + Result 异常类型保留
- `tests/test_token_estimate.py` — 中英混排 token 估算
- `tests/test_trace.py` — trace / span 埋点
- `tests/test_metrics_command.py` — `/metrics` 命令与事件名清单自检
- `tests/test_cron_lifecycle.py` — 定时任务计时器停止（`stop()` / `stop_all()`）、默认管理器单一真相源、恢复幂等
- 总计 **2300+ 个测试**（`python -m pytest tests/ -q`）

测试覆盖：VFS、Security、Config、History、Plugin、Cron、Web、WeaponLoader、Recommender、CommandExecutor、ContextMemory、AIToolCallingIntegration、StructuredToolInvocation、MasterAgent、AutoSession、ThinkingModes、PlanMode、Gatekeeper

### 离线评测（eval）

单元测试之外还有一层**离线 eval** —— 回答"改了 prompt / 模型 / 工具描述之后，agent 是变好还是变坏"：

```bash
python tests/evals/run_evals.py
```

不需要 API key、不联网。四个指标：工具选择正确率 / 参数正确率 / 多步完成率 / 越权拦截率。

---

## Bot 统一适配层（v2.8.7 新增）

fr-cli 此前只有**出站**通知（`weapon/notifier.py`：飞书/钉钉/企微/Slack/Discord/Telegram 的 webhook 推送），**没有任何入站通道** —— 机器人在 IM 里说话，没人听得见。

本节描述「统一适配层」：上层只面向统一消息编程，平台差异全部收敛在通道实现里。

### 目录结构

```
fr_cli/bot/
├── core/                       与平台无关的核心
│   ├── message.py              BotMessage / BotReply —— 跨平台统一消息模型
│   ├── channel.py              Channel 抽象基类 + 通道注册表
│   ├── router.py               路由：群里要不要理（@ 判定 / 群白名单）
│   ├── idempotency.py          去重：平台会重投 webhook
│   ├── session_store.py        会话隔离：按 session_key 隔离消息与摘要
│   ├── confirm.py              安全确认：把 Y/A/F/N 搬到聊天窗口
│   ├── confirm_broker.py       确认请求的跨线程配对
│   ├── state_pool.py           状态池：多个会话安全共享运行时
│   └── dispatcher.py           调度器：入站消息 → 执行 → 回复
├── runtime/                    运行时
│   ├── gateway.py              HTTP 网关（统一接收平台 webhook）
│   ├── engine.py               从配置装配出全部组件
│   ├── daemon.py               守护进程（脱离 REPL 独立运行）
│   └── manager.py              进程启停
└── channels/                   各平台实现
    ├── generic.py              通用 webhook（基准实现）
    ├── lark.py                 飞书
    └── telegram.py             Telegram
```

### 新增一个平台

只需三步，**不做任何平台特判**：

1. 在 `fr_cli/bot/channels/<平台>.py` 继承 `Channel`，实现 `parse()` 与 `send()`（可选 `verify()` / `challenge_response()`）
2. 加 `@register_channel` 装饰器登记
3. 在 `~/.fr_cli/bot/config.json` 的 `channels` 里加一段配置

```python
@register_channel
class MyChannel(Channel):
    name = "myplatform"

    def verify(self, headers, payload) -> bool:
        return headers.get("x-signature") == self._expected()

    def parse(self, headers, payload) -> Optional[BotMessage]:
        return BotMessage(channel=self.name, chat_id=payload["chat"], text=payload["text"])

    def send(self, reply: BotReply) -> BotReply:
        requests.post(self.config["url"], json={"chat": reply.chat_id, "text": reply.text}, timeout=10)
        return reply
```

### 执行链路

```
平台 webhook ──► BotGateway (POST /bot/<channel>)
                  │ verify() → challenge_response() → parse()
                  ▼
               BotMessage
                  │
                  ▼
               BotDispatcher
                  │ route()        要不要理（群里是否 @ 我）
                  │ idempotency    是不是重投
                  │ StatePool      借一个隔离的 AppState
                  │ handle_ai_chat 无头模式（不写 stdout）
                  ▼
               SessionStore      按 session_key 存回消息与摘要
                  │
                  ▼
               Channel.send()     发回平台
```

### 关键设计决策

| 决策 | 理由 |
|---|---|
| 通道接口**保持同步** | fr-cli 现有三套 HTTP 服务（`agent/server.py`、`agent/hermes_api.py`、`web/console/handler.py`）都基于标准库 `http.server` 同步模型。改成 async 要连三套一起重写 |
| 网关用 `ThreadingHTTPServer` | `agent/server.py` 是单线程 `HTTPServer`，并发请求直接排队 |
| **立即 ack，异步处理** | 平台 webhook 通常 3~5 秒超时，LLM 调用可能几十秒 |
| 会话摘要**不写全局 config** | `context.summaries` 以全局 `session_name` 为 key —— 多用户场景 A 的摘要会喂给 B。bot 用自己的 `SessionStore` 按 `session_key` 隔离 |
| 状态池而非每会话一个 AppState | 每个 AppState 构造都会 `_restore_cron_jobs()` + `_bootstrap_dynamic_tools()`，几十个会话就是几十倍开销 |
| 确认**超时按拒绝** | fail-closed —— 没人应答时绝不放行高危操作 |

### 无头模式（headless）

`state.headless = True` 时，`core/chat/pipeline*.py` 会：

- `stream_cnt(..., silent=True)` —— 不写 stdout
- 不打印统计行 / 功能推荐 / 工具执行结果
- **跳过交互式产物检测**（`agent/artifact_detector.py` 会 `input()` 索要名称，必然挂死）
- **不写全局 `config.json` 的 `context.summaries`**
- 回复正文通过 `state.last_reply` 回传

判定统一走 `fr_cli/core/headless.py::is_headless(state)`（严格 `is True` 比较，避免测试里的 MagicMock 被当成真）。

### 配置

`~/.fr_cli/bot/config.json`：

```json
{
  "host": "127.0.0.1",
  "port": 8790,
  "pool_size": 2,
  "bot_names": ["凡人"],
  "group_whitelist": [],
  "require_mention_in_group": true,
  "confirm_timeout": 120,
  "dedup_ttl": 3600,
  "channels": {
    "lark": {"app_id": "", "app_secret": "", "verification_token": ""},
    "telegram": {"bot_token": ""}
  }
}
```

### REPL 命令

```
/bot_start            启动 Bot 守护进程（别名 /bot）
/bot_stop             停止
/bot_status           查看状态与统计
/bot_config           查看 / 修改配置
/bot_channels         列出已实现的通道与配置状态
```

### 运行时文件

| 文件 | 说明 |
|---|---|
| `~/.fr_cli/bot/config.json` | Bot 配置 |
| `~/.fr_cli/bot/sessions/` | 会话持久化（按 session_key 隔离） |
| `~/.fr_cli/bot/bot.pid` | 守护进程 PID |
| `~/.fr_cli/bot/bot.stop` | 停止标记 |
| `~/.fr_cli/bot/bot.log` | 运行日志 |

---

## Harness 改造（v2.8.7 新增）

### 统一工具调用协议层（`core/tool_protocol.py`）

**问题**：历史上 AI 工具调用有**两套独立实现**，容错强度不一致 ——

| 路径 | 实现 | 容错 |
|---|---|---|
| 传统流式对话 | `command/executor_parse.py` | JSON → `ast.literal_eval` → 正则宽松解析（三级） |
| ReAct / MasterAgent | `agent/master_loop.py` | 【调用：…】**只走 `json.loads`** |

后果（live 实测）：同一段 AI 文本在传统路径能被兜底救回，在 ReAct 路径被**静默丢弃** —— 用户看到"AI 好像想调工具但什么都没发生"。

**改造**：`core/tool_protocol.py` 成为唯一真相源，两条旧路径都改为委托。

```python
from fr_cli.core.tool_protocol import extract_calls, parse_tool_args

calls = extract_calls(ai_text)      # ToolCall 列表，覆盖全部格式
params = parse_tool_args(arg_str)    # 三级回退的参数解析
```

支持的格式：【调用：tool({...})】/ ```tool 围栏 / 裸 JSON / `<tool_call>` XML / 对象数组。
参数解析失败会返回带 `error` 的 `ToolCall`（不静默丢弃），让上层有机会把错误反馈给模型自纠正。

### 可注入的确认策略（`security/strategy.py`）

原 `security/security.py::ask()` 把确认硬编码为终端 `input()` —— 无超时、无重试上限、非 TTY 下抛 EOFError。这让 fr-cli 无法作为 bot / 服务端进程运行。

四种策略：

| 策略 | 行为 |
|---|---|
| `TerminalStrategy` | 终端交互 Y/A/F/N（默认，行为与 v2.8.6 一致） |
| `AutoDenyStrategy` | 非交互默认拒绝（fail-closed） |
| `AutoAllowStrategy` | 全部放行（脚本 / CI） |
| `CallbackStrategy` | 外部回调决策（bot：把问题发回聊天窗口） |

`SecurityManager` 持有策略并委托，新增 `set_strategy()` 供运行时替换：

```python
state.security.set_strategy(BotConfirmStrategy(ask_user, timeout=120))
```

`ask_user(question, timeout) -> str` 由 bot 运行时注入（发消息 + 等回复）。

### 并发安全

| 位置 | 改动 |
|---|---|
| `state.messages` | 新增 `get_messages()` / `set_messages()` / `append_message()` / `message_lock()`（`core/app_state_core.py`）。原先读-改-写完全无锁却有 4 个写点 |
| `core/usage.py` | `UsageTracker` 真正线程安全（原先自称线程安全但全文件无 `import threading`）；落盘改为**批量延迟写**（原先每次调用全量重写 10 万条 JSON） |
| `command/registry.py` | 注册表加锁 + 遍历前取快照（动态工具运行时注册与并发 dispatch 竞态） |

### MCP 全面接入

- **schema 注入**：`core/chat/helpers.py::fetch_mcp_desc` 现在输出完整参数 schema（原先只列名字，模型拿不到参数定义就无法正确构造调用）
- **修掉一处隐藏死代码**：原实现读 `srv.tools`，但 `MCPServer` dataclass 根本没有该字段 —— 真实 manager 恒返回空
- **调用超时**：`manager_invocation.py` 用 `asyncio.wait_for` 包裹（原先完全依赖服务端自己返回）
- **跨线程安全**：`call_tool_sync` 在已有 running event loop 的线程里不再抛 RuntimeError（改在新线程里跑）
- **工具缓存**：`manager_tools.py` 按 server 缓存工具列表（TTL 300s），`invalidate_cache()` 手动刷新
- **接入统一注册表**：`mcp_<server>_<tool>` 作为普通工具注册，AI 可直接调用：

```
【调用：mcp_filesystem_read_file({"path": "/tmp/a.txt"})】
【调用：mcp_tool({"server": "fs", "tool": "read_file", "arguments": {...}})]
```

工具发现放在**后台线程**做（`app_state_core.py`）—— MCP server 可能不可达，同步发现会拖慢启动与每轮对话的 prompt 组装。

---

## 安全考量

### 1. 四阶安全确认与自治模式（security/security.py、security/policy.py）

对危险操作（文件读写、命令执行、插件安装等），系统默认会提示用户并等待输入：

- `Y` — 仅允许一次（Once）
- `A` — 本次会话允许（Session）
- `F` — 永久允许（Forever），会写入 `~/.fr_cli/config.json` 的 `auto_confirm` 字典
- `N` / 回车 — 拒绝（Deny）

**自治模式（v2.5.1）**：

通过 `/autonomous [manual|sandbox_auto|full_auto|off]` 或环境变量 `FR_CLI_AUTONOMOUS_MODE` 设置：

- `manual`（默认）：每个 `sec_*` 都询问。
- `sandbox_auto`：`sec_read`、`sec_write`、`sec_fetch_web`、`sec_gen_img` 自动放行；`sec_shell`、`sec_exec`、`sec_send_mail` 等系统级操作仍询问或在非交互时默认拒绝。
- `full_auto`：所有 `sec_*` 自动放行（危险）。

Hermes 后台任务默认使用 `execution_mode="sandbox"`，等价于在任务执行期间设置 `FR_CLI_AUTONOMOUS_MODE=sandbox_auto`。

### 2. 虚拟文件系统沙盒（weapon/fs.py）

- `VFS._resolve()` 使用 `Path.resolve()` 解析后，检查路径前缀是否落在 `allowed_dirs` 内。
- 禁止 `../` 逃逸到允许目录之外。
- 路径检查使用 `== base_path or startswith(base_path + os.sep)`，防止 `/foo` 错误匹配 `/foo-bar`。

### 3. AI 自动工具执行

- 内置工具通过注册表统一调度，参数走结构化 `kwargs`，避免字符串 split 导致的问题。
- `registry.dispatch()` 自动进行参数校验和安全确认。
- `registry.dispatch_cmd()` 用于用户命令，跳过安全确认（由 `main.py` 在调用前确认）。
- 插件通过 `execute()` 解析命令字符串执行。

### 4. 插件子进程隔离（安全加固后）

- 插件名称通过 `name.isidentifier()` 校验，只允许合法 Python 标识符
- 参数使用 `json.dumps()` 序列化传递，消除字符串拼接注入
- 使用 `runpy.run_path(path, run_name="__plugin__", init_globals={"ARGS": json.dumps(args)})` 执行，替代 `subprocess.run([sys.executable, "-c", runner_code], shell=True)` 的字符串拼接方式
- 超时 15 秒，输出捕获后打印

### 5. 定时任务安全

- `CronManager._job_runner()` 使用 `shlex.split(cmd) + shell=False` 替代 `shell=True`
- `add_job` 强制 `interval >= 5`，防止高频执行

### 6. SSH 远程安全

- `agent/builtins/remote.py` 全面改用 `paramiko.SSHClient().connect() + exec_command()`
- 彻底消除 `subprocess.run(ssh_cmd, shell=True)` 的远程命令注入风险

### 7. 网页抓取 SSRF 防护

- `weapon/web.py` 中 `_is_private_url(url)` 拦截：
  - 非 http/https 协议（file://、ftp:// 等）
  - localhost / 127.0.0.1 / 0.0.0.0
  - 私有 IP 段：10/8、172.16/12、192.168/16、169.254/16

### 8. 邮件头注入防护

- `weapon/mail.py` 中邮件头字段过滤换行符（`\r`、`\n`），防止 SMTP 头注入攻击

### 9. 配置文件原子写入

- `conf/config.py` 中 `save_config()` 使用：
  - `tempfile.mkstemp(dir=CONFIG_FILE.parent)` 创建临时文件
  - `os.chmod(fd, 0o600)` 设置仅所有者可读写
  - `os.replace(tmp, CONFIG_FILE)` 原子替换，防竞态条件和截断写入
- ⚠️ **`save_config(c)` 是整文件替换**：`c` 里没有的键，磁盘上那些键就没了。
  - 只改一两个字段时（如置一次性标志）必须用 **`save_config_merge(c)`**（读磁盘 → 逐键覆盖 → 整份写回），
    否则一次局部更新就会抹掉用户其余配置（provider / API Key / 定时任务全丢）。
  - 需要**真正删键**的流程（如 `/providers del`）继续用 `save_config`。

### 10. Agent HTTP 安全

- 默认绑定 `host="127.0.0.1"`（原为 `0.0.0.0`）
- 启动时生成随机 Bearer Token：`secrets.token_hex(16)`
- 所有端点需携带 `Authorization: Bearer <token>`
- CORS 改为按需而非全局 `*`

### 11. 架构解耦带来的安全收益

- `CommandExecutor` 从快照同步改为**动态构建依赖**（`_build_deps(state)`），消除状态不同步导致的安全边界漂移
- `main.py` 已瘦身，命令处理器拆分为 `repl/commands/` 包并由 `repl/router.py` 统一路由，降低单文件复杂度带来的安全风险

---

## 给 AI 助手的快速参考

| 任务 | 建议操作 |
|---|---|
| **添加新 weapon 工具** | **只需在 `command/registry.py` 中用 `@register(...)` 注册一个 handler**，可选在 `WEAPON.MD` 中添加人类可读描述 |
| 添加新 Agent | 在 `~/.fr_cli/agents/<name>/` 下创建 `persona.md` + `memory.md` + `skills.md` + `agent.py`（可选） |
| 添加本机应用启动 | 修改 `weapon/launcher.py` 的 `_APP_ALIASES` 映射表，按平台添加别名 |
| 添加数据库支持 | 修改 `agent/builtins/db.py` 的 `_connect()` 添加新数据库驱动 |
| 添加 RAG 文件类型 | 修改 `agent/builtins/rag.py` 的 `_read_file()` 添加新文件格式解析 |
| 修改 RAG 检索流程 | 修改 `agent/builtins/rag.py` 的 `query()` — 调整嵌入模型、候选池大小、生成 prompt |
| 添加 Excel/CSV 支持 | 修改 `weapon/dataframe.py` 添加新的数据读取/分析方法 |
| 添加 MCP 传输方式 | 修改 `weapon/mcp.py` 添加新传输协议（如 SSE） |
| 添加 Agent 工作流 | 在 Agent 目录下创建 `workflow.md`，使用 `## 步骤N` 格式定义步骤 |
| 启动 Agent HTTP 服务 | 在 CLI 中输入 `/agent_server start [port]`，或直接用 `AgentHTTPServer(state, port=8080).start()` |
| 添加 Agent HTTP 端点 | 修改 `agent/server.py` 的 `_AgentHTTPHandler`，新增路由和处理逻辑 |
| 启动 Gatekeeper 守护进程 | 在 CLI 中输入 `/gatekeeper start`，持久化 Agent HTTP 服务 + 定时任务 + Agent 定时任务 |
| 添加 Agent 定时任务 | 在 CLI 中输入 `/agent_cron_add <agent名称> <秒> [输入]`，Gatekeeper 后台自动执行 |
| 修改定时任务执行逻辑 | 修改 `weapon/cron.py` 的 `CronManager._execute_job()`，支持 shell/agent 两种类型。**注意**：全局默认管理器 `_default_manager` 是唯一真相源（`/cron_list`、`/status`、gatekeeper 同步都读它），不要再 `CronManager()` 新建实例 |
| 使用蜂群调度任意任务 | `/swarm parallel agent:a,@local,tool:search_web,cmd:/ls,mcp:fs/read_file,plugin:myplugin 任务描述` |
| 动态构建新工具 | `/build <需求描述>` 或 AI 调用 `dynamic_build({"requirement": "..."})` |
| 上下文 Token 压缩 | `/context compress` 手动压缩；自动阈值 `/context threshold 8000`；保留轮数 `/context keep 5` |
| 使用 Microsoft 365 邮件 | 配置 Azure AD 应用后执行 `/m365_config setup`，支持 OAuth2 设备码/授权码流 + MFA |
| 添加新配置项 | 修改 `conf/config.py` 的默认字典 `d`，在 `AppState` 中读取并使用 |
| 修改安全策略 | 修改 `security/security.py` 的 `ask()`，确保返回值在 `command/security.py` 的 `SecurityManager.check()` 中正确处理 |
| 切换思维模式 | 在 CLI 中输入 `/mode cot|tot|react|plan`，启用 CoT/ToT/ReAct/Plan 深度推理 |
| 修改思维引擎 | 修改 `core/thinking.py` 的 prompt 模板或 `ThinkingEngine.analyze()` 逻辑；计划模式逻辑在 `core/plan.py` |
| 修改插件机制 | 修改 `addon/plugin.py`，保持 `def run(args='')` 的约定和子进程超时 15 秒的限制 |
| 修改流式输出 | 修改 `core/stream.py` 的 `stream_cnt()`，注意代码块高亮状态机；推理模型的思考内容由 `_yield_chunks` 打 `reasoning` 标记、在此与答案分离（见「推理模型：思考与答案分离」） |
| 修改国际化文本 | 修改 `lang/i18n.py` 的 `I18N` 字典，确保 `zh` 与 `en` 键同时存在 |
| 添加测试 | 在 `tests/` 目录中新增或修改，运行 `python -m pytest tests/ -v` 验证 |
| 发布新版本 | 修改 `pyproject.toml` 的 `version`，运行 `rm -rf build dist *.egg-info && python -m build && twine upload dist/*`（**必须先清陈旧构建产物**，见下） |
| Docker 部署 | 使用 `docker build -t fr-cli -f docker/Dockerfile .` 构建，`docker compose -f docker/docker-compose.yml up fr-cli` 运行；配置通过卷挂载持久化 |

### 发布前：必须清掉陈旧构建产物

⚠️ **setuptools 的 `build_py` 不清理 `build/lib`** —— 源码里删掉的文件会留在
仓库根目录的 `build/lib` 里（该目录被 gitignore，所以 `git status` 看不见）。
于是**任何直接在源码树里构建的路径**都会把"源码已删、产物还在"的文件
原样打进 wheel：

```bash
python -m build --wheel .   # ⚠️ 会打进陈旧 build/lib 里的残留
pip wheel .                 # ⚠️ 同上
pip install .               # ⚠️ 同上
```

默认的 `python -m build`（先打 sdist，**再从解包后的 sdist 构建 wheel**）
碰巧干净 —— 但那是构建顺序的巧合，**不是保证**。

**因此发版前必须**：

```bash
rm -rf build dist *.egg-info
python -m build
python check_release.py dist/     # 闸门会逐个比对产物成员与源码树
twine upload dist/*
```

`check_release.py` 的**陈旧产物残留**检查（`audit_stale_members`）会报
`[ERROR] 陈旧产物残留：fr_cli/xxx 在源码树中已不存在（build/ 未清理？）`。
它查的是**通用规则**（产物里的包文件必须仍在源码树中），不是硬编码某个
文件名 —— 任何模块被删而 `build/` 没清，都会被抓到。

⚠️ `twine upload dist/*` 是通配上传 —— `dist/` 里若躺着旧版本的 wheel，
会一起被提交（PyPI 会因版本已存在而报错，整个上传中断）。
`rm -rf dist` 一起清掉。

---

## 自主增强收尾（OpenClaw/HermesAgent 对齐）

以下能力在 v2.5+ 中加入，用于提升 autonomous 任务的自我管理与进化能力：

| 能力 | 用法 / 入口 | 关键文件 |
|---|---|---|
| 自动目标分解 | `/hermes goal [--autonomous] [--tags a,b] <目标描述>` 或 HTTP `POST /goal`（带 `decompose=true`） | `agent/hermes/engine.py`, `agent/hermes/managers.py` |
| 子任务依赖 / 链式执行 | 任务 `dependencies` / `chain_next` 字段；调度器自动检测循环依赖 | `agent/hermes/engine.py`, `agent/hermes/scheduler.py` |
| 自动生成物验证 | 动态构建的工具注册后会立即自测；失败自动回滚 | `dynamic_builder/runner.py`, `dynamic_builder/registry_manager.py` |
| 失败驱动自我学习 | MasterAgent 按 `(tool, error_type)` 统计失败，生成 `failure_hints` 并注入 system prompt | `agent/master_reflect.py`, `agent/master_prompt_builder.py` |
| 能力缺口发现 | `/build check <需求>`、AI 工具 `analyze_gap` / `build_missing_tool` | `dynamic_builder/gap_analyzer.py`, `command/registered/dynamic_build.py` |
| 跨任务记忆 | Hermes 任务携带 `context_tags`，执行前注入相关历史任务摘要 | `agent/hermes/managers.py` 的 `HermesMemoryStore` |
| 集中式错误报告 | `/status errors` 聚合 Hermes 失败、自测回滚、审核拒绝、MasterAgent 失败模式 | `core/error_ledger.py`, `core/core.py`, `repl/commands/system/status.py` |

## 消息平台推送（v2.8+）

通过 webhook 单向推送通知到主流协作平台（零依赖，仅 requests）：

| 平台 | 命令 | 关键文件 |
|---|---|---|
| 飞书 / Lark | `/notify_add lark <webhook> [secret]` | `weapon/notifier.py` `_send_lark` |
| 钉钉 | `/notify_add dingtalk <webhook> [secret]` | `weapon/notifier.py` `_send_dingtalk` |
| 企业微信 | `/notify_add wecom <webhook>` | `weapon/notifier.py` `_send_wecom` |
| Slack | `/notify_add slack <webhook>` | `weapon/notifier.py` `_send_slack` |
| Discord | `/notify_add discord <webhook>` | `weapon/notifier.py` `_send_discord` |
| Telegram | `/notify_add telegram <webhook>` | `weapon/notifier.py` `_send_telegram` |

典型用法：定时任务执行结果通知
```bash
/cron_add "0 9 * * *" "/notify lark '早安,今日数据已就绪'"
/notify lark '手动推送测试'
/notify all '重要告警'  # 群发所有通道
```

## Dream 梦境机制（v2.8+）

参考 OpenClaw/HermesAgent 的「Dream」概念：用户空闲时主动整理长期记忆。

| 入口 | 行为 | 关键文件 |
|---|---|---|
| `/dream` | 立即执行一次梦境整理（LLM 提炼经验/偏好/最佳实践） | `agent/dream.py` `DreamEngine.dream_now` |
| `/dream search <关键词>` | 搜索长期记忆里的主题 | `agent/dream.py` `search_dream_memory` |
| `/dream status` | 显示梦境统计 + 两条自动触发的当前状态 | `agent/dream.py` `get_dream_summary` |
| 空闲自动 | 连续 `master.idle_dream_minutes` 分钟无交互后触发（默认 30，0=关闭） | `agent/dream.py` `DreamEngine.start_idle_watcher` |
| 每日定时 | 每天 `master.daily_dream_hour` 点触发一次（默认凌晨 3 点） | `agent/hermes/engine_execution.py` `_execute_daily_dream` |
| **读回** | 长期记忆自动注进 system prompt，Agent 自己看得见 | `agent/master_prompt_builder.py` `_build_dream_section` |

配置（`~/.fr_cli/config.json` 的 `master` 命名空间）：

```json
{
  "master": {
    "idle_dream_minutes": 30,
    "daily_dream_enabled": true,
    "daily_dream_hour": 3,
    "dream_prompt_enabled": true,
    "dream_prompt_max_items": 3
  }
}
```

**两条自动触发怎么实现的**（v2.8.15 补齐 —— 此前文件头声称有、代码里没有）：

| 触发 | 实现 | 关键点 |
|---|---|---|
| 空闲看门狗 | `DreamEngine.start_idle_watcher` 起后台线程，按「最后一次交互」计时 | `notify_interaction()` / `begin_interaction()` / `end_interaction()` 三个方法才是空闲的真相源。**有交互在跑时不触发** —— 否则会在用户对话半途插进来抢 LLM，并把半轮对话写进档案。`MasterAgent.handle` 用装饰器 `_dream_tracked` 包住，保证异常路径也会归零 |
| 每日定时 | 复用 **Hermes 自己的任务队列**（`task_type="daily_dream"`），跑完把 `scheduled_at` 拨到下一个凌晨、状态回 PENDING | 不另起线程：复用现成 scheduler、持久化、统计。任务在 **AppState 装配层**创建（`core/app_state_core.py`），不是 `HermesEngine.__init__` —— 引擎是通用组件，不该擅自决定产品行为 |

**读回端：长期记忆必须回到模型上下文**（v2.8.15 补齐 —— 此前只写不读）

dream 写出来的长期记忆（用户偏好 / 最佳实践 / 改进建议 / 常见主题）如果不读回
system prompt，等于给 Agent 建了个笔记本却从来不翻：用户用 `/dream search` 能查到，
**Agent 自己永远看不到** —— 记忆闭环断在「写」这一侧。

| 环节 | 实现 | 关键点 |
|---|---|---|
| 写入 | `dream_now` 把最近一次提炼结果**结构化**存进 `dream_index.json` 的 `latest` 键 | 不去解析 `dream_log.md` 的 Markdown —— 既脆又难控长度。写端每类存 20 条（写端限量不能比读端还狠，否则用户把 `dream_prompt_max_items` 调到 50 也读不出更多条） |
| 原子写 | `_save_dream_index` 走「同目录临时文件 + `os.replace()`」 | 读回端**每轮**都读这个文件（后台线程写、正文线程读）。不原子会偶发读到半截 JSON → 长期记忆整段消失。临时名**带进程号+线程号** —— 固定名字的话两个进程同时写会踩同一个 `.tmp` |
| 注入 | `master_prompt_builder.py::_build_dream_section` → `[长期记忆]` 段 | 与 `_build_insights_section()` 同一形状；任何异常都被吞掉（长期记忆只是辅助），但**失败会写一行 Hermes 日志** —— 吞掉不等于无声无息，否则长期记忆 100% 失效都没人知道 |
| 类型收敛 | `_as_dict()` / `_as_count()` 逐个收敛索引字段 | 索引文件是人写的、也可能是旧版本 —— `themes` 是字符串、`count` 是 `None` 都遇到过。**抛异常的后果不是"报错"，而是整段长期记忆静默消失**（调用方吞异常），所以读回端绝不能抛。同一条读路径上的 `/dream status`（`get_dream_summary`）与 `/dream search`（`search_dream_memory`）一并收敛 —— 它们读的是同一份索引 |
| 文本净化 | `_one_line()` 把 LLM 产出压成一行 | dream 的提炼结果**原样进 system prompt** —— 内嵌换行会破坏 `- ` 列表结构（第二行看着像上一条的续行），顺带也是一道注入面。压成一行把口子关上 |
| 预算 | 每分类 ≤ `dream_prompt_max_items` 条、单条 ≤ 83 字符（含 `- ` 前缀）、**整段**（含标题行）≤ 600 字符 | 这段**每轮**都要背，标题行也算 token。超预算时从**价值最低**的分类开始丢（偏好 > 最佳实践 > 改进建议 > 常见主题），偏好永远保留。实测最坏 351 字符 / 典型 190 字符（token 数随分词器而异：o200k ≈ 293 / 123，cl100k ≈ 436 / 166） |

> ⚠️ **概览行不是装饰**：`latest["summary"]` 存了就得用 —— 存了不读等于白存。
> 一句话说明"用户在做什么"，比任何单条偏好都更能把模型定位到上下文，
> 而且只占 ~30 字符。后面还跟着 `latest["saved_at"]` 的日期 —— 模型得知道
> 这些偏好有多新，否则会把几个月前的偏好当成当前指令照做。
> 预算不够时**先丢概览**（它比单条偏好低价值，但比整段消失强）。

**两条自动触发的共同前提**：

| 条件 | 行为 | 理由 |
|---|---|---|
| MasterAgent 被 `/master off` 关掉 | **不触发**（`DreamEngine.auto_dream_allowed()`） | `memory.json` 不再更新 —— 整理只是把同一批旧交互反复重写，每 30 分钟烧一次 LLM 而产出为零。手动 `/dream` 不受此限 |
| 批处理 / 无头环境 | 空闲看门狗**不启动** | 那里没有"用户在不在"这回事。批处理模式在 `bootstrap()` 里**建 AppState 之前**置位 `FR_CLI_NON_INTERACTIVE`（否则引导阶段仍会弹模型向导、抢终端） |
| 用户手动 `/dream` | 不受上面两条限制 | 用户显式要求就该照做 |

**手动与自动必须共用同一个 `DreamEngine` 实例**（`state.master_agent.dream_engine`）：
`dream_index.json` 是「读-改-写」，两个实例并发写会互相覆盖，把对方刚提炼的主题丢掉。

输出归档：
- 长期索引：`~/.fr_cli/master/dream_index.json`（按主题、含频次 + `latest` 结构化条目）
- 人类可读：`~/.fr_cli/master/dream_log.md`（Markdown 章节）

## Cron 表达式（v2.8+）

定时任务支持三种调度模式（向 OpenClaw / HermesAgent 看齐）：

```bash
# 旧式 interval（兼容）：每秒/分钟间隔
/cron_add echo hello 60

# 标准 cron 表达式：每天 9 点
/cron_add echo morning "0 9 * * *"

# 每 5 分钟一次
/cron_add "*/5 * * * *" "/notify lark 心跳检测"

# 一次性任务：指定时间
/cron_add echo "2026 新年快乐" "2027-01-01 00:00:00"
```

底层用 `croniter` 库，支持标准 5/6 字段 cron 表达式。

## 选品洞察提炼器（v2.9+ / Unreleased）

让 MasterAgent 从选品历史中提炼爆款规律，自动注入到 system prompt。属于"业务经验学习"维度。

**数据源**（可插拔，`fr_cli/agent/insight_source.py`）：
- `MockSelectionSource` — 默认，~80 条合成数据，零配置跑通
- `JSONSelectionSource` / `CSVSelectionSource` — 真实数据接入
- `register_source(name, cls)` — 动态扩展（如接 ERP / 选品平台 API）

**提炼引擎**（`fr_cli/agent/insight_extractor.py`）：
- 分批-聚合模式，应对 100-1000 条规模
- 输出结构化洞察：强势品类 / 价格带规律 / 生命周期 / 季节性 / 关键信号
- `format_for_prompt(insights, max_chars=2000)` 输出可注入 prompt 的 Markdown

**档案存储**（`fr_cli/agent/insight_storage.py`）：
- `~/.fr_cli/master/insights/latest.json` — 最新洞察，供 prompt 注入
- `~/.fr_cli/master/insights/history/YYYY-MM-DD_HHMMSS.json` — 历史快照

**REPL 命令**（`fr_cli/repl/commands/insight.py`）：
- `/insight` 或 `/insight show` — 查看最新洞察
- `/insight extract [--source mock|json|csv] [--path <file>] [--since YYYY-MM-DD] [--batch N]` — 立即跑一次提炼
- `/insight history [N]` — 查看最近 N 条历史
- `/insight sources` — 列出可用数据源
- `/insight_extract` — 等价于 `/insight extract`

**Prompt 注入**（`fr_cli/agent/master_prompt_builder.py`）：
- 在 `[高频失败与恢复提示]` 段后追加 `[选品经验]` 段落
- 来源元信息（数据源 + 提炼时间）一并注入，便于 LLM 评估时效

**Dream 集成**（`fr_cli/agent/dream.py`）：
- `DreamEngine(client, model_name, lang, selection_source=None)` 可选传 `selection_source`
- 每次 Dream 末尾会顺带跑一次 `insight_extract`，失败不影响 Dream 主流程

**典型使用**：
```bash
# 第一次:跑一次提炼(用 mock 数据看效果)
/insight extract

# 接真实数据:
/insight extract --source json --path ~/Downloads/selection_history.json

# 之后 MasterAgent 每次启动,会自动读取 latest.json 注入
```

## 竞品监控 能力缺口扫描器（v2.9+ / Unreleased）

让 dynamic_builder 主动发现"竞品监控"领域的能力缺口，而不是等用户提需求。

**能力模型**（`fr_cli/dynamic_builder/capabilities/competitor_monitor.yaml`）：
- 8 个子能力：价格/库存/上新/活动/评价/销量/搜索排名/SKU 变更
- 每个能力带 `name / description / key_signals / priority / example_usage`
- 优先级 high / medium / low,影响输出顺序

**扫描器**（`fr_cli/dynamic_builder/competitor_gap_scan.py`）：
- `CompetitorGapScanner(model_path, state, lang)` — 加载模型 → 遍历 → 复用 `CapabilityGapAnalyzer.analyze(req, tools, state)` 判断覆盖
- 报告结构：`{domain, title, scanned, gap_count, tools_count, timestamp, gaps[]}`
- 持久化：`~/.fr_cli/dynamic_builder/gap_reports/competitor_monitor/{latest.json, history/}`
- `format_report_text(report)` 按优先级+置信度排序后输出

**REPL 命令**（`fr_cli/repl/commands/competitor_gaps.py`）：
- `/competitor_gaps` 或 `/competitor_gaps scan` — 立即跑扫描
- `/competitor_gaps show` — 查看最近报告
- `/competitor_gaps add <name>` — 把指定缺口推到 `/hermes review` 队列
- `/competitor_gaps model` — 显示能力模型概要

**典型使用**：
```bash
# 第一次:跑一次扫描,看缺什么
/competitor_gaps scan

# 缺啥补啥:把某个缺口推到 review 队列
/competitor_gaps add competitor_price_monitor
/hermes review approve rev-xxxxxxxx

# 定期自动:用 cron 每周一跑一次
/cron_add "0 9 * * 1" "/competitor_gaps scan"
```

*文档更新时间：2026-08-14（v2.9 Unreleased：选品洞察提炼器 Insight Extractor + 竞品监控能力缺口扫描器 Competitor Gap Scan + 业务经验自动注入 MasterAgent）。*
