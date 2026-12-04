"""
方向键选择器 —— 多选项确认的 TUI 交互

v2.8.7 第四阶段。

问题
----
TUI 里"提示用户选择"此前一律让用户**敲选项的值**（安全确认是 y/a/f/n）：

    [!] 检测到高危操作，请选择操作:
      >> 写入文件: /tmp/a.txt
        [Y]仅此  [A]本轮  [F]永世  [N]拒绝

两个实际缺陷：
1. 用户得先记住该敲哪个字母，敲错要重试一轮；
2. 选项信息印在**上方**，而输入框在下方 —— 视线要来回切，还容易把字母
   打进输入框里当成聊天消息发出去。

改法
----
把选项直接渲染在输入区**上方一行**，用 **↑↓（或 ←→）移动、Enter 确认**：

    ⚠ 待确认 写入文件: /tmp/a.txt
      ❯ Y 仅此     A 本轮     F 永世     N 拒绝
                        ↑ 当前选中项

约定
----
* 选择器**不感知终端** —— 只管状态与渲染，键盘由调用方（``ui/prompt/tui.py``）
  转发给它；
* 非 TTY 环境（批处理 / HTTP / bot）**没有方向键可按** —— 一律按**取消**
  处理（fail-closed），绝不回落到"打印编号列表 + 读文本"那条老路。
"""
from __future__ import annotations

from typing import List, Optional, Sequence, Tuple

from fr_cli.ui.prompt.styles import STYLE_SELECTED, STYLE_UNSELECTED  # noqa: F401 (re-export)

__all__ = [
    "Choice",
    "Selector",
    "render_choice_rows",
    "key_name",
]

#: 渲染用的样式类（与 ui/prompt/styles.py 的 PROMPT_STYLE 对齐）
#
# ⚠️ 这些是**自定义**类 —— prompt_toolkit 的默认样式表里没有它们，
#    用了没传 style= 的 PromptSession 会**全部回落成默认前景色**
#    （选中的和没选中的长得一模一样，只剩 ❯ 标记能区分）。
#    所以样式表必须共用 ui/prompt/styles.py。
#:
# ⚠️ STYLE_SELECTED / STYLE_UNSELECTED **不在这里定义** —— 它们住在
#    ui/prompt/styles.py（与样式表放在一起），这里只是转出去给老调用方用。
STYLE_TITLE = "class:status-red"
STYLE_SEP = "class:status-sep"


def key_name(event) -> str:
    """取按键的**键名**（"up" / "down" / "left" / "right"）。

    ⚠️ **别直接拿 ``event.key_sequence`` 当字符串比** —— 它是
    **KeyPress 实例的列表**（不是键名），``kp in ("up", "left")`` 恒为
    False，于是**所有方向键都被当成"下一个"**：按 ↑ 不会回到上一个，
    只会一直往下走到底再从头开始。

    ⚠️ 也**不能**用 ``event.key`` —— prompt_toolkit 3.0.52 的
    ``KeyPressEvent`` 根本没有这个属性（老版本才有），``KeyProcessor``
    也没有 ``.key``。唯一可靠的来源是 ``event.key_sequence`` 里的
    KeyPress：它的 ``.key`` 是 ``Keys`` 枚举，而 ``Keys`` 是 **str 子类**
    （``Keys.Up == "up"`` 为 True）。

    Args:
        event: prompt_toolkit 的按键事件

    Returns:
        str: 键名；取不到时返回空串
    """
    try:
        presses = event.key_sequence
        if presses:
            key = presses[-1].key
            value = getattr(key, "value", None)
            if isinstance(value, str):
                return value
            return str(key)
    except Exception:
        pass
    return ""


class Choice:
    """一个可选项。"""

    __slots__ = ("value", "label", "hint")

    def __init__(self, value: str, label: str, hint: str = ""):
        self.value = value
        self.label = label
        self.hint = hint

    def __repr__(self) -> str:  # pragma: no cover - 调试用
        return f"Choice({self.value!r}, {self.label!r})"


def _visible_prefix(value: str) -> str:
    """选项值要不要显示在标签前面。

    交互形态只有"方向键 + Enter"一种，所以**编号绝不显示** ——
    摆一列 "❯ 1 QQ邮箱" 等于在暗示"还能敲编号"，两套机制并存只会让用户猜。

    但**单个字母**的选项值要显示：那是"一下就能敲出来"的快捷键
    （安全确认的 Y/A/F/N 就是这类），藏起来反而丢信息。

    多字符的值（``qq`` / ``mysql`` / 模型名）是**内部数据** ——
    显示出来只是噪声（"❯ qq QQ邮箱"），编号更是误导，一律不显示。

    Args:
        value: 选项值

    Returns:
        str: 显示用的前缀（可能为空串）
    """
    v = (value or "").strip()
    # ⚠️ 数字**不显示** —— 那正是"可以敲编号"的暗示，要消灭的就是它
    return v if len(v) == 1 and v.isalpha() else ""


def render_choice_rows(choices: Sequence[Choice], index: int = 0) -> List[Tuple[str, str]]:
    """把选项渲染成「每行一个选项」的 FormattedText 片段。

    两条**多行**选择器路径（主会话弹窗 / bootstrap 独立会话）共用它 ——
    选中样式只有这一处定义。渲染路径把类名写死的话，改类名时它会**静默
    回落成默认前景色**，那正是「选中项没有颜色」那个 bug 的形态。

    Args:
        choices: 选项列表
        index: 当前选中项下标

    Returns:
        list[(style, text)]: 可直接喂给 FormattedText 的片段列表
    """
    rows: List[Tuple[str, str]] = []
    for i, c in enumerate(choices):
        selected = (i == index)
        style = STYLE_SELECTED if selected else STYLE_UNSELECTED
        mark = "❯ " if selected else "  "
        prefix = _visible_prefix(c.value)
        text = f"{prefix} {c.label}" if prefix else c.label
        rows.append((style, f"{mark}{text}"))
    return rows


class Selector:
    """一个待用户选择的多选项提示。

    只负责**状态**（当前选中项）与**渲染**，不碰键盘 —— 键盘事件由调用方
    转成 :meth:`move` / :meth:`confirm` 调用。
    """

    def __init__(self, title: str, desc: str = "",
                 choices: Sequence[Choice] = ()):
        self.title = title
        self.desc = desc
        self.choices: List[Choice] = list(choices)
        self.index = 0

    # ---------- 状态 ----------

    @property
    def current(self) -> Optional[Choice]:
        """当前选中的选项（没有选项时返回 None）"""
        if not self.choices:
            return None
        return self.choices[self.index % len(self.choices)]

    @property
    def current_value(self) -> Optional[str]:
        c = self.current
        return c.value if c else None

    def move(self, delta: int) -> bool:
        """移动选中项（循环）。返回是否真的移动了。"""
        if not self.choices or len(self.choices) == 1:
            return False
        self.index = (self.index + delta) % len(self.choices)
        return True

    def select(self, value: str) -> bool:
        """按值定位选中项（找不到返回 False）"""
        for i, c in enumerate(self.choices):
            if c.value == value:
                self.index = i
                return True
        return False

    # ---------- 渲染 ----------

    #: 单行渲染时选项后面的操作提示
    HINT = "↑↓ 选择 · Enter 确认"

    @staticmethod
    def _width(text: str) -> int:
        """显示宽度（CJK 算 2 列）"""
        try:
            from fr_cli.ui.ui import get_display_width
            return get_display_width(text)
        except Exception:
            return len(text)

    def render_items(self, width: int = 0) -> List[Tuple[str, str]]:
        """渲染成 prompt_toolkit 的 FormattedText 列表（**单行**）。

        为什么是单行、且选项排最左：
        prompt_toolkit 的 bottom_toolbar 是 ``dont_extend_height`` 的单行窗口，
        多行会被裁掉；而按显示宽度裁剪时**右边先没** —— 选项若排在末尾，
        窄终端上恰好把最该看见的东西截没了。选项放最左即可保证可见。

        Args:
            width: 可用宽度（列）；<= 0 表示不限制
        """
        out: List[Tuple[str, str]] = []
        if not self.choices:
            return out

        for i, c in enumerate(self.choices):
            if i:
                out.append((STYLE_SEP, "  "))
            selected = (i == self.index)
            prefix = _visible_prefix(c.value)
            label = f"{prefix.upper()} {c.label}" if prefix else c.label
            if selected:
                out.append((STYLE_SELECTED, f"❯ {label}"))
            else:
                out.append((STYLE_UNSELECTED, f"  {label}"))

        title = self.title or ""
        if self.desc:
            title = f"{title}: {self.desc}"

        if width and width > 8:
            used = sum(self._width(t) for _s, t in out)
            used += self._width(" │ ") * 2
            avail = width - used
            if avail < 4:
                # 没空间放目标了 —— 只留一个省略号（选项与提示仍然可见）
                title = "…"
            elif self._width(title) > avail:
                title = title[:max(2, avail - 1)] + "…"

        out.append((STYLE_SEP, " │ "))
        out.append((STYLE_TITLE, title))
        out.append((STYLE_SEP, " │ "))
        out.append((STYLE_UNSELECTED, self.HINT))
        return out

    def render_line(self) -> str:
        """纯文本一行（给非 TTY / 日志用）"""
        parts = []
        for i, c in enumerate(self.choices):
            mark = "❯" if i == self.index else " "
            parts.append(f"{mark} {c.value} {c.label}")
        return "   ".join(parts)
