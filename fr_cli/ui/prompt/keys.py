"""
终端按键扩展 —— 给 prompt_toolkit 补上 Shift+Enter（v2.8.14）

背景
----
"Shift+Enter" 与 "Enter" 在**大多数终端**里发的是同一串字节（``\\r``），
终端不告诉程序"这次带没带 Shift" —— 所以 prompt_toolkit 3.0.52 的键表里
根本没有 ``s-enter`` 这个键。

但有一批终端**能**报告修饰键：

- **xterm modifyOtherKeys**：``ESC [ 27 ; 2 ; 13 ~``
  —— iTerm2（需开启 "Report modifiers for key presses"）/ xterm 系。
- **kitty 键盘协议**（CSI u）：``ESC [ 13 ; 2 u``
  —— kitty / Ghostty / WezTerm（kitty 协议）/ 新版 VS Code 终端。

这两种序列 prompt_toolkit **不认识** —— 不处理的话，用户按 Shift+Enter
屏幕上会直接冒出一串乱码 ``[13;2u``，键也进不了绑定表。

这里做两件事
------------
1. 给 ``prompt_toolkit.keys.Keys`` 动态补一个 ``ShiftEnter``（值 ``s-enter``）
   —— 枚举建好之后不能再加成员，只能按 prompt_toolkit 自己的结构补进
   ``_member_map_`` / ``_value2member_map_``；
2. 把上面两种序列登记进 ``ANSI_SEQUENCES``，并清掉前缀缓存
   （那个缓存是"查过就记住"的字典，不清会把新序列拆成一堆单字符）。

诚实边界
--------
⚠️ **kitty 系终端默认还发不出来**：kitty 键盘协议是**渐进增强** ——
终端只有在应用主动推送 ``CSI > 1 u`` 之后才改用 CSI u 上报修饰键，
默认仍发传统转义码（兼容存量程序）。prompt_toolkit 3.0.52 全包没有
kitty 支持，fr-cli 也没推送过那个开启序列 ——
所以 kitty / Ghostty / WezTerm 上 Shift+Enter 与 Enter **仍不可区分**。
**真正可用的是 xterm modifyOtherKeys**（iTerm2 开启
"Report modifiers for key presses"、xterm 系）。

终端**不**报告修饰键时（如 macOS 自带 Terminal.app、上述 kitty 系），
Shift+Enter 与 Enter 在字节层面无法区分 —— 那种终端下 Shift+Enter
等同于 Enter（排进下一轮队列）。
此时用 **Ctrl+S** 达到同样的"注入当前轮"效果：两个键绑到同一个处理器，
谁能用就用哪个。
"""
from __future__ import annotations

__all__ = [
    "SHIFT_ENTER",
    "SHIFT_ENTER_SEQUENCES",
    "ensure_shift_enter",
    "shift_enter_supported",
]

#: Shift+Enter 的键名（prompt_toolkit 的修饰键约定：``s-`` 前缀）
SHIFT_ENTER = "s-enter"

#: 各类终端报告 Shift+Enter 时使用的转义序列
SHIFT_ENTER_SEQUENCES = (
    "\x1b[13;2u",     # kitty 键盘协议（CSI u）
    "\x1b[27;2;13~",  # xterm modifyOtherKeys
)


def _add_keys_member(name: str, value: str):
    """给 prompt_toolkit 的 ``Keys`` 枚举动态补一个成员。

    枚举在类定义完成之后不能再加成员，但 prompt_toolkit 自己就是用
    ``_member_map_`` / ``_value2member_map_`` 两个字典做查找的 ——
    按同样的结构补进去即可（``Keys`` 是 ``str`` 枚举，所以成员本身要
    真的是一个 str，``Keys("s-enter")`` 才认得出）。

    Args:
        name: 成员名（如 ``ShiftEnter``）
        value: 成员值（如 ``s-enter``）

    Returns:
        枚举成员；已经存在时直接返回原有的
    """
    from prompt_toolkit.keys import Keys

    if value in Keys._value2member_map_:
        return Keys(value)

    member = str.__new__(Keys, value)
    member._name_ = name
    member._value_ = value
    Keys._member_map_[name] = member
    Keys._value2member_map_[value] = member
    Keys._member_names_.append(name)
    return member


_installed = False


def ensure_shift_enter() -> bool:
    """幂等地注册 Shift+Enter 支持。

    可以在任何时候调用（重复调用无副作用）。

    Returns:
        bool: 是否注册成功（prompt_toolkit 不可用时返回 False）
    """
    global _installed
    if _installed:
        return True
    try:
        from prompt_toolkit.input.ansi_escape_sequences import ANSI_SEQUENCES

        member = _add_keys_member("ShiftEnter", SHIFT_ENTER)
        for seq in SHIFT_ENTER_SEQUENCES:
            ANSI_SEQUENCES[seq] = member

        # 前缀缓存（"这个前缀是不是更长序列的开头"）是**查过就记住**的字典 ——
        # 补了新序列必须清掉，否则 "\x1b[13" 早就被判成"不是更长序列的前缀"，
        # 解析器会把 kitty 序列拆成一堆单字符（屏幕上就是乱码）。
        try:
            from prompt_toolkit.input.vt100_parser import (
                _IS_PREFIX_OF_LONGER_MATCH_CACHE,
            )
            _IS_PREFIX_OF_LONGER_MATCH_CACHE.clear()
        except Exception:
            pass

        _installed = True
        return True
    except Exception:
        return False


def shift_enter_supported() -> bool:
    """当前环境是否**可能**收到 Shift+Enter。

    ⚠️ 这是**能力**判断，不是**终端配置**判断 —— 终端到底会不会报告修饰键，
    程序无从得知（除非去读终端的 capability 数据库）。所以这里只能回答
    "prompt_toolkit 侧认不认识这个键"。

    Returns:
        bool: prompt_toolkit 侧已支持 Shift+Enter
    """
    return _installed
