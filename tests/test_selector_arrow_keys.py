"""方向键选择器：↑/↓ 必须**双向**可用，且只保留方向键一种交互（v2.8.15）

背景
----
用户反馈：「通过方向键选择选项，应该是可以通过向上选上一个，向下选下一个，
而不是只能一直选下一个直到最后一个再重头开始选择。」

根因
----
``event.key_sequence`` 是 **KeyPress 实例的列表**，不是键名。
``key in ("up", "left")`` 恒为 False → 四个方向键**全部**被当成"下一个"。

实测（pty，3 个选项，初始停在第 1 项）::

    修复前：↓ → 1    ↑ → 1    ← → 1    ↓再↑ → 2      ← 全都变成"下一个"
    修复后：↓ → 1    ↑ → 2    ← → 2    ↓再↑ → 0      ← 双向回绕

⚠️ 同一个 bug 还波及**主输入框**：那里的处理器用 ``key == "up"`` 判断，
恒为 False → 四个方向键全部落进最后的 else 分支 → 一律 ``cursor_right()``，
于是 ← 不往左走、↑↓ 永远翻不了历史。

顺带统一
--------
交互形态只保留**方向键**一种：

- 选项列表**只渲染标签**（value 转为内部数据）—— 摆出 "❯ 1 QQ邮箱" 或
  "❯ y 仅此" 等于在暗示"还能敲编号/敲字母"，两套机制并存只会让用户猜；
- 选项的**值**也不再用序号（改成有意义的 id：``qq`` / ``mysql`` / 模型名）；
- 弹窗里敲入**不匹配任何选项**的内容 → 按**取消**处理（fail-closed），
  绝不静默落回高亮项（那等于替用户确认了默认项，默认项常是"是"）。
"""
from __future__ import annotations

import pytest
from prompt_toolkit.key_binding.key_processor import KeyPress
from prompt_toolkit.keys import Keys


# ===================================================================
# 假事件 / 假会话 —— 复刻 prompt_toolkit 的形状，不依赖真终端
# ===================================================================

class _FakeApp:
    def invalidate(self):
        pass


class _FakeBuffer:
    def __init__(self, text=""):
        self.text = text

    def validate_and_handle(self):
        pass


class _FakeEvent:
    """模拟 prompt_toolkit 的 KeyPressEvent。

    ⚠️ ``key_sequence`` 是 **KeyPress 列表**（不是键名）—— 这正是 bug 的温床，
    测试必须忠实复刻这个形状，否则测不出问题。
    """

    def __init__(self, key, buffer_text=""):
        self.key_sequence = [KeyPress(key)]
        self.app = _FakeApp()
        self.current_buffer = _FakeBuffer(buffer_text)


class _FakeSession:
    """捕获 select_choice 装上的 KeyBindings，并按脚本触发按键。"""

    def __init__(self, script=(), typed=""):
        self.key_bindings = None
        self._script = list(script)
        self._typed = typed

    def prompt(self, _text_func):
        for key in self._script:
            _fire(self.key_bindings, key)
        return self._typed


def _fire(kb, key):
    """在 KeyBindings 里触发某个键的处理器"""
    for binding in kb.bindings:
        if binding.keys == (key,):
            binding.handler(_FakeEvent(key))
            return
    raise AssertionError(f"KeyBindings 里没有 {key} 的绑定")


def _prompt_with_session(session):
    """造一个只挂了假会话的 FanRenPrompt（绕过真正的 PromptSession 构造）"""
    from fr_cli.ui.prompt.tui import FanRenPrompt

    obj = object.__new__(FanRenPrompt)
    obj.state = None
    obj._session = session
    obj._prefix_hint = ""
    return obj


# ===================================================================
# key_name —— 键名的唯一来源
# ===================================================================

class TestKeyName:
    """``key_name()`` 必须返回**键名**（"up"/"down"/…）。

    ⚠️ prompt_toolkit 3.0.52 的 ``KeyPressEvent`` **没有** ``key`` 属性
    （老版本才有），``KeyProcessor`` 也没有 ``.key`` ——
    唯一可靠的来源是 ``event.key_sequence`` 里的 KeyPress。
    """

    @pytest.mark.parametrize("keys,name", [
        (Keys.Up, "up"),
        (Keys.Down, "down"),
        (Keys.Left, "left"),
        (Keys.Right, "right"),
    ])
    def test_returns_key_name(self, keys, name):
        from fr_cli.ui.prompt.selector import key_name
        assert key_name(_FakeEvent(keys)) == name

    def test_empty_sequence_returns_empty_string(self):
        from fr_cli.ui.prompt.selector import key_name

        class _Empty:
            key_sequence = []
        assert key_name(_Empty()) == ""

    def test_broken_event_does_not_raise(self):
        from fr_cli.ui.prompt.selector import key_name

        class _Broken:
            @property
            def key_sequence(self):
                raise RuntimeError("炸了")
        assert key_name(_Broken()) == ""


# ===================================================================
# 弹窗选择器：↑/↓ 双向可用
# ===================================================================

class TestPopupSelectorArrows:
    """``select_choice`` 的方向键必须双向回绕。"""

    CHOICES = [("a", "甲"), ("b", "乙"), ("c", "丙")]

    def _pick(self, script, typed="", default_index=0):
        from fr_cli.ui.prompt.tui import FanRenPrompt

        session = _FakeSession(script=script, typed=typed)
        obj = _prompt_with_session(session)
        return FanRenPrompt.select_choice(
            obj, "测试", self.CHOICES, default_index=default_index)

    def test_down_moves_forward(self):
        assert self._pick([Keys.Down]) == "b"

    def test_up_moves_backward(self):
        """↑ 从第 1 项回到上一个（第 3 项）—— 修复前它会往前走。"""
        assert self._pick([Keys.Up]) == "c"

    def test_left_moves_backward(self):
        assert self._pick([Keys.Left]) == "c"

    def test_right_moves_forward(self):
        assert self._pick([Keys.Right]) == "b"

    def test_down_then_up_returns_to_start(self):
        """↓ 再 ↑ 必须回到第 1 项 —— 修复前停在第 2 项。"""
        assert self._pick([Keys.Down, Keys.Up]) == "a"

    def test_up_twice_wraps_around(self):
        """连续按 ↑：第 3 项 → 第 2 项。"""
        assert self._pick([Keys.Up, Keys.Up]) == "b"

    def test_down_three_times_wraps_to_start(self):
        assert self._pick([Keys.Down, Keys.Down, Keys.Down]) == "a"


# ===================================================================
# 主输入框：↑↓ 翻历史、←→ 移光标
# ===================================================================

class TestMainInputArrows:
    """主输入框的方向键绑定同样受这个 bug 影响。

    修复前：``key == "up"`` 恒为 False → 四个方向键全落进 else 分支 →
    一律 ``cursor_right()``（← 不往左走、↑↓ 翻不了历史）。
    """

    def _bindings(self):
        from fr_cli.ui.prompt.tui import FanRenPrompt

        obj = object.__new__(FanRenPrompt)
        obj.state = None
        obj._shift_enter_ok = False
        obj._kb = obj._build_keybindings()
        return obj, obj._kb

    def test_up_browses_history(self):
        obj, kb = self._bindings()
        calls = []
        obj._move_pending_choice = lambda delta: False
        obj._history_move = lambda delta: calls.append(delta) or True
        _fire(kb, Keys.Up)
        assert calls == [-1], "↑ 必须往更旧的一条走（delta=-1）"

    def test_down_browses_history(self):
        obj, kb = self._bindings()
        calls = []
        obj._move_pending_choice = lambda delta: False
        obj._history_move = lambda delta: calls.append(delta) or True
        _fire(kb, Keys.Down)
        assert calls == [1], "↓ 必须往更新的一条走（delta=+1）"

    def test_pending_choice_moves_backward_on_up(self):
        obj, kb = self._bindings()
        calls = []
        obj._move_pending_choice = lambda delta: calls.append(delta) or True
        obj._history_move = lambda delta: True
        _fire(kb, Keys.Up)
        assert calls == [-1], "有待确认选项时，↑ 必须选上一个"

    def test_left_moves_cursor_left(self):
        obj, kb = self._bindings()
        obj._move_pending_choice = lambda delta: False
        obj._history_move = lambda delta: True
        moved = []
        buf = _FakeBuffer("hello")
        buf.cursor_left = lambda: moved.append("left")
        buf.cursor_right = lambda: moved.append("right")
        _fire_with_buffer(kb, Keys.Left, buf)
        assert moved == ["left"], "← 必须左移光标，不能变成右移"


def _fire_with_buffer(kb, key, buffer):
    """触发按键并替换 current_buffer（光标移动要动 buffer）"""
    for binding in kb.bindings:
        if binding.keys == (key,):
            event = _FakeEvent(key)
            event.current_buffer = buffer
            binding.handler(event)
            return
    raise AssertionError(f"KeyBindings 里没有 {key} 的绑定")


# ===================================================================
# 只保留方向键一种交互
# ===================================================================

class TestSingleInteraction:
    """数字/值不再出现在选项列表里。"""

    def test_numeric_value_is_not_rendered(self):
        """编号**不显示** —— "❯ 1 QQ邮箱" 是在暗示"还能敲编号"。"""
        from fr_cli.ui.prompt.selector import Choice, render_choice_rows

        rows = render_choice_rows([Choice("1", "QQ邮箱"), Choice("2", "163邮箱")], 0)
        texts = [t for _s, t in rows]
        assert texts[0].strip() == "❯ QQ邮箱", f"编号不该出现在列表里: {texts!r}"
        assert texts[1].strip() == "163邮箱", f"编号不该出现在列表里: {texts!r}"

    def test_multi_char_value_is_internal_only(self):
        """多字符的值（id / 模型名）是内部数据 —— 显示出来只是噪声。"""
        from fr_cli.ui.prompt.selector import Choice, render_choice_rows

        rows = render_choice_rows([Choice("qq", "QQ邮箱"), Choice("mysql", "MySQL")], 0)
        text = "".join(t for _s, t in rows)
        assert "❯ QQ邮箱" in text, f"内部 id 不该显示: {text!r}"
        assert "qq" not in text.replace("QQ邮箱", ""), f"内部 id 不该显示: {text!r}"

    def test_letter_shortcut_is_still_shown(self):
        """单个字母是"一下就能敲"的快捷键（安全确认的 Y/A/F/N）—— 保留。"""
        from fr_cli.ui.prompt.selector import Choice, render_choice_rows

        rows = render_choice_rows([Choice("a", "本轮"), Choice("n", "拒绝")], 0)
        text = "".join(t for _s, t in rows)
        assert "a 本轮" in text, f"字母快捷键要显示: {text!r}"

    def test_single_line_render_hides_numeric_value(self):
        from fr_cli.ui.prompt.selector import Choice, Selector

        sel = Selector("标题", "", [Choice("1", "QQ邮箱"), Choice("2", "163邮箱")])
        texts = [t for _s, t in sel.render_items()]
        assert any("QQ邮箱" in t for t in texts)
        assert not any("1 QQ邮箱" in t for t in texts), f"编号不该出现在列表里: {texts!r}"

    def test_typed_unmatched_input_cancels(self):
        """敲了不匹配的内容 → **取消**，不能静默确认高亮项。

        落回高亮项等于替用户确认了默认项 —— 默认项常是"是"，
        用户的输入被静默丢弃 = 安全问题。
        """
        from fr_cli.ui.prompt.tui import FanRenPrompt

        session = _FakeSession(typed="乱敲的东西")
        obj = _prompt_with_session(session)
        assert FanRenPrompt.select_choice(
            obj, "测试", [("y", "是"), ("n", "否")]) is None

    def test_typed_matching_input_still_works(self):
        """敲了**恰好是选项值**的内容仍按该项处理（兼容老习惯）。"""
        from fr_cli.ui.prompt.tui import FanRenPrompt

        session = _FakeSession(typed="n")
        obj = _prompt_with_session(session)
        assert FanRenPrompt.select_choice(
            obj, "测试", [("y", "是"), ("n", "否")]) == "n"


# ===================================================================
# 选项值不再用序号
# ===================================================================

class TestChoiceValuesAreNotNumbers:
    """选项的**值**会显示在列表里 —— 编号会诱导用户敲数字。"""

    def test_mail_presets_use_meaningful_ids(self):
        """预设表的键不该是**序号**。

        ⚠️ "163" 是 163 邮箱的服务商标识（天然是数字），不是序号 ——
        所以判据是"不是一位数的序号"，不是"不是数字"。
        """
        from fr_cli.conf.wizard import MAIL_PRESETS

        assert MAIL_PRESETS, "预设表不该是空的"
        for key in MAIL_PRESETS:
            assert not (key.isdigit() and len(key) == 1), \
                f"邮箱预设的键不该是编号: {key!r}"

    def test_disk_presets_use_meaningful_ids(self):
        from fr_cli.conf.wizard import DISK_PRESETS

        for key in DISK_PRESETS:
            assert not (key.isdigit() and len(key) == 1), \
                f"云盘预设的键不该是编号: {key!r}"

    def test_model_wizard_list_uses_item_ids(self):
        """_choose_from_list 的选项值用条目自己的 id，不是序号。"""
        from fr_cli.conf import model_wizard

        captured = {}

        def _fake_ask_choice(prompt, choices, **kwargs):
            captured["choices"] = list(choices)
            return choices[1][0]

        # ⚠️ model_wizard 是 `from ... import ask_choice` —— 直接 import 到
        # 自己的命名空间，所以要打在 model_wizard 上，不是 interactive 上
        original = model_wizard.ask_choice
        model_wizard.ask_choice = _fake_ask_choice
        try:
            idx = model_wizard._choose_from_list(
                "选择供应商", [{"id": "zhipu", "name": "智谱"},
                               {"id": "deepseek", "name": "DeepSeek"}])
        finally:
            model_wizard.ask_choice = original

        values = [v for v, _l in captured["choices"]]
        assert values == ["zhipu", "deepseek"], f"选项值不该是序号: {values}"
        assert idx == 1, "返回值仍应是下标"

    def test_session_picker_uses_names(self):
        """会话列表的选项值用会话名，不是序号。"""
        from fr_cli.repl.commands import session as session_mod

        captured = {}

        def _fake_ask_choice(prompt, choices, **kwargs):
            captured["choices"] = list(choices)
            return choices[1][0]

        import fr_cli.security.interactive as interactive
        original = interactive.ask_choice
        interactive.ask_choice = _fake_ask_choice
        try:
            idx = session_mod._pick_session(
                None,
                [{"name": "第一次会话"}, {"name": "第二次会话"}],
                "选择会话",
            )
        finally:
            interactive.ask_choice = original

        values = [v for v, _l in captured["choices"]]
        assert values == ["第一次会话", "第二次会话"], f"选项值不该是序号: {values}"
        assert idx == 1, "返回值仍应是下标"

    def test_duplicate_session_names_are_disambiguated(self):
        """同名会话在列表里要能区分（标签也要去重）。"""
        from fr_cli.repl.commands import session as session_mod

        captured = {}

        def _fake_ask_choice(prompt, choices, **kwargs):
            captured["choices"] = list(choices)
            return choices[1][0]

        import fr_cli.security.interactive as interactive
        original = interactive.ask_choice
        interactive.ask_choice = _fake_ask_choice
        try:
            session_mod._pick_session(
                None, [{"name": "同名会话"}, {"name": "同名会话"}], "选择会话")
        finally:
            interactive.ask_choice = original

        labels = [l for _v, l in captured["choices"]]
        assert len(set(labels)) == 2, f"标签重复了，用户分不清: {labels}"


# ===================================================================
# bootstrap 阶段的独立会话选择器
# ===================================================================

class TestStandalonePicker:
    """``security/interactive.py::_pick_standalone`` —— 独立开一个会话。

    没有主 REPL 会话时（首次启动向导）走这条路，键名同样要靠
    :func:`key_name`，敲入不匹配的内容同样按取消处理。
    """

    def _pick(self, monkeypatch, typed):
        import sys

        import prompt_toolkit
        from fr_cli.security import interactive

        class _FakeTTY:
            def isatty(self):
                return True

        class _FakeSession:
            def __init__(self, **kwargs):
                self.kwargs = kwargs

            def prompt(self, text_func, key_bindings=None):
                return typed

        monkeypatch.setattr(sys, "stdin", _FakeTTY())
        monkeypatch.setattr(sys, "stdout", _FakeTTY())
        monkeypatch.delenv("FR_CLI_NON_INTERACTIVE", raising=False)
        monkeypatch.setattr(prompt_toolkit, "PromptSession", _FakeSession)
        return interactive._pick_standalone(
            "测试", [("qq", "QQ邮箱"), ("163", "163邮箱")])

    def test_typed_unmatched_input_cancels(self, monkeypatch):
        """敲了不匹配的内容 → 取消，不能静默确认高亮项。"""
        assert self._pick(monkeypatch, "乱敲的东西") is None

    def test_typed_matching_input_works(self, monkeypatch):
        assert self._pick(monkeypatch, "163") == "163"

    def test_empty_input_returns_highlighted(self, monkeypatch):
        """空输入（直接回车）→ 确认当前高亮项。"""
        assert self._pick(monkeypatch, "") == "qq"
