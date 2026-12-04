"""
交互式确认的中转站 —— 主线程读输入，后台线程等答案

v2.8.7 新增（修 REPL 假死）。

问题背景
--------
REPL 主循环用 prompt_toolkit 占着 stdin（raw 模式），而工具执行跑在**后台线程**
（``repl/queue.py`` 的 worker）。工具需要安全确认时，原实现直接 ``input()``：

    后台线程   input()               ←── 抢同一个 fd
    主线程     PromptSession.prompt() ←── 一直在 read()

两个读者抢同一个 stdin：prompt_toolkit 的读取器先拿到按键，用户敲的
Y / A / F / N 全被吞进输入框，``input()`` 永远等不到 —— 终端看起来
**完全没反应**（每按一次回车只是把一条空消息塞进对话队列）。

修法
----
把"读输入"这件事交回给**拥有 stdin 的主线程**：

- 后台线程：``BROKER.request(key, desc)`` 阻塞等答案
- 主线程：拿到用户输入后 ``BROKER.deliver(answer)`` 把答案送回去

安全边界
--------
* 只有**非主线程**发起的请求才走中转站 —— 主线程自己发起的确认（例如斜杠
  命令里触发的高危操作）此刻并没有 prompt_toolkit 在读 stdin，裸 ``input()``
  才是对的，走中转站反而会自己等自己。
* 中转站禁用时（非 TTY / 批处理 / HTTP 服务 / bot）保持原来的裸 ``input()``
  行为，**零行为变化**。
* 等待超时（默认 300s）或被取消一律按**拒绝**处理（fail-closed）。
"""
from __future__ import annotations

import os
import threading

__all__ = [
    "PendingConfirm",
    "ConfirmBroker",
    "BROKER",
    "DEFAULT_TIMEOUT",
    "VALID_ANSWERS",
    "ask_yes_no",
    "ask_choice",
    "broker_usable",
    "deliver_if_confirm",
]

#: 等待确认答案的默认超时（秒）。超时按**拒绝**处理（fail-closed）。
DEFAULT_TIMEOUT = 300.0

#: 合法的确认答案（小写）。主线程只把这些值当作"确认回答"，
#: 其余输入一律当普通对话消息处理 —— 免得把用户的正常发言误当成授权。
VALID_ANSWERS = ("y", "yes", "a", "f", "n", "no")

#: 答案别名归一表 —— 选项值是 "y"/"n"，但文本通道也接受 "yes"/"no"。
_ANSWER_ALIASES = {"yes": "y", "no": "n"}


class PendingConfirm:
    """一次待确认的请求（后台线程等待，主线程投递答案）。

    v2.8.7 第四阶段：可选地带**选项列表**（``choices``）—— 此时主线程用
    方向键移动、Enter 确认，选中项的值即答案（见 ``ui/prompt/selector.py``）。
    """

    __slots__ = ("key", "desc", "answer", "choices", "index", "_event")

    def __init__(self, key: str, desc: str, choices=None, index: int = 0):
        self.key = key
        self.desc = desc
        #: 答案（'y'/'a'/'f'/'n'）；超时或取消时为 None（按拒绝处理）
        self.answer = None
        #: 可选项 [(value, label), ...]；为空表示纯文本输入模式
        self.choices = list(choices or [])
        #: 当前选中项下标
        #:
        #: ⚠️ **必须由调用方指定**（默认项常是"取消"/"拒绝"）。
        #: 此前这里硬编码 0，于是中转站路径把调用方声明的
        #: ``default_index=1``（默认取消）**反转成默认放行** ——
        #: "覆盖已有 Agent""授权 autonomous 系统级操作"这类提示
        #: 一路回车就会被放行，与 fail-closed 的意图正好相反。
        self.index = index if 0 <= index < max(len(self.choices), 1) else 0
        self._event = threading.Event()

    def resolve(self, answer) -> None:
        """给出答案并唤醒等待方。"""
        self.answer = answer
        self._event.set()

    def wait(self, timeout: float = None) -> bool:
        """等待答案。返回 False 表示超时。"""
        return self._event.wait(timeout)

    @property
    def resolved(self) -> bool:
        return self._event.is_set()

    # ---------- 选项导航（方向键） ----------

    def move(self, delta: int) -> bool:
        """移动选中项（循环）。返回是否真的移动了。"""
        if not self.choices or len(self.choices) == 1:
            return False
        self.index = (self.index + delta) % len(self.choices)
        return True

    @property
    def current_value(self):
        """当前选中项的值（没有选项时返回 None）"""
        if not self.choices:
            return None
        return self.choices[self.index % len(self.choices)][0]


class ConfirmBroker:
    """确认请求中转站（进程内单例 :data:`BROKER`）。"""

    def __init__(self):
        self._lock = threading.Lock()
        self._pending: PendingConfirm = None
        self._enabled = False

    # ---------- 开关 ----------

    def enable(self) -> None:
        """开启中转（REPL 有 prompt_toolkit 输入框时调用）。"""
        with self._lock:
            self._enabled = True

    def disable(self) -> None:
        """关闭中转 —— 正在等待的请求按拒绝处理（不丢请求）。"""
        with self._lock:
            self._enabled = False
            pending = self._pending
            self._pending = None
        if pending is not None:
            pending.resolve(None)

    @property
    def enabled(self) -> bool:
        with self._lock:
            return self._enabled

    # ---------- 待确认状态 ----------

    def has_pending(self) -> bool:
        """当前是否有待确认的请求（主线程据此决定输入的含义）。"""
        with self._lock:
            return self._pending is not None

    def pending_desc(self) -> str:
        """待确认请求的描述（状态栏展示用）。"""
        with self._lock:
            return self._pending.desc if self._pending else ""

    def pending_key(self) -> str:
        """待确认请求的安全类别（sec_*）。"""
        with self._lock:
            return self._pending.key if self._pending else ""

    # ---------- 请求 / 投递 ----------

    def register(self, key: str, desc: str, choices=None, index: int = 0):
        """挂上一个待确认请求（**不等待**）。

        为什么要把"注册"和"等待"拆开：

        用户看到确认提示就可能**立刻**做选择。若"先打印提示、后注册请求"，
        主线程读到的选择会早于请求注册 —— 被当成普通聊天消息丢掉，
        确认永远等不到（终端表现为"敲了没反应"，比假死更难查）。
        先注册再打印，用户看到提示时请求必然已就绪。

        Args:
            key:     安全类别（sec_read / sec_write / ...）
            desc:   展示给用户的目标描述
            choices: 可选项 [(value, label), ...]；给了就走方向键选择模式
            index:  默认选中项下标（调用方声明的默认项 —— 常见是"取消"）

        Returns:
            PendingConfirm | None: None 表示中转站未启用（调用方应回落裸 input()）
        """
        pending = PendingConfirm(key, desc, choices, index=index)
        with self._lock:
            if not self._enabled:
                return None
            self._pending = pending
        return pending

    def wait_for(self, pending, timeout: float = DEFAULT_TIMEOUT):
        """等待**已注册**的请求返回答案。

        Returns:
            str | None: 答案；超时 / 被取消返回 None（调用方按拒绝处理）
        """
        if pending is None:
            return None
        try:
            if not pending.wait(timeout):
                return None
            return pending.answer
        finally:
            with self._lock:
                if self._pending is pending:
                    self._pending = None

    def request(self, key: str, desc: str, timeout: float = DEFAULT_TIMEOUT):
        """注册并阻塞等待答案（register + wait_for 的组合）。

        Returns:
            str | None: 答案（'y'/'a'/'f'/'n'）；超时或被取消返回 None
                         —— 调用方必须按**拒绝**处理。
        """
        pending = self.register(key, desc)
        if pending is None:
            # 中转站没开 —— 调用方应回退到裸 input()
            return None
        return self.wait_for(pending, timeout)

    def deliver(self, answer: str) -> bool:
        """主线程把用户的输入送给等待中的请求。

        Returns:
            bool: 是否成功投递（没有待确认请求 / 已超时 → False）
        """
        with self._lock:
            pending = self._pending
            if pending is None:
                return False
            self._pending = None
        pending.resolve(answer)
        return True

    def move_selection(self, delta: int) -> bool:
        """方向键：移动待确认请求的选中项。

        Returns:
            bool: 是否真的移动了（没有待确认请求 / 没有可选项 → False）
        """
        with self._lock:
            pending = self._pending
            if pending is None:
                return False
            return pending.move(delta)

    def deliver_current(self) -> bool:
        """Enter：投递**当前选中项**的值（方向键选择模式）。

        Returns:
            bool: 是否成功投递（没有待确认请求 → False）
        """
        with self._lock:
            pending = self._pending
            if pending is None:
                return False
            value = pending.current_value
        if value is None:
            return False
        return self.deliver(value)

    def pending_choices(self):
        """待确认请求的可选项 [(value, label), ...]（没有则空列表）"""
        with self._lock:
            return list(self._pending.choices) if self._pending else []

    def pending_index(self) -> int:
        """待确认请求当前选中项的下标"""
        with self._lock:
            return self._pending.index if self._pending else 0

    def cancel_all(self) -> int:
        """取消所有待确认请求（按拒绝处理）—— 退出 / 中断时调用。

        Returns:
            int: 取消掉的请求数
        """
        with self._lock:
            pending = self._pending
            self._pending = None
        if pending is None:
            return 0
        pending.resolve(None)
        return 1


#: 进程级单例
BROKER = ConfirmBroker()


def deliver_if_confirm(text: str) -> bool:
    """主线程用：把用户输入当作**确认答案**投递。

    只有 ``VALID_ANSWERS`` 里的值才被当作确认 —— 其余输入（哪怕只差一个字符）
    一律当普通对话消息处理，免得把用户的正常发言误当成授权。

    Args:
        text: 用户在输入框里敲的内容

    Returns:
        bool: 是否已作为确认答案投递（False = 不是确认答案 / 当前没有待确认）
    """
    ans = (text or "").strip().lower()
    if ans not in VALID_ANSWERS:
        return False
    return BROKER.deliver(ans)


# ==================================================================
# 通用「是/否」确认（v2.8.15）
#
# 背景：动态构建的"安装依赖 / 是否继续构建"此前用**裸 input()**，
# 而它跑在 REPL 的**后台 worker 线程**里 —— 主线程的 prompt_toolkit 正占着
# stdin（raw 模式），两边抢同一个 fd：
#
#   * 用户敲的 Y 被输入框吞掉，``input()`` 永远等不到 → 终端**假死**；
#   * 两边同时重绘 → 提示与 ANSI 码交错（用户看到的
#     "确认安装? [Y/n?[93m需要安装依赖: python-pptx?[0m"）。
#
# 四阶确认（``security/security.py::ask``）早已改走中转站，这里把同一套
# 通道复用到"是/否"型确认上。
# ==================================================================


def broker_usable() -> bool:
    """本次确认是否应走「主线程代读」通道。

    两条同时满足才走中转站：

    1. 中转站已启用（REPL 有 prompt_toolkit 输入框时才启用）
    2. 当前**不是**主线程 —— 主线程自己发起确认时（斜杠命令里触发的高危操作）
       此刻并没有 prompt_toolkit 在读 stdin，裸 ``input()`` 才是对的；
       走中转站会自己等自己（死锁）。
    """
    try:
        if not BROKER.enabled:
            return False
        return threading.current_thread() is not threading.main_thread()
    except Exception:
        return False


def _is_main_thread() -> bool:
    """当前是否主线程（驱动主会话的选择器只允许主线程调用）。"""
    try:
        return threading.current_thread() is threading.main_thread()
    except Exception:
        return False


def _confirm_lock():
    """全局确认锁（与四阶确认共用）；取不到就退化为无锁。"""
    try:
        from fr_cli.security.security import confirm_lock
        return confirm_lock()
    except Exception:
        import contextlib
        return contextlib.nullcontext()


def _yes_no_choices(lang: str, yes_label: str = "", no_label: str = ""):
    """「是/否」的可选项 —— 供方向键选择器渲染。

    ⚠️ 默认文案是**通用**的"是/否"。此前这里写死成"确认安装/取消"，
    于是"是否继续构建 [xxx]?"这类问题渲染出来的是"确认安装 / 取消" ——
    选项和问题对不上，用户容易误选。
    需要贴合场景的文案由调用方通过 ``ask_yes_no(yes_label=..., no_label=...)`` 传入。
    """
    from fr_cli.lang.i18n import T
    return [
        ("y", yes_label or T("choice_yes", lang)),
        ("n", no_label or T("choice_no", lang)),
    ]


def _print_confirm_hint(desc: str) -> None:
    """打印确认提示（TUI 模式下选项由输入区下方的选择器渲染）。"""
    from fr_cli.ui.ui import DIM, RESET, YELLOW, print_styled
    print_styled(f"\n{YELLOW}{desc}{RESET}")
    print_styled(f"  {DIM}↳ 选项见输入框下方：↑↓ 选择，Enter 确认{RESET}")


def ask_yes_no(desc: str, lang: str = "zh", timeout: float = DEFAULT_TIMEOUT,
               default_yes: bool = True, yes_label: str = "",
               no_label: str = "", key: str = "sec_install") -> bool:
    """问一次「是/否」确认 —— **后台线程安全**，交互统一为方向键。

    v2.8.15：本函数不再自己实现"裸 input() 回退"，而是委托给统一入口
    :func:`ask_choice` —— 这样"是/否"与"多选"共用同一套方向键交互，
    也共用同一把全局确认锁（并行工具调用时答案不会串台）。

    - 中转站可用（REPL 有输入框 + 当前是后台线程）→ 注册请求，由**主线程**
      代读（方向键选择）；
    - 主线程 + 有 REPL 会话 → 复用主会话弹方向键选择器；
    - 无方向键可按的环境（批处理 / HTTP 服务 / bot）→ **自动拒绝**
      （fail-closed，且绝不阻塞终端）。

    Args:
        desc: 展示给用户的描述
        lang: 界面语言
        timeout: 等待秒数；超时按**拒绝**处理（fail-closed）
        default_yes: 默认选中项（True=默认选中"是"）
        yes_label: "是"选项的自定义文案（默认"是"）
        no_label: "否"选项的自定义文案（默认"否"）
        key: 安全类别（仅 broker 路径生效）

    Returns:
        bool: True = 确认；False = 拒绝 / 超时 / 取消 / 非交互
    """
    choices = _yes_no_choices(lang, yes_label=yes_label, no_label=no_label)
    value = ask_choice(
        desc,
        choices,
        lang=lang,
        default_index=0 if default_yes else 1,
        timeout=timeout,
        key=key,
    )
    # 只有明确的肯定才算确认；None（取消 / 超时 / 非交互）按拒绝处理
    return str(value or "").strip().lower() in ("y", "yes")


# ==================================================================
# 通用「从固定选项里选」入口（v2.8.15）
#
# 背景：项目里"让用户选一个"此前有两种形态并存 ——
#   * 四阶安全确认 → 方向键选择（security/security.py::ask）
#   * 其余二十来处 → 裸 ``input()`` 敲字母或编号（"[Y/n]" / "[1/2/3]" / "ID:"）
# 同一件事两种操作方式，用户得先记住该敲哪个键。
#
# v2.8.15 起：那二十来处**全部**改走本入口，项目里只剩方向键一种选法。
# 自由文本输入（API Key、路径、模型名…）不在此列 —— 那不是"从固定选项里选"。
#
# 这里给出**唯一入口** ``ask_choice``，交互一律是方向键选择，
# 并按运行上下文自动降级：
#   1. 后台线程 + 中转站可用 → 主线程代读（方向键，状态栏渲染）
#   2. 主线程 + 有 prompt_toolkit 会话 → 直接弹方向键选择器
#   3. 主线程 + 无会话但是 TTY（bootstrap 阶段）→ 独立开一个会话做方向键选择
#   4. 其它（批处理 / HTTP / bot / 非 TTY）→ **自动取消**（fail-closed）
#
# 四条路都返回**选项的 value**，调用方不需要关心走的是哪条。
# ==================================================================


def _get_prompt(state):
    """取当前 REPL 的 prompt 对象（主线程方向键路径用）。

    两条来源：
    1. 调用方显式传的 ``state._prompt``（main.py 挂上去的）；
    2. 进程级登记的当前 prompt（见 :func:`set_active_prompt`）——
       给那些手上只有 security 组件、拿不到 AppState 的调用方用
       （例如 ``security.security.ask`` 的四阶确认）。
    """
    if state is not None:
        prompt = getattr(state, "_prompt", None)
        if prompt is not None:
            return prompt
    return get_active_prompt()


#: 当前 REPL 的 prompt 对象（进程级单例）。
#:
#: 为什么需要它：``security.security.ask``（四阶确认）拿得到 AppState 吗？拿不到 ——
#: 它只拿到 (key, target, lang, fconfirm, sconfirm, config)。但主线程触发的确认
#: 同样要走方向键，所以需要一个进程级的"当前 prompt"指针。
_ACTIVE_PROMPT = None


def set_active_prompt(prompt) -> None:
    """登记当前 REPL 的 prompt 对象（main.py 启动时调用）。"""
    global _ACTIVE_PROMPT
    _ACTIVE_PROMPT = prompt


def get_active_prompt():
    """取当前登记的 prompt 对象（没有则 None）。"""
    return _ACTIVE_PROMPT


def _pick_standalone(title: str, choices, desc: str = "", default_index: int = 0):
    """独立开一个 PromptSession 做方向键选择。

    什么时候用这个？
    - **bootstrap 阶段**（首次启动向导）：REPL 主循环还没跑，没有主 prompt 会话，
      但用户确实在终端前 —— 这时自己开一个会话最自然；
    - 其它没有主 prompt 会话、但确实是 TTY 的场景。

    此刻 stdin 上**没有竞争读者**（主循环没在 prompt() 里），所以安全。

    ⚠️ **只允许主线程调用** —— 后台线程如果也去开会话，就会有两个读者抢
    stdin（主线程的 prompt_toolkit + 这里新开的），重演 v2.8.7 的"假死"。
    后台线程拿不到方向键时应当直接按拒绝处理（fail-closed）。

    Args:
        title: 提示标题
        choices: [(value, label), ...]
        desc: 补充说明
        default_index: 默认选中项

    Returns:
        str | None: 选中项的 value；取消 / 非交互返回 None
    """
    opts = [(str(v), str(l)) for v, l in (choices or [])]
    if not opts:
        return None
    if os.environ.get("FR_CLI_NON_INTERACTIVE"):
        return None
    # 只有主线程拥有 stdin —— 后台线程开新会话会和主线程抢 fd（假死）
    if threading.current_thread() is not threading.main_thread():
        return None
    try:
        import sys

        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            return None
    except Exception:
        return None

    try:
        from prompt_toolkit import PromptSession
        from prompt_toolkit.formatted_text import FormattedText
        from prompt_toolkit.key_binding import KeyBindings
        from prompt_toolkit.styles import Style
        from fr_cli.ui.prompt.selector import (
            Choice,
            Selector,
            key_name,
            render_choice_rows,
        )
        from fr_cli.ui.prompt.styles import PROMPT_STYLE
    except Exception:
        return None

    sel = Selector(title, desc, [Choice(v, l) for v, l in opts])
    sel.index = default_index if 0 <= default_index < len(sel.choices) else 0

    def _prompt_text():
        parts = []
        # 标题 + 说明 —— 必须显示出来。
        # 与主会话的选择器（ui/prompt/tui.py::select_choice）保持一致：
        # 用户只看到一列 "y 立即更新 / n 稍后再说"，却不知道在问什么。
        if title:
            parts.append(("class:status-yellow", f"{title}"))
        if desc:
            parts.append(("class:status-gray", f"  {desc}"))
        if parts:
            parts.append(("class:status-gray", ""))
        # 选项行统一走 render_choice_rows —— 选中样式的类名只有一处定义
        parts.extend(render_choice_rows(sel.choices, sel.index))
        parts.append(("class:status-gray", "   ↑↓ 选择 · Enter 确认 · Esc 取消"))
        return FormattedText(parts)

    kb = KeyBindings()

    @kb.add("up")
    @kb.add("down")
    @kb.add("left")
    @kb.add("right")
    def _(event):
        """↑↓（或 ←→）在选项间移动。

        ⚠️ **必须用 :func:`ui.prompt.selector.key_name`** 取键名 ——
        ``event.key_sequence`` 是 **KeyPress 实例的列表**（不是键名），
        直接拿它比会恒为 False，于是**所有方向键都被当成"下一个"**：
        按 ↑ 不会回到上一个，只会一直往下走到底再从头开始。
        """
        key = key_name(event)
        sel.move(-1 if key in ("up", "left") else 1)
        event.app.invalidate()

    @kb.add("enter")
    def _(event):
        event.current_buffer.validate_and_handle()

    @kb.add("escape")
    @kb.add("c-c")
    @kb.add("c-d")
    def _(event):
        event.app.exit(result="__cancel__")

    try:
        # ⚠️ **必须传 style=** —— prompt_toolkit 的默认样式表里没有
        #    ``class:status-selected`` / ``class:status-gray`` 这些自定义类，
        #    不传的话它们会**全部回落成默认前景色** —— 选中的选项和没选中的
        #    长得一模一样，只剩 ❯ 标记能区分（此前实测输出里 0 个颜色序列）。
        #    这正是「启动时 PyPI 更新提示」没有颜色高亮的原因。
        session = PromptSession(style=Style.from_dict(PROMPT_STYLE))
        result = session.prompt(_prompt_text, key_bindings=kb)
    except (EOFError, KeyboardInterrupt):
        return None
    except Exception:
        return None

    if result is None or result == "__cancel__":
        return None
    # ⚠️ 键入的内容**不匹配任何选项**时不能落回高亮项 —— 那等于把用户的
    # 输入静默丢弃、替他确认了默认项（默认项常是"是"）。**按取消处理**。
    # 与主会话的 select_choice 保持同一套语义。
    typed = (result or "").strip()
    if typed:
        for value, _label in opts:
            if value.strip().lower() == typed.lower():
                return value
        return None
    return sel.current_value


def ask_choice(desc: str, choices, state=None, lang: str = "zh",
               default_index: int = 0, timeout: float = DEFAULT_TIMEOUT,
               key: str = "sec_install"):
    """统一的「从固定选项里选」入口 —— 一律方向键选择。

    交互形态**只有一种**：↑↓ 移动 + Enter 确认 + Esc / Ctrl+C / Ctrl+D 取消。
    （项目此前"敲 Y/A/F/N"与"方向键"两套并存，用户得先记住该敲哪个键。）

    按运行上下文自动降级：

    1. **后台线程** + 中转站可用 → 注册请求，由主线程代读（方向键，状态栏渲染）；
    2. **主线程** + 有 REPL 的 prompt 会话 → 复用主会话弹方向键选择器；
    3. **没有主会话但确实是 TTY**（首次启动向导等 bootstrap 阶段，**仅主线程**）→
       独立开一个 PromptSession 做方向键选择；
    4. **非 TTY / 批处理 / HTTP / bot** → 没有方向键可按，**自动取消**
       （返回 None，调用方按拒绝处理 —— fail-closed，且绝不阻塞终端）。

    Args:
        desc: 展示给用户的描述
        choices: [(value, label), ...] —— value 是返回值，label 是展示文案
        state: AppState（用于取 prompt 对象）；None 则走进程级登记的 prompt
        lang: 界面语言
        default_index: 默认选中项下标
        timeout: 等待秒数（仅 broker 路径生效）；超时按**取消**处理
        key: 安全类别（仅 broker 路径生效）

    Returns:
        str | None: 选中项的 value；用户取消 / 超时 / 非交互环境返回 None
    """
    opts = [(str(v), str(l)) for v, l in (choices or [])]
    if not opts:
        return None

    # 与四阶确认、ask_yes_no 共用全局锁 —— 同一时刻只允许一个确认问句，
    # 否则并行工具调用时用户的答案可能落到另一个工具上（安全问题）。
    with _confirm_lock():
        # 1. 后台线程 → 中转站，由主线程代读（方向键）
        if broker_usable():
            pending = BROKER.register(key, desc, opts, index=default_index)
            if pending is not None:
                _print_confirm_hint(desc)
                ans = BROKER.wait_for(pending, timeout)
                if ans is None:
                    return None
                ans = str(ans).strip().lower()
                # 文本通道 deliver_if_confirm 会把 "yes"/"no" 也当合法答案放行，
                # 但选项值只有 "y"/"n" —— 这里补一层别名归一，否则用户敲
                # "yes" 会被当成"无法识别" → 按拒绝处理。
                ans = _ANSWER_ALIASES.get(ans, ans)
                for value, _label in opts:
                    if value.lower() == ans:
                        return value
                return None

        # 2. 主线程 + 有 REPL 的 prompt 会话 → 复用主会话弹方向键选择器
        #
        # ⚠️ **只有主线程能走这一步**：
        # 主线程的 prompt_toolkit 正占着 stdin（raw 模式），worker 线程再去
        # 驱动它 = 两个读者抢同一个 fd —— 正是本次改动要消灭的"终端假死"。
        # （第 3 步 `_pick_standalone` 也有同样的主线程护栏，这里不能缺。）
        if _is_main_thread():
            prompt = _get_prompt(state)
            if prompt is not None:
                picker = getattr(prompt, "select_choice", None)
                if callable(picker):
                    try:
                        return picker(desc, opts, default_index=default_index)
                    except Exception:
                        # 选择器异常 → 直接取消。
                        # 落到第 3 步会在主会话还活着的情况下**再开一个会话**，
                        # 同样变成两个读者抢 stdin。
                        return None

        # 3. bootstrap 阶段等没有主会话的 TTY → 独立开一个会话
        picked = _pick_standalone(desc, opts, default_index=default_index)
        if picked is not None:
            return picked

        # 4. 非交互环境 → 自动取消（fail-closed，不阻塞）
        return None
