# Changelog

所有 fr-cli 的变更记录。

## [Unreleased]

## [2.8.15] - 2026-12-04

### 修复

- **方向键选择只能往下走，↑ 不会回到上一个**（用户反馈：「应该是可以通过向上选上一个，向下选下一个，而不是只能一直选下一个直到最后一个再重头开始选择」）

  根因是一行取键名的代码：`event.key_sequence` 在 prompt_toolkit 3.0.52 里是
  **KeyPress 实例的列表**，不是键名字符串。`key in ("up", "left")` 恒为 False
  → **四个方向键全部被当成"下一个"**。

  | 按键 | 修复前 | 修复后 |
  |---|---|---|
  | ↓ | 索引 1 | 索引 1 |
  | ↑ | 索引 1（本该回绕到 2） | **索引 2** |
  | ← | 索引 1 | **索引 2** |
  | ↓ 后再 ↑ | 索引 2（本该回到 0） | **索引 0** |

  同一个 bug 还波及**主输入框**：那里用 `key == "up"` 判断，同样恒为 False
  → 四个方向键全落进最后的 else 分支 → 一律 `cursor_right()`。于是
  **← 不往左走、↑↓ 永远翻不了历史**（v2.8.15 早先加的"↑ 调历史"从未生效）。

  修法：新增 `ui/prompt/selector.py::key_name(event)` 作为**唯一**取键名入口
  （这个版本的 `KeyPressEvent` 没有 `key` 属性、`KeyProcessor` 也没有 `.key`，
  只能从 `key_sequence` 里的 KeyPress 取 —— `Keys` 是 str 子类）。

  > 回归测试：`tests/test_selector_arrow_keys.py`（31 项）。
  > 变异测试验证过：把 `key_name` 退回旧实现 → 15 条挂。
  > pty 端到端直接驱动生产代码 `FanRenPrompt.select_choice` 验证 ↑↓←→ 与渲染。

- **存量假阳性**：`tests/test_history_nav.py` 的假事件把 `key_sequence` 设成了
  字符串 `"up"` —— 形状与真实 prompt_toolkit 不符，于是那些"↑ 接通了
  `_history_move`"的用例一直是**假阳性**（真实 ↑ 根本没接上）。改成真实的
  KeyPress 列表后，它们才真的在测东西。

- **选项列表里的编号全部去掉，只留方向键一种交互**

  交互形态只有"↑↓ + Enter"一种，摆一列 "❯ 1 QQ邮箱" 等于在暗示"还能敲编号"
  —— 两套机制并存只会让用户猜。

  | 位置 | 原来 | 现在 |
  |---|---|---|
  | `conf/wizard.py` 邮箱预设 | 键为 `"1"`~`"5"` | `qq` / `163` / `gmail` / `outlook` / `aliyun` |
  | `conf/wizard.py` 云盘预设 | 键为 `"1"`~`"3"` | `aliyundrive` / `baidu` / `onedrive` |
  | `conf/model_wizard.py::_choose_from_list` | 值 = 序号 | 值 = 条目自己的 id（模型名 / 厂商 id） |
  | `conf/model_wizard.py` default/backup 三选一 | `"1"/"2"/"3"` | `default` / `backup` / `keep` |
  | `conf/model_wizard.py` 打印的 provider / model 清单 | 带 `[1][2][3]` 编号 | 无编号 |
  | `repl/commands/session.py::_pick_session` | 值 = 序号 | 值 = 会话名（同名自动去重） |
  | `repl/commands/ocr.py` 厂商选择 | 值 = 序号 | 值 = 厂商 id |
  | `repl/commands/config/model.py` 模型选择 | 值 = 序号 | 值 = `provider_id:model` |

  渲染规则：**编号一律不显示**；多字符的内部值（id / 模型名）也不显示；
  **只保留单个字母的快捷键**（安全确认的 Y/A/F/N —— 那是"一下就能敲"的答案键）。

- **弹窗里敲入不匹配的内容不再静默确认高亮项**（安全边界）

  此前用户在选择器里敲了任意内容再回车，若内容不匹配任何选项，会**落回高亮项**
  —— 等于把用户的输入静默丢弃、替他确认了默认项（默认项常是"是"）。
  现在**按取消处理**（fail-closed）。主会话弹窗与 bootstrap 独立会话两条路径
  语义统一。

### 新增

- **dream 长期记忆的自动读回与提示词注入** —— 补齐 Agent 记忆更新闭环

  dream 此前**只写不读**：整理出的长期记忆（用户偏好 / 最佳实践 / 改进建议 /
  常见主题）只有人能用 `/dream search` 查到，**Agent 自己的 system prompt 里
  从来没有这些内容** —— 等于给 Agent 建了个笔记本却从来不翻，记忆闭环断在
  「写」这一侧。

  | 环节 | 实现 |
  |---|---|
  | 写入 | `dream_now` 把最近一次提炼结果**结构化**存进索引的 `latest` 键（不去解析 Markdown） |
  | 原子写 | `_save_dream_index` 走「同目录临时文件 + `os.replace()`」，临时名带进程号+线程号 |
  | 注入 | `master_prompt_builder.py::_build_dream_section` → `[长期记忆]` 段 |
  | 类型收敛 | `_as_dict()` / `_as_count()` 逐个收敛索引字段 —— 抛异常的后果不是报错，而是整段长期记忆**静默消失** |
  | 文本净化 | `_one_line()` 把 LLM 产出压成一行（内嵌换行会破坏列表结构，也是注入面） |
  | 预算 | 每分类 ≤ `dream_prompt_max_items` 条、单条 ≤ 83 字符、整段（含标题行）≤ 600 字符 |

  配套：`read_master_config()` 收口 `master` 命名空间读取（三处重复实现合一）、
  `cfg_flag()` 统一开关语义（`"false"` / `"0"` / `"off"` 都能关）。

  > ⚠️ 实测 token 成本：最坏 351 字符 / 典型 190 字符
  > （o200k ≈ 293 / 123 tokens，cl100k ≈ 436 / 166）—— 每轮都要背，预算卡得住。
  > 回归测试：`tests/test_dream_prompt.py`（48 项）。

### 改进

- **方向键选中项用独立颜色**（`class:status-selected`，亮青加粗）

  此前选中项与普通高亮语义混用（`status-cyan` 同时是状态栏模型名的普通高亮），
  一处改动会波及别处。三条渲染路径（主会话工具栏 / 主会话弹窗 / bootstrap
  独立会话）现在共用 `ui/prompt/styles.py` 的样式表与
  `ui/prompt/selector.py::render_choice_rows`。

  > 根因：bootstrap 独立会话裸开 `PromptSession()`（**没传 `style=`**）——
  > prompt_toolkit 默认样式表里没有 `class:status-selected`，自定义类**全部
  > 回落成默认前景色**，选中的和没选中的长得一模一样，只剩 ❯ 标记能区分。
  > pty 实测：修复前输出里颜色序列为 0，修复后选中 `\x1b[0;96;1m`、未选中 `\x1b[0;90m`。

- **dream 的两条自动触发真正落地**（此前 `dream.py` 声称有、实际从没跑过）

  | 触发 | 实现 |
  |---|---|
  | 空闲看门狗 | `DreamEngine.start_idle_watcher` 真实空闲检测（活动计数 + 停止事件），有交互在跑时不触发 |
  | 每日凌晨定时 | Hermes 任务队列 `task_type="daily_dream"`，跑完把 `scheduled_at` 拨到下一个凌晨、状态回 PENDING 自重排 |

  空闲阈值 `master.idle_dream_minutes`（默认 30）、定时开关 `master.daily_dream_enabled`、
  定时小时 `master.daily_dream_hour`（默认 3）。

## [2.8.14] - 2026-11-28

### 修复

- **韩立 ASCII 形象彻底移除**（用户明确指令：「启动不再显示韩立的形象」→ 拍板「彻底移除韩立形象」）

  启动画面只保留信息框 + 快速上手卡片，**不再有任何角色形象**。

  | 对象 | 处理 |
  |---|---|
  | `fr_cli/ui/hanli.py` | **删除**（半块字符 + 真彩色渲染模块） |
  | `fr_cli/assets/hanli_{bust,full}.{ansi,txt}` | **删除**（4 个素材，共约 310 KB） |
  | `-logo` 命令行参数 | **删除**（`frcli -logo` → argparse 报未识别参数） |
  | `-noart` 命令行参数 | **删除**（`frcli -noart` → argparse 报未识别参数） |
  | `/hanli` REPL 命令 | **删除**（路由表 + 补全表一并清理） |
  | `startup_art` 配置项 | 失效（已无任何读取点） |

  `-noart` 一度被保留为兼容空参数 —— 但它描述的是**一个已不存在的东西**
  （"启动时不显示韩立字符画"）。留着只会让人以为还有东西可关，
  用户拍板连它一起删。

  > ⚠️ **破坏性变更**：老脚本里若还带着 `frcli -noart`，现在会报
  > 「unrecognized arguments」并退出 —— 去掉这个参数即可
  > （它本来就什么都不做）。

  > ⚠️ **教训**：这条指令一度被**误读**成「韩立不显示了（故障）」，
  > 于是做了**反向**操作 —— 把画像提到 `init_config()` 之前、让它更早更
  > 稳定地出现，那恰好与指令**相反**。现已彻底移除。
  >
  > 回归测试：`tests/test_hanli_removed.py`（14 项：模块/素材已删、
  > `/hanli` 已注销、`-logo` 与 `-noart` 均已删且 argparse 会拒绝、
  > 帮助文本不再提及、启动横幅无大块字符画）。

- **独立方向键选择器不显示问题标题**（启动阶段那条路径）

  主会话的选择器一直显示标题，只有 bootstrap 阶段的独立会话漏了 ——
  用户只看到一列 `y 立即更新 / n 稍后再说`，却不知道在问什么。已与主会话对齐。

- **9 个 i18n 词条根本不存在 → 提示信息整条消失**（顺带查出并补齐）
  `T(key)` 在 key 不存在时返回**空字符串**（不报错、不回退）—— 所以这些
  提示在运行时是**整条空白**：

  | 缺失词条 | 表现 |
  |---|---|
  | `ok_replace` | `/replace` 执行成功后**没有任何输出** |
  | `ok_rename` | `/rename` 成功提示为空 |
  | `diff_replace` | 文本替换的 diff 标题行是空的 |
  | `grep_header` / `grep_truncated` | `/grep` 结果没有标题、没有截断提示 |
  | `stats_model` / `stats_time` / `stats_seconds` | 回答末尾的统计行变成 `": xxx \| : 1.20"` |
  | `unconfirm_none` | `/unconfirm` 无可撤销时提示为空（代码里靠 `or "…"` 兜底） |

  已补齐 zh + en 两套，并加了一条**回归测试**（扫全仓 `T("key")` 字面量，
  任何缺失都会红）。

- **方向键统一：剩下 5 处固定选项选择点收口**
  此前迁移了 25 处，审计全仓后又找出 5 处漏网的：

  | 位置 | 原来 | 现在 |
  |---|---|---|
  | `memory/resume.py::ask_resume_choice` | 裸 `input()` 敲 `[y/n/s]` | `ask_choice`（三项方向键） |
  | `ui/prompt/fallback.py::confirm` | 裸 `input()` 敲 `[Y/n]` | `ask_choice`（是/否方向键） |
  | `ui/prompt/tui.py::_select_choice_text` | 打印编号列表 + 读编号（**死代码**） | **删除** |
  | `conf/model_wizard.py` 提示文案 | "输入编号选择,或按 q 取消" | "↑↓ 选择，Enter 确认（Esc 取消）" |
  | `ui/prompt/selector.py` / `security/interactive.py` 注释 | 还写着"非 TTY 走裸 input() 分支" | 同步为"非交互一律自动取消" |

  现在全仓**只剩一种选法**（方向键）；剩下的 `input()` 全是**自由文本**
  输入（API Key、路径、模型名、别名…）—— 那不是"从固定选项里选"。

- **根治"思考泄漏"：从启发式剥离改为协议层判定**
  2.8.13 用启发式剥离开头的英文思考段落 —— 只是兜底，没解决根因。
  本版在**原始 delta 层**取证，定位到真正的机制：

      聚合阶段实测：reasoning 7131 字符、content **0 字符**、finish_reason=length

  推理模型（stepfun step-5 等）的思考与答案**共享** max_tokens 预算。预算不够时
  思考把额度用光，**答案通道一个字都吐不出来**；旧实现无条件兜底
  ``text = reasoning_text`` —— 于是把整段**思考**当答案输出，用户看到的就是
  ``We need answer user. They gave previous member outputs? ...`` 开头的"答案"。

  现在按协议层信号处理：

  - `core/llm/base.py` 采集并透出 **`finish_reason`**（此前全仓没有任何地方采集
    它 —— 而它是区分"思考"与"答案"的唯一可靠依据）；
  - `finish_reason == "length"` → 预算被推理吃光 → **绝不**把思考当答案；
  - 其他结束原因（如 `stop`）→ 保留旧兜底（provider 确实把答案放在
    `reasoning_content` 里，如火山方舟 coding endpoint）。

- **预算自适应：思考吃光预算时自动加大 max_tokens 重试**
  推理模型的思考长度不可控，与其猜预算，不如**测出来**：一旦收到
  `finish_reason=length`（无论是否已有部分文本 —— 有文本也是截断的），就把
  `max_tokens` 翻倍重试。升级序列是 `起始预算 → ×2 → ×2`（共 2 次升级），
  即起始 4096 时实际是 **4096 → 8192 → 16384**；起始预算更高时（例如
  20000）一次升级即到 **32768** 上限。

- **截断必须可见：半截答案不再被当成完整答案**（发布前审查发现并修复）
  此前"内容**非空**但被截断"的情况会静默通过 —— `complete_text_ex` 返回
  `err=None`，团队聚合 / 蜂群汇总以为完全成功，把半截内容当成最终结论交给
  用户；流式路径更是既不重试也不提示，屏幕上就是一段断在半截的话。

  现在：

  - `complete_text_ex` 的返回值变成**三态** —— `(内容, 错误, usage)`：
    内容与错误**同时非空** = 部分成功（内容被截断）。调用方必须同时看两者：
    只看错误会丢掉已产出的内容，只看内容会把半截答案当成完整答案。
  - 团队聚合 / 蜂群汇总：被截断的结果**保留内容并标注**"可能不完整"；
    成员产出被截断时仍参与聚合（带标注），胜过直接丢弃。
  - 流式路径（`core/stream.py`）：半截答案在终端打一行黄色告警，并在返回
    文本末尾追加标注（headless / bot 场景看不到终端告警，只能靠这条标注）。
    **不重试** —— 这段内容已经打在屏幕上了，重跑会把同一段再来一遍。
  - token 统计的 `usage` 与返回的文本**同源**（同一轮调用）——
    此前取的是最后一轮的，与实际产出（最长的一轮）对不上。

- **"模型返回空内容"不再谎报成"请检查 API 密钥配置"**（相邻问题，一并修）
  无异常、也没拿到内容的失败路径，此前一律提示"请检查 API 密钥配置" ——
  但密钥早在调用前就校验过、调用本身是成功的，这是误导。现在如实说
  "模型返回空内容"。

- **启动即报 `'NoneType' object has no attribute 'insert'`**（用户实测报障）
  症状是一启动就打印这行裸错误（REPL 仍能进入），根因是一条**数据损坏链**：

      save_session 工具（needs_msgs=True）
        ↓ 调用方没传 msgs（原生 function calling / MasterAgent / workflow / plan / swarm）
        ↓ 注册表原样转发 None
      save_sess(name, None) → 会话文件写成 {"msgs": null}
        ↓ 下次启动
      load_sess → data.get("msgs", []) → 键存在但值为 null，默认值不生效 → None
        ↓
      msgs.insert(0, {...}) → AttributeError

  现在有**三道防线**：

  1. **写入侧**：`save_sess` 绝不落盘 null —— `None` / 非 list 一律归一成 `[]`；
  2. **读取侧**：`load_sess` / `load_session` / `read_session_full_data` 容忍已损坏
     的文件（null、非 list、首条消息缺 `role`），错误提示也补上了文件名上下文
     （此前只有一句裸的 `str(e)`，用户完全看不懂是哪坏了）；
  3. **调度侧**：注册表在 `needs_msgs` 工具拿到 `msgs=None` 时，从 `deps.state`
     兜底取实时消息列表 —— 顺带修好了**一直坏着的** `enter_plan_mode` / `exit_plan_mode`
     （它们用 `deps.state`，而 `_build_deps` 从来没把 `state` 放进 deps，
     AI 主动进入计划模式此前必然 AttributeError）。

  > **诚实边界**：已经损坏的会话文件里的消息**救不回来**（当时写进去的就是 null）。
  > 读取侧保证的是"不再崩溃"，并把它当成空会话继续。

- **普通对话的流式路径同步修**（`core/stream.py`）
  此前普通对话有**同样的无条件兜底**。现在同样按 `finish_reason` 判定，并做
  预算自适应重试；重试时不再重复显示思考（避免同一段思考显示两遍）。

- **团队协作给足 token 预算**
  团队的拆解 / 成员 / 聚合三类调用统一用 `TEAM_MAX_TOKENS = 8192`
  （此前是默认 4096 —— 实测聚合阶段仅思考就吃掉约 4700 token，必然截断）。

- **装依赖不再"像假死"**：确认走主线程代读 + pip 输出实时透传

  用户实测反馈：动态构建装包时终端看着像卡住了 ——

      >> 执行法宝: install_package
        ↳ 选项见输入框下方：↑↓ 选择，Enter 确认
       ❯ 确认安装? [Y/n?[93m需要安装依赖: python-pptx?[0m    ← 提示被 ANSI 码切碎
       ❯ Y
      正在安装 python-pptx...
      （此后屏幕一动不动，直到 pip 结束）

  两个原因，都已修：

  1. **确认用了裸 `input()`** —— 它跑在 REPL 的**后台 worker 线程**里，
     而主线程的 prompt_toolkit 正占着 stdin（raw 模式），两边抢同一个 fd：
     用户敲的 Y 被输入框吞掉（`input()` 永远等不到 → 终端假死），
     两边同时重绘还会把提示切碎成上面那行乱码。
     现在改走 `security/interactive.py::ask_yes_no` —— 与四阶确认同一套
     "主线程代读"通道（方向键选择，或直接敲 Y 回车），
     并与四阶确认共用全局确认锁（并行工具调用时答案不会串台）。
  2. **pip 输出被 `capture_output=True` 全部扣住** —— 整个安装过程屏幕上一行
     输出都没有。现在用 `Popen` + 后台读线程把 pip 的输出实时打出来
     （Downloading… / Installing… / Successfully installed…），屏幕持续滚动。
     超时（默认 300 秒）会杀掉子进程并如实报错。

  同时把 `python-pptx` / `python-docx` / `pyyaml` 等 pip 名与 import 名不一致的
  常见包补进 `is_installed` 映射 —— 装之前先查，省掉一次白跑的 pip。

  > **诚实边界**：工具的**返回值仍是同步的** —— 装包必须真的装完，AI 才能在
  > 下一句里 import 它（否则 `build_missing_tool` 会拿还没装上的依赖去构建）。
  > 变的是**用户侧**：确认在主线程交互、安装输出实时滚动、输入框全程可用。

- **后台线程不再抢 stdin**（统一方向键时的收口）
  没有方向键可按、又没有中转站可用时（例如批处理 / HTTP 服务 / bot），
  此前会回落"独立开一个 PromptSession"—— 但后台线程这么做就等于和主线程的
  `prompt_toolkit` **抢同一个 stdin**，重演 v2.8.7 的假死。现在独立会话
  **仅限主线程**；后台线程拿不到方向键时直接按拒绝处理（fail-closed）。

- **确认通道的死循环隐患**（统一方向键时引入，已修）
  四阶确认走中转站时，"答案无法识别 → 打一行重试提示 → 再等一次"的重试分支
  是个**死循环**：等待句柄是一次性的（`threading.Event` 一旦置位就再也等不到
  新答案），再 `wait` 会**立刻返回同一个答案** → 确认永远等不到新答案，
  REPL 永久卡死。

  正常路径其实到不了那里（选项只有 y/a/f/n 四个，方向键选择器投递的永远是
  选项值），但异常投递时就会踩到。现在**无法识别的答案一律按拒绝处理**
  （fail-closed）—— 拒绝比死循环安全。

  附带：文本通道 `deliver_if_confirm` 放行 `yes` / `no`，而选项值只有
  `y` / `n` —— 补了一层**别名归一**，否则用户敲 `yes` 会被当成"无法识别"
  → 按拒绝处理。

- **韩立字符画在普通终端上永远不显示**（用户实测反馈：`fr-cli -logo` 与
  `/hanli` 都看不到人）

  > ⚠️ **本条已作废** —— 韩立形象在 2.8.14 被**彻底移除**（见本节开头），
  > 下面的"高度自适应缩放"修复随模块与素材一起删掉了，从未发布。
  > 保留这段文字只为记录曾经走过的弯路。
  >
  > 素材是"半块字符(▀) + 真彩色"渲染的，一个字符行 = 2 个像素行 ——
  > 半身像彩色版 **80 字符行**、全身像 **103 字符行**。而高度保护是
  > "终端行数 < 字符画行数 + 12 就**跳过**" ⇒ 24~50 行的普通终端**永远看不到**，
  > 而且是**静默跳过**，用户完全不知道为什么。
  >
  > 当时的修法是**高度自适应**：不够高时把字符画**缩放**到可用高度
  > （垂直方向按**像素行**重采样，颜色取平均 —— 相当于降采样，轮廓不走形）。
  > 实测 24 行终端缩到 12 行仍能看出人形；只有终端连 `MIN_ART_ROWS`(12) 行
  > 都放不下时才跳过。

- **本轮 4 路并行审查发现的 18 个缺陷**（逐条修复并补回归测试）
  审查范围覆盖安全确认、工具注册表、TUI 交互、LLM 流式、计划模式、
  记忆会话与文件操作。**高危与中危摘要**：

  | 严重度 | 缺陷 | 后果 |
  |---|---|---|
  | **高** | `ask_choice` 中转站路径丢弃 `default_index` | 「默认取消」被反转成「默认放行」—— 一路回车就会覆盖已有 Agent / 授权 autonomous 系统级操作 |
  | **高** | 团队聚合丢掉成员的截断标注 | 半截结论被当成完整答案交给用户（单成员分支会标，多成员分支不标） |
  | **高** | 备用 provider 路径绕过截断标注 | 降级模型的半截答案既无标注也无终端告警 |
  | 中 | `undo` 弹的是消息列表**副本** | 工具返回"撤销成功"，实际什么都没撤销 |
  | 中 | pip 超时判定放在 `queue.Empty` 分支里 | 子进程持续输出时**超时永不触发**，安装可无限跑 |
  | 中 | pip 超时只杀直接子进程 | 孙进程被 reparent 到 init 继续跑（占 CPU、继续写构建目录） |
  | 中 | `select_choice` 丢弃用户键入的字母 | 敲 `n` 回车被当成"确认高亮项（是）"—— **把拒绝变成放行** |
  | 中 | `ensure_shift_enter()` 失败仍绑 `s-enter` | `ValueError: Invalid key` → **整个 REPL 起不来** |
  | 中 | 代理期裸打 ANSI | 用户看到 `?[93m[!] 输出被 token 预算截断…` 乱码 |
  | 中 | `render_execution_summary` 只列失败步骤 | AI 拿不到成功步骤的清单与产出摘要 |
  | 中 | 无头模式（bot）候选列表不再打印 | bot 拿不到候选命令，注释承诺的功能凭空消失 |
  | 低 | `record_usage` 传 `usage=` 关键字 | `TypeError` 被 `except` 静默吞掉 → **`/usage` 在主对话路径上恒为 0** |
  | 低 | `stream_cnt` 在 length 且无 content/reasoning 时不重试 | 拿不到答案，也看不到"调大 max_tokens"的建议 |
  | 低 | 团队 token 预算硬编码 8192 | 无视用户的 `/limit`（设 32000 反而被压回 8192） |
  | 低 | anthropic / wenxin 客户端不透出 `finish_reason` | 这两类 provider 的截断检测**完全失效** |
  | 低 | 计划图例里的「⊘ 跳过」永不出现 | 状态机只产出 pending/running/completed/failed；现在无工具步骤真正落成 skipped |
  | 低 | 英文界面图例前缀是中文「图例:」 | 中英混排 |
  | 低 | `tool: None` 渲染成 "None" | `.get("tool", "?")` 的默认值对显式 None 不生效 |
  | 低 | 队列位置提示打印两遍 | 同一件事两行、格式还不一样 |

  `record_usage` 那条是 **HEAD 就存在的老 bug**（不是本轮引入的）——
  它让 `/usage` 在最常用的对话路径上一直是 0。

- **发布前复核（第 2 轮审查）又发现 4 个缺陷** —— 逐条修复并补回归测试

  | 严重度 | 缺陷 | 后果 |
  |---|---|---|
  | **高** | `line_stats` 用 difflib 默认的 `autojunk=True` | 文件 ≥200 行且含重复行时**找不到任何锚点**，整块内容被算成替换 —— 只改 1 行却报成 **+250 -250**。**这个数字经 Result 进入模型上下文**，模型会据此对用户宣称"我改了 250 行" |
  | **高** | `core/dependency.py` 的超时判断在"读完 stdout"之后 | 子进程活着但 stdout 不关时（brew/apt 卡在锁上或等交互输入），`for line in proc.stdout` **永久阻塞** → 超时形同虚设，线程被挂死 |
  | 中 | `_kill` 只杀直接子进程 | brew/apt 装包时 spawn 的孙进程被 reparent 到 init 继续跑（继续占 CPU、继续往系统里写东西） |
  | 低 | 新建/追加用 `splitlines()`、删除用 `count_file_lines` | 同一文件先建后删，摘要自相矛盾（`+6` / `-4`） |
  | 低 | 4 个 `diff_*` 词条成了孤儿 | 翻译表里留死条目；`diff_replace` 是本轮为补"提示整条消失"的 bug 新加的，随后又被新摘要取代 —— 一次改动里加进来又成了死的 |

  **autojunk 那条**（`weapon/fs_diff.py`）改法是三件事一起做：

  1. `autojunk=False` —— 关掉那个"popular 行不配当锚点"的启发式；
  2. **先裁公共前后缀**（各留 3 行上下文）—— "改一行 + 后面一大段重复行一直到
     文件尾"这种形态裁完中间段只剩 1 行，既算得对又算得快；
  3. **用 O(n) 的成本预估兜底**（`_too_expensive`）—— 精确匹配在"两边共享
     大量重复行"时是 O(n²)，超预算就降级到多重集口径。

  ⚠️ 成本指标踩了个坑，值得记一笔：**"候选配对总数"不是好指标**。
  5 万行**唯一**行的文件配对总数 5 万，实测只要 0.06 秒；而"两行交替重复"
  的文件配对总数才 4 万，却要 0.4 秒 —— 真正的成本驱动是 difflib 会对**同一行**
  的每个出现位置都试探延伸，所以要看**单行最大配对数**（交替重复时是 4 万，
  唯一行时是 1）。指标选错的后果很具体：预算设在 100 万，对抗用例的工作量
  恰好落在预算**内**（判断用了 `>`），于是走了慢路径 —— **测试直接挂住 27 秒**。
  换成"单行最大配对数 + 配对总数"双指标后，最差用时从 **70 秒降到 0.0084 秒**。

  现在 `line_stats` 与 diff 展示**共用同一个匹配器** —— 不会再出现"摘要说改了
  1 行、diff 却显示整个文件都变了"的自相矛盾。

  **dependency.py 那条**还有个更隐蔽的坑：照抄 `killpg` 却漏了
  `start_new_session=True`，`os.getpgid(proc.pid)` 会返回**fr-cli 自己的 pgid**
  —— `killpg` 会把整个应用连人带进程一起干掉。两个必须**成对**出现，
  并各有一条回归测试盯着。

- **发布闸门漏检：陈旧 `build/lib` 残留会被打进产物**（审查代理发现，已复现）

  setuptools 的 `build_py` **不清理** `build/lib` —— 源码里删掉的文件会留在
  仓库根目录那个 gitignore 的 `build/lib` 里。于是**任何直接在源码树里构建
  的路径**都会把"源码已删、产物还在"的文件原样打进 wheel：

  ```bash
  python -m build --wheel .   # ⚠️ 打进陈旧 build/lib 里的残留
  pip wheel . / pip install . # ⚠️ 同上
  ```

  实测：带着陈旧 `build/` 构建 2.8.14，wheel 里出现了已删除的
  `fr_cli/ui/hanli.py` + 4 个素材 —— 源码删干净了，产物里却还在。

  默认的 `python -m build`（先打 sdist，**再从解包后的 sdist 构建 wheel**）
  碰巧干净 —— 但那是构建顺序的巧合，**不是保证**。

  现在 `check_release.py` 加了**陈旧产物残留**检查（`audit_stale_members`）：
  逐个把产物里的包文件映射回源码树，**源码树里已不存在 → 报 ERROR**。
  它查的是通用规则（不是硬编码某个文件名），任何模块被删而 `build/` 没清
  都会被抓到。AGENTS.md 的发版流程也补上了 `rm -rf build dist *.egg-info`
  的前置步骤。

  > 顺带清掉了本地陈旧产物：`build/`（3.5 MB，含已删的韩立副本）、
  > `dist/`（6.1 MB，2.8.11~2.8.13 的旧 wheel —— `twine upload dist/*`
  > 是通配上传，旧 wheel 会被一起提交，PyPI 因版本已存在而报错中断整个上传）、
  > `fr_cli.egg-info/`、`fr_cli/lang/i18n.py.bak`（40 KB 旧翻译表）。

- **进程组杀逻辑三份复制粘贴 → 收口成一份**（审查代理发现）

  `core/dependency.py`（系统包）、`dynamic_builder/dependency_manager.py`（pip）、
  `dynamic_builder/sandbox.py`（动态沙箱）各有一份 `_kill` —— 进程组杀的
  逻辑改一处漏一处，就会出现「pip 路径修了、系统包路径没修」的行为分叉。

  现在统一到 `core/dependency.py::kill_process_group`，
  `pump_stdout`（后台读线程把 stdout 搬进队列）也一并共用。

  顺带把沙箱那份**更安全**的守卫提到了公共实现里：

  ```python
  if pgid == proc.pid:   # 子进程确实是组长才整组杀
      os.killpg(pgid, signal.SIGKILL)
  else:
      proc.kill()        # 否则绝不 killpg（会误伤父进程所在组）
  ```

  依赖安装的两条路径本来就都用 `start_new_session=True`，所以这个守卫对
  它们是**零行为变化**的纯加固；但万一将来有人忘了加 `start_new_session`，
  它能挡住「把整个 fr-cli 一起杀掉」。

### 新增

- **启动时自动检测 PyPI 新版本，选「立即更新」就自动升**（用户需求）

  PyPI 发了新版，用户常常过很久才知道 —— 得自己记得敲
  `pip install -U fr-cli`。现在启动时顺手查一下，**有新版才问一句**。

  | 场景 | 行为 |
  |---|---|
  | 已是最新版本 | **完全静默** —— 不提示、不输出（用户明确要求） |
  | 有新版 | 提示「是否现在更新到 X？」（方向键选择） |
  | 用户选「立即更新」 | 执行 `pip install --upgrade fr-cli`，成功后**自动重启** |
  | 用户选「稍后再说」/ 按 Esc | 什么都不做 |
  | 非交互环境（bot / 批处理 / CI） | 不提示、**不联网** |
  | 网络失败 | 静默跳过 —— 查不到更新不是错误，绝不让启动卡住 |

  六条边界都有回归测试：

  1. **已是最新版本时完全静默**；
  2. **只提示，不偷偷更新** —— 用户不选就什么都不发生；
  3. **默认停在「稍后再说」** —— 回车**不会**升级（fail-closed）；
  4. **非交互环境不提示、不联网**；
  5. **网络失败静默跳过**，且任何异常都不影响启动；
  6. **editable（开发版）安装不自动升级** —— 开发者的 `pip install -e .`
     被 PyPI 正式包顶掉等于**丢掉他的本地改动**，改为提示用 git 更新。

  另外还带**节流**：默认 24 小时最多查一次（上次失败 1 小时后可重试），
  别每次启动都打 PyPI。配置项 `update_check`（总开关）与
  `update_check_interval_hours`（间隔，设 `0` = 每次都查）。

  > ⚠️ **和既有的 `/update` 是两套机制**：那个查第三方服务
  > （`up.seeknew.cn`）走"下载源码 ZIP → 覆盖安装目录"；这个查 **PyPI 官方
  > JSON API**，走**标准 pip 升级** —— 对 `pip install fr-cli` 装的用户来说
  > 这才是真正能用的那条路。

  > **重启是免费的**：提示发生在启动阶段（还没开始对话），所以更新成功后
  > 用 `os.execv` 重启当前进程**不丢任何会话状态**，也不留孤儿进程。

  顺带修了独立方向键选择器（bootstrap 阶段那条路径）**不渲染标题**的毛病 ——
  用户此前只看到一列 "y 立即更新 / n 稍后再说"，却不知道在问什么。

- **启动命令改名：`fr-cli` → `frcli`**（用户需求）

  终端里敲的那个词改成 **`frcli`**（不带连字符）。

  | 名字 | 是什么 | 处理 |
  |---|---|---|
  | `frcli` | 启动命令（console script） | ✅ 新名字 |
  | `fr-cli` | 同一入口 | ✅ **保留为兼容别名** —— 2.8.13 及更早的用户脚本里写的是它，不能让它们升级后突然 `command not found` |
  | `fr-cli`（PyPI 包名） | `pip install fr-cli` | ✅ **不动** —— 改了会破坏所有老用户的升级路径 |
  | `.fr-cli/`（项目配置目录） | 项目级 persona / agents / config | ✅ **不动** —— 改了用户已有的项目目录就找不到了 |
  | `--fr-cli-daemon-home` | 守护进程归属标记（进程间协议） | ✅ **不动** —— 改了新旧 daemon 无法互认 |

  **只有「用户在终端敲的那个词」改了** —— 品牌名、PyPI 包名、协议 flag 是另外
  三套东西，动它们破坏的是兼容性而不只是改个显示。

  落到实处的位置：`pyproject.toml` 的 `[project.scripts]`（两个入口都注册）、
  `main.py` 的 `prog=` / usage 文本 / 终端标题、`release/fr-cli-install.{sh,bat}`
  生成的启动器（`frcli` 为主 + `fr-cli` 别名，两个都指向同一入口）、
  以及全部文档里的命令用法示例。

- **输入框为空时，↑↓ 调出历史输入**（用户需求）

  此前 ↑↓ 在单行输入框里**什么也不做**（`cursor_up` 在单行里是空操作），
  而"把上一条命令翻出来改"是高频需求。

  | 按键 | 行为 |
  |---|---|
  | ↑（输入框为空） | 调出最近一条历史 |
  | ↑（连按） | 连续往回翻 —— 翻出一条后输入框就有内容了，所以"浏览态"要一直保持 |
  | ↓ | 往更新的方向走；走到最新端则**清空输入框**，回到"还没输入"的状态 |
  | 任意编辑 | 退出历史浏览（下次 ↑ 从最近一条重新开始） |
  | ↑↓（输入框有内容） | **不接管** —— 那是补全与光标移动的领地 |

  历史来自 `~/.fr_cli/history/input_history`（`FileHistory`），每次按键重读文件
  —— 不用 `get_strings()`，因为后者只返回**已加载**的部分，首次按 ↑ 会没反应。

- **文件变更摘要：改了哪个文件、加了几行、减了几行**（用户实测反馈）
  用户让 AI 改文件时，最想看到的一句话是**这次改动的量**。此前只有
  "新建文件: xxx" / "覆盖文件: xxx" 这类**没有量**的提示 —— 用户得自己
  数 diff 才知道这次改动有多大。

  现在每次文件变更都有一行摘要（`weapon/fs_diff.py::render_change_summary`）：

      新建 ~/work/a.py  +45
      修改 ~/work/b.py  +12 -3
      删除 ~/work/c.txt  -120
      重命名 ~/work/d.py

  - **增加用绿色 `+N`，减少用红色 `-N`**；零的行不显示（纯新增只有 `+45`）；
  - 动作词按语义着色：新建/追加=绿、修改/重命名=青、删除=红；
  - 覆盖全部文件变更入口：**新建 / 覆盖 / 追加 / 删除 / 重命名 / 文本替换**
    （`multi_edit`、`write_file` 等工具都走 VFS，自动覆盖）；
  - 增删行数用 `difflib.SequenceMatcher` 做**行级配对** —— 只有真正被替换的
    那几行才算"删 + 增"，上下文行不计入；
  - 二进制文件没有"行"的概念 → 只报动作与文件，不报行数；
  - **Result 里也带增删行数** —— 终端摘要只给用户看，**模型**看不到那行，
    但模型需要知道改动的影响面；
  - 路径里的 home 目录缩成 `~`（绝对路径在终端里能省一大截）。

- **生成期间持续输入：Enter 排队、Shift+Enter 插进当前轮**（用户实测反馈）
  用户在大模型思考/回答期间连续输入时，此前只有一种提交方式（Enter），
  而 Ctrl+S 这条"插进当前轮"的路没有提示、队列内容也**完全看不见**。

  **① Shift+Enter = 注入当前轮**

  给 prompt_toolkit 补了一个它本来没有的键 —— `s-enter`。原因很具体：
  "Shift+Enter" 与 "Enter" 在**大多数终端**里发的是同一串字节（`\r`），
  prompt_toolkit 3.0.52 的键表里根本没有这个键。但有一批终端**能**报告修饰键：

  | 终端 | 序列 |
  |---|---|
  | kitty / Ghostty / WezTerm（kitty 协议）/ 新版 VS Code | `ESC [ 13 ; 2 u` |
  | iTerm2（需开 "Report modifiers"）/ xterm 系 | `ESC [ 27 ; 2 ; 13 ~` |

  新增 `ui/prompt/keys.py::ensure_shift_enter()`：给 `Keys` 枚举动态补一个
  `ShiftEnter` 成员，把两种序列登记进 `ANSI_SEQUENCES`，并**清掉前缀缓存**
  （那个缓存"查过就记住"，不清的话解析器会把新序列拆成一堆单字符 ——
  屏幕上直接冒乱码 `[13;2u`）。

  TUI 里 `"s-enter"` 与 `"c-s"` 绑到**同一个处理器**：Shift+Enter 需要终端
  配合，Ctrl+S 始终可用。

  > ⚠️ **诚实边界**：终端**不**报告修饰键时（如 macOS 自带 Terminal.app），
  > Shift+Enter 与 Enter 在字节层面无法区分 —— 那种终端下 Shift+Enter 等同于
  > Enter。此时用 Ctrl+S 达到同样效果。

  **② 排队中的问题看得见**

  此前按 Enter 排进下一轮队列后，用户只看到状态栏一个"队列 2" —— 不知道
  排了什么、排的是哪几条。现在排队面板直接列在**输入框下方**
  （`FanRenPrompt._queue_panel()`，走 `bottom_toolbar` 的**多行**渲染）：

      ① 帮我把这个 Excel 转成 CSV
      ② 再查一下昨天那个商品的销量

  **灰底白字 + 序号（①②③…，超过 10 用 `(11)`），按提交顺序排列**；
  最多显示 5 条，其余折叠成"… 还有 N 条排队中"。

  > ⚠️ **`noreverse` 是必须的**：prompt_toolkit 默认给整个 `bottom-toolbar`
  > 加反显（`"bottom-toolbar": "reverse"`），反显会把前景/背景**对调** ——
  > 不写 `noreverse` 的话"灰底白字"会渲染成"白底灰字"，正好反了。

  附带：`ChatQueueManager.process()` 现在返回**位置序号**，排队时告诉用户
  "排到了第几位"（面板上也是这个序号）。

- **终端标题改成 `fr-cli`**（用户实测反馈）
  终端默认把窗口 / 标签标题设成**前台进程名** —— fr-cli 是 Python 入口脚本
  （`[project.scripts] fr-cli = "fr_cli.main:main"`），实际跑的是解释器，
  macOS Terminal / iTerm2 的标签页显示的是 **`Python`**，完全看不出在跑什么。

  现在启动时显式发 OSC 序列（`ESC ]2;fr-cli BEL`）把标题设成 `fr-cli`：

  - 非 TTY（管道 / 重定向 / CI）**不写**控制序列 —— 否则 `]0;fr-cli` 这种
    垃圾会混进重定向的输出文件；
  - 批处理模式（`-c` / `-p` / `-f` / `-s`，一次性执行完就退出）不设 ——
    改标题没有意义；
  - 标题文本里的控制字符会被剥掉（防 OSC 注入）；
  - **不负责还原** —— 终端模拟器在前台进程退出、交还给 shell 时会自行恢复
    成 shell 的标题，硬发空标题反而会把标题弄成空白。

- **工具调用过程自动折叠**：长参数不再铺屏
  AI 回答里的工具调用（`【调用：write_file({"path": "...", "content": "<整篇文档>"})】`）
  此前是**原样打印**的。原因很具体：JSON 里的换行是**转义**过的（`\n`），
  整个标记是**一行** —— 基于行数的折叠（60 行阈值）根本不触发，
  一篇几 KB 的文档就把输入区顶出视野。

  新增 `ui/tool_fold.py`，渲染层识别工具调用标记，超过阈值（120 字符）就换成
  一行摘要，原文登记进折叠登记表（Ctrl+O 可原样展开）：

      🔧 write_file · path=output/x.md · 5.2k 字符已折叠 · Ctrl+O 展开

  支持四种形态：`【调用：t({...})】`、`【并行调用：...】`、`【命令：/cmd ...】`、
  以及整行的裸 JSON 工具调用（`{"tool": ..., "params": {...}}`）。

  **只折叠显示，不改 AI 原文** —— 工具执行与上下文回填走的仍是原始文本。
  阈值以内的短调用照常显示；代码块（``` 围栏）里的内容不折叠（模型显式展示代码）。

- **计划模式：每一步的完成状态用不同颜色的符号标出来**
  此前"计划里每一步长什么样"完全看状态：审批前的计划清单只有黄色 `[1/3]`，
  执行中成功步**没有任何标记**（只有失败打 `[x]`），`render_execution_progress`
  里 `pending` / `running` 的图标干脆是**空字符串** —— 未开始和正在跑的步骤
  在终端上完全分不出来。

  现在有一套**单一真相源**的符号表（`core/plan_ui.py::STEP_STATUS_SPECS`），
  贯穿"计划预览 → 执行中 → 收尾清单"三处：

      ○ 待执行   ◐ 执行中   ● 完成   ✗ 失败   ⊘ 跳过

  符号用几何/符号区 Unicode 字符（终端字体普遍有，且只占一格 —— emoji 会占两格
  把框线挤歪）。每处渲染都带图例，用户不用猜。

  附带修掉两个真问题：

  - `core/plan/executor.py` 用**裸 `print` 打 ANSI** —— 计划模式跑在 REPL 的
    `patch_stdout` 代理期，ESC 字节会被替换成字面 `?`，用户看到的是
    `?[32m 执行步骤…?[0m` 乱码。改走 `print_styled`（与 `generator.render_plan`
    同一个出口）。
  - 收尾汇总此前会把**全部步骤连同结果预览**再列一遍，而完整清单刚刚才打印过 ——
    同一屏里刷两遍。现在执行器打印完整清单（每步一个彩色符号 + 结果摘要），
    汇总只列**失败**步骤（失败原因不能丢，全部成功则不再重复刷列表）。

### 变更

- **统一方向键选择：全项目只有一种"让用户选"的方式**
  此前项目里同一件事有**两套操作方式**：四阶安全确认（后台线程）走方向键，
  其余二十来处却是裸 `input()` 敲字母或编号（`[Y/n]` / `[1/2/3]` / `ID:`）。
  用户得先记住该敲哪个键 —— 同一件事两种玩法。

  现在统一成**只有一种**交互：**↑↓ 移动 + Enter 确认 + Esc / Ctrl+C / Ctrl+D 取消**。
  唯一入口是 `security/interactive.py::ask_choice(desc, choices, ...)`，
  调用方不关心走的是哪条路，只拿到选项的 value。它按运行上下文自动降级：

  | 场景 | 行为 |
  |---|---|
  | 后台线程 + 中转站可用 | 主线程代读（状态栏渲染选项，方向键选） |
  | 主线程 + 有 REPL 的 prompt 会话 | 复用主会话弹方向键选择器 |
  | 没有主会话但确实是 TTY（首次启动向导） | 独立开一个 PromptSession |
  | 无方向键可按（批处理 / HTTP 服务 / bot / 非 TTY） | **自动取消**（fail-closed，绝不读 stdin、绝不阻塞终端） |

  连带修掉三个真问题：

  1. **Ctrl+D 曾等于"默认确认"** —— 旧 `confirm()` 判断写的是
     `if result == "__deny__"`，而 Ctrl+D 让 `session.prompt()` 返回 `None`，
     `None != "__deny__"` 于是落回"当前高亮项"。默认项是"是"时，
     用户按 Ctrl+D 想退出，结果被当成**放行**（违反 fail-closed）。已修。
  2. **一次选择会永久顶掉主输入框的键位** —— `PromptSession.prompt(key_bindings=...)`
     是**直接改写** `session.key_bindings`（不是合并），所以用完必须还原。
     此前调一次 `confirm()` 之后，Ctrl+S(转向) / Ctrl+O(展开) / ↑↓(补全) /
     Enter(待确认投递) 全都失灵。现在选择器用完即还原。
  3. **四阶安全确认的主线程路径此前要敲 Y/A/F/N** —— 现在也走方向键，
     默认项是**拒绝**（高危操作不该默认放行）。

- **去掉修仙/玄幻风格的描述，改用现代中性术语**
  项目此前把"洞府/法宝/神通/卷轴/轮回/结界/推演"等修仙词用作界面文案与内部注释。
  现已统一替换为对应的现代词：洞府→目录、轮回→会话、法宝→插件、神通→工具、
  卷轴→文件、结界→定时任务、推演→推理、天道→服务、邮差→邮件、腾云→云盘、
  天眼→图像、驭器→应用启动、走火入魔→错误、分身→Agent 实例……

  **保留不动**（用户明确要求）：产品名「凡人打字机」。

  > ⚠️ 韩立 ASCII 角色画素材**没有**保留 —— 用户随后拍板彻底移除
  > （见本节开头），素材与渲染模块已一并删除。

  > **兼容性**：全仓的 Python 标识符、配置键、JSON 字段、`sec_*` 安全类别、
  > 存储目录名**本来就一个修仙词都没有**，无需迁移。唯一需要处理的是 3 处
  > **写入用户数据的字面量**（导出 Markdown 的角色标题、`dream_log.md` 首行、
  > 工作空间 `MANUAL.md` 标题）—— 已改为新词，旧文件仍可正常读取。
  > i18n 词条的 **key 名一律不改**（只改 value），零兼容风险。

### 保留

- `strip_thinking_leak` 启发式剥离**保留**为第二道防线：provider 偶尔在
  思考与答案的边界分片上把两者混发，协议层无法判定时仍能兜住。

### 验证

- 真实模型（stepfun step-5-preview）跑完整团队协作 3 轮：
  **0 轮泄漏**；聚合阶段自动从 8192 重试到 **16384**，`finish_reason` 从
  `length` 变 `stop`，答案长度 4857（截断）→ **6418**（完整）。
- 新增 `tests/test_reasoning_budget.py`（20 项）：finish_reason 透出、
  length 不把思考当答案、预算翻倍重试、截断答案也重试、到顶即止、
  旧兜底保留、普通回答路径不受影响、流式路径不泄漏，
  以及**截断可见性**（截断非空必须带错误、usage 与文本同源、
  升级序列与文档一致、重试成功后不残留截断标注、告警排在答案之后）。
- 新增 `tests/test_tool_fold.py`（33 项）：四种标记形态识别、嵌套括号、
  折叠阈值边界、短调用不折叠、普通 JSON 不误判、代码块不折叠、
  折叠登记与 Ctrl+O 取回、显示层与执行侧判定一致。
- `tests/test_agent_team.py` 新增 `TestTruncationVisibility`（4 项）：
  聚合结果被截断要标注、单成员被截断要标注、被截断的成员产出仍参与聚合、
  成员结果显式带 `truncated` 标记；`TestSwarmCouncilFix` 补 1 项
  （议会汇总被截断要标注）。
- 新增 `tests/test_install_async.py`（16 项）：后台线程走中转站且**完全不碰
  stdin**、主线程回落裸 input、超时 fail-closed、拒绝安装不执行、
  已安装不重复问、pip 输出实时上屏、失败输出进 Result、超时杀进程、
  输出确为流式（三行之间有间隔而非一次性回放）。
- 真机跑一次 pip 下载（装到临时目录，不碰开发 venv），屏幕现在是这样滚的：

      正在安装 six...
        Collecting six
          Downloading six-1.17.0-py2.py3-none-any.whl.metadata (1.7 kB)
        Downloading six-1.17.0-py2.py3-none-any.whl (11 kB)
        Installing collected packages: six
        Successfully installed six-1.17.0
      [OK] six 安装成功

  此前这几秒是**一行输出都没有**的。
- 新增 `tests/test_terminal_title.py`（6 项）：TTY 下确实设标题、非 TTY
  **不写**控制序列（不污染重定向的输出）、prompt_toolkit 不可用时回落
  手写 OSC 0、标题里的控制字符被剥掉（防 OSC 注入）、批处理模式不设标题。
- 新增 `tests/test_queue_panel.py`（21 项）：Shift+Enter 的转义序列登记与解析
  （kitty CSI u / xterm modifyOtherKeys）、**普通 Enter 不被误判**、F3 等
  已有序列不受影响、`s-enter` 与 `c-s` 绑同一个处理器、队列面板的编号与顺序、
  灰底白字（`noreverse` 必须显式写，否则颜色对调）、条数上限与折叠、
  超宽截断、多行输入压平、`process()` 返回位置序号。
- 新增 `tests/test_change_summary.py`（39 项）：行级配对统计（上下文行不计入）、
  摘要行的动作词与路径、**`+N` 是绿 / `-N` 是红**、零的行不显示、
  六个变更入口（新建/修改/追加/删除/重命名/文本替换）、
  二进制不报行数、**Result 里也带增删行数**（模型要看得到）、
  i18n key 完整性（扫全仓 `T("key")` 字面量，缺一个就红）、
  **autojunk 错算的 5 个回归用例**（改在@0 / 改在重复块中 / 恰好 200 行阈值 /
  2 万行重复分布 / 交错替换）、
  **性能上界 4 项**（2 万行重复、整块替换、两行交替重复（difflib 的最坏输入，
  实测精确匹配要 27 秒）、多种行各重复上百次 —— 都必须 < 2 秒）、
  **摘要与 diff 一致 3 项**（行数对得上、hunk 行号是原文件行号、没有多余空行）、
  **行数口径 2 项**（`count_text_lines` 与文件口径一致、`\x0b`/`\u2028` 不算换行）。
- 新增 `tests/test_system_dependency.py`（21 项）：系统软件自动安装 ——
  **超时真的会触发**（挂死的安装必须失败而不是永久阻塞）、
  **超时能杀掉孙进程**（brew/apt 的子进程不能漏网）、
  **子进程自成进程组**（否则 `killpg` 会把 fr-cli 自己也杀掉）、
  静态守卫（`install_system_binary` 必须带 `start_new_session=True`、
  `_kill` 必须用 `os.killpg`）、已安装不重复装、候选顺序、无包管理器时给手动命令、
  **先告知再安装**的顺序。
  > 这套测试是**实证过**的：把实现退回旧写法，测试会**卡住**而不是通过
  > （旧实现的 `for line in proc.stdout` 永久阻塞），修复后 21 项 5.3 秒跑完。
- `tests/test_resume.py` 的 `ask_resume_choice` 断言同步为新签名
  （`asker=` 注入选择函数，而不是注入 `input`）。
- 全量 `pytest`：**3035 passed / 0 failed / 12 skipped**；`ruff check fr_cli/ tests/`
  → **All checks passed!**
- 新增 `tests/test_update_check.py`（37 项）：PyPI 查询（成功 / 网络失败 / 返回体
  不含版本号）、版本号比较、**节流**（24 小时 / 失败 1 小时重试 / 配置关 /
  间隔设 0）、**editable 安装不自动升级**、pip 升级（成功 / 非零退出 / 超时 /
  必须用当前解释器）、启动流程（最新→静默无输出 / 有新版→提示且默认停在
  「稍后」/ 选稍后→什么都不做 / 选立即更新→真的升级 / editable→跳过 /
  网络失败→静默 / 非交互→不提示不联网 / 配置关→一次网络都不发 /
  节流→不发 / 任何异常都不影响启动）。
- 新增 `tests/test_hanli_removed.py`（18 项）：韩立形象**彻底移除**的终态断言 ——
  模块与 4 个素材文件已删、`import fr_cli.ui.hanli` 报 ImportError、`/hanli`
  已从路由表与补全表注销、`-logo` 与 `-noart` 参数均已删（`frcli -logo` /
  `frcli -noart` 都被 argparse 拒绝）、帮助文本不再提及这两个参数、
  `bootstrap()` / `print_startup_banner()` 不再有形象相关参数、
  **端到端跑完整 `bootstrap(show_banner=True)` 路径也不画像**
  （只测 `print_startup_banner` 不够 —— 画像若被加回 `bootstrap()` 本体，
  那条测试照样绿）、`startup_art` 在生产代码里**零读取点**（文档承诺了但没
  断言锁）、发布闸门的**陈旧产物残留检测**能抓出假造的过期成员。
  同时删除 `tests/test_hanli_art.py`（2.8.6 发布版 15 项，本轮加缩放修复后
  共 24 项 —— 随模块一起下线，从未发布）。
- i18n 全仓扫描：**缺失 0 个**，zh / en 键集**完全一致**。
- pty 实测（真终端）：Shift+Enter（kitty 序列）成功注入当前轮
  （"↯ 转向指令已注入（1 条待生效）"，无 `[13;2u` 乱码）；
  队列面板渲染为**灰底白字**（SGR `38;5;231;48;5;237`，无反显位）。
- 文件变更摘要实测渲染：

      新建 /path/a.py  +2
      修改 /path/a.py  +1 -1
      追加 /path/a.py  +1
      删除 /path/a.py  -2
      重命名 /path/c.py
      替换 /path/a.py  +1 -1

## [2.8.13] - 2026-11-26

### 修复

- **团队聚合的最终答案混入模型思考文本**（PyPI 实测抓到）：
  推理模型（stepfun step-5 等）在思考较长时会把思考过程下发到 `delta.content`，
  而 `core/llm/base.py` 按"同包时以 content 为准"的规则取 content ——
  于是这段思考被当成正文进入最终答案。实测症状是答案开头出现：

      We need answer user. They gave previous member outputs? They provided two
      outputs? ... Need not mention agents/team/summary. Need output final answer
      in Chinese. Need cover task: 分别为智能手机和智能手表设计……

  之后才是真正的中文正文。新增 `core/llm/completion.py::strip_thinking_leak`：
  逐句扫描，命中**元指令强特征**（`Need not mention` / `The user asks` /
  `Need cover task` 等）即进入"思考模式"，删除该句及其后的英文碎片，
  直到遇到 markdown 标题或普通中文句子。

  **诚实边界**：这是**启发式**，不是协议层分离 —— provider 把 thinking 塞进
  content 时没有任何标记可依。规则刻意收紧：只在**中文回答**场景启用
  （中文字符数 ≥20）、只处理**开头**连续的一段、正文中间出现的
  "Need include …" 属正常内容不会被动。宁可偶尔残留，也不误伤正常答案。

### 测试

- `tests/test_agent_team.py` 新增 `TestThinkingLeakStrip`（7 项）：真实泄漏样本
  完整剥离、正文保留、正常中文答案不动、纯英文答案不动、正文中间的元指令
  不被动、整段思考不清空、`complete_text` 路径已应用。

## [2.8.12] - 2026-11-26

### 修复

- **Agent Team 超时后进程挂死不退出**（PyPI 实测抓到的最严重问题）：
  `ThreadPoolExecutor` 的 worker 是**非 daemon** 线程，而 Python 在解释器退出时
  会 join 它们。`shutdown(wait=False)` 只保证"本轮不等"，**保证不了进程能退出**
  —— 于是 `/agent_team run` 打印完失败信息后进程一直挂着，
  批处理模式（`fr-cli -c`）只能 kill -9（实测挂住 15 分钟）。
  新增 `fr_cli/core/parallel.py`：**daemon 线程 + Future**，超时到点立即返回，
  进程也能立即退出。

- **团队整体超时不再复用蜂群的 60 秒**：
  `resolve_team_timeout` 之前读 `config.json` 的 `swarm_timeout`（默认 60），
  把代码里的 120 秒兜底盖掉了。而团队的每个子任务都是**一次完整 LLM 生成**，
  reasoning 模型写中等长度内容常要 60~120 秒 —— 实测 2 个子任务**全部 60 秒超时**，
  整轮协作失败。现在团队用独立配置项 `agent_team_timeout`（默认 180 秒），
  与蜂群的 `swarm_timeout` **刻意解耦**（两者语义不同：蜂群是"尽快返回"，
  团队是"多个完整子任务"）。`/agent_team` 状态里会显示当前超时值。

- **蜂群（swarm）同一处挂死一并修掉**：
  `_execute_parallel` / `_call_with_deadline` 用的也是 `ThreadPoolExecutor`，
  同样会在超时后卡住进程（`fr-cli -c "/swarm parallel ..."`）。改用同一个
  `run_with_deadline`。

### 新增

- `fr_cli/core/parallel.py`：`run_with_deadline(items, worker, timeout, max_workers)`
  —— 带整体 deadline 的并行执行，结果按原始顺序装配、单项异常隔离、
  并发上限可配、工作线程为 daemon。

### 测试

- `tests/test_core_parallel.py`（新增 15 项）：顺序 / deadline / 异常隔离 /
  并发上限 / daemon 线程 / **子进程实测"超时后能退出"**。
- `tests/test_agent_team.py`（+8 项）：超时策略优先级、超时报错给出调参入口、
  worker 是 daemon 线程、**子进程实测"超时后能退出"**。

## [2.8.11] - 2026-11-26

### 修复

- **Intel Mac 上 `pip install fr-cli` 还会去源码编译 cryptography**：
  `mcp>=1.20` 经 `pyjwt[crypto]` 拉入 cryptography，而 **cryptography>=47
  只发 macOS arm64 轮子**（≤46.0.3 还有 `macosx_10_9_universal2` 轮子）
  —— pip 于是去编译 sdist，**要 Rust 工具链**，极慢且常失败。
  现在显式声明 `cryptography<47`：46.x 同时有 universal2 / manylinux 轮子，
  Intel 与 Apple Silicon 都能直接装轮子。

> 2.8.10 已修掉同类问题的另一半（PyMuPDF 2.x 只有 arm64 轮子）；
> 本次把 cryptography 这条链也补上 —— 两处都是"上游新版本砍掉 Intel 轮子"
> 造成的**全新环境装不上**问题。

> 实测环境：macOS 13.7.8 x86_64、Python 3.13.13、全新 venv 直连 PyPI 安装
> fr-cli==2.8.10 → `/agent_team on|run|off` 回归实测。

## [2.8.10] - 2026-11-26

### 修复

- **Intel Mac 上 `pip install fr-cli` 会去源码编译 PyMuPDF**：
  PyMuPDF 重启版本号后发布了 2.x，**2.x 只发 macOS arm64 轮子**，
  没有 macOS x86_64 轮子 —— pip 于是回退到 89MB 的 sdist 源码编译
  （要装 MuPDF 工具链，极慢且常失败）。
  现在把依赖卡成 `pymupdf>=1.23.0,<2`：1.28.x 同时提供
  `macosx_10_15_x86_64` 与 arm64 轮子，Intel / Apple Silicon 都能直接装轮子。

- **成员失败时整轮团队协作崩掉**：`ui/output.py::warning` 的参数名是 `detail`，
  Agent Team 却写成了 `reason=` → 成员一失败就抛
  `TypeError: warning() got an unexpected keyword argument 'reason'`，
  最终答案都出不来。

- **不该把活派给跑不起来的成员**：内置 Agent 的可选依赖（selenium /
  chromadb / akshare / paramiko 等）不在基础依赖里。规划器此前会把
  "去网上查资料" 这类子任务派给 `spider`，而 selenium 没装 → 执行必炸。
  现在成员清单会标注「⚠️ 本轮不可用（缺 xxx）」，规划器只从**可用**成员里挑，
  万一仍派了不可用成员则退回 `main`。

> 实测环境：macOS 13.7.8 x86_64、Python 3.13.13、全新 venv 从 PyPI 安装
> fr-cli 2.8.9（SHA256 与 PyPI 公布值一致）→ `/agent_team on|run|off` 实测，
> 并据此修复以上问题。

## [2.8.9] - 2026-11-26

### 新增功能

#### Agent Team —— 多 Agent 协作小组（`/agent_team on|off`）

此前 fr-cli 的多 Agent 能力只有**蜂群**（`/swarm`）：用户得**手动点名** Agent，
让它们跑**同一个**任务。没有"把一个复杂请求自动拆开、交给不同角色分别完成、
再汇总"这条链路。

现在新增 Agent Team：

- **三段式流水线**（`fr_cli/agent/team.py`）
  - **规划 Planner**：LLM 读用户请求 + 可用成员清单，输出子任务 JSON
  - **执行 Runner**：子任务并行执行（`ThreadPoolExecutor` + 真实整体 deadline）
  - **聚合 Aggregator**：LLM 综合各成员产出，去重 / 补全 / 解决冲突
- **成员模型**
  - `main` —— **通用成员**：用全局 LLM 直接完成子任务，**零配置可用**
    （没有自建 Agent 也能开团队）。它是**纯文本**调用，**不调用工具**
  - 具体 Agent 名 —— 本地分身 / 远程 Agent / 内置 Agent
    （`local` / `remote` / `spider` / `db` / `RAG` / `stock`），
    统一走 `fr_cli/agent/client.py::call_agent` 分发
- **开关**：`/agent_team on` / `/agent_team off`，写进 `config.json` 的
  `agent_team_enabled`。开启后普通对话自动走团队流程（计划模式与 MasterAgent
  主控被团队接管 —— 团队优先，关掉即恢复原有路由顺序）
- **一次性执行**：`/agent_team run <任务>` —— 跑一轮协作但不改变开关状态
- **注册表工具** `agent_team_run` —— 大模型自己也能触发团队协作
- **诚实边界**（写进了模块文档）
  - 拆解与聚合各额外消耗 1 次 LLM 调用；只有 1 个子任务时跳过聚合
  - `main` 成员不调用工具 —— 要干活的子任务得指派给具备工具的 Agent
  - Python 无法强杀线程：超时的子任务线程会继续跑完，但不再阻塞返回
  - 规划失败时**如实降级**为"单成员 `main` 直接做整件事"，不返回空列表
- **追问场景可用**：规划器的 prompt 会带上**最近几轮对话** —— "那第二点呢？"
  这类追问能被正确拆解
- **与普通对话链路对齐**：团队模式同样走会话存档、记忆摘要、token 用量统计
  （`core/chat/pipeline_post.py::_post_process`）

#### TUI 安全确认改为方向键选择（`↑↓` / `←→` + Enter）

此前高危操作确认要让用户**敲字母**（Y/A/F/N）。现在改为**方向键选择 + Enter 确认**：

- 新增 `fr_cli/ui/prompt/selector.py` —— `Choice` / `Selector`
  （循环移动、单行渲染、选项排最左、CJK 宽度感知）
- `security/interactive.py` 的 `PendingConfirm` 增 `choices` / `index` /
  `move()` / `current_value()`；broker 增 `move_selection()` / `deliver_current()`
- `ui/prompt/tui.py` 绑定 `↑↓←→` / `Enter` / `Esc`；无待确认项时方向键回退为
  默认光标移动
- **Esc = 拒绝**；非 TTY（批处理 / HTTP 服务 / bot）保留文本输入路径，行为不变
- 选择行显示在状态栏，选项**排最左**（`bottom_toolbar` 是单行窗口）
- **TUI 下不再重复打印旧式选项行**：此前输入框上方印 `[Y]仅此 [A]本轮…`、
  状态栏又渲染一份带 `❯` 标记的选择器 —— 两份并存分不清哪份能操作。
  现在 TUI 只留选择器；非交互场景（批处理 / HTTP / bot）仍打印那一行
  （那里它是**唯一**的选项说明）

#### TUI 语义色分层

- **问句青色**：模型向用户提问的段落（启发式：以问号结尾的行）用青色区分
- **答案绿 / 思考暗色**：推理模型的思考过程与最终答案分色显示
- **等待状态黄、失败状态红**：spinner 不再占用红色（红色只留给失败）
- **工具执行结果回显**：`✓ 工具名`（绿）/ `✗ 工具名: 原因`（红）——
  此前工具结果**只回给模型、不回显给用户**，失败现场只有状态栏可见

### 修复

- **蜂群议会（council）汇总在所有 OpenAI 兼容厂商上一直失败**：
  `swarm.py::_summarize_with_llm` 直接调 `client.chat.completions.create` ——
  那是 OpenAI SDK 的**内部**对象（`openai_compat.py` 里是 `self._client.chat.completions`），
  不是 fr-cli 客户端的公开属性。结果只会吐一句
  `[汇总失败: 'OpenAICompatibleClient' object has no attribute 'chat']`。
  现统一走公开接口 `stream_chat`（新增 `fr_cli/core/llm/completion.py::complete_text`，
  顺带拿到重试 / 降级 / 思考-答案分离能力）

## [2.8.8] - 2026-11-26

> ⚠️ 本版本**已打 tag 并推送，但未发布到 PyPI** —— 后续功能并入 2.8.9 一并发布。

### 修复

- **确认答案的竞态：用户看到提示就敲 Y，答案却早于请求注册到达**（2.8.7 引入的「确认中转站」带此缺陷）：`ask()` 原先**先打印确认提示、再向中转站注册请求** —— 用户看到提示的瞬间敲下的 Y/A/F/N 可能**早于**注册到达主线程，被当成普通聊天消息丢掉，确认永远等不到（终端表现为"敲了 Y 毫无反应"，比假死更难查；真实 TUI 四阶实测中以偶发失败的形式暴露）。现已把中转站拆成 `register()` + `wait_for()`：**先注册、再打印**，用户看到提示时请求必然已就绪，竞态从根上消除。新增 `tests/test_confirm_broker.py::test_request_registered_before_prompt_shown` 固化该顺序

## [2.8.7] - 2026-11-26

### 新增功能

#### Bot 统一适配层（`fr_cli/bot/`）
- fr-cli 此前只有**出站** webhook 推送，没有任何入站通道。现在可以把 fr-cli 当作 IM 机器人使用。
- **统一适配层**：新增 `fr_cli/bot/core/channel.py` 的 `Channel` 抽象 —— 新增一个平台只需实现 `verify` / `parse` / `send` 三个方法 + 一段配置，**不做任何平台特判**。
  - 统一消息模型 `fr_cli/bot/core/message.py`（`BotMessage` / `BotReply`）
  - 路由 `fr_cli/bot/core/router.py`：群里是否 @ 我、群白名单、命令前缀
  - 幂等 `fr_cli/bot/core/idempotency.py`：平台会重投 webhook
  - 会话隔离 `fr_cli/bot/core/session_store.py`：按 `session_key` 隔离消息与摘要
  - 聊天窗口确认 `fr_cli/bot/core/confirm.py` + `confirm_broker.py`：Y/A/F/N 搬到 IM，**超时按拒绝**
  - 状态池 `fr_cli/bot/core/state_pool.py`：多会话安全共享运行时
  - 调度器 `fr_cli/bot/core/dispatcher.py`
- **运行时** `fr_cli/bot/runtime/`：HTTP 网关（统一接收平台 webhook，立即 ack + 异步处理）、引擎（配置装配）、守护进程（脱离 REPL 独立运行）、进程管理
- **首批通道** `fr_cli/bot/channels/`：`generic`（通用 webhook，基准实现）、`lark`（飞书）、`telegram`（Telegram）
- **REPL 命令**：`/bot_start`（别名 `/bot`）、`/bot_stop`、`/bot_status`、`/bot_config`、`/bot_channels`
- 配置位置 `~/.fr_cli/bot/config.json`；运行时文件在 `~/.fr_cli/bot/`

#### 统一工具调用协议层（`fr_cli/core/tool_protocol.py`）
- 把两条独立的 tool-call 解析路径合并为**唯一**实现（`command/executor_parse.py` 与 `agent/master_loop.py` 改为委托）。
- 支持格式：【调用：tool({...})】/ ```tool 围栏 / 裸 JSON / `<tool_call>` XML / 对象数组
- 参数解析三级回退（JSON → `ast.literal_eval` → 正则宽松），且**修复了宽松解析匹配不到无引号 key** 的缺陷
- 参数解析失败返回带 `error` 的 `ToolCall`（不静默丢弃），上层可把错误反馈给模型自纠正

#### 可注入的确认策略（`fr_cli/security/strategy.py`）
- 把安全确认从"终端 `input()`"抽象为可替换的策略对象：`TerminalStrategy`（默认，行为不变）/ `AutoDenyStrategy` / `AutoAllowStrategy` / `CallbackStrategy`（bot：把确认问题发回聊天窗口）
- `SecurityManager.set_strategy()` 支持运行时替换

#### 工具 Schema 与参数校验（`fr_cli/command/schema.py`）
- `export_schemas()` 导出全部工具的 JSON Schema（实测 149 个），`export_schema_text()` 导出可注入 prompt 的文本
- `validate_params()` 接入 `registry.dispatch()`：类型不符先宽容转换再报错

#### 子 Agent 统一注册表（`fr_cli/agent/registry.py`）
- 本地 / 远程 / 内置 / 动态 Agent 的统一视图，已接入 `/agent_list`

#### 动态工具子进程沙箱（P0-1）
- `/build` 生成的工具是 **LLM 生成的代码**，此前直接在 fr-cli **主进程**里 `exec()` —— 无沙箱、无超时、无资源限制，bot 场景下构成完整的 RCE 链（平台消息 → prompt injection → 模型调 `/build` → 任意代码在主进程执行）。现改为 **父进程授权 + 子进程执行 + 能力 RPC 回代理**
- 新增 `fr_cli/dynamic_builder/sandbox.py`（父进程侧）：静态 AST 校验、带类型标签的线上协议编解码、凭证脱敏、RPC 宿主、超时终止、rlimit 下发
- 新增 `fr_cli/dynamic_builder/sandbox_worker.py`（子进程侧）：受限 builtins（`open`/`eval`/`exec`/`compile`/`input` 直接不存在）、`__import__` 守卫（黑名单模块直接 ImportError，并清洗放行模块夹带的黑名单属性如 `logging.os`）、RPC 客户端
- 协议走 stdin/stdout 双向管道（父→子：请求 + RPC 回执；子→父：RPC 请求 + 最终结果），跨平台一致（Windows 上 `pass_fds` 不可用）
- **凭证不出主进程**：`deps.cfg` 传的是脱敏副本，api key / secret / token / password 全部替换为 `***`
- **网络与文件只走 deps**：`deps.web_c` / `deps.mail_c` / `deps.disk_c` / `deps.client` / `deps.mcp` 是 RPC 代理，实际调用回到父进程执行，并按 `sec_fetch_web` / `sec_send_mail` / `sec_write` / `sec_exec` / `sec_mcp_call` 走**真实**确认
- **授权永远在父进程**：沙箱内 `deps.security` 是一律拒绝的桩
- **超时与资源限额**：默认 30s（`meta["timeout"]` 可调），超时杀掉整个进程组；子进程内设 `RLIMIT_CPU` / `RLIMIT_AS` / `RLIMIT_FSIZE` / `RLIMIT_NPROC`
- 动态工具注册时 `security="sec_exec"` —— 每次调用走正常 Y/A/F/N 确认
- 代码生成 prompt 增加「沙箱限制」章节，明确引导模型用 `deps.vfs` / `deps.web_c` 而非 `open()` / `requests`
- ⚠️ **诚实边界**：子进程**不是**操作系统级沙箱 —— 它仍能用自己的 Python 能力访问真实文件系统与网络（只要不写 `open()`），第三方 pip 依赖也能读写本机文件。本层提供的是崩溃隔离 + 超时 + 资源限额 + 凭证隔离 + 静态白名单 + import 守卫；内核级隔离需 Landlock（Linux）/ Seatbelt（macOS），属独立议题

#### 原生 function calling（P0-3）
- 新增 `fr_cli/core/llm/function_calling.py`：`ToolCall` / `ToolCallAccumulator`（按 index 归并流式分片、JSON 解析失败不静默吞）/ `build_tools_payload`（复用 `command/schema.py::export_schemas`）/ `client_supports_tools`
- `core/llm/base.py::stream_chat` 新增 `tools` / `tool_choice` 参数；`_yield_chunks` 只在真有分片时透出 `delta.tool_calls`，**不改变既有 chunk 形状**
- provider 支持情况：zhipu / openai_compat 原生支持；**anthropic / 文心暂不支持**（协议不同，`SUPPORTS_TOOLS=False`，走文本标记路径）
- `core/chat/pipeline_respond.py` 补齐闭环：模型请求工具 → 本地执行 → `role="tool"` 回填 → 第二轮 LLM
- 与文本标记路径（`【调用：tool({...})】`）**并存**：provider 不支持或拒绝 tools 时自动退回（`_looks_like_tools_rejection()`）
- ⚠️ 关键修复：provider 客户端是生成器函数，**拒绝异常发生在迭代期而非调用期** —— 兜底逻辑必须包住整个迭代，否则第一次就崩

#### LLM 调用韧性（P0-2）
- 新增 `fr_cli/core/llm/resilience.py`：`classify_error`（瞬时/认证/致命三分）/ `is_transient` / `describe_error` / `call_with_retry`（指数退避）/ `resolve_fallback`
- `core/stream.py::stream_cnt` 新增 `timeout` / `retry` / `fallback` / `provider` 参数
- **重试仅在未产出任何内容时进行** —— 已产出内容则保留 partial 并如实报错，避免重复输出
- **降级不改变用户的 `/model` 选择**：`state.get_fallback_client()` 只影响本次调用
- **失败原因如实带回** —— 不再笼统报「请检查 API 密钥配置」
- 超时秒数从 `config.json` 的 `llm_timeout` 读（此前写死 60，配置层形同虚设）

#### Trace / Span（P1-1）
- 新增 `fr_cli/core/trace.py`：`TraceSpan` / `start_span` / `current_span` / `TraceRecorder` / `get_recent_spans` / `get_traces` / `trace_summary`
- `command/executor_dispatch.py::invoke_tool` 埋点：一次工具调用 = 一个 span（`kind="tool"`）
- 落盘默认关闭，`FR_CLI_TRACE_ENABLE=1` / `FR_CLI_TRACE_DIR=<dir>` 开启（JSONL，每 trace 一文件）

#### `/metrics` 命令（P1-3）
- 新增 `fr_cli/repl/commands/config/metrics.py`：终端里直接看运行时指标
- `/metrics`（人类可读摘要）/ `/metrics json` / `/metrics prom`（Prometheus 文本）
- 此前指标只在 Web Console 可见 —— 终端用户完全看不到观测数据

#### 流式期间可交互（UX）
- 新增 `fr_cli/core/steering.py`：`push_steer` / `drain_steer` / `peek_steer` / `steer_count` / `clear_steer`
- **Ctrl+S 转向注入**：AI 生成途中把当前输入作为**本轮**的追加指令注入 —— 与对话队列（排成下一轮）不同，模型在同一轮里带着新指令继续推理
- **Ctrl+C 语义拆分**：生成中只中断流式输出、**保留草稿**（此前会连草稿一起清掉）；空闲时才清空输入行
- 状态栏新增**队列深度**与**待生效转向指令数**
- 注入点覆盖两条路径：传统对话流水线（`core/chat/pipeline_respond.py`）与 MasterAgent ReAct 循环（`agent/master_loop.py`）

#### 显示层与交互重构（UX）
- **代码块语法高亮**（零依赖）：新增 `fr_cli/ui/syntax.py` —— 此前代码块内容整行染成 DIM 灰，关键字/字符串/注释/数字全是同一个颜色；而 `core/optimizations.py::LANG_KEYWORDS` 早就有现成的关键字表却**全仓零引用**
- **长回答自动折叠 + Ctrl+O 展开**：新增 `fr_cli/core/collapse.py`（折叠内容登记表）；超长回答折叠成「头部 + 折叠提示 + 尾部」，命令输出折叠后的省略部分也不再**直接丢弃** —— 两者都能按 Ctrl+O 原样找回。阈值 60 行，正常长度回答流式体验零损失
- **`@` 补全文件路径**：此前 `@` 只能补 Agent，引用工作区文件得手打完整路径；现在同时补全单层文件/目录路径
- **状态栏重排**：从"十来项用 `│` 平铺"改为**左右分栏 + 全局优先级裁剪** —— 模型与忙碌状态永远保留，目录/时间/模式等低优先级项按终端宽度自动丢弃，窄屏不再折行把输入框顶变形
- **状态栏新增上下文占用 %**：接近压缩阈值时黄/红预警（此前只有回答末尾一行 `usage_pct`，状态栏看不到）
- **状态栏展示工具参数**：此前 `tool_name` 字段**从未被赋值**，工具执行分支是死代码 —— 用户只能看到 spinner，看不到在跑什么；现由 `command/executor_dispatch.py` 上报真实工具名与关键参数摘要
- **状态栏展示工具来源与失败原因**：原文要求的"来源 agent、失败原因"此前也缺 —— 现补上 `[master]` / `[local]` / `[workflow]` / `[plan]` 来源前缀，工具失败时以红色显示失败原因（工具结果本身不回显给用户，状态栏是失败现场唯一可见的地方；失败原因保留到本轮对话结束）。来源用 ContextVar 传递（`tool_source_scope`），因为 Agent 内部代码调 `invoke_tool` 时不会传来源
- **首次启动"快速上手"卡片**：只出现一次（`onboarding_card_shown` 标志），给出快捷键与四种输入形态，并附一条可直接抄的示例（`@local 帮我总结 README.md`）
- **占位符精简**：原先是一行 40+ 字符的固定提示（把所有快捷键塞进去），窄终端溢出且一输入就消失；现在只留「输消息 · /命令 · @Agent或文件 · !shell」
- **代码块分隔线跟随终端宽度**：不再硬编码 60 列（窄屏折行、宽屏留白）
- **表格列宽对齐**：中英混排不再列列歪斜
- **上手卡片框线对齐**：此前顶边 / 内容行 / 底边三者宽度互不相同（+3 / +2 / +4），框是歪的；现按显示宽度统一，并随终端宽度自适应（窄屏压缩描述列 + 省略号，框线仍对齐）

#### 欠账收口（P2 细节打磨 + 长线 3/4/5）

> 这一批是把此前**清单上挂着、实际没做**的项清干净。逐条核实代码后发现：三条"长线"里有两条的 TODO 本身就是**过时信息**。

- **token 三处口径统一**：状态栏显示 `100/200/300`、回答末尾显示 `↓100 ↑200 Σ300 (12%)`、第三处显示 `tokens_used/limit` —— 而 `tokens_used` **全仓无人写入**（与当年的 `tool_name` 同一类死代码）。现由 `core/usage.py::format_token_usage` 作为唯一真相源，两处同一格式、同一占比分母，死分支删除
- **多行粘贴降级（`/paste`）**：prompt_toolkit 的渲染器会自动开启 bracketed paste，所以现代终端粘贴多行**本来就是一条消息**；真正缺的是**不支持该协议的终端没有降级出路**。新增 `/paste`：读到 EOF（Ctrl+D）或单独一行 `.` 为止，整段作为**一条消息**提交，任何终端都能用
- **未知命令模糊建议**：此前只有 `get_close_matches(n=3, cutoff=0.3)` —— 只给 3 条且不认子序列（`/mdl` 想打 `/model` 常常一条都匹配不上）。现按统一相似度排序（编辑距离 + 子序列 + 前缀），最多 5 条，子序列权重按覆盖率折算（`/kee` → `/key` 而不是 `/gatekeeper`）
- **原生 function calling 多调用并发**（长线-3）：模型一次返回多个 tool_calls 时，此前仍是**串行**执行，把模型的一次决策拆成 N 次等待。现并发执行，结果按调用顺序回填（`role="tool"` 消息必须与请求一一对应）
- **并行执行下的安全确认互斥**（新发现的安全问题）：并发工具调用会让多个线程同时 `input()` 抢终端 —— 用户回答的 Y/A/F/N 可能落到**另一个工具**上（"允许读文件"被当成"允许执行命令"）。已加全局确认锁（`security/security.py::_CONFIRM_LOCK`），一次只会有一个确认问句
- **会话增量持久化接线**（长线-4）：增量写入器（snapshot + delta + 周期全量快照）**早就写好了，但只有它自己的测试在用** —— 生产路径 `memory/session.py::update_session` 仍是每轮把整个 messages 重写一遍（1000 条消息 ≈ 1MB/轮）。现已接线，并补上 v1 → v2 存量迁移、`/undo` 截断历史时的全量重写、`list_sessions` 对 v2 的计数、删除时清理附属文件
- **长线-5 RAG 缓存**：**早已实现并接线**（`agent/builtins/rag_cache.py` 内存 TTL 600s + 跨会话磁盘持久化，查询路径命中即返回）。`optimizations.py` 里那条"未实现"的 TODO 是**过时信息**，已更正 —— 留着会让人以为缓存没做
- **`optimizations.py` 收口记录**：把三条过时 TODO 换成逐条核实后的真实状态（已实现 / 本次补齐 / 有意不做），并注明各项的真实归属

#### 顺带清掉的既有欠账

- **并行工具调用的安全确认会串**（安全问题，不只是显示问题）：并发执行时多个线程同时 `input()` 抢终端 —— 用户回答的 Y/A/F/N 可能落到**另一个工具**上（"允许读文件"被当成"允许执行命令"）。已加全局确认锁（RLock，可重入），一次只出现一个确认问句；EOF/中断按**拒绝**处理，不让整批工具卡死
- **状态栏工具状态在并行下会误清**：一个工具结束时会把另一个还在跑的工具状态清成"就绪"。已改为"只有状态栏显示的仍是自己时才清"
- **`tests/test_security.py` 环境变量泄漏**：`os.environ["FR_CLI_BATCH_CONFIRM"] = "1"` **不会被回滚** —— autouse fixture 里的 `monkeypatch.delenv(..., raising=False)` 对"本来就不存在的变量"是空操作、不登记 undo，于是这个变量永久留在进程环境里，把后续所有用例的确认流程变成"一律放行"。已改用 `monkeypatch.setenv`
- **`tests/test_dataframe.py` 用了未导入的 `MagicMock`**（F821）：该文件整类被 `skipif` 跳过（缺 pandas），**掩盖了这个错误** —— 装了 pandas 的环境会直接 NameError 崩掉。已补导入
- **测试目录 lint 全绿**：README 里写的 `ruff check fr_cli tests` 此前一直有 19 处报错（未用导入、未用变量、F821），现已全部清零 —— CI 只门禁 `fr_cli/`，所以这些一直没人管
- **文档漂移**：USAGE.md 两处快捷键表写的是 `Shift+Enter`，代码里绑定的其实是 **`Esc+Enter`**（`ui/prompt/tui.py`）；README 的"745+ 个测试用例"实际已是 2563。均已校正

### 修复

- **颜色常量被"按值冻结"，全局关色对 95 个模块无效**：`from fr_cli.ui.ui import RED` 拿到的是 import 期的**字符串副本**，运行时 `set_no_color(True)` 只能改 `ui.ui` 自己的全局 —— 那 95 个副本纹丝不动，非 TTY / prompt_toolkit.patch_stdout 代理期仍会漏出 `?[91m` 乱码。现改为 `_LiveColor`（str 子类活引用）：常量记住自己的名字，取值时实时回读；`CYAN + BOLD` 这类组合即使在 import 期求值也同样是活的
- **`save_config` 是整文件替换 → "只改一个字段"就能抹掉用户整份配置**：`save_config(c)` 把传进来的字典**原样写全量文件**，`c` 里没有的键就没了。上手卡片为了记一个 `onboarding_card_shown` 标志直接 `save_config(cfg)`，一旦传入的是局部字典，用户整份配置（provider / API Key / 定时任务）当场蒸发 —— 本轮真实踩中，配置被抹成 `{"onboarding_card_shown": true}`。现已新增 `conf/config.py::save_config_merge(c)`（读磁盘 → 逐键覆盖 → 整份写回）并改用它；`save_config` 的替换语义保持不变（`/providers del` 等依赖它真正删键）
- **`core/optimizations.py` 一半是"只有标题没有实现"的空桩**：`FOLD_THRESHOLD_LINES` / `LANG_KEYWORDS` 全仓零引用，读代码会以为功能已存在。现已清理为显式 TODO，并注明各项的真实归属
- **AGENTS.md 文档漂移**：项目结构里列的 `ui/buddha.py` 早已被删除（commit b304121），已校正

- **11 个事件常量零派发 → 指标恒为 0**：`core/events.py` 23 个事件里有一半从未被派发，监控面板给的是**假零**。现已建立 `ALL_V2_EVENTS` 事件名清单 + 派发自检，并补齐 `command.executed` / `session.created` / `session.saved` / `app.stopped` / `error.occurred` 的生产派发点
- **`llm.*` 事件绕过 MasterAgent**：`stream_cnt` 是全仓 LLM 调用的唯一漏斗，事件派发已下沉到此处 —— 覆盖 ReAct 循环，且不重复计数
- **MasterAgent 工具调用绕过统一执行器**：此前直调 `registry.dispatch`，绕过了 `tool.*` 事件与 Pre/PostToolUse hook。现已改走 `executor.invoke_tool`
- **swarm 的 timeout 是死代码**：`as_completed(futures, timeout=...)` 不带 timeout → `future.result(timeout=)` 立刻返回，超时分支几乎不可达 —— **假能力比没有更危险**。现已改为真整体 deadline（实测 `timeout=0.1 + sleep 1.0` 从 1.003s 降到 0.107s），超时条目带真实任务名并按部分失败语义返回
- **workflow 依赖图算了却不用**：只用于环检测，执行仍全串行；任一步失败则已成功步骤的结果全丢。现已按依赖图**分层并行**（纯 LLM 补全层才并行，碰 `state.executor` 的层保守串行），失败保留部分结果
- **`_run_with_timeout` 名不副实**：`with ThreadPoolExecutor(...)` 退出时 `shutdown(wait=True)` 阻塞到挂起任务结束 → 超时后仍要等任务跑完。已改显式 `shutdown(wait=False)`
- **MasterAgent session/memory 落盘非原子**：`master_storage._save_json` 裸 `open(path,"w")`，写入中途崩溃会损坏文件。已改 tmp + fsync + `os.replace`
- **中文 token 低估 2.7~4 倍**：`memory/compress.py` 用 `len//4`（英文经验值）估算，中文实际约 1.5 字/token → 压缩触发点远晚于模型真实上限 → 直接导致 context 超限。已改为 CJK/西文分别计权 + 安全系数
- **上下文压缩信息不可逆丢失**：早期对话一次性合并成 300 字摘要，模型分不清"早期定了什么"和"中期改了什么"。已改为**分层摘要**（最多 3 段，按时间顺序各出一份，标注覆盖的对话区间；单段失败保留原文片段；全失败才退化为截断）
- **MasterAgent 无死循环检测**：同一 tool+params 连调 8 次只是把预算耗光。现已加**重复调用检测**（累计成功 N 次即收尾）+ 单步失败重试 + `MAX_STEPS` 从 config 读
- **并行工具共享同一个 `msgs` list**：任何 `needs_msgs` 工具往上下文里写东西都会与其他线程互相踩。已改为每线程一份独立副本（列表 + 每条消息 dict 各拷一份）
- **异常类型被吞成纯字符串**：`registry.dispatch` 的 `except Exception as e` 只留 `str(e)` → 错误账本只能靠事后字符串匹配分类，等于没有分类。`Result` 现已支持 `error_type`
- **Windows 上 `shell=True` 是注入面**：`weapon/launcher.py` 把应用名与目标拼成 shell 命令。现已消除全部 `shell=True`（`os.startfile` / `Popen([...], shell=False)`）
- **`agent/shell_mode.py` 的 `shell=True` 刻意保留**：命令来源只有用户手输（`!cmd` 与 shell 模式），**没有任何 LLM 输出路径能到达**（注册表里的 `shell` 工具只是桩）；且 `!ls | grep x` 这类管道正是这个功能本身。真正的加固点是"谁能把命令送进来"，已在注释里写明
- **断言 ANSI 色的用例在 CI 里必然失败**：`fr_cli/ui/ui.py` 在 import 时就 `set_no_color(_NO_COLOR)`，非 TTY 下把颜色常量清空。测试现改为显式恢复常量 + 强制判定，而不是依赖环境碰运气
- **文档与代码漂移**：AGENTS.md 写的 `fr_cli/ui/markdown.py` 实际是 `ui/markdown_stream.py`；`docker build -t fr-cli .` 因 Dockerfile 在 `docker/` 下根本跑不通。均已校正


- **两条 tool-call 解析路径容错不一致**：同一段 AI 文本在传统路径能被兜底救回，在 ReAct 路径被**静默丢弃** —— 用户看到"AI 好像想调工具但什么都没发生"。现已统一
- **per-tool 权限层是死代码**：`security/permissions.py` 的 `PermissionManager.check_tool` 实现了、有测试，但全仓零调用点 —— 用户写在 config 里的权限规则**永远不生效**。现已接入 `registry.dispatch()`
- **MCP 工具描述恒为空**：`core/chat/helpers.py::fetch_mcp_desc` 读 `srv.tools`，而 `MCPServer` dataclass 根本没有该字段 → 真实 manager 恒返回 `""`，模型拿不到任何 MCP 工具。现已修复并输出完整参数 schema
- **MCP 调用无超时 / 跨线程不安全**：新增 `asyncio.wait_for` 超时；`call_tool_sync` 在已有 running event loop 的线程里不再抛 RuntimeError
- **`UsageTracker` 自称线程安全却无锁**：全文件无 `import threading`，并发调用丢记录；且每次调用全量重写 10 万条 JSON。现已加锁 + 批量延迟落盘
- **`state.messages` 读-改-写无锁**：4 个写点 + 后台 worker → 多用户场景消息交错。现已提供加锁访问器
- **交互式产物检测在无头环境必然挂死**：`agent/artifact_detector.py` 在 `_post_process` 里无条件 `input()`，只要 AI 回复含 `def run(...)` 代码块就索要名称。现已在无头模式跳过
- **MCP 工具发现拖慢启动与每轮对话**：改为后台线程预热，prompt 组装只读缓存
- **Bot 停止时被误判为"还活着"**：僵尸进程对 `os.kill(pid, 0)` 仍返回成功，导致停止流程一路走到 SIGKILL。现已回收子进程
- **`/bot_start` 在网关监听前就返回**：原先只等 PID 文件出现，调用方立刻发请求会连接被拒。现改为等健康检查通过
- **`build_tool` 规划失败时返回元组而非 `Result`**：`dynamic_builder/runner.py` 里 `return False, f"规划失败: ..."`，而调用方（`repl/commands/build.py`）直接调 `result.is_ok()` → `AttributeError` 崩溃。现已改为 `Result.fail(...)`
- **推理模型的思考过程被当成代码喂给 `exec()`**：`core/llm/base.py::_yield_chunks` 在 `content` 为空时回退到 `reasoning_content`，于是 stepfun / glm 等推理模型的返回文本变成「思考过程 + 代码块 + 后续思考」。`_clean_code_markers` 原来只处理「整段就是 ``` 代码```」的情况，散文会原样进入 `exec()` → `SyntaxError` → `/build` 对推理模型**完全不可用**。现已改为：优先抽取包含 `def run(` 的代码块（多个草稿时取最完整的一段），无围栏时从 `def run(` 处切开
- **REPL 假死：安全确认与输入框抢同一个 stdin**：REPL 主循环用 prompt_toolkit 占着 stdin（raw 模式），而工具执行跑在**后台线程**（`repl/queue.py` 的 worker）。工具需要安全确认时原实现直接 `input()` —— 两个读者抢同一个 fd，prompt_toolkit 的读取器先拿到按键，用户敲的 Y/A/F/N 全被吞进输入框，`input()` 永远等不到 → 终端**完全没反应**（每按一次回车只是把一条空消息塞进对话队列），高危操作既批不了也停不下。现已改为「确认中转站」（新增 `fr_cli/security/interactive.py`）：后台线程经 `BROKER.request()` 阻塞等答案，拥有 stdin 的**主线程**把用户输入经 `BROKER.deliver()` 送回去；状态栏同步显示 `⚠ 待确认 <工具名> (Y/A/F/N)`。边界处理：主线程自己发起的确认（斜杠命令触发的高危操作）仍走裸 `input()`（此刻没有 prompt_toolkit 在读 stdin，走中转站会自己等自己）；中转站关闭时（非 TTY / 批处理 / HTTP 服务 / bot）行为**零变化**；等待超时（300s）、退出或 Ctrl+D 时按**拒绝**处理（fail-closed）；非 Y/A/F/N 的输入一律当普通对话消息，不会被误当成授权。新增 `tests/test_confirm_broker.py`（20 个用例）
- **`tests/test_batch_mode.py` 的环境变量泄漏**：`run_batch` 会把 `FR_CLI_NON_INTERACTIVE=1` 写进**进程环境**且不还原 —— 该语义被既有测试固化（`test_run_batch_sets_non_interactive_env` 断言调用返回后变量仍在），生产代码不能改；但测试文件里 4 个用例调完 `run_batch` 就没还原，这个变量因此永久留在进程环境里，把后续所有用例的安全确认变成"一律拒绝"，表现为别的测试文件**单跑绿、全量红**。现已加 autouse fixture 逐例还原（与当初 `tests/test_security.py` 的 `FR_CLI_BATCH_CONFIRM` 泄漏同类）
- **代码生成 token 上限偏小**：`generate_tool_code` 的 `max_tokens=2048` 对推理模型不够（思考就吃掉了预算，代码被截断）。现已提到 4096，并在 prompt 中要求「只输出一个完整实现」
- **推理模型的「思考过程」被当成最终答案写进历史/记忆**：stepfun step-5 / GLM thinking 系 / 火山方舟 thinking 系把思考下发到 `delta.reasoning_content`、把答案下发到 `delta.content`，而 `core/llm/base.py::_yield_chunks` 在 `content` 为空时回退到 `reasoning_content` —— 于是思考与答案被拼成同一段文本，思考被写进历史/记忆/`context.json` 摘要，污染后续每一轮的上下文。现已分离：`_yield_chunks` 保持 `content` 语义**完全不变**（既有调用方与测试零影响），仅在正文实际取自 `reasoning_content` 时追加 `reasoning: True` 标记；`core/stream.py` 把思考单独收集，**不进返回文本**（只有答案进历史/记忆），终端显示路径不变 —— 思考照常可见。兜底保留：答案只出现在 `reasoning_content`（火山方舟 coding endpoint）时把思考内容当答案返回，避免「答非所问」。实测 step-5-preview 返回文本从 615 字符（含思考）降到 86 字符（纯答案）。新增 `tests/test_reasoning_separation.py`（10 个用例）
- **沙箱子进程启动慢**：`sandbox_worker` 通过 `python -m` 拉起，包 `__init__` 会连带导入 `runner` → `command.executor` → `command.registry` → `weapon.mcp` → `mcp` 整条重链（实测 0.79s，其中 `mcp.types` 一项 174ms），而子进程只需要 `sandbox` + `weapon.fs`。现把 `fr_cli/dynamic_builder/__init__.py` 改为**惰性导入**（PEP 562），对外接口不变 —— 沙箱单次调用从 ~0.45s 降到 **0.13s**
- **CronManager 多实例割裂**：恢复任务时新建了一个临时 `CronManager()`，而 `/cron_list`、`/status`、gatekeeper 同步读的都是模块级默认管理器 —— 结果是**任务在跑却谁都看不见它**；`/status` 的定时任务数恒为 0，gatekeeper 同步过去的 `cron_jobs` 恒为空。现已统一收敛到默认管理器（单一真相源），并让 `load_persistent_jobs()` **幂等**（重复恢复不产生重复任务）
- **定时任务计时器从不回收 → 跨用例随机污染**：计时器是 daemon 线程，用例创建的 interval 任务会在整套测试跑到一半时触发；每次触发都进入 `prompt_toolkit.patch_stdout` 守卫，而它是**进程级**的 `sys.stdout` 替换，会把此刻其它线程/用例的 print 全部劫持走 —— 表现为"某个用例单跑通过、全量跑时随机失败且断言输出为空"。现新增 `CronManager.stop()` / `stop_all()`，应用退出时收干净（`_dispatch_app_stopped`），测试夹具 teardown 也收干净

### 新增

- 无头模式（headless）：`state.headless = True` 时对话流水线不写 stdout、跳过交互式产物检测、不写全局 `context.summaries`，回复正文经 `state.last_reply` 回传
- 新增 6 个测试文件共 192 个用例（tool_protocol / security_strategy / bot_core / bot_gateway / bot_integration / dynamic_sandbox）

### 变更

- **测试报告改为 CI 生成**：`TEST_REPORT.md` 原是手工维护的静态报告（还停留在 v2.4.3 / 357 个用例），必然与真实结果脱节。现已改为**指针文档** —— `.github/workflows/tests.yml` 生成 JUnit XML + 覆盖率 XML/HTML 并作为构建产物上传（`test-report-py<版本>-<系统>`，保留 14 天）
- CI 的测试步骤去掉了 `-x`（fail-fast 会让报告只跑到第一个失败就停），改用 `--junitxml` + `--cov`
- 新增测试文件：`tests/test_steering.py`（流式期间交互）、`tests/test_master_loop_limits.py`（ReAct 运行时预算）、`tests/test_parallel_isolation.py`（msgs 隔离 + 异常类型）、`tests/test_function_calling.py`、`tests/test_token_estimate.py`、`tests/test_trace.py`、`tests/test_metrics_command.py`、`tests/test_cron_lifecycle.py`（定时任务停止 / 单一真相源 / 幂等恢复）

## [2.8.6] - 2026-11-24

### 新增功能

#### 韩立启动字符画
> ⚠️ **本节内容已于 2.8.14 全部移除** —— 韩立 ASCII 形象（模块 / 素材 /
> `-logo` / `-noart` / `/hanli`）已彻底删除，见 [2.8.14](#2814---2026-11-28)。
> 本节仅作历史记录。

- 新增 `fr_cli/ui/hanli.py`：半块真彩色字符画渲染（`print_hanli(variant, min_free_rows)`）
  - 素材：`fr_cli/assets/hanli_bust.ansi`（56×80 半身像，默认）/ `hanli_full.ansi`（72×103 完整立绘）
  - 修复 `hanli_full.ansi`（43 个）/ `hanli_bust.ansi`（29 个）中所有只设背景色的 `▄` 单元格：统一改写为等价上半块 `[38;2;X;49m▀`，避免深色主题下下半块透出默认前景的浅灰杂点或行内继承色；修复后素材不再含独立 bg SGR 序列（fg/bg 均合并或显式声明）
  - 终端高度不足时自动跳过，不撑破布局
- 启动时默认打印（`repl/bootstrap.py`）；`fr-cli -noart` 跳过；配置 `startup_art: false` 永久关闭
- REPL 内 `/hanli [full]` 随时重看

#### `!` 命令直执行 + 管道模式
- 新增 `fr_cli/repl/bang.py`：
  - 普通模式 `!<cmd>`：执行并展示（截断 3000 字符），不进 AI 上下文
  - 管道模式 `!<cmd> | <prompt>`：输出截断后作为 user 消息进上下文，问题走对话队列
- 安全口径：用户显式键入的命令不再二次确认（与 `/shell` 一致）；AI 发起的调用仍走 `sec_shell` 四阶确认

#### 流式 Markdown 渲染
- `core/stream.py::stream_cnt` 新增 `markdown=True`：非 silent 时经 `ui/markdown_stream.py::StreamingMarkdownRenderer` 边生成边排版（标题/列表/代码块/表格），代码块带 `─` 分隔线与语言标签
- 中断路径输出 `[已中断]` 标记，三个退出点均先 flush
- `NO_COLOR=1` 下自动降级纯文本

#### Ctrl+C 中断 + 工具调用可视化
- AI 输出 / 工具执行中按 `Ctrl+C` 中断当前轮（不再只是清空输入）
- 工具调用改 Claude Code 风格：`[*]` 头 + dim 体

### 清理与拆分

#### 死代码清理
- 删除约 28 个零引用函数与 v3 未接线模块（container / lifecycle / pipeline / provider / errors / builtin_plugins / compat / examples）
- 删除重复全量渲染的 `fr_cli/ui/markdown.py`（流式渲染器上线后无用）

#### 大文件拆分（均保持导入面不变）
- `command/registered/services.py`（532 行）→ 扁平 6 文件：mail / cron / notify / dream / disk / m365
- `core/metrics/plugin.py`（485 行）→ 4 mixin：primitives / hooks / render / labels
- `agent/builtins/rag.py`（509 行）→ 4 mixin：rag_chunking / rag_index / rag_query / rag_cache
- `command/executor.py`（509 行）→ 3 mixin：executor_parse / executor_dispatch / executor_ai（顺带提取共享的 `_fmt_tool_result`，消灭 5 处重复）
- `repl/commands/_common.py`（420 行）→ _help_data（纯数据）/ _help_views（视图）
- `weapon/defi.py`（464 行）→ defi_format（渲染层）
- `weapon/m365.py`（456 行）→ m365_auth（认证层）
- `weapon/cron.py`（439 行）→ cron_schedule（纯函数）
- `weapon/fs.py`（415 行）→ fs_diff（渲染辅助）
- `agent/hermes_daemon.py`（449 行）→ hermes_api（HTTP 层）
- `core/chat/pipeline.py`（488 行）→ pipeline_intent / pipeline_respond / pipeline_post 三阶段

#### 拆分约束（后续维护注意）
- 测试 monkeypatch 的模块属性不能搬：`weapon.defi._http_get`、`weapon.m365.M365_CONFIG_FILE`、`weapon.cron.CRON_STORE_FILE` 必须留在原模块
- 带 `@register` / `@hook` 装饰器的函数不是死代码（引用计数分析看不到装饰器注册）

### 修复
- 降级路径 Markdown 围栏被 chunk 边界截断、语言标签状态丢失、表格头行不含 `-` 不被识别（3 个既存 bug）
- 韩立字符画高度保护按纯文本版行数（40）判断，彩色终端实际打印 80 行会溢出一倍——改为按实际打印版本（彩色/纯文本）计算
- 流式输出在未闭合代码块内结束时最后一行重复打印：`flush()` 的 IN_CODE 分支不清空 buffer，且 `stream_cnt` 两个退出点都 flush——flush 改为幂等 + 去掉重复调用
- MasterAgent（默认开启）路径的最终回答原文 `print`，绕过流式 Markdown 渲染——改为交互模式流式输出（每轮 ReAct 思考与最终回答都实时渲染），Hermes 后台隔离运行保持 silent；pipeline 不再重复打印
- `m365_config_wizard` 对 Result 解包必抛 TypeError（`__slots__` 不可迭代）

### 测试
- 新增 `tests/test_hanli_art.py`（15）、`tests/test_bang_and_interrupt.py`（9）、`tests/test_stream_markdown.py`（12）、`tests/test_markdown_stream.py`（+1 flush 幂等回归）
- 全量：74 failed / 1715 passed / 12 skipped —— 失败数与改动前基线（74 failed / 1750 passed）完全一致，均为环境性预存失败（无 API Key / 无默认模型配置 / 顺序依赖）；passed 减少来自随 v3 死代码一并删除的测试

---

### 新增功能

#### 选品洞察提炼器(Insight Extractor)
- 新增 `fr_cli/agent/insight_source.py`：可插拔选品数据源
  - `MockSelectionSource`（默认，~80 条合成数据，让流程在没有真实数据时也能跑通）
  - `JSONSelectionSource` / `CSVSelectionSource`
  - `register_source(name, cls)` 动态扩展
- 新增 `fr_cli/agent/insight_extractor.py`：LLM 提炼引擎
  - 分批-聚合模式，应对 100-1000 条规模
  - 输出结构化洞察（品类/价格带/生命周期/季节性/关键信号）
  - `format_for_prompt(insights)` 输出可注入 system prompt 的 Markdown
- 新增 `fr_cli/agent/insight_storage.py`：洞察档案
  - `~/.fr_cli/master/insights/latest.json`（最新洞察，供 prompt 注入）
  - `~/.fr_cli/master/insights/history/`（历史快照，便于回溯对比）
- 新增 `/insight` 与 `/insight_extract` 命令：
  - `/insight show` — 查看最新
  - `/insight extract [--source mock|json|csv] [--path <file>] [--since <YYYY-MM-DD>] [--batch <N>]` — 立即跑一次提炼
  - `/insight history [N]` — 查看历史快照
  - `/insight sources` — 列出可用数据源
- 扩展 `master_prompt_builder.py`：在 system prompt 中新增 `[选品经验]` 段落，自动读取最新洞察并注入
- 扩展 `dream.py`：DreamEngine 支持可选 `selection_source`；每次 Dream 末尾会顺带跑一次 insight_extract（失败不影响 Dream 主流程）

#### 竞品监控 能力缺口扫描器(Competitor Gap Scan)
- 新增 `fr_cli/dynamic_builder/capabilities/competitor_monitor.yaml`：能力模型（8 个子能力）
  - 价格/库存/上新/活动/评价/销量/搜索排名/SKU 变更
  - 每个能力带 `name / description / key_signals / priority / example_usage`
- 新增 `fr_cli/dynamic_builder/competitor_gap_scan.py`：扫描器
  - `CompetitorGapScanner(model_path, state, lang)` — 加载能力模型 → 遍历 → 复用 `CapabilityGapAnalyzer` 判断覆盖
  - 报告 schema：scanned / gap_count / tools_count / gaps（按优先级+置信度排序）
  - 持久化：`~/.fr_cli/dynamic_builder/gap_reports/competitor_monitor/{latest.json, history/}`
  - 兜底排序：`format_report_text` 也按优先级排序（高 → 中 → 低）
- 新增 `/competitor_gaps` 命令：
  - `/competitor_gaps scan` — 立即跑扫描，打印缺口报告
  - `/competitor_gaps show` — 查看最近一次报告
  - `/competitor_gaps add <name>` — 把指定缺口推到 `/hermes review` 队列（供后续自动构建）
  - `/competitor_gaps model` — 显示当前能力模型概要

### 优化
- MasterAgent 启动即可用上历史选品经验，无需人工搬运
- 能力扩展从"被动等需求"升级为"主动扫领域"：dynamic_builder 可主动扫描"竞品监控"领域，把缺口推到 review queue

### 测试
- 新增 `tests/test_insight_extractor.py`（26 个测试，含 2 个 E2E smoke test），全部通过
  - 覆盖：数据源(Mock/JSON/CSV)、存储、format_for_prompt、分批-聚合抽取(含 code block 解析)、Dream 集成、prompt 注入、命令端到端
- 新增 `tests/test_competitor_gap_scan.py`（16 个测试），全部通过
  - 覆盖：YAML 加载、模型验证、扫描流程、异常处理、format_report 排序、4 个命令路径
- 现有 dream / master_evolution / master_prompt_fix / integration / dynamic_builder / gap_analyzer / review_queue 测试 87/87 全部通过

### 兼容
- 路径访问改为 lambda/函数形式，便于测试 monkeypatch `MASTER_DIR / ROOT` 隔离
- 无破坏性变更

### 新增功能

#### ReAct 主循环强制规划步
- 新增 `fr_cli/agent/master_planner.py`：任务型输入（本地启发式门控，零成本）先让 LLM 产出 N 步结构化计划并渲染，再把计划作为 system 消息播种进 ReAct 循环
- 修"模型不自觉就静默退化成一问一答"（session.json 实证 17 个任务 11 个零工具调用）
- 规划调用 silent=True，模型思维链不刷屏；计划展示统一走 `render_plan`
- `/mode plan` 与 MasterAgent 解耦：计划模式不再被整体禁用（cot/tot/react 仍禁用）

#### 工具调用容错识别
- 新增 `fr_cli/core/plan/toolcalls.py::extract_tool_calls`：四层兜底（整段裸 JSON / 任意代码围栏 / 字符串感知括号匹配挖标签内 JSON / 显式扫工具标签内层），键位兼容 `tool+params`、`tool+arguments`、`name+arguments`、OpenAI `function` 风格，按 `(tool, params)` 去重
- 修 live 实测静默失败：step-5-preview 实际吐裸 JSON，旧解析只认 tool 围栏，导致工具调用被当成"最终答案"、ReAct 循环一步退出、工具从未执行
- 播种消息补显式格式规定作双保险

### 优化

#### 输入区蓝色箭头 + 自适应分隔线
- 提示位置蓝色小箭头；输入区蓝色横线，Enter 后变浅灰

### 修复

#### ANSI 序列泄漏治理
- security 高危确认路径 5 处带色裸 print / `input()` 提示，在 REPL `patch_stdout` 代理期把 ESC 吐成字面问号加方括号，用户看到乱码；改走 `print_styled` 并新增公开 `ui.use_color()` 助手
- 核心对话路径 19 处带色裸 print 转 `print_styled()`，带全量对比基线
- 计划 JSON 容错：`parse_plan_json` 容忍思维链前后文与代码围栏，不再一讲废话就解析失败

### 测试
- 新增 `test_master_planner` / `test_input_separator` / `test_toolcall_extraction`；全量 3 失败 / 1990 通过 / 12 跳过，零新增失败
- live 复验：裸 JSON 工具调用真执行（session.json 实证 step_count=4、3 个 steps），原始字节流乱码计数 0

---

## [2.8.0] - 2026-07-07

### 新增功能

#### Cron 表达式标准支持
- `cron` 引擎升级到支持三种调度模式：
  - `interval` 模式（旧式兼容）：`/cron_add echo hello 60`
  - `cron` 表达式：`/cron_add echo morning "0 9 * * *"`（每天 9 点）
  - `at` 一次性任务：`/cron_add echo bye "2026-12-31 23:59"`
- 新增依赖 `croniter>=2.0.0`
- 定时任务持久化格式升级（含 `mode` + `value` 字段），向下兼容

#### Dream 梦境机制
- 新增 `~/.fr_cli/master/dream_log.md`：长期记忆归档
- 新增 `~/.fr_cli/master/dream_index.json`：按主题索引
- 新增 `/dream` 命令：
  - `/dream` 立即整理（提炼经验/偏好/技能/改进）
  - `/dream status` 显示统计
- 自动空闲监听（>30 分钟无交互触发）

#### Notifier 多平台消息推送
- 支持 6 大协作平台 webhook 推送：
  - 飞书 / Lark（支持签名校验）
  - 钉钉（支持加签 + @手机号/所有人）
  - 企业微信（支持 @成员）
  - Slack / Discord / Telegram
- 新增命令：
  - `/notify_add <channel> <webhook_url> [secret]`
  - `/notify_list` / `/notify_rm <channel>`
  - `/notify <channel|all> <消息>` / `/notify all <消息>`
- 配合 `/cron_add` 实现定时通知：
  ```bash
  /cron_add "0 9 * * *" "/notify lark '早安,今日数据已就绪'"
  ```

### 优化

- **代码结构清理**：移除死代码、合并重复模块
- **CI/CD**：新增 `.github/workflows/tests.yml`，自动跑测试矩阵（Python 3.10-3.13 × Ubuntu/macOS）+ 自动构建
- **依赖**：新增 `croniter>=2.0.0`
- **Ruff 静态检查**：0 警告

### 测试
- **1687 个测试全部通过**（新增 46 个）
  - `test_cron_schedules.py` (13 个) - cron 表达式/at/迁移
  - `test_dream.py` (12 个) - 梦境机制
  - `test_notifier.py` (21 个) - 多平台推送

### 兼容
- 全部向下兼容：旧式 `interval` 调用、已有 `cron.json`、`m365.json` 等配置文件自动迁移到主配置

---

## [2.7.0] - 之前

详见 git log。