"""
回归测试：输入框为空时用 ↑↓ 调取历史输入（v2.8.15）
====================================================

需求
----
"在用户输入框中，如果用户没有输入任何信息，可以通过方向键显示之前历史输入的
命令或要求" —— 此前 ↑↓ 在单行输入框里**什么也不做**（cursor_up 在单行里
是空操作），而"把上一条命令翻出来改"是高频需求。

交互契约
--------
* 输入框为空 → ↑ 调出最近一条历史，↓ 往更新的方向走；
* **连按 ↑ 能连续往回翻**（不能翻一条就卡住 —— 翻出来后输入框就有内容了）；
* 走到最新端再按 ↓ → 清空输入框，回到"还没输入"的状态；
* 用户一旦**动手改字**，就退出历史浏览（下次 ↑ 从最近一条重新开始）；
* 输入框**有内容**时 ↑↓ 不接管 —— 那是补全/光标移动的领地。

⚠️ 历史条目从 ``history.load_history_strings()`` 取（每次重读文件），
不用 ``get_strings()`` —— 后者只返回**已加载**的部分，首次按 ↑ 会没反应。
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ==================================================================
# 桩件
# ==================================================================


class FakeBuffer:
    """够用的 prompt_toolkit Buffer 桩"""

    def __init__(self):
        self.text = ""
        self.cursor_position = 0

    def cursor_left(self):
        self.cursor_position = max(0, self.cursor_position - 1)

    def cursor_right(self):
        self.cursor_position = min(len(self.text), self.cursor_position + 1)

    def cursor_up(self):
        pass

    def cursor_down(self):
        pass


class FakeHistory:
    """桩历史。

    输入按**时间顺序**（最旧在前），而 ``load_history_strings()`` 返回
    **最新在前** —— 与真实的 ``FileHistory`` 一致（它内部就是 ``reversed``）。
    """

    def __init__(self, entries):
        self._entries = list(reversed(list(entries)))

    def load_history_strings(self):
        return list(self._entries)

    def get_strings(self):
        # 真实 API 返回最旧在前 —— 故意反过来，验证实现没有依赖它
        return list(reversed(self._entries))


class FakeSession:
    def __init__(self, entries):
        self.default_buffer = FakeBuffer()
        self.history = FakeHistory(entries)


def _make_prompt(entries):
    """造一个不建真会话的 FanRenPrompt"""
    from fr_cli.ui.prompt.tui import FanRenPrompt

    p = FanRenPrompt.__new__(FanRenPrompt)
    p._session = FakeSession(entries)
    p._hist_idx = None
    p._hist_setting = False
    p.state = None
    return p


# ==================================================================
# 核心行为
# ==================================================================


class TestHistoryMove:

    def test_up_recalls_latest_entry(self):
        """空输入框按 ↑ → 调出最近一条历史"""
        p = _make_prompt(["/help", "/ls", "/model"])
        assert p._history_move(-1) is True
        assert p._session.default_buffer.text == "/model"
        assert p._session.default_buffer.cursor_position == len("/model")

    def test_up_again_goes_older(self):
        """连按 ↑ 能连续往回翻（翻一条就卡住是错的）"""
        p = _make_prompt(["/help", "/ls", "/model"])
        p._history_move(-1)
        assert p._history_move(-1) is True
        assert p._session.default_buffer.text == "/ls"
        p._history_move(-1)
        assert p._session.default_buffer.text == "/help"

    def test_up_stops_at_oldest(self):
        """没有更旧的了 → 停在当前这条"""
        p = _make_prompt(["/help", "/ls"])
        p._history_move(-1)
        p._history_move(-1)
        assert p._session.default_buffer.text == "/help"
        p._history_move(-1)
        assert p._session.default_buffer.text == "/help"

    def test_down_goes_newer_then_clears(self):
        """↓ 往更新的方向走；走到最新端 → 清空输入框"""
        p = _make_prompt(["/help", "/ls", "/model"])
        p._history_move(-1)          # /model
        p._history_move(-1)          # /ls
        assert p._history_move(1) is True
        assert p._session.default_buffer.text == "/model"
        assert p._history_move(1) is True
        assert p._session.default_buffer.text == ""
        assert p._hist_idx is None

    def test_down_without_browsing_is_noop(self):
        """没在浏览历史时按 ↓ → 什么都不做"""
        p = _make_prompt(["/help"])
        assert p._history_move(1) is False
        assert p._session.default_buffer.text == ""

    def test_non_empty_buffer_is_not_taken_over(self):
        """输入框有内容 → ↑ 不接管（不能抢用户的输入）"""
        p = _make_prompt(["/help", "/ls"])
        p._session.default_buffer.text = "hello"
        assert p._history_move(-1) is False
        assert p._session.default_buffer.text == "hello"

    def test_no_history_is_noop(self):
        """没有历史 → 不报错、不动输入框"""
        p = _make_prompt([])
        assert p._history_move(-1) is False
        assert p._session.default_buffer.text == ""

    def test_blank_history_entries_skipped(self):
        """空行/纯空白的历史条目要被跳过"""
        p = _make_prompt(["", "   ", "/real"])
        assert p._history_move(-1) is True
        assert p._session.default_buffer.text == "/real"

    def test_browsing_continues_even_with_text(self):
        """翻出内容后仍在浏览 → ↑ 继续往回（这是"连按 ↑"能用的关键）"""
        p = _make_prompt(["/help", "/ls", "/model"])
        p._history_move(-1)
        assert p._session.default_buffer.text != ""
        # 输入框非空，但因为处于浏览态，↑ 仍然接管
        assert p._history_move(-1) is True
        assert p._session.default_buffer.text == "/ls"


class TestBrowsingState:

    def test_user_edit_resets_browsing(self):
        """用户动手改字 → 退出历史浏览（下次 ↑ 从最近一条重新开始）"""
        p = _make_prompt(["/help", "/ls", "/model"])
        p._history_move(-1)
        assert p._hist_idx == 0
        # 模拟用户输入（不是程序化写入）
        p._on_text_changed(p._session.default_buffer)
        assert p._hist_idx is None

    def test_programmatic_write_keeps_browsing(self):
        """程序化写入（调历史本身）不该重置浏览位置"""
        p = _make_prompt(["/help", "/ls", "/model"])
        p._history_move(-1)
        p._history_move(-1)
        assert p._hist_idx == 1
        assert p._session.default_buffer.text == "/ls"

    def test_history_setting_guard(self):
        """``_hist_setting`` 为真时 on_text_changed 不重置"""
        p = _make_prompt(["/help", "/ls"])
        p._hist_idx = 1
        p._hist_setting = True
        p._on_text_changed(p._session.default_buffer)
        assert p._hist_idx == 1


# ==================================================================
# 键位接线
# ==================================================================


class _FakeEvent:
    """够用的 KeyPressEvent 桩。

    ⚠️ ``key_sequence`` 必须是 **KeyPress 实例的列表**（prompt_toolkit 3.0.52
    的真实形状），不是键名字符串 —— 之前这里塞的是字符串，于是
    ``key == "up"`` 恒为 True，用例一直是**假阳性**：真实事件里 ↑ 根本
    进不了历史分支（四个方向键全部落进 else → 一律 cursor_right()）。
    键名要走 :func:`ui.prompt.selector.key_name` 取。
    """

    def __init__(self, buffer, key):
        from prompt_toolkit.key_binding.key_processor import KeyPress
        from prompt_toolkit.keys import Keys

        self.current_buffer = buffer
        keys_enum = getattr(Keys, key.capitalize(), None)
        if keys_enum is None:
            raise AssertionError(f"未知键名: {key}")
        self.key_sequence = [KeyPress(keys_enum)]
        self.app = None


class TestKeyBindingWiring:
    """↑↓ 必须真的接到 ``_history_move`` 上"""

    def _handler(self, p, key):
        kb = p._build_keybindings()
        handlers = kb.get_bindings_for_keys((key,))
        assert handlers, f"{key} 没有绑定"
        return handlers[-1].handler

    def test_up_key_calls_history_move(self, monkeypatch):
        from fr_cli.security.interactive import BROKER

        BROKER.disable()          # 没有待确认请求 → 不会走选择器分支
        p = _make_prompt(["/help", "/ls", "/model"])
        called = []

        def fake_move(delta):
            called.append(delta)
            return True

        monkeypatch.setattr(p, "_history_move", fake_move)
        handler = self._handler(p, "up")
        handler(_FakeEvent(p._session.default_buffer, "up"))
        assert called == [-1]

    def test_down_key_calls_history_move(self, monkeypatch):
        from fr_cli.security.interactive import BROKER

        BROKER.disable()
        p = _make_prompt(["/help", "/ls"])
        called = []

        def fake_move(delta):
            called.append(delta)
            return True

        monkeypatch.setattr(p, "_history_move", fake_move)
        handler = self._handler(p, "down")
        handler(_FakeEvent(p._session.default_buffer, "down"))
        assert called == [1]

    def test_left_right_do_not_touch_history(self, monkeypatch):
        """←→ 只做光标移动，不碰历史"""
        from fr_cli.security.interactive import BROKER

        BROKER.disable()
        p = _make_prompt(["/help"])
        called = []
        monkeypatch.setattr(p, "_history_move", lambda d: called.append(d) or True)
        handler = self._handler(p, "left")
        handler(_FakeEvent(p._session.default_buffer, "left"))
        assert called == []


# ==================================================================
# 持久化位置
# ==================================================================


class TestHistorySource:
    """历史来源：必须每次重读文件，不能用只含"已加载部分"的缓存"""

    def test_uses_load_history_strings(self):
        p = _make_prompt(["/a", "/b"])       # 时间顺序：/a 在前
        entries = p._history_entries()
        assert entries == ["/b", "/a"]       # 取出来是最新在前

    def test_real_file_history_is_readable(self, tmp_path):
        """用真实的 FileHistory 走一遍（格式 + 顺序）"""
        from prompt_toolkit.history import FileHistory

        f = tmp_path / "h"
        hist = FileHistory(str(f))
        hist.append_string("第一条")
        hist.append_string("第二条")

        from fr_cli.ui.prompt.tui import FanRenPrompt

        p = FanRenPrompt.__new__(FanRenPrompt)
        p._session = type("S", (), {"history": hist})()
        p._hist_idx = None
        p._hist_setting = False
        entries = p._history_entries()
        assert entries[0] == "第二条"
        assert "第一条" in entries


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
