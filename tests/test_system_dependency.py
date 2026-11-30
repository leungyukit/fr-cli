"""
系统软件自动安装（``fr_cli/core/dependency.py``）的回归测试（v2.8.14）

背景
----
``fr_cli/core/dependency.py`` 是"用户要装什么组件，**告知之后直接装上**"里
负责**系统软件**（brew / apt / dnf / yum / pacman）的那一半。

它一开始是**零测试覆盖**的新文件 —— 而它恰恰是"往系统里装东西"的那部分，
最该有测试。这里锁住三条硬边界：

1. **超时必须真的会触发**
   —— 原实现把超时判断放在"迭代 stdout 读完"**之后**：
   ``for line in proc.stdout`` 会一直阻塞到 EOF，而子进程活着但 stdout
   不关时（brew/apt 卡在锁上、等着交互输入）**永远等不到 EOF**，
   后面那句 ``proc.wait(timeout=...)`` 根本执行不到 → 超时形同虚设、
   线程被永久挂住。

2. **超时必须能杀掉孙进程**
   —— brew / apt 装包时自己会 spawn 子进程（解压、configure、跑脚本）。
   只 ``proc.kill()`` 杀直接子进程，孙进程会被 reparent 到 init 继续跑。

3. **``killpg`` 不能把我们自己杀掉**
   —— ``os.getpgid(proc.pid)`` 在**没有** ``start_new_session=True`` 时
   会返回**fr-cli 自己的 pgid**，``os.killpg`` 会把整个应用连人带进程
   一起干掉。所以"自成进程组"和"整组杀"必须**成对**出现。

跑法::

    python -m pytest tests/test_system_dependency.py -v
"""

import os
import signal
import subprocess
import time

import pytest

from fr_cli.core import dependency


# ------------------------------------------------------------------
# 测试用的假"包管理器"
# ------------------------------------------------------------------

def _write_script(tmp_path, body: str, name: str = "fake_pkg.sh"):
    """写一个可执行的假安装脚本（忽略命令行参数）。"""
    script = tmp_path / name
    script.write_text(body)
    script.chmod(0o755)
    return str(script)


@pytest.fixture
def fake_pkg(tmp_path, monkeypatch):
    """把 ``_installer_cmd`` 换成一个跑假脚本的命令前缀。

    假脚本会忽略所有参数并一直挂着 —— 模拟"brew 卡住不动"。
    """
    script = _write_script(tmp_path, "#!/bin/sh\nsleep 60\n")

    def _cmd(system):
        return [script]

    monkeypatch.setattr(dependency, "_installer_cmd", _cmd)
    return script


# ------------------------------------------------------------------
# 1. 超时必须真的触发
# ------------------------------------------------------------------

class TestTimeout:
    def test_hanging_install_times_out(self, fake_pkg):
        """子进程一直挂着 → 超时必须触发，而不是永久阻塞。

        这是本文件最重要的一条：原来的实现会在这里**卡死**。
        """
        started = time.monotonic()
        res = dependency.install_system_binary("ffmpeg", timeout=1)
        elapsed = time.monotonic() - started

        assert not res.is_ok(), "挂住的安装必须失败，不能当成成功"
        assert "超时" in res.error, f"错误信息应说明超时，实际: {res.error!r}"
        assert res.error_type == "TimeoutError", (
            f"错误类型应保留 TimeoutError，实际: {res.error_type!r}"
        )
        # 给足余量但不能真的等 60 秒 —— 原来的实现这里会永久阻塞
        assert elapsed < 20, f"超时没及时触发，耗时 {elapsed:.1f}s"

    def test_timeout_uses_deadline_not_idle(self, tmp_path, monkeypatch):
        """超时是**总时长**上限，不是"两次输出之间的间隔"。

        持续输出的安装（brew 打日志）也必须在总时长到点时被杀。
        """
        noisy = _write_script(
            tmp_path,
            "#!/bin/sh\nwhile true; do echo installing...\n"
            "sleep 0.1; done\n",
            name="noisy.sh",
        )
        monkeypatch.setattr(dependency, "_installer_cmd", lambda system: [noisy])

        started = time.monotonic()
        res = dependency.install_system_binary("ffmpeg", timeout=2)
        elapsed = time.monotonic() - started

        assert not res.is_ok()
        assert "超时" in res.error
        assert elapsed < 20, f"持续输出时超时也没触发，耗时 {elapsed:.1f}s"


# ------------------------------------------------------------------
# 2. 超时要能杀掉孙进程
# ------------------------------------------------------------------

class TestKillProcessGroup:
    def test_grandchild_is_killed(self, tmp_path, monkeypatch):
        """brew/apt 的孙进程必须跟着一起死。

        假安装器 spawn 一个长命子进程，把子进程 PID 写进文件；
        超时后检查那个 PID 已经不在了。
        """
        pidfile = tmp_path / "grandchild.pid"
        script = _write_script(
            tmp_path,
            "#!/bin/sh\n"
            "sleep 60 &\n"
            f"echo $! > {pidfile}\n"
            "sleep 60\n",
            name="spawner.sh",
        )
        monkeypatch.setattr(dependency, "_installer_cmd", lambda system: [script])

        res = dependency.install_system_binary("ffmpeg", timeout=1)
        assert not res.is_ok()

        # 给孙进程一点时间被 reap
        for _ in range(30):
            if pidfile.exists():
                break
            time.sleep(0.1)
        assert pidfile.exists(), "假安装器没写出子进程 PID，测试本身失效"
        pid = int(pidfile.read_text().strip())

        # 子进程应该已经不在了（僵尸态也不算 —— 活着的才算漏网）
        alive = True
        for _ in range(30):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                alive = False
                break
            except PermissionError:
                alive = True
                break
            time.sleep(0.1)
        assert not alive, f"孙进程 {pid} 还在跑 —— 只杀了直接子进程"

    def test_child_runs_in_its_own_process_group(self, tmp_path, monkeypatch):
        """子进程必须自成进程组 —— 否则 killpg 会把 fr-cli 自己也杀掉。

        没有 ``start_new_session=True`` 时 ``os.getpgid(proc.pid)`` 返回的是
        **我们自己的** pgid，``killpg`` 会把整个应用干掉。
        """
        pgidfile = tmp_path / "pgid.txt"
        script = _write_script(
            tmp_path,
            "#!/bin/sh\n"
            f"ps -o pgid= -p $$ > {pgidfile}\n"
            "sleep 60\n",
            name="pgid.sh",
        )
        monkeypatch.setattr(dependency, "_installer_cmd", lambda system: [script])

        dependency.install_system_binary("ffmpeg", timeout=1)

        assert pgidfile.exists(), "假安装器没写出 pgid，测试本身失效"
        child_pgid = int(pgidfile.read_text().strip())
        our_pgid = os.getpgid(0)

        assert child_pgid != our_pgid, (
            f"子进程与 fr-cli 同属进程组 {our_pgid} —— "
            "killpg 会把我们自己也杀掉！"
        )


# ------------------------------------------------------------------
# 3. 正常路径
# ------------------------------------------------------------------

class TestNormalPath:
    def test_already_installed_skips_install(self, monkeypatch):
        """已经装好的软件**不该**再去装一次。"""
        monkeypatch.setattr(dependency.shutil, "which", lambda n: "/usr/bin/ffmpeg")
        called = []
        monkeypatch.setattr(
            dependency, "install_system_binary",
            lambda *a, **k: called.append(a) or dependency.Result.ok("ffmpeg"),
        )

        res = dependency.ensure_system_binary(["ffmpeg", "sox"])

        assert res.is_ok()
        assert res.data == "ffmpeg"
        assert not called, "已安装的软件不该触发安装"

    def test_candidate_fallback(self, monkeypatch):
        """第一个候选装不上 → 试第二个。"""
        monkeypatch.setattr(dependency.shutil, "which", lambda n: None)

        tried = []

        def _fake_install(name, lang="zh", timeout=None):
            tried.append(name)
            if name == "ffmpeg":
                return dependency.Result.fail("装不上")
            return dependency.Result.ok(name)

        monkeypatch.setattr(dependency, "install_system_binary", _fake_install)

        res = dependency.ensure_system_binary(["ffmpeg", "sox"])

        assert res.is_ok()
        assert res.data == "sox"
        assert tried == ["ffmpeg", "sox"], "应按候选顺序依次尝试"

    def test_all_candidates_fail(self, monkeypatch):
        """全挂了 → 如实失败。"""
        monkeypatch.setattr(dependency.shutil, "which", lambda n: None)
        monkeypatch.setattr(
            dependency, "install_system_binary",
            lambda *a, **k: dependency.Result.fail("装不上"),
        )

        res = dependency.ensure_system_binary(["ffmpeg", "sox"])

        assert not res.is_ok()
        assert "ffmpeg" in res.error and "sox" in res.error

    def test_empty_candidates(self):
        res = dependency.ensure_system_binary([])
        assert not res.is_ok()


# ------------------------------------------------------------------
# 4. 没有包管理器 → 如实告诉用户手动命令
# ------------------------------------------------------------------

class TestNoPackageManager:
    def test_no_pkg_manager_gives_manual_hint(self, monkeypatch):
        monkeypatch.setattr(dependency, "_installer_cmd", lambda system: None)
        monkeypatch.setattr(dependency.platform, "system", lambda: "Darwin")

        res = dependency.install_system_binary("ffmpeg")

        assert not res.is_ok()
        assert "brew install ffmpeg" in res.error, (
            f"应给出可手动执行的命令，实际: {res.error!r}"
        )

    def test_unknown_platform_fails_cleanly(self, monkeypatch):
        monkeypatch.setattr(dependency, "_installer_cmd", lambda system: None)
        monkeypatch.setattr(dependency.platform, "system", lambda: "Plan9")

        res = dependency.install_system_binary("ffmpeg")

        assert not res.is_ok()
        assert "ffmpeg" in res.error


# ------------------------------------------------------------------
# 5. 告知用户
# ------------------------------------------------------------------

class TestAnnounce:
    def test_announce_prints_and_returns(self, capsys):
        text = dependency.announce(["ffmpeg", "sox"], lang="zh")
        assert "ffmpeg" in text and "sox" in text
        out = capsys.readouterr().out
        assert "ffmpeg" in out, "安装前必须让用户看见要装什么"

    def test_announce_english(self):
        text = dependency.announce(["ffmpeg"], lang="en")
        assert "ffmpeg" in text

    def test_announce_called_before_install(self, monkeypatch):
        """顺序：**先告知，再安装**。"""
        order = []
        monkeypatch.setattr(dependency.shutil, "which", lambda n: None)
        monkeypatch.setattr(
            dependency, "announce",
            lambda items, lang="zh": order.append("announce") or "x",
        )
        monkeypatch.setattr(
            dependency, "install_system_binary",
            lambda *a, **k: order.append("install") or dependency.Result.ok("x"),
        )

        dependency.ensure_system_binary(["ffmpeg"])
        assert order == ["announce", "install"]


# ------------------------------------------------------------------
# 6. 包管理器命令选取
# ------------------------------------------------------------------

class TestInstallerCommand:
    def test_darwin_uses_brew_without_sudo(self, monkeypatch):
        monkeypatch.setattr(dependency.shutil, "which", lambda n: "/opt/bin/brew")
        cmd = dependency._installer_cmd("Darwin")
        assert cmd == ["brew", "install"]
        assert "sudo" not in cmd

    def test_linux_root_does_not_use_sudo(self, monkeypatch):
        monkeypatch.setattr(dependency.shutil, "which", lambda n: "/usr/bin/apt-get")
        monkeypatch.setattr(dependency.os, "geteuid", lambda: 0, raising=False)
        cmd = dependency._installer_cmd("Linux")
        assert cmd is not None
        assert "sudo" not in cmd

    def test_linux_non_root_uses_sudo_non_interactive(self, monkeypatch):
        """``sudo -n``（非交互）—— 否则会卡在密码输入上把线程挂住。"""
        def _which(name):
            return "/usr/bin/sudo" if name == "sudo" else "/usr/bin/apt-get"

        monkeypatch.setattr(dependency.shutil, "which", _which)
        monkeypatch.setattr(dependency.os, "geteuid", lambda: 1000, raising=False)
        cmd = dependency._installer_cmd("Linux")
        assert cmd is not None
        assert cmd[:2] == ["sudo", "-n"], f"sudo 必须是非交互的 -n，实际: {cmd}"

    def test_linux_without_sudo_fails_closed(self, monkeypatch):
        """没有 sudo 就**不装** —— 不能退化成交互式 sudo 挂住线程。"""
        monkeypatch.setattr(dependency.shutil, "which", lambda n: None)
        monkeypatch.setattr(dependency.os, "geteuid", lambda: 1000, raising=False)
        assert dependency._installer_cmd("Linux") is None

    def test_unknown_platform(self):
        assert dependency._installer_cmd("Plan9") is None


# ------------------------------------------------------------------
# 7. 回归护栏：start_new_session 与 killpg 必须成对
# ------------------------------------------------------------------

class TestProcessGroupGuard:
    def test_install_uses_start_new_session(self):
        """静态守卫：``Popen`` 必须带 ``start_new_session=True``。

        没有它，``_kill`` 里的 ``os.killpg`` 会把 fr-cli 自己也杀掉 ——
        这是比"装不完"严重得多的故障。
        """
        import inspect
        src = inspect.getsource(dependency.install_system_binary)
        assert "start_new_session=True" in src, (
            "install_system_binary 必须用 start_new_session=True 让子进程自成进程组"
        )

    def test_kill_uses_killpg(self):
        import inspect
        src = inspect.getsource(dependency._kill)
        assert "os.killpg" in src, "_kill 必须整组杀，否则孙进程会漏网"

    def test_kill_group_does_not_kill_us(self):
        """实测：killpg 的目标 pgid 必须与我们的 pgid 不同。"""
        proc = subprocess.Popen(
            ["/bin/sh", "-c", "sleep 30"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )
        try:
            child_pgid = os.getpgid(proc.pid)
            our_pgid = os.getpgid(0)
            assert child_pgid != our_pgid
            assert child_pgid == proc.pid, "start_new_session 后子进程应是组长"

            os.killpg(child_pgid, signal.SIGKILL)
            proc.wait(timeout=5)
            assert proc.returncode != 0
        finally:
            if proc.poll() is None:
                dependency._kill(proc)
