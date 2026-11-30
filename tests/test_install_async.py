"""
安装类长操作的「不假死」回归测试（v2.8.15）

背景（用户实测反馈）
--------------------
动态构建装依赖时终端"像假死"：

    >> 执行法宝: install_package
      ↳ 选项见输入框下方：↑↓ 选择，Enter 确认
     ❯ 确认安装? [Y/n?[93m需要安装依赖: python-pptx?[0m     ← 提示被 ANSI 码切碎
     ❯ Y
    正在安装 python-pptx...
    （此后屏幕一动不动，直到 pip 结束）

两个原因：

1. **确认用了裸 ``input()``** —— 它跑在 REPL 的**后台 worker 线程**里，
   而主线程的 prompt_toolkit 正占着 stdin（raw 模式），两边抢同一个 fd：
   用户敲的 Y 被输入框吞掉（``input()`` 永远等不到 → 终端假死），
   两边同时重绘还会把提示切碎成上面那行乱码。
2. **pip 输出被 ``capture_output=True`` 全部扣住** —— 整个安装过程屏幕上一行
   输出都没有，用户看到"正在安装…"之后就是一片死寂。

修法：确认走中转站（主线程代读）+ pip 输出实时透传。

覆盖：
- ``ask_yes_no`` 的三条路径：中转站（后台线程）/ 方向键选择（主线程）/ 非交互拒绝
- 安装确认**不再碰 stdin**（任何路径都不读）
- pip 输出实时透传（子进程写了一行，屏幕上就能看到）
- 超时杀进程、拒绝安装、已安装不重复问
"""

import io
import sys
import threading
import time
from contextlib import redirect_stdout

import pytest

from fr_cli.dynamic_builder import dependency_manager as dm
from fr_cli.security.interactive import BROKER, ask_yes_no, broker_usable


# ==================================================================
# 工具
# ==================================================================


#: 投递线程的停止信号（见 _reset_broker 的说明）
_STOP = threading.Event()

#: 本文件启动过的投递线程（teardown 时统一停掉）
_deliver_threads = []


@pytest.fixture(autouse=True)
def _reset_broker():
    """每个用例前后都把中转站恢复到"关闭"状态。

    ⚠️ 必须同时**停掉投递线程**：``_deliver_after`` 起的线程会一直等
    （最长 10 秒）去找待确认请求。若下一个用例注册了请求，这个"过期"的
    投递线程会把答案递到**别的用例**的请求上 —— 表现为毫不相干的用例
    偶发失败（本次就踩到过：test_confirm_broker 被本文件的残留线程打乱）。
    """
    _STOP.clear()
    BROKER.disable()
    yield
    _STOP.set()
    for t in _deliver_threads:
        t.join(timeout=1)
    _deliver_threads.clear()
    BROKER.disable()


def _deliver_after(delay: float, answer: str = "y") -> threading.Thread:
    """后台线程：等一会儿后投递确认答案（模拟主线程的 prompt_toolkit）"""

    def _run():
        deadline = time.time() + delay + 10
        while time.time() < deadline:
            if _STOP.is_set():
                return
            if BROKER.has_pending():
                BROKER.deliver(answer)
                return
            time.sleep(0.01)

    t = threading.Thread(target=_run, daemon=True)
    t.start()
    _deliver_threads.append(t)
    return t


# ==================================================================
# 1. ask_yes_no —— 确认通道
# ==================================================================


class TestAskYesNo:
    """``ask_yes_no`` 的确认通道。

    v2.8.15：确认统一走方向键选择器，**彻底不再读 stdin**。
    - 主线程 + 有 REPL 会话 → 复用主会话弹方向键选择器
    - 主线程 + 无会话但有 TTY → 独立开一个会话
    - 后台线程 + 中转站可用 → 主线程代读
    - 其余（批处理 / HTTP / bot / CI）→ **自动拒绝**（fail-closed）
    """

    def test_main_thread_does_not_read_stdin(self, monkeypatch):
        """主线程 → 不碰 stdin；没有方向键可按 → 自动拒绝"""
        calls = []

        def fake_input(prompt=""):
            calls.append(prompt)
            return "y"

        monkeypatch.setattr("builtins.input", fake_input)
        assert ask_yes_no("需要安装依赖: foo") is False
        assert calls == [], "确认不该读 stdin"

    def test_non_interactive_means_no(self, monkeypatch):
        """没有方向键可按时一律拒绝 —— 绝不默认放行"""
        monkeypatch.setattr("builtins.input", lambda prompt="": "")
        assert ask_yes_no("需要安装依赖: foo") is False

    def test_raw_input_no_means_no(self, monkeypatch):
        monkeypatch.setattr("builtins.input", lambda prompt="": "n")
        assert ask_yes_no("需要安装依赖: foo") is False

    def test_raw_input_eof_means_no(self, monkeypatch):
        """EOF（批处理 / HTTP 服务）→ 按拒绝处理，不能挂死"""
        def boom(prompt=""):
            raise EOFError

        monkeypatch.setattr("builtins.input", boom)
        assert ask_yes_no("需要安装依赖: foo") is False

    def test_background_thread_uses_broker_not_input(self, monkeypatch):
        """后台线程 → 走中转站，**完全不碰 stdin**"""
        BROKER.enable()
        monkeypatch.setattr(
            "builtins.input",
            lambda prompt="": pytest.fail("后台线程不该调用 input() —— 会与 prompt_toolkit 抢 stdin"),
        )
        answer = {}
        t = threading.Thread(target=lambda: answer.setdefault("v", ask_yes_no("装包?")))
        t.start()
        _deliver_after(0.05, "y")
        t.join(timeout=10)
        assert answer.get("v") is True

    def test_background_thread_rejection(self):
        """后台线程 + 用户选"取消" → False"""
        BROKER.enable()
        answer = {}
        t = threading.Thread(target=lambda: answer.setdefault("v", ask_yes_no("装包?")))
        t.start()
        _deliver_after(0.05, "n")
        t.join(timeout=10)
        assert answer.get("v") is False

    def test_timeout_is_fail_closed(self):
        """没人应答 → 超时按**拒绝**处理（不能默认放行）"""
        BROKER.enable()
        answer = {}
        t = threading.Thread(target=lambda: answer.setdefault("v", ask_yes_no("装包?", timeout=0.3)))
        t.start()
        t.join(timeout=10)
        assert answer.get("v") is False

    def test_broker_usable_only_in_background(self):
        """主线程永远不走中转站（会自己等自己 → 死锁）"""
        BROKER.enable()
        assert broker_usable() is False
        seen = {}
        t = threading.Thread(target=lambda: seen.setdefault("v", broker_usable()))
        t.start()
        t.join(timeout=10)
        assert seen.get("v") is True

    def test_broker_disabled_falls_back(self, monkeypatch):
        """中转站关闭（批处理 / HTTP 服务 / bot）→ 不读 stdin，直接拒绝"""
        monkeypatch.setattr(
            "builtins.input",
            lambda prompt="": pytest.fail("后台线程不该调用 input() —— 会与 prompt_toolkit 抢 stdin"),
        )
        seen = {}
        t = threading.Thread(target=lambda: seen.setdefault("v", ask_yes_no("装包?")))
        t.start()
        t.join(timeout=10)
        assert seen.get("v") is False


# ==================================================================
# 2. 安装：告知之后直接装（v2.8.14）
# ==================================================================


class TestInstallAutoProceeds:

    def test_install_does_not_touch_stdin(self, monkeypatch):
        """安装**完全不碰 stdin** —— 不再有"要装吗?"这一问"""
        BROKER.enable()
        monkeypatch.setattr(
            "builtins.input",
            lambda prompt="": pytest.fail("安装不该调用 input()"),
        )
        monkeypatch.setattr(dm, "is_installed", lambda pkg: False)
        # 装完就返回 —— 不真跑 pip
        monkeypatch.setattr(
            dm, "_pip_install_streaming",
            lambda package, lang="zh", timeout=0, cmd=None: dm.Result.ok("装了"),
        )
        answer = {}
        t = threading.Thread(
            target=lambda: answer.setdefault(
                "v", dm.install_dependency("somepkg", lang="zh", confirm=True)
            )
        )
        t.start()
        _deliver_after(0.05, "n")     # 即使没人应答，也照样装
        t.join(timeout=10)
        assert answer["v"].is_ok()

    def test_install_announces_before_installing(self, monkeypatch, capsys):
        """先告知用户要装什么，再装"""
        monkeypatch.setattr(dm, "is_installed", lambda pkg: False)
        order = []
        monkeypatch.setattr(
            dm, "_pip_install_streaming",
            lambda *a, **k: order.append("install") or dm.Result.ok("装了"),
        )
        res = dm.install_dependency("somepkg", lang="zh")
        out = capsys.readouterr().out
        assert res.is_ok()
        assert "需要安装依赖" in out
        assert "somepkg" in out
        assert order == ["install"]

    def test_already_installed_skips_install(self, monkeypatch):
        """已安装 → 不重复告知、不重装"""
        monkeypatch.setattr(dm, "is_installed", lambda pkg: True)
        called = []
        monkeypatch.setattr(
            dm, "_pip_install_streaming",
            lambda *a, **k: called.append(1) or dm.Result.ok("装了"),
        )
        res = dm.install_dependency("somepkg", lang="zh")
        assert res.is_ok()
        assert not called

    def test_already_installed_skips_confirm(self, monkeypatch):
        """已安装 → 直接返回，不问、不装"""
        monkeypatch.setattr(dm, "is_installed", lambda pkg: True)
        monkeypatch.setattr(
            "builtins.input",
            lambda prompt="": pytest.fail("已安装不该再问"),
        )
        res = dm.install_dependency("somepkg", lang="zh", confirm=True)
        assert res.is_ok()
        assert "已安装" in str(res.unwrap())


# ==================================================================
# 3. pip 输出实时透传
# ==================================================================


class TestStreamingInstallOutput:

    def test_child_output_is_echoed(self):
        """子进程写了一行 → 屏幕上必须能看到（不是死寂）"""
        cmd = [sys.executable, "-c", "print('HELLO-FROM-PIP-SUBPROCESS')"]
        buf = io.StringIO()
        with redirect_stdout(buf):
            res = dm._pip_install_streaming("fake", lang="zh", timeout=30, cmd=cmd)
        out = buf.getvalue()
        assert "HELLO-FROM-PIP-SUBPROCESS" in out
        assert res.is_ok()

    def test_failure_output_is_echoed_and_returned(self):
        """失败的输出既上屏也进 Result（模型才知道为什么失败）"""
        cmd = [sys.executable, "-c", "import sys; print('BOOM-REASON'); sys.exit(3)"]
        buf = io.StringIO()
        with redirect_stdout(buf):
            res = dm._pip_install_streaming("fake", lang="zh", timeout=30, cmd=cmd)
        assert "BOOM-REASON" in buf.getvalue()
        assert res.is_fail()
        assert "BOOM-REASON" in (res.error or "")

    def test_timeout_kills_process(self):
        """超时 → 杀进程并如实报错（不能无限等）"""
        cmd = [sys.executable, "-c", "import time; time.sleep(60)"]
        buf = io.StringIO()
        t0 = time.time()
        with redirect_stdout(buf):
            res = dm._pip_install_streaming("fake", lang="zh", timeout=1, cmd=cmd)
        elapsed = time.time() - t0
        assert res.is_fail()
        assert "超时" in (res.error or "")
        assert elapsed < 30          # 1 秒超时应很快返回

    def test_output_streams_while_running(self, monkeypatch):
        """输出是**边跑边出**的，不是等进程结束才一次性倒出来"""
        cmd = [
            sys.executable, "-u", "-c",
            "import time\n"
            "for i in range(3):\n"
            "    print('LINE-%d' % i, flush=True)\n"
            "    time.sleep(0.4)\n",
        ]
        marks = []
        orig = dm._echo_install_line

        def spy(text):
            marks.append((time.monotonic(), text))
            orig(text)

        monkeypatch.setattr(dm, "_echo_install_line", spy)
        with redirect_stdout(io.StringIO()):
            dm._pip_install_streaming("fake", lang="zh", timeout=30, cmd=cmd)

        assert len(marks) == 3
        # 三行之间有间隔（子进程每次 sleep 0.4s）→ 是**流式**，
        # 若是一次性回放，三行的间隔会≈0
        gaps = [marks[i + 1][0] - marks[i][0] for i in range(len(marks) - 1)]
        assert all(g > 0.2 for g in gaps), gaps


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
