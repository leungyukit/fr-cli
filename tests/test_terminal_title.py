"""终端窗口 / 标签标题的回归测试（v2.8.14）

背景
----
终端默认把标题设成**前台进程名**。frcli 是 Python 入口脚本
（``pyproject.toml`` 的 ``[project.scripts] frcli = "fr_cli.main:main"``），
实际跑的是解释器 —— macOS Terminal / iTerm2 的标签页显示的是 ``Python``，
完全看不出在跑什么。

修法：启动时显式发 OSC 序列把标题设成 ``frcli``。

覆盖
----
- TTY 下确实设置了标题（值为 ``frcli``）
- 非 TTY（管道 / 重定向 / CI）**不写**控制序列（否则污染输出文件）
- prompt_toolkit 不可用时回落手写 OSC 0
- 批处理模式（一次性执行）不设标题
"""

import io
import sys

import pytest

from fr_cli.ui.ui import set_terminal_title


class _FakeStdout(io.StringIO):
    """可控 ``isatty`` 的假 stdout。"""

    def __init__(self, tty: bool):
        super().__init__()
        self._tty = tty

    def isatty(self) -> bool:
        return self._tty


def test_tty_sets_title(monkeypatch):
    """TTY 下标题被设成产品名。"""
    calls = []
    monkeypatch.setattr(sys, "stdout", _FakeStdout(True))
    import prompt_toolkit.shortcuts.utils as pt_utils

    monkeypatch.setattr(pt_utils, "set_title", lambda t: calls.append(t))

    assert set_terminal_title("frcli") is True
    assert calls == ["frcli"]


def test_non_tty_writes_nothing(monkeypatch):
    """非 TTY —— 不设标题、也不往 stdout 写控制序列。"""
    buf = _FakeStdout(False)
    monkeypatch.setattr(sys, "stdout", buf)
    import prompt_toolkit.shortcuts.utils as pt_utils

    monkeypatch.setattr(
        pt_utils, "set_title",
        lambda t: pytest.fail("非 TTY 不该设标题 —— 会污染重定向的输出"),
    )

    assert set_terminal_title("frcli") is False
    assert buf.getvalue() == ""


def test_fallback_writes_osc0(monkeypatch):
    """prompt_toolkit 不可用 → 回落手写 OSC 0 序列。"""
    buf = _FakeStdout(True)
    monkeypatch.setattr(sys, "stdout", buf)
    import prompt_toolkit.shortcuts.utils as pt_utils

    def boom(_title):
        raise RuntimeError("prompt_toolkit 不可用")

    monkeypatch.setattr(pt_utils, "set_title", boom)

    assert set_terminal_title("frcli") is True
    assert "\033]0;frcli\007" in buf.getvalue()


def test_title_sanitizes_escape_chars(monkeypatch):
    """标题里的控制字符必须被剥掉 —— 否则能注入 OSC 序列。"""
    buf = _FakeStdout(True)
    monkeypatch.setattr(sys, "stdout", buf)
    import prompt_toolkit.shortcuts.utils as pt_utils

    def boom(_title):
        raise RuntimeError("prompt_toolkit 不可用")

    monkeypatch.setattr(pt_utils, "set_title", boom)

    assert set_terminal_title("fr\x1b]0;pwned\x07") is True
    out = buf.getvalue()
    assert "\x1b" not in out.replace("\033]0;fr]0;pwned\007", "")
    assert out.count("\033]0;") == 1


def test_empty_title_is_noop(monkeypatch):
    """空标题什么都不做。"""
    buf = _FakeStdout(True)
    monkeypatch.setattr(sys, "stdout", buf)
    assert set_terminal_title("") is False
    assert buf.getvalue() == ""


def test_batch_mode_does_not_set_title(monkeypatch):
    """批处理模式（一次性执行完就退出）不设标题。"""
    from fr_cli import main as main_mod

    calls = []
    monkeypatch.setattr(main_mod, "set_terminal_title", lambda t: calls.append(t))

    main_mod._apply_terminal_title(batch_mode=True)
    assert calls == []

    main_mod._apply_terminal_title(batch_mode=False)
    assert calls == ["frcli"]


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
