"""队列面板 + Shift+Enter 转向 的回归测试（v2.8.14）

背景
----
用户在大模型思考/回答期间持续输入时，需要两种不同的提交语义：

- **Enter** → 排进**下一轮**队列（对话队列）；
- **Shift+Enter** → 注入**当前轮**，模型带着新指令在同一轮里继续推理。

此前只有 Ctrl+S 能做第二件事，而且**队列内容完全不可见** —— 状态栏只有
一个"队列 2"，用户不知道排了什么、排的是哪几条。

本版：
1. 给 prompt_toolkit 补上 Shift+Enter（终端报告修饰键时可用）；
2. 队列面板：排队中的问题按顺序列在输入框下方，**灰底白字 + 序号**。

覆盖
----
- Shift+Enter 的转义序列登记与解析（kitty CSI u / xterm modifyOtherKeys）
- 普通 Enter 不受影响（不能被误判成 Shift+Enter）
- TUI 把 "s-enter" 与 "c-s" 绑到同一个转向处理器
- 队列面板：编号、顺序、灰底白字（noreverse）、条数上限、空队列
- 队列管理器 ``process()`` 返回位置序号
"""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest


# ==================================================================
# 1. Shift+Enter 的键位注册
# ==================================================================


class TestShiftEnterRegistration:

    def test_ensure_shift_enter_is_idempotent(self):
        from fr_cli.ui.prompt.keys import ensure_shift_enter

        assert ensure_shift_enter() is True
        assert ensure_shift_enter() is True

    def test_key_name_resolves(self):
        """注册后 ``Keys("s-enter")`` 要能认出来（否则绑定表直接抛异常）"""
        from prompt_toolkit.keys import Keys
        from fr_cli.ui.prompt.keys import SHIFT_ENTER, ensure_shift_enter

        ensure_shift_enter()
        assert Keys(SHIFT_ENTER).value == "s-enter"

    def test_binding_accepts_shift_enter(self):
        """绑定表必须能接受这个键名 —— prompt_toolkit 只认枚举成员或单字符"""
        from prompt_toolkit.key_binding.key_bindings import KeyBindings
        from fr_cli.ui.prompt.keys import SHIFT_ENTER, ensure_shift_enter

        ensure_shift_enter()
        kb = KeyBindings()
        kb.add(SHIFT_ENTER, eager=True)(lambda event: None)

    def test_sequences_registered(self):
        from prompt_toolkit.input.ansi_escape_sequences import ANSI_SEQUENCES
        from fr_cli.ui.prompt.keys import (
            SHIFT_ENTER,
            SHIFT_ENTER_SEQUENCES,
            ensure_shift_enter,
        )

        ensure_shift_enter()
        for seq in SHIFT_ENTER_SEQUENCES:
            assert seq in ANSI_SEQUENCES, f"{seq!r} 没登记到转义表"
            assert ANSI_SEQUENCES[seq].value == SHIFT_ENTER


class TestShiftEnterParsing:

    def _parse(self, data: str):
        from prompt_toolkit.input.vt100_parser import Vt100Parser

        got = []
        parser = Vt100Parser(lambda key_press: got.append(key_press))
        parser.feed(data)
        return got

    def test_kitty_sequence_maps_to_shift_enter(self):
        from fr_cli.ui.prompt.keys import SHIFT_ENTER, ensure_shift_enter

        ensure_shift_enter()
        got = self._parse("\x1b[13;2u")
        assert len(got) == 1
        assert got[0].key.value == SHIFT_ENTER

    def test_xterm_modify_other_keys_maps_to_shift_enter(self):
        from fr_cli.ui.prompt.keys import SHIFT_ENTER, ensure_shift_enter

        ensure_shift_enter()
        got = self._parse("\x1b[27;2;13~")
        assert len(got) == 1
        assert got[0].key.value == SHIFT_ENTER

    def test_plain_enter_is_not_shift_enter(self):
        """普通 Enter 不能被误判成 Shift+Enter（否则 Enter 全变成转向了）"""
        from fr_cli.ui.prompt.keys import SHIFT_ENTER, ensure_shift_enter

        ensure_shift_enter()
        got = self._parse("\r")
        assert len(got) == 1
        assert got[0].key.value != SHIFT_ENTER
        assert got[0].key.value == "c-m"

    def test_f3_sequence_still_works(self):
        """补转义表不能影响已有的按键（F3 也是 \\x1b[13~ 前缀）"""
        from fr_cli.ui.prompt.keys import ensure_shift_enter

        ensure_shift_enter()
        got = self._parse("\x1b[13~")
        assert len(got) == 1
        assert got[0].key.value == "f3"


# ==================================================================
# 2. TUI 键位
# ==================================================================


class TestTuiBindings:

    def _binding(self, prompt, key):
        return next(b for b in prompt._kb.bindings if b.keys == (key,))

    def _prompt(self, processing=True):
        from fr_cli.ui.prompt.tui import FanRenPrompt

        st = SimpleNamespace(
            _queue_mgr=SimpleNamespace(is_processing=processing, depth=lambda: 0,
                                       peek=lambda: []),
            lang="zh",
        )
        return st, FanRenPrompt(st)

    def test_shift_enter_and_ctrl_s_share_handler(self):
        """两个键绑到同一个处理器 —— 终端不支持修饰键时至少还有 Ctrl+S"""
        from fr_cli.ui.prompt.keys import SHIFT_ENTER

        _st, prompt = self._prompt()
        a = self._binding(prompt, SHIFT_ENTER)
        b = self._binding(prompt, "c-s")
        assert a.handler is b.handler

    def test_shift_enter_injects_steer_and_clears_buffer(self):
        from fr_cli.core.steering import drain_steer
        from fr_cli.ui.prompt.keys import SHIFT_ENTER

        st, prompt = self._prompt()
        event = MagicMock()
        event.current_buffer.text = "改成用 Rust 写"

        self._binding(prompt, SHIFT_ENTER).handler(event)

        assert drain_steer(st) == ["改成用 Rust 写"]
        event.current_buffer.reset.assert_called_once()

    def test_shift_enter_when_idle_does_not_inject(self):
        from fr_cli.core.steering import steer_count
        from fr_cli.ui.prompt.keys import SHIFT_ENTER

        st, prompt = self._prompt(processing=False)
        event = MagicMock()
        event.current_buffer.text = "普通提问"

        self._binding(prompt, SHIFT_ENTER).handler(event)

        assert steer_count(st) == 0
        event.current_buffer.reset.assert_not_called()


# ==================================================================
# 3. 队列面板
# ==================================================================


class TestQueuePanel:

    def _prompt(self, pending):
        from fr_cli.ui.prompt.tui import FanRenPrompt

        st = SimpleNamespace(
            _queue_mgr=SimpleNamespace(
                is_processing=True,
                depth=lambda: len(pending),
                peek=lambda: list(pending),
            ),
            lang="zh",
        )
        return FanRenPrompt(st)

    def _text(self, panel):
        return "".join(t for _style, t in panel)

    def test_empty_queue_renders_nothing(self):
        prompt = self._prompt([])
        assert prompt._queue_panel(80) == []

    def test_items_are_numbered_in_order(self):
        prompt = self._prompt(["第一个问题", "第二个问题", "第三个问题"])
        text = self._text(prompt._queue_panel(80))
        assert "①" in text and "②" in text and "③" in text
        assert text.index("第一个问题") < text.index("第二个问题") < text.index("第三个问题")

    def test_each_item_is_its_own_line(self):
        prompt = self._prompt(["第一问", "第二问"])
        panel = prompt._queue_panel(80)
        # 每个条目自带换行 —— 面板要能在输入框下方**逐行**显示
        assert sum(1 for _s, t in panel if t.endswith("\n")) == 2

    def test_uses_gray_background_white_foreground(self):
        """灰底白字 —— 且必须显式 noreverse（默认工具栏是反显的，会把颜色对调）"""
        from fr_cli.ui.prompt.tui import _PROMPT_STYLE

        assert "bg:#3a3a3a" in _PROMPT_STYLE["queue-item"]
        assert "#ffffff" in _PROMPT_STYLE["queue-item"]
        assert "noreverse" in _PROMPT_STYLE["queue-item"]

    def test_panel_style_resolves_to_expected_colors(self):
        from prompt_toolkit.styles import Style
        from fr_cli.ui.prompt.tui import _PROMPT_STYLE

        attrs = Style.from_dict(_PROMPT_STYLE).get_attrs_for_style_str(
            "class:bottom-toolbar class:queue-item"
        )
        assert attrs.bgcolor == "3a3a3a"
        assert attrs.color == "ffffff"
        assert attrs.reverse is False

    def test_caps_visible_items_and_shows_rest(self, monkeypatch):
        from fr_cli.ui.prompt.tui import QUEUE_PANEL_MAX_ITEMS

        # 固定终端高度 → 断言不受跑测试时的窗口大小影响
        monkeypatch.setattr(
            "fr_cli.ui.prompt.tui.FanRenPrompt._terminal_height", lambda self: 24
        )
        pending = [f"问题{i}" for i in range(1, QUEUE_PANEL_MAX_ITEMS + 3)]
        prompt = self._prompt(pending)
        text = self._text(prompt._queue_panel(80))
        assert f"还有 {2} 条排队中" in text
        # 只列出前 N 条
        assert f"问题{QUEUE_PANEL_MAX_ITEMS}" in text
        assert f"问题{QUEUE_PANEL_MAX_ITEMS + 1}" not in text

    def test_short_terminal_compresses_panel(self, monkeypatch):
        """矮终端下压缩面板，**状态栏不能被挤掉**

        回归：6 行终端时 5 条队列项全显示，但"… 还有 N 条"与状态栏被整行裁掉；
        4 行终端时只剩 3 条且没有任何截断提示。
        """
        from fr_cli.ui.prompt.tui import QUEUE_PANEL_MAX_ITEMS

        pending = [f"问题{i}" for i in range(1, QUEUE_PANEL_MAX_ITEMS + 3)]

        for height in (4, 6, 8, 24):
            monkeypatch.setattr(
                "fr_cli.ui.prompt.tui.FanRenPrompt._terminal_height",
                lambda self, h=height: h,
            )
            prompt = self._prompt(pending)
            panel = prompt._queue_panel(80)
            text = self._text(panel)
            # 面板行数 = 条目数 + （截断提示行）
            body_lines = [ln for ln in text.split("\n") if ln.strip()]
            assert len(body_lines) <= max(2, height - 2), \
                f"{height} 行终端下面板占了 {len(body_lines)} 行，会把状态栏挤掉"
            # 被截断时必须有提示
            assert "还有" in text

    def test_short_terminal_keeps_status_row(self, monkeypatch):
        """面板 + 状态栏的总行数不能超过终端高度 - 1（输入区要留位置）"""
        pending = ["问题" + str(i) for i in range(1, 9)]
        for height in (4, 6, 8, 12, 24):
            monkeypatch.setattr(
                "fr_cli.ui.prompt.tui.FanRenPrompt._terminal_height",
                lambda self, h=height: h,
            )
            prompt = self._prompt(pending)
            panel = prompt._queue_panel(80)
            body_lines = [ln for ln in self._text(panel).split("\n") if ln.strip()]
            # 面板行数 + 状态栏 1 行 ≤ 高度 - 1（输入区至少 1 行）
            assert len(body_lines) + 1 <= height - 1, \
                f"{height} 行终端下工具条会把输入区顶出视野"

    def test_long_item_is_truncated_to_width(self):
        prompt = self._prompt(["很长的一个问题" * 30])
        panel = prompt._queue_panel(40)
        for _style, text in panel:
            from fr_cli.ui.ui import get_display_width

            assert get_display_width(text.rstrip("\n")) <= 40

    def test_multiline_input_is_flattened(self):
        prompt = self._prompt(["第一行\n第二行"])
        text = self._text(prompt._queue_panel(80))
        assert "第一行 第二行" in text

    def test_number_beyond_circled_falls_back(self):
        from fr_cli.ui.prompt.tui import FanRenPrompt

        assert FanRenPrompt._queue_index(1) == "①"
        assert FanRenPrompt._queue_index(10) == "⑩"
        assert FanRenPrompt._queue_index(11) == "(11)"


# ==================================================================
# 4. 队列管理器
# ==================================================================


class TestQueueManagerPosition:

    def test_process_returns_position(self):
        """``process()`` 要返回位置序号 —— 用户据此知道排到了第几位"""
        from fr_cli.repl.queue import ChatQueueManager

        mgr = ChatQueueManager(SimpleNamespace(), MagicMock())
        # 不启动真实处理线程：把 _try_process_next 换掉
        mgr._try_process_next = lambda: None

        assert mgr.process("问题一") == 1
        assert mgr.process("问题二") == 2
        assert mgr.process("问题三") == 3


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
