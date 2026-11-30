"""
fr-cli TUI 主面板 —— 基于 prompt_toolkit

特性：
- 多行编辑（Enter 发送、Esc+Enter / Ctrl+J 换行）
- / 命令补全（带描述）
- @ Agent 补全
- 历史回溯（跨 session 持久化）
- 底部状态条（model / token / dir / mode / 队列深度 / 待生效转向指令）
- 队列面板：排队中的问题按顺序列在输入框下方（灰底白字 + 序号）
- 快捷键：Ctrl+L 清屏、Ctrl+C 清空（生成中只打断）、Ctrl+S / Shift+Enter 转向注入、
  Ctrl+D 退出、Esc 取消
- AI 流式输出时 spinner
"""
import sys
import threading
from typing import List, Optional

try:
    from prompt_toolkit import PromptSession
    from prompt_toolkit.history import FileHistory
    from prompt_toolkit.key_binding import KeyBindings
    from prompt_toolkit.formatted_text import FormattedText
    from prompt_toolkit.styles import Style

    HAS_PT = True
except ImportError:
    HAS_PT = False

from fr_cli.ui.prompt.completer import FanRenCompleter
from fr_cli.ui.prompt.keys import SHIFT_ENTER, ensure_shift_enter
from fr_cli.ui.prompt.selector import Choice, Selector
from fr_cli.ui.prompt.status import StatusState
from fr_cli.ui.ui import CYAN, DIM, YELLOW, RESET
from fr_cli.conf.paths import ROOT

# 输入态指示符: 蓝色小箭头(样式见 _PROMPT_STYLE 的 "indicator"), 与输入区上方
# 的蓝色分隔线组成"输入区"视觉; Enter 提交后分隔线变浅灰表示退出输入态。
# 3 字符宽度(" ❯ ")与旧指示符(" ▍ ")一致, placeholder 的前导对齐不用改。
INPUT_INDICATOR = ("class:indicator", " ❯ ")

#: 队列面板的序号字符（1→① … 10→⑩；超出则用 (11) 这种形式）
_CIRCLED_NUMBERS = "①②③④⑤⑥⑦⑧⑨⑩"

#: 队列面板最多显示几条（其余折叠成"… 还有 N 条"）
QUEUE_PANEL_MAX_ITEMS = 5


# prompt_toolkit 样式表(模块级常量, 便于测试锁定"蓝色箭头"不回退)
_PROMPT_STYLE = {
    "indicator": "ansibrightblue bold",
    "placeholder": "ansibrightblack",
    "separator": "ansibrightblack",
    "input-label": "bg:ansicyan ansiblack bold",
    "hint": "ansiyellow",
    "status-yellow": "ansiyellow",
    "status-cyan": "ansibrightcyan",
    "status-green": "ansigreen",
    "status-gray": "ansibrightblack",
    "status-magenta": "ansimagenta",
    "status-red": "ansired",
    "status-sep": "ansibrightblack",
    "completion-menu": "bg:#1e1e1e #ffffff",
    "completion-menu.completion": "bg:#1e1e1e #cccccc",
    "completion-menu.completion.current": "bg:#094771 #ffffff bold",
    "completion-menu.meta": "bg:#1e1e1e #888888",
    "completion-menu.meta.current": "bg:#094771 #ffffff",
    "scrollbar.arrow": "bg:#1e1e1e #888888",
    "scrollbar": "bg:#444444",
    # 队列面板：灰底白字 —— 排队中的问题要和"正在输入的内容"明显区分开，
    # 一眼看出它还没被处理。
    #
    # ⚠️ 必须显式写 "noreverse"：prompt_toolkit 默认给整个 bottom-toolbar 加
    # 反显（"bottom-toolbar": "reverse"），而反显会把前景/背景**对调** ——
    # 不写 noreverse 的话，"灰底白字"会被渲染成"白底灰字"，正好反了。
    #
    # 背景用中灰 #3a3a3a 而不是浅灰：浅灰底 + 白字在亮色终端上根本看不清，
    # 白字只在中灰/深灰底上才读得出来。
    "queue-item": "bg:#3a3a3a #ffffff noreverse",
    "queue-item-index": "bg:#3a3a3a #ffffff bold noreverse",
}


class FanRenPrompt:
    """基于 prompt_toolkit 的 TUI 输入面板

    用法：
        prompt = FanRenPrompt(state)
        text = prompt.get_input()  # None 表示退出
        if text is None:
            break
    """

    def __init__(self, state):
        self.state = state
        self.status = StatusState()
        # 记录真实 TTY 状态，用于某些需要 TTY 的操作
        self._is_tty = sys.stdin.isatty() and sys.stdout.isatty()
        self._session: Optional[PromptSession] = None
        self._completer: Optional[FanRenCompleter] = None
        self._kb: Optional[KeyBindings] = None
        self._spinner_thread: Optional[threading.Thread] = None
        self._spinner_stop = threading.Event()
        self._exit_requested = False
        # ---- 历史回溯（v2.8.15）----
        #: 当前正在浏览历史的位置（0 = 最近一条）；None = 不在浏览历史中。
        #: 存在这里是为了"连按 ↑ 能连续往回翻"，而不是每次都跳回最近一条。
        self._hist_idx: Optional[int] = None
        #: 程序化写 buffer 时置 True —— 免得自己写的文本被当成"用户编辑"
        #: 把历史浏览位置重置掉。
        self._hist_setting = False
        #: Shift+Enter 是否注册成功（失败时只保留 Ctrl+S 作为转向键）
        self._shift_enter_ok = False

        # 只要 prompt_toolkit 可用就初始化 TUI
        # 某些终端（VS Code 集成终端、tmux、Windows Terminal）isatty() 可能误判
        if HAS_PT:
            self._init_tty()
        else:
            print(f"{YELLOW}[!] prompt_toolkit 未安装，使用基础 input(){RESET}", file=sys.stderr)
            print("  安装: pip install prompt_toolkit>=3.0.0", file=sys.stderr)

    def _init_tty(self):
        """初始化 prompt_toolkit session"""
        # v2.8.14：先注册 Shift+Enter 的转义序列 —— 必须在建 session **之前**，
        # 否则解析器的转义表里没有这个键，用户按 Shift+Enter 屏幕上会冒出乱码。
        #
        # ⚠️ 注册结果要**记下来**：失败时不能再去绑 "s-enter" ——
        # Keys 枚举里没有这个成员，kb.add 会抛 ValueError("Invalid key")，
        # 整条 _init_tty 链崩掉 → 整个 REPL 起不来。
        # 本意是"降级为只有 Ctrl+S"，实际是硬崩。
        self._shift_enter_ok = ensure_shift_enter()

        # 历史文件
        history_file = ROOT / "history" / "input_history"
        history_file.parent.mkdir(parents=True, exist_ok=True)

        # 补全器
        self._completer = FanRenCompleter(
            get_commands=self._get_command_completions,
            get_agents=self._get_agent_completions,
            get_files=self._get_file_completions,
        )

        # 快捷键
        self._kb = self._build_keybindings()

        # 在 PromptSession 初始化时设置 bottom_toolbar，确保 Layout 正确计算高度
        self._prefix_hint = ""

        def _toolbar():
            # v2.8.7(UX)：状态栏实时反映队列深度 / 待生效转向指令
            self._sync_dynamic_status()
            result = []
            # v2.8.14(UX)：队列面板 —— 排队中的问题按顺序列在输入框下方
            # （多行；prompt_toolkit 的 bottom_toolbar 支持换行，实测可渲染）
            result.extend(self._queue_panel(self._terminal_width()))
            if self._prefix_hint:
                result.append(("class:hint", f"{self._prefix_hint}  "))
            # 待确认选择器：状态栏让位给它（选项排最左，窄屏也不会被截掉）
            sel = self._pending_selector()
            if sel:
                result.extend(sel.render_items(self._terminal_width()))
            else:
                result.extend(self.status.render(self._terminal_width()))
            return result

        self._session = PromptSession(
            history=FileHistory(str(history_file)),
            completer=self._completer,
            complete_while_typing=True,   # 输入 / / @ 时自动弹出补全菜单
            key_bindings=self._kb,
            mouse_support=False,
            bottom_toolbar=_toolbar,
            style=Style.from_dict(_PROMPT_STYLE),
        )

        # 用户在调历史的过程中改了输入框 → 历史浏览位置要重置
        # （否则下次 ↑ 会从上次的位置接着翻，而不是从最近一条开始）。
        try:
            self._session.default_buffer.on_text_changed += self._on_text_changed
        except Exception:
            pass

    # ------------------------------------------------------------------
    # 历史回溯（v2.8.15）
    # ------------------------------------------------------------------

    def _history_entries(self) -> List[str]:
        """取历史条目列表（**最新在前**）。

        直接问 session 自己的 history，而不是 ``get_strings()``：
        后者只返回**已经加载**的部分（要等异步加载任务跑完），
        刚启动时可能是空的 —— 表现为"第一次按 ↑ 没反应"。
        ``load_history_strings()`` 每次都从文件重读，顺序统一是最新在前。
        """
        hist = getattr(self._session, "history", None)
        if hist is None:
            return []
        try:
            entries = [s for s in hist.load_history_strings() if s and s.strip()]
        except Exception:
            try:
                entries = [s for s in hist.get_strings() if s and s.strip()]
            except Exception:
                return []
        # load_history_strings 是"最新在前"；get_strings 是"最旧在前" → 反转对齐
        return entries

    def _on_text_changed(self, _buffer) -> None:
        """输入框内容变了。

        程序化写入（调历史）不算用户编辑 —— 由 ``_hist_setting`` 区分。
        """
        if self._hist_setting:
            return
        self._hist_idx = None

    def _history_move(self, delta: int) -> bool:
        """方向键调历史 —— **仅在输入框为空时**生效。

        - ``delta = -1``（↑）：往更旧的一条走；没有更旧的就停在当前这条
        - ``delta = +1``（↓）：往更新的一条走；走到最新端则清空输入框

        Returns:
            bool: 是否消费了这次按键（消费了就别再做光标移动）
        """
        if self._session is None:
            return False
        buf = self._session.default_buffer
        # ⚠️ 接管条件：**输入框为空**，或**已经在浏览历史**。
        # 只看"空"会让"连按 ↑ 连续往回翻"用不了 —— 翻出一条后输入框就有内容了，
        # 下一次 ↑ 又会被挡回去。
        # 正在浏览时用户一旦动手改字（on_text_changed），浏览状态就退出。
        browsing = self._hist_idx is not None
        if buf.text.strip() and not browsing:
            return False

        entries = self._history_entries()
        if not entries:
            return False

        # entries 是**最新在前**的：下标越大越旧。
        #   delta = -1（↑）→ 往更旧走 → 下标 +1
        #   delta = +1（↓）→ 往更新走 → 下标 -1
        if self._hist_idx is None:
            if delta >= 0:
                # 没在浏览历史时按 ↓ → 什么都不做（没有"更新的"可去）
                return False
            idx = 0
        else:
            idx = self._hist_idx - delta

        if idx < 0:
            # 走过最新端 → 清空输入框（回到"还没输入"的状态）
            self._hist_idx = None
            text = ""
        elif idx >= len(entries):
            # 没有更旧的了 → 停在最旧那条
            self._hist_idx = len(entries) - 1
            text = entries[self._hist_idx]
        else:
            self._hist_idx = idx
            text = entries[idx]

        self._hist_setting = True
        try:
            buf.text = text
            buf.cursor_position = len(text)
        finally:
            self._hist_setting = False
        return True

    def _build_keybindings(self) -> KeyBindings:
        """构建快捷键绑定"""
        kb = KeyBindings()

        @kb.add("/", eager=True)
        def _(event):
            """输入 / 时自动触发补全菜单

            eager=True 确保在 prompt_toolkit 默认可打印字符绑定之前处理，
            从而可靠地触发补全菜单。
            """
            event.current_buffer.insert_text("/")
            event.current_buffer.start_completion(select_first=False)

        @kb.add("tab", eager=True)
        @kb.add("c-i", eager=True)
        def _(event):
            """Tab / Ctrl+I 触发或切换补全"""
            b = event.current_buffer
            if b.complete_state:
                b.complete_next()
            else:
                b.start_completion(select_first=False)

        @kb.add("enter")
        def _(event):
            """Enter = 提交；有**待确认选项**时 = 确认当前选中项

            v2.8.7 第四阶段：安全确认改成方向键选择后，Enter 有了两个语义。
            有待确认请求时先确认选择（不提交输入行），否则照常提交消息。
            """
            if self._confirm_pending_choice(event.current_buffer.text):
                # 答案已投递 —— 清掉输入框里残留的字符（否则会留在那儿）
                try:
                    event.current_buffer.reset()
                except Exception:
                    pass
                return
            event.current_buffer.validate_and_handle()

        # 方向键：有待确认选项时在选项间移动；否则维持默认的光标移动
        @kb.add("up")
        @kb.add("down")
        @kb.add("left")
        @kb.add("right")
        def _(event):
            """↑↓（或 ←→）在待确认选项间移动；输入框为空时 ↑↓ 调历史

            v2.8.7 第四阶段：把「敲 Y/A/F/N」换成「方向键选 + Enter 确认」。
            没有待确认请求时，保持默认的光标移动行为（单行输入时上下无效果）。

            v2.8.15：**输入框为空**时 ↑/↓ 改为调取历史输入 ——
            此前这个位置毫无用处（单行输入上下移动没有效果），
            而"把上一条命令翻出来改"是高频需求。
            有输入内容时 ↑↓ 仍然只做光标移动，不抢输入。
            """
            key = event.key_sequence
            delta = -1 if key in ("up", "left") else 1
            if self._move_pending_choice(delta):
                return
            b = event.current_buffer
            if key == "up":
                if self._history_move(-1):
                    return
                b.cursor_up()
            elif key == "down":
                if self._history_move(1):
                    return
                b.cursor_down()
            elif key == "left":
                b.cursor_left()
            else:
                b.cursor_right()

        @kb.add("escape", "enter")
        def _(event):
            """Esc+Enter = 换行（多行输入）"""
            event.current_buffer.insert_text("\n")

        @kb.add("c-j")
        def _(event):
            """Ctrl+J = 换行（多行输入）"""
            event.current_buffer.insert_text("\n")

        @kb.add("c-l")
        def _(event):
            """Ctrl+L = 清屏"""
            event.app.renderer.erase()

        @kb.add("c-c")
        def _(event):
            """Ctrl+C —— 空闲时清空输入；AI 生成中只中断流式输出、**保留草稿**

            v2.8.7(UX) 语义拆分（对齐 kimi-cli）：
            - AI 正在回答：用户多半是"等太久了"，按 Ctrl+C 只想让它停下，
              这时把已经敲好的草稿一起清掉是误伤 —— 故只打断，不清草稿；
            - 空闲：保持传统 Unix 语义，Ctrl+C 清空当前行。
            """
            queue_mgr = getattr(self.state, "_queue_mgr", None)
            if queue_mgr is not None and queue_mgr.is_processing:
                # 生成中：只请求中断（stream_cnt 会显示 [已中断]），草稿原样留着
                self._request_interrupt()
                return

            # 空闲：使用 reset() 替代 text="" 以彻底清除 buffer 的 IME/preedit 状态
            event.current_buffer.reset()
            # 强制清除终端渲染状态，防止残留字符
            event.app.renderer.erase()

        def _steer(event):
            """把当前输入作为**转向指令**注入正在运行的这一轮

            v2.8.7(UX)：流式期间可交互。
            与 Enter 的区别：
            - Enter：排进对话队列，**下一轮**独立处理；
            - Ctrl+S / Shift+Enter：注入**当前轮**，模型带着新指令在同一轮里
              继续推理。

            空闲时按没有意义（此时应直接 Enter），故不暂存。
            """
            self._steer_current_input(event)

        kb.add("c-s")(_steer)

        # Shift+Enter —— **只在注册成功时才绑**。
        # ⚠️ ensure_shift_enter() 失败时（prompt_toolkit 结构变化 /
        #    ANSI_SEQUENCES 不可写），Keys 枚举里没有 "s-enter" 这个成员，
        #    kb.add(SHIFT_ENTER) 会抛 ValueError("Invalid key") ——
        #    整条 _init_tty 链崩掉，**整个 REPL 起不来**。
        #    本意是"降级为只有 Ctrl+S"，不能变成硬崩。
        #    （用 getattr：测试里会绕过 __init__ 造对象）
        if getattr(self, "_shift_enter_ok", False):
            kb.add(SHIFT_ENTER)(_steer)

        @kb.add("c-o")
        def _(event):
            """Ctrl+O —— 展开最近一次被折叠的内容

            v2.8.7(UX)：超长回答与超长命令输出都会被折叠（省略号 + 尾部），
            折叠掉的内容存在 ``fr_cli/core/collapse.py`` 里，这里原样打印回来。
            """
            from fr_cli.core.collapse import take

            item = take()
            if item is None:
                self._notify(f"{DIM}没有可展开的折叠内容{RESET}")
                return

            def _run():
                print(f"\n{DIM}──── 展开：{item.meta or '折叠内容'} ────{RESET}")
                print(item.text)

            self._run_in_terminal(_run)
            self._invalidate()

        @kb.add("c-d")
        def _(event):
            """Ctrl+D = 退出"""
            self._exit_requested = True
            event.app.exit(result=None)

        # 编辑/重试/撤销 快捷键：返回特殊标记让 main.py 处理
        # 使用 Ctrl+字母 避免干扰普通文本输入（用户可能输入含 e/r/u 的消息）
        @kb.add("c-e")
        def _(event):
            """Ctrl+E = 编辑上一条 AI 回答"""
            event.app.exit(result="__ACTION__:edit")

        @kb.add("c-r")
        def _(event):
            """Ctrl+R = 重试上一条 user prompt"""
            event.app.exit(result="__ACTION__:retry")

        @kb.add("c-u")
        def _(event):
            """Ctrl+U = 撤销最后一条对话"""
            event.app.exit(result="__ACTION__:undo")

        # Esc：流式输出中按下立即中断（让 stream_cnt 检测到）
        @kb.add("escape")
        def _(event):
            """Esc = 立即中断当前流式输出；有待确认选项时 = 拒绝该操作"""
            if self._deny_pending_choice():
                return
            self._request_interrupt()
            # 不退出 prompt（用户可能还要再发）

        return kb

    # ---------- 转向注入（Ctrl+S / Shift+Enter） ----------

    def _steer_current_input(self, event) -> bool:
        """把输入框里的内容作为**转向指令**注入正在运行的这一轮。

        转向指令**不**排成下一轮对话，而是在当前这一轮结束前注入消息历史，
        让模型在同一轮里带着新指令继续推理。

        Args:
            event: prompt_toolkit 的按键事件

        Returns:
            bool: 是否真的注入了（没有正在跑的对话 / 内容为空 → False）
        """
        buffer = event.current_buffer
        text = (buffer.text or "").strip()
        if not text:
            return False

        queue_mgr = getattr(self.state, "_queue_mgr", None)
        if queue_mgr is None or not queue_mgr.is_processing:
            # 没有正在跑的对话 —— 无处可注入，提示用户改用 Enter
            self._notify(f"{DIM}当前没有进行中的对话，直接按 Enter 提交即可{RESET}")
            return False

        from fr_cli.core.steering import push_steer
        count = push_steer(self.state, text)

        # 取走输入框内容，避免和 Enter 语义混淆（重复提交）
        buffer.reset()
        try:
            event.app.renderer.erase()
        except Exception:
            pass
        self._notify(f"{CYAN}↯ 转向指令已注入（{count} 条待生效）{RESET}")
        self._invalidate()
        return True

    # ---------- 待确认选择（方向键） ----------

    def _pending_selector(self):
        """构造当前待确认请求的选择器（没有则 None）。

        选择器状态住在确认中转站里（后台线程注册、主线程操作），
        这里只是把它的状态**投影**成可渲染的选择器。
        """
        try:
            from fr_cli.security.interactive import BROKER
            from fr_cli.ui.prompt.selector import Choice, Selector
            choices = BROKER.pending_choices()
            if not choices:
                return None
            from fr_cli.lang.i18n import T
            lang = getattr(self.state, "lang", "zh")
            key = BROKER.pending_key()
            title = T(key, lang) if key else "待确认"
            sel = Selector(title, BROKER.pending_desc(),
                           [Choice(v, label) for v, label in choices])
            sel.index = BROKER.pending_index()
            return sel
        except Exception:
            return None

    def _move_pending_choice(self, delta: int) -> bool:
        """方向键：移动待确认选项（没有待确认请求时返回 False）"""
        try:
            from fr_cli.security.interactive import BROKER
            moved = BROKER.move_selection(delta)
            if moved:
                self._invalidate()
            return moved
        except Exception:
            return False

    def _confirm_pending_choice(self, typed: str = "") -> bool:
        """Enter：确认当前选中的选项（没有待确认请求时返回 False）

        ⚠️ **安全边界**：用户在输入框里敲了明确的字母答案（y/a/f/n）时，
        以**输入框**为准，而不是高亮项。否则"敲 n 再回车"会被当成
        "确认当前高亮项（默认 Y 仅此）"—— 把用户的**拒绝变成放行**。

        保留这条路径也是为了兼容老习惯：直接敲 ``Y`` 回车就能放行。

        Args:
            typed: 输入框当前内容（用于识别明确的字母答案）
        """
        try:
            from fr_cli.security.interactive import BROKER, VALID_ANSWERS
            if not BROKER.pending_choices():
                return False
            ans = (typed or "").strip().lower()
            if ans in VALID_ANSWERS:
                delivered = BROKER.deliver(ans)
                if delivered:
                    self._invalidate()
                return delivered
            delivered = BROKER.deliver_current()
            if delivered:
                self._invalidate()
            return delivered
        except Exception:
            return False

    def _deny_pending_choice(self) -> bool:
        """Esc：拒绝当前待确认操作（fail-closed）"""
        try:
            from fr_cli.security.interactive import BROKER
            choices = BROKER.pending_choices()
            if not choices:
                return False
            deny = next((v for v, _label in choices if v in ("n", "no")), None)
            if deny is None:
                return False
            delivered = BROKER.deliver(deny)
            if delivered:
                self._invalidate()
            return delivered
        except Exception:
            return False

    def _get_command_completions(self) -> List[tuple]:
        """获取所有 / 命令的 (name, description) 列表（优先使用别名，方便用户按实际输入过滤）"""
        try:
            from fr_cli.command.registry import get_registry
            reg = get_registry()
            cmds = []
            seen = set()
            for name, tool in reg._tools.items():
                desc = tool.get("description", "")
                aliases = [a.lstrip("/") for a in tool.get("aliases", []) if a.lstrip("/")]
                # 优先使用短别名作为展示名（用户实际输入的命令）
                display_name = aliases[0] if aliases else name
                if display_name in seen:
                    continue
                seen.add(display_name)
                cmds.append((display_name, desc))
            # 按名称排序
            return sorted(cmds, key=lambda x: x[0])
        except Exception:
            return []

    def _get_agent_completions(self) -> List[tuple]:
        """获取所有 @ Agent 名称（含内置和用户）"""
        agents = []
        # 内置 Agent
        builtin = [
            ("local", "本地系统命令生成与执行"),
            ("remote", "远程 SSH 命令"),
            ("spider", "网页爬虫"),
            ("db", "数据库智能助手"),
            ("RAG", "本地知识库问答"),
            ("stock", "股票/量化交易助手"),
        ]
        agents.extend(builtin)
        # 用户 Agent
        try:
            from fr_cli.agent.manager import list_agents
            for a in list_agents():
                agents.append((a.get("name", ""), "用户 Agent"))
        except Exception:
            pass
        return agents

    def _get_file_completions(self, prefix: str = "") -> List[tuple]:
        """获取可补全的文件路径（@ 补全用）

        v2.8.7(UX)：只列**一层**不递归 —— 递归扫描大目录会让补全卡住。
        根目录取用户配置的 allowed_dirs（VFS 可写范围）+ 当前工作目录。

        Args:
            prefix: 已输入的路径片段（前缀匹配，大小写不敏感）

        Returns:
            list[tuple[str, str]]: (路径, 说明) 列表，最多 30 条
        """
        import os
        from pathlib import Path

        roots = []
        try:
            allowed = (getattr(self.state, "cfg", None) or {}).get("allowed_dirs") or []
        except Exception:
            allowed = []
        for d in allowed:
            try:
                p = Path(d).expanduser()
                if p.is_dir():
                    roots.append(p)
            except Exception:
                continue
        try:
            roots.append(Path(os.getcwd()))
        except Exception:
            pass

        needle = (prefix or "").lower()
        results = []
        seen = set()
        for root in roots:
            try:
                entries = sorted(root.iterdir(), key=lambda x: x.name.lower())
            except Exception:
                continue
            for entry in entries:
                name = entry.name
                if needle and needle not in name.lower():
                    continue
                if name.startswith("."):
                    continue
                key = str(entry)
                if key in seen:
                    continue
                seen.add(key)
                suffix = "/" if entry.is_dir() else ""
                results.append((name + suffix, "目录" if entry.is_dir() else "文件"))
                if len(results) >= 30:
                    return results
        return results

    def _invalidate(self):
        """触发 prompt_toolkit 重绘底部状态栏"""
        if self._session and hasattr(self._session, 'app'):
            try:
                self._session.app.invalidate()
            except Exception:
                pass

    def refresh(self):
        """请求重绘（队列内容变化后调用，让排队面板立刻反映最新队列）"""
        self._invalidate()

    # ------------------------------------------------------------------
    # 队列面板（v2.8.14）
    # ------------------------------------------------------------------

    @staticmethod
    def _queue_index(i: int) -> str:
        """队列序号：1→① … 10→⑩；超出则退化成 ``(11)``"""
        if 1 <= i <= len(_CIRCLED_NUMBERS):
            return _CIRCLED_NUMBERS[i - 1]
        return f"({i})"

    @staticmethod
    def _queue_preview(text: str, limit: int) -> str:
        """把一条排队问题压成一行、按显示宽度截断"""
        from fr_cli.ui.ui import get_display_width

        flat = " ".join((text or "").split())
        if limit <= 0:
            return ""
        if get_display_width(flat) <= limit:
            return flat
        out = ""
        for ch in flat:
            if get_display_width(out + ch) > limit - 1:
                break
            out += ch
        return out + "…"

    def _queue_panel(self, width: int = 0):
        """渲染"待处理队列"面板 —— 排队中的问题按顺序列在输入框下方。

        v2.8.14(UX)：用户在大模型思考/回答期间持续输入时，按 Enter 的问题
        排进下一轮队列 —— 但此前队列**内容完全不可见**，用户只看到状态栏一个
        "队列 2"，不知道排了什么、排的是哪几条。

        现在每条排队问题都在输入框下方列出：**灰底白字 + 序号**，
        按提交顺序排列。显示的是**还在等**的那些（正在处理的那条已经在
        屏幕上回答了，不重复列）。

        Returns:
            list[tuple[str, str]]: prompt_toolkit FormattedText 片段
        """
        try:
            queue_mgr = getattr(self.state, "_queue_mgr", None)
            pending = list(queue_mgr.peek()) if queue_mgr is not None else []
        except Exception:
            pending = []
        if not pending:
            return []

        from fr_cli.ui.ui import get_display_width

        total_width = width or 80

        # ---- 高度自适应 ----
        # 底部工具条 = 队列面板 + 状态栏(1 行)；输入区至少要留 1 行。
        # 面板最多占 (高度 - 2) 行 —— 矮终端（≤8 行）下把面板**压扁**，
        # 绝不让它把状态栏整行挤掉（此前 6 行终端时状态栏被裁掉，
        # 4 行终端时连"还有 N 条"的截断提示都没了）。
        height = self._terminal_height()
        budget = max(2, height - 2) if height else (QUEUE_PANEL_MAX_ITEMS + 1)

        if len(pending) > budget:
            # 放不下全部 → 留一行给"… 还有 N 条"
            # （否则用户不知道自己的问题被截掉了）
            shown = pending[:max(1, budget - 1)]
        else:
            shown = pending[:QUEUE_PANEL_MAX_ITEMS]

        lines = []
        for i, text in enumerate(shown, 1):
            prefix = f"  {self._queue_index(i)} "
            avail = max(12, total_width - get_display_width(prefix) - 1)
            preview = self._queue_preview(text, avail)
            lines.append(("class:queue-item-index", prefix))
            lines.append(("class:queue-item", preview + "\n"))
        if len(pending) > len(shown):
            rest = len(pending) - len(shown)
            lines.append(("class:queue-item", f"  … 还有 {rest} 条排队中\n"))
        return lines

    @staticmethod
    def _request_interrupt():
        """请求中断当前流式输出（Esc / Ctrl+C 共用）"""
        try:
            from fr_cli.core.stream import request_interrupt
            request_interrupt()
        except Exception:
            pass

    @staticmethod
    def _run_in_terminal(func):
        """在 prompt_toolkit 的终端层执行一个打印动作。

        prompt_toolkit 下裸 print 会和渲染打架，用 run_in_terminal 把输出
        挪到提示符上方；没有运行中的事件循环时（无 TTY 的测试环境）
        退回普通调用。
        """
        def _safe():
            try:
                func()
            except Exception:
                pass

        try:
            import asyncio
            asyncio.get_running_loop()
        except Exception:
            # 不在事件循环里 —— run_in_terminal 不可用
            _safe()
            return

        try:
            from prompt_toolkit.application import run_in_terminal
            run_in_terminal(_safe)
        except Exception:
            _safe()

    @staticmethod
    def _notify(message: str):
        """在输入框上方打印一行提示，不破坏当前输入行"""
        FanRenPrompt._run_in_terminal(lambda: print(message))

    def _terminal_width(self) -> int:
        """当前终端宽度（用于状态栏按宽度裁剪）"""
        try:
            from prompt_toolkit.application import get_app
            return int(get_app().output.get_size().columns)
        except Exception:
            pass
        try:
            import shutil
            return shutil.get_terminal_size(fallback=(80, 24)).columns
        except Exception:
            return 80

    def _terminal_height(self) -> int:
        """当前终端高度（行）；取不到时返回 0（表示"不限制"）"""
        try:
            from prompt_toolkit.application import get_app
            h = int(get_app().output.get_size().rows)
            if h > 0:
                return h
        except Exception:
            pass
        try:
            import shutil
            h = shutil.get_terminal_size(fallback=(80, 24)).lines
            return int(h) if h and h > 0 else 0
        except Exception:
            return 0

    def _sync_dynamic_status(self):
        """把队列深度 / 待生效转向指令数同步到状态条

        由底部状态栏的 toolbar 回调驱动 —— 生成期间 spinner 每 0.1s 触发
        一次 invalidate，状态条因此能实时反映这两个数字。
        """
        try:
            queue_mgr = getattr(self.state, "_queue_mgr", None)
            self.status.queue_depth = queue_mgr.depth() if queue_mgr is not None else 0
        except Exception:
            self.status.queue_depth = 0
        try:
            from fr_cli.core.steering import steer_count
            self.status.steer_pending = steer_count(self.state)
        except Exception:
            self.status.steer_pending = 0

    def update_last_stats(self, response_time: float = 0, input_tokens: int = 0,
                          output_tokens: int = 0, total_tokens: int = 0):
        """更新上次 AI 回答的统计信息并触发重绘"""
        self.status.last_response_time = response_time
        self.status.last_input_tokens = input_tokens
        self.status.last_output_tokens = output_tokens
        self.status.last_total_tokens = total_tokens
        self._sync_context_usage()
        self._invalidate()

    def _sync_context_usage(self):
        """同步上下文占用（接近压缩阈值时状态栏预警）

        每轮回答结束后算一次（不是每次状态栏刷新都算 —— 状态栏每 0.1s
        刷新一次，重算整个 messages 的 token 会拖慢输入响应）。
        """
        try:
            from fr_cli.memory.compress import estimate_tokens
            messages = self.state.get_messages()
            if not messages:
                return
            self.status.context_tokens = estimate_tokens(messages)
            self.status.context_limit = int(
                getattr(self.state, "context_compress_threshold", 0) or 0
            )
        except Exception:
            pass

    def set_busy(self, busy: bool):
        """设置 AI 是否正在生成（控制 spinner）"""
        self.status.is_busy = busy
        if busy:
            self._start_spinner()
        else:
            self._stop_spinner()
            # 本轮结束 —— 清掉工具字段。
            # 失败原因保留到本轮结束为止：工具结果本身不回显给用户，
            # 状态栏是失败现场唯一可见的地方。
            self.status.tool_name = ""
            self.status.tool_args = ""
            self.status.tool_source = ""
            self.status.tool_error = ""
            self.status.tool_started = 0.0
        self._invalidate()

    def _start_spinner(self):
        """启动 spinner 线程（仅更新 frame，不直接写 stdout）"""
        if self._spinner_thread and self._spinner_thread.is_alive():
            return
        self._spinner_stop.clear()
        self._spinner_thread = threading.Thread(target=self._spin_loop, daemon=True)
        self._spinner_thread.start()

    def _stop_spinner(self):
        """停止 spinner"""
        self._spinner_stop.set()
        if self._spinner_thread:
            self._spinner_thread.join(timeout=0.5)

    def _spin_loop(self):
        """spinner 循环：只更新 frame 并触发 prompt_toolkit 重绘"""
        while not self._spinner_stop.is_set():
            self.status.spinner_frame += 1
            self._invalidate()
            self._spinner_stop.wait(0.1)

    def get_input(self, prefix_hint: str = "") -> Optional[str]:
        """获取用户输入

        Args:
            prefix_hint: 在 prompt 前打印的提示（如 "试试 /help"）
        Returns:
            str: 用户输入（已 strip）
            "" : 用户按 Ctrl+C 清空
            None: 用户按 Ctrl+D 退出
        """
        if self._session is None:
            try:
                if prefix_hint:
                    print(prefix_hint)
                line = input()
                return line.strip() if line else ""
            except EOFError:
                return None
            except KeyboardInterrupt:
                return ""

        try:
            self._prefix_hint = prefix_hint
            indicator = FormattedText([INPUT_INDICATOR])
            # v2.8.7(UX)：占位符精简
            # 此前是一行 40+ 字符的固定提示（把所有快捷键都塞进去），
            # 窄终端会溢出，而且 placeholder 一输入就消失 —— 没人读得到。
            # 现在只留"怎么用"的四种输入形态；快捷键交给 /help 与启动卡片。
            placeholder = FormattedText([
                ("class:placeholder", "  输消息 · /命令 · @Agent或文件 · !shell")
            ])

            result = self._session.prompt(
                indicator,
                placeholder=placeholder,
                complete_in_thread=True,
            )
            self._exit_requested = False
            # 提交后退出历史浏览状态 —— 否则下一轮 ↑ 会从上次的位置接着翻
            self._hist_idx = None
            return result.strip() if result else ""
        except EOFError:
            return None
        except KeyboardInterrupt:
            return ""
        finally:
            self._prefix_hint = ""

    def confirm(self, prompt_text: str, default: bool = True) -> bool:
        """确认提示（v2.8.7 第四阶段：**方向键选择 + Enter 确认**）

        v2.8.15：本方法改为 :meth:`select_choice` 的薄封装 —— 所有"从固定
        选项里选"的场景统一走同一套交互（↑↓ 移动 + Enter 确认 + Esc 取消）。

        ⚠️ 现在 Ctrl+D / Ctrl+C / Esc 一律按**取消**处理（fail-closed）。

        旧实现是**间接**兜底的：选择器的键绑定里没有 c-d，
        prompt_toolkit 的默认绑定会让 Ctrl+D 抛 EOFError，
        于是被 ``except (EOFError, KeyboardInterrupt): return False`` 兜住。
        那种兜底依赖"默认绑定恰好抛异常"—— prompt_toolkit 换个版本
        行为就可能变。现在**显式接管** c-d / c-c / escape，语义明确。

        Args:
            prompt_text: 提示文字
            default: 默认选中项（True=默认选中"是"，False=默认选中"否"）
        """
        lang = getattr(self.state, "lang", "zh")
        yes_label = "是" if lang == "zh" else "Yes"
        no_label = "否" if lang == "zh" else "No"
        value = self.select_choice(
            prompt_text,
            [("y", yes_label), ("n", no_label)],
            default_index=0 if default else 1,
        )
        # 取消（None）→ False，fail-closed
        return value == "y"

    # ------------------------------------------------------------------
    # 通用方向键选择器（v2.8.15）
    # ------------------------------------------------------------------

    def select_choice(self, title: str, choices, desc: str = "",
                      default_index: int = 0) -> Optional[str]:
        """通用方向键选择器 —— 从若干**固定选项**里挑一个。

        这是"统一用户操作体验"的落点：凡是"让用户从固定选项里选"的场景
        （是/否确认、编号列表、覆盖确认……）都走这里，交互一律是
        **↑↓ 移动 + Enter 确认 + Esc / Ctrl+C / Ctrl+D 取消**。

        Args:
            title: 提示标题
            choices: [(value, label), ...]
            desc: 补充说明
            default_index: 默认选中项下标

        Returns:
            str | None: 选中项的 value；用户取消时返回 None（调用方按拒绝处理）
        """
        opts = [(str(v), str(l)) for v, l in (choices or [])]
        if not opts:
            return None
        if self._session is None:
            # 没有会话 = 没有方向键可按 —— 与 fallback 一致，按**取消**处理。
            # （FanRenPrompt 正常情况下一定有会话，这里只是防御性分支。）
            return None

        sel = Selector(title, desc, [Choice(v, l) for v, l in opts])
        sel.index = default_index if 0 <= default_index < len(sel.choices) else 0

        def _prompt_text():
            parts = []
            # 标题 + 说明 —— 必须显示出来。
            # 此前只渲染选项列表，用户看到一列"y 覆盖 / n 取消"却不知道在问什么；
            # 中转站路径（broker）会把 desc 显示在状态栏，两条路径体验不一致。
            if title:
                parts.append(("class:status-yellow", f"{title}"))
            if desc:
                parts.append(("class:status-gray", f"  {desc}"))
            if parts:
                parts.append(("class:status-gray", ""))
            for i, c in enumerate(sel.choices):
                style = "class:status-cyan" if i == sel.index else "class:status-gray"
                mark = "❯ " if i == sel.index else "  "
                parts.append((style, f"{mark}{c.value} {c.label}"))
            parts.append(("class:status-gray", "   ↑↓ 选择 · Enter 确认 · Esc 取消"))
            return FormattedText(parts)

        kb = KeyBindings()

        @kb.add("up")
        @kb.add("down")
        @kb.add("left")
        @kb.add("right")
        def _(event):
            key = event.key_sequence
            sel.move(-1 if key in ("up", "left") else 1)
            event.app.invalidate()

        @kb.add("enter")
        def _(event):
            event.current_buffer.validate_and_handle()

        @kb.add("escape")
        @kb.add("c-c")
        @kb.add("c-d")
        def _(event):
            """Esc / Ctrl+C / Ctrl+D = 取消（fail-closed）

            ⚠️ 必须显式接管 ``c-d``：会话级的 Ctrl+D 绑定是"退出程序"，
            在选择器里按下会退出整个 REPL —— 而用户多半只是想取消这次选择。
            """
            event.app.exit(result="__cancel__")

        # ⚠️ PromptSession.prompt(key_bindings=...) 是**直接改写** session.key_bindings
        # （prompt_toolkit 源码：self.key_bindings = key_bindings），不是合并。
        # 用完必须还原 —— 否则主输入框的 Ctrl+S(转向) / Ctrl+O(展开折叠) /
        # ↑↓(补全) / Enter(待确认投递) 绑定会被这一次选择**永久顶掉**。
        saved_kb = self._session.key_bindings
        try:
            self._session.key_bindings = kb
            result = self._session.prompt(_prompt_text)
        except (EOFError, KeyboardInterrupt):
            return None
        finally:
            self._session.key_bindings = saved_kb

        # Ctrl+D 在这里返回 None —— 必须当"取消"，不能落回"当前高亮项"
        # （那等于把默认项当成用户的选择 = 误放行）。
        if result is None or result == "__cancel__":
            return None

        # ⚠️ 用户**键入**的答案要优先于高亮项。
        # 在选择器里直接敲 "n" 回车，意图明确是"拒绝"；
        # 若一律落回高亮项（默认常是"是"）→ **用户的拒绝被静默丢弃、
        # 默认的放行被确认**（安全问题）。
        # 交互主体仍然是方向键（敲字母只是"恰好输入了某个选项值"的兜底）。
        typed = (result or "").strip()
        if typed:
            for value, _label in opts:
                if value.strip().lower() == typed.lower():
                    return value
        return sel.current_value

    def update_status(self, **kwargs):
        """更新状态条信息"""
        for k, v in kwargs.items():
            if hasattr(self.status, k):
                setattr(self.status, k, v)
