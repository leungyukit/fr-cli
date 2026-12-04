"""
回归测试：统一方向键选择
========================

需求：项目里"让用户从固定选项里选"此前两套操作方式并存 ——
  * 四阶安全确认（后台线程）→ 方向键选择
  * 其余二十来处 → 裸 ``input()`` 敲字母或编号（"[Y/n]" / "[1/2/3]" / "ID:"）

v2.8.15 统一为**只有一种**交互：↑↓ 移动 + Enter 确认 + Esc / Ctrl+C / Ctrl+D 取消。

统一入口：``fr_cli/security/interactive.py::ask_choice``，按运行上下文自动降级：
  1. 后台线程 + 中转站可用 → 主线程代读（方向键）
  2. 主线程 + 有 REPL 的 prompt 会话 → 复用主会话弹方向键选择器
  3. 没有主会话但确实是 TTY（bootstrap 阶段）→ 独立开一个 PromptSession
  4. 无方向键可按（批处理 / HTTP / bot）→ **自动取消**（fail-closed，不阻塞）

本文件锁住：
- 降级链路的每一档
- "非交互不读 stdin"（不阻塞终端）
- 四阶确认的主线程路径也走方向键
- Ctrl+D / Ctrl+C 按**取消**处理（fail-closed，不落回默认项）
- 选择器不污染主会话的键位绑定
"""
import os
import sys
import threading
import time
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


@pytest.fixture(autouse=True)
def _no_interactive(monkeypatch):
    """默认非交互 —— 各用例按需覆盖"""
    monkeypatch.setenv("FR_CLI_NON_INTERACTIVE", "1")


@pytest.fixture(autouse=True)
def _reset_broker():
    """每个用例后把中转站恢复成"关闭"。

    ⚠️ 必须收尾：本文件有���例会 ``BROKER.enable()``，而中转站是**进程级单例**。
    留着不管的话，后续文件里的确认会走中转站分支（等一个没人投递的答案）
    → 线程在 ``_CONFIRM_LOCK`` 上死等 → 整个测试进程挂住。
    （本文件排在 test_confirm_broker.py 之前，全量跑时正好被那个文件的
    autouse fixture 顺手清了；但单独跑某些组合就会暴露。）
    """
    from fr_cli.security.interactive import BROKER

    BROKER.disable()
    yield
    BROKER.disable()


def _boom_input(prompt=""):
    raise AssertionError("统一方向键后不应该再读 stdin（会阻塞终端）")


# ==================================================================
# 降级链路
# ==================================================================

class TestAskChoiceDegradation:

    def test_empty_choices_returns_none(self):
        from fr_cli.security.interactive import ask_choice

        assert ask_choice("选一个", []) is None

    def test_non_interactive_cancels_without_reading_stdin(self, monkeypatch):
        """非交互 → 自动取消，**绝不读 stdin**"""
        from fr_cli.security.interactive import ask_choice

        monkeypatch.setattr("builtins.input", _boom_input)
        assert ask_choice("选一个", [("a", "甲"), ("b", "乙")]) is None

    def test_uses_registered_prompt(self, monkeypatch):
        """有 prompt 对象 → 交给它弹方向键选择器"""
        from fr_cli.security import interactive

        calls = {}

        class FakePrompt:
            def select_choice(self, desc, choices, desc2="", default_index=0):
                calls["desc"] = desc
                calls["choices"] = choices
                calls["default_index"] = default_index
                return "b"

        monkeypatch.setattr(interactive, "get_active_prompt", lambda: FakePrompt())
        value = interactive.ask_choice(
            "选一个", [("a", "甲"), ("b", "乙")], default_index=1
        )
        assert value == "b"
        assert calls["choices"] == [("a", "甲"), ("b", "乙")]
        assert calls["default_index"] == 1

    def test_state_prompt_takes_precedence(self, monkeypatch):
        """state._prompt 优先于进程级登记的 prompt"""
        from fr_cli.security import interactive

        class FakePrompt:
            def __init__(self, ret):
                self.ret = ret

            def select_choice(self, desc, choices, desc2="", default_index=0):
                return self.ret

        monkeypatch.setattr(interactive, "get_active_prompt", lambda: FakePrompt("global"))
        state = SimpleNamespace(_prompt=FakePrompt("from_state"))
        value = interactive.ask_choice("选一个", [("a", "甲")], state=state)
        assert value == "from_state"

    def test_background_thread_uses_broker(self, monkeypatch):
        """后台线程 + 中转站 → 主线程代读，**不碰 stdin**"""
        from fr_cli.security.interactive import BROKER, ask_choice

        BROKER.enable()
        monkeypatch.setattr("builtins.input", _boom_input)

        answer = {}

        def worker():
            answer["v"] = ask_choice("选一个", [("a", "甲"), ("b", "乙")])

        t = threading.Thread(target=worker, daemon=True)
        t.start()

        deadline = time.time() + 3
        while not BROKER.has_pending() and time.time() < deadline:
            time.sleep(0.01)
        assert BROKER.has_pending(), "后台线程没有挂上选择请求"

        BROKER.deliver("b")
        t.join(timeout=3)
        assert answer.get("v") == "b"

    def test_broker_timeout_cancels(self, monkeypatch):
        """没人应答 → 超时按取消处理"""
        from fr_cli.security.interactive import BROKER, ask_choice

        BROKER.enable()
        answer = {}

        def worker():
            answer["v"] = ask_choice("选一个", [("a", "甲")], timeout=0.3)

        t = threading.Thread(target=worker, daemon=True)
        t.start()
        t.join(timeout=5)
        assert answer.get("v") is None


class TestActivePromptRegistry:

    def test_set_and_get(self):
        from fr_cli.security.interactive import get_active_prompt, set_active_prompt

        sentinel = object()
        try:
            set_active_prompt(sentinel)
            assert get_active_prompt() is sentinel
        finally:
            set_active_prompt(None)
        assert get_active_prompt() is None


# ==================================================================
# 是/否确认也走统一入口
# ==================================================================

class TestAskYesNo:

    def test_yes(self, monkeypatch):
        from fr_cli.security import interactive

        monkeypatch.setattr(
            interactive, "ask_choice", lambda *a, **k: "y"
        )
        assert interactive.ask_yes_no("装包?") is True

    def test_no(self, monkeypatch):
        from fr_cli.security import interactive

        monkeypatch.setattr(
            interactive, "ask_choice", lambda *a, **k: "n"
        )
        assert interactive.ask_yes_no("装包?") is False

    def test_cancel_is_deny(self, monkeypatch):
        """取消（None）→ 拒绝（fail-closed）"""
        from fr_cli.security import interactive

        monkeypatch.setattr(
            interactive, "ask_choice", lambda *a, **k: None
        )
        assert interactive.ask_yes_no("装包?") is False

    def test_non_interactive_denies_without_stdin(self, monkeypatch):
        """非交互 → 自动拒绝，且不读 stdin"""
        from fr_cli.security.interactive import ask_yes_no

        monkeypatch.setattr("builtins.input", _boom_input)
        assert ask_yes_no("装包?") is False


# ==================================================================
# 四阶确认：主线程也走方向键
# ==================================================================

class TestFourTierConfirm:

    def test_main_thread_uses_ask_choice(self, monkeypatch):
        """主线程发起 → 走统一方向键入口，不再裸 input()"""
        import fr_cli.security.security as sec

        # 让确认流程真的走到"问用户"这一步（否则非交互会直接拒绝）
        monkeypatch.delenv("FR_CLI_NON_INTERACTIVE", raising=False)

        seen = {}

        def fake_ask_choice(desc, choices, lang="zh", default_index=0):
            seen["desc"] = desc
            seen["choices"] = choices
            seen["default_index"] = default_index
            return "y"

        monkeypatch.setattr(sec, "_ask_choice", fake_ask_choice)
        monkeypatch.setattr("builtins.input", _boom_input)

        ok, _s, _f = sec.ask("sec_read", "/tmp/x", "zh", {}, {}, {})
        assert ok is True
        assert seen["default_index"] == 3, "默认项应是「拒绝」，高危操作不该默认放行"
        assert [c[0] for c in seen["choices"]] == ["y", "a", "f", "n"]

    def test_main_thread_cancel_denies(self, monkeypatch):
        """主线程取消（None）→ 拒绝"""
        import fr_cli.security.security as sec

        monkeypatch.delenv("FR_CLI_NON_INTERACTIVE", raising=False)
        monkeypatch.setattr(sec, "_ask_choice", lambda *a, **k: None)
        ok, _s, _f = sec.ask("sec_exec", "rm -rf /", "zh", {}, {}, {})
        assert ok is False

    def test_non_interactive_denies(self, monkeypatch):
        """非交互环境 → 拒绝，不碰 stdin"""
        import fr_cli.security.security as sec

        monkeypatch.setattr("builtins.input", _boom_input)
        ok, _s, _f = sec.ask("sec_exec", "danger", "zh", {}, {}, {})
        assert ok is False

    def test_forever_option_still_persists(self, tmp_path, monkeypatch):
        """F = 永久放行 —— 语义不变"""
        import fr_cli.security.security as sec

        monkeypatch.delenv("FR_CLI_NON_INTERACTIVE", raising=False)
        monkeypatch.setattr(sec, "_ask_choice", lambda *a, **k: "f")
        cfg = {}
        ok, s, f = sec.ask("sec_read", "/tmp/x", "zh", {}, {}, cfg)
        assert ok is True
        assert f.get("sec_read") is True
        assert cfg.get("auto_confirm", {}).get("sec_read") is True


# ==================================================================
# prompt 对象
# ==================================================================

class TestPromptObjects:

    def test_standalone_picker_shows_the_question(self, monkeypatch):
        """独立选择器（bootstrap 阶段）必须显示**问的是什么**。

        此前只渲染选项列表 —— 用户看到一列 "y 立即更新 / n 稍后再说"，
        却不知道在问什么（主会话的选择器一直显示标题，只有这条路径漏了）。
        """
        import prompt_toolkit

        from fr_cli.security.interactive import _pick_standalone

        captured = {}

        class _FakeSession:
            def __init__(self, *a, **kw):
                pass

            def prompt(self, text_func, **kw):
                captured["parts"] = text_func()
                # 直接回车（空输入）→ 确认当前高亮项，由 Selector 的 index 决定
                return ""

        monkeypatch.setattr(prompt_toolkit, "PromptSession", _FakeSession)
        # _pick_standalone 要求 stdin / stdout 都是 TTY
        monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False)
        monkeypatch.setattr(sys.stdout, "isatty", lambda: True, raising=False)
        monkeypatch.delenv("FR_CLI_NON_INTERACTIVE", raising=False)

        result = _pick_standalone(
            "是否现在更新到 3.0.0？",
            [("y", "立即更新"), ("n", "稍后再说")],
            default_index=1,
        )

        assert result == "n", "default_index=1 → 默认停在第二项"
        text = "".join(part[1] for part in captured["parts"])
        assert "是否现在更新到 3.0.0？" in text, f"标题没渲染出来: {text!r}"
        assert "立即更新" in text
        assert "稍后再说" in text

    def test_standalone_picker_honors_typed_answer(self, monkeypatch):
        """独立选择器与主会话弹窗**同一套语义**。

        用户敲了明确的选项值（"y"）→ 以键入为准，不看高亮项；
        敲了不匹配的内容 → **取消**，绝不静默落回高亮项
        （那等于替用户确认了默认项，默认项常是"是"）。
        """
        import prompt_toolkit

        from fr_cli.security.interactive import _pick_standalone

        def _run(typed):
            class _FakeSession:
                def __init__(self, *a, **kw):
                    pass

                def prompt(self, text_func, **kw):
                    return typed

            monkeypatch.setattr(prompt_toolkit, "PromptSession", _FakeSession)
            monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False)
            monkeypatch.setattr(sys.stdout, "isatty", lambda: True, raising=False)
            monkeypatch.delenv("FR_CLI_NON_INTERACTIVE", raising=False)
            return _pick_standalone(
                "是否现在更新到 3.0.0？",
                [("y", "立即更新"), ("n", "稍后再说")],
                default_index=1,
            )

        assert _run("y") == "y", "键入的明确答案要优先于高亮项"
        assert _run("乱敲的东西") is None, "不匹配的键入按取消处理"

    def test_fallback_select_choice_cancels_without_stdin(self, monkeypatch):
        """FallbackPrompt（无 TTY）→ 自动取消，不读 stdin"""
        from fr_cli.ui.prompt.fallback import FallbackPrompt

        monkeypatch.setattr("builtins.input", _boom_input)
        p = FallbackPrompt(SimpleNamespace(lang="zh"))
        assert p.select_choice("选一个", [("a", "甲"), ("b", "乙")]) is None

    def test_fallback_empty_choices(self):
        from fr_cli.ui.prompt.fallback import FallbackPrompt

        p = FallbackPrompt(SimpleNamespace(lang="zh"))
        assert p.select_choice("选一个", []) is None

    def test_tui_select_choice_without_session_cancels(self):
        """TUI 对象但没有会话 → 取消（没有方向键可按）"""
        from fr_cli.ui.prompt.tui import FanRenPrompt

        p = FanRenPrompt.__new__(FanRenPrompt)   # 不跑 __init__（会建真会话）
        p._session = None
        assert p.select_choice("选一个", [("a", "甲")]) is None

    def test_tui_confirm_uses_select_choice(self, monkeypatch):
        """confirm() 是 select_choice 的薄封装"""
        from fr_cli.ui.prompt.tui import FanRenPrompt

        p = FanRenPrompt.__new__(FanRenPrompt)
        p._session = None
        p.state = SimpleNamespace(lang="zh")

        seen = {}

        def fake_select(title, choices, desc="", default_index=0):
            seen["title"] = title
            seen["choices"] = choices
            seen["default_index"] = default_index
            return "y"

        p.select_choice = fake_select
        assert p.confirm("确认?") is True
        assert seen["default_index"] == 0
        assert seen["choices"][0][0] == "y"
        assert seen["choices"][1][0] == "n"

    def test_tui_confirm_default_no(self, monkeypatch):
        """default=False → 默认选中「否」"""
        from fr_cli.ui.prompt.tui import FanRenPrompt

        p = FanRenPrompt.__new__(FanRenPrompt)
        p._session = None
        p.state = SimpleNamespace(lang="zh")

        seen = {}
        p.select_choice = lambda title, choices, desc="", default_index=0: seen.setdefault(
            "di", default_index
        ) and "y" or "y"
        p.confirm("确认?", default=False)
        assert seen["di"] == 1

    def test_tui_confirm_cancel_is_false(self):
        """取消 → False（fail-closed），不能因为默认项是「是」就放行"""
        from fr_cli.ui.prompt.tui import FanRenPrompt

        p = FanRenPrompt.__new__(FanRenPrompt)
        p._session = None
        p.state = SimpleNamespace(lang="zh")
        p.select_choice = lambda *a, **k: None
        assert p.confirm("确认?") is False
