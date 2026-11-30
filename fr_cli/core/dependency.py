"""
依赖自动安装 —— **告知之后直接装上**（v2.8.14）

为什么
------
用户的要求需要额外组件/包/软件时，AI 说完"需要装 xxx"就该把事做完。
再问一句"要装吗？"只是把活儿推回给用户 —— 用户其实已经用自然语言
把需求说清楚了。

分工
----
* **Python 包** → ``dynamic_builder/dependency_manager.py``（pip，带流式输出）
* **系统软件** → 本模块（brew / apt / dnf / yum / pacman）

安全边界
--------
* 安装前**一定先告知**用户装什么（用户有权看见正在往系统里装什么）；
* 需要 root 的 Linux 包管理器用 ``sudo -n``（**非交互**）——
  否则会卡在密码输入上，把后台线程永久挂住；密码不对就直接失败并如实报错；
* 平台没有对应包管理器时 → 如实告诉用户手动命令，不瞎试；
* 所有安装都有**超时**，超时杀进程并如实报错；
* **不装来路不明的包** —— 只按包管理器的标准流程装。

⚠️ 诚实的边界：``install_package`` 工具本身声明了 ``security="sec_exec"`` ——
AI 调用它仍然会走**四阶安全确认**（y/a/f/n）。本模块管的是"要不要再多问一次
'要装吗'"这一层，不动安全层。
"""
from __future__ import annotations

import os
import platform
import queue
import shutil
import signal
import subprocess
import sys
import threading
import time
from typing import List, Optional, Sequence

from fr_cli.core.result import Result
from fr_cli.ui.ui import CYAN, DIM, GREEN, RED, RESET, YELLOW, print_styled

#: 系统软件安装超时（秒）—— brew/apt 装 ffmpeg 这类可能要好几分钟
SYSTEM_INSTALL_TIMEOUT = 900


def announce(items: Sequence[str], lang: str = "zh") -> str:
    """告知用户"要装什么"，并返回同样的话（便于塞进 Result）。

    Args:
        items: 组件/包名列表
        lang: 界面语言

    Returns:
        str: 告知文案
    """
    names = ", ".join(items)
    if lang == "zh":
        text = f"需要安装依赖: {names}"
    else:
        text = f"Dependencies required: {names}"
    print_styled(f"{YELLOW}{text}{RESET}")
    return text


def _installer_cmd(system: str) -> Optional[List[str]]:
    """本机可用的系统包管理器命令（已带好免交互参数）。

    Returns:
        list[str] | None: 命令前缀（后面接包名）；没有可用包管理器 → None
    """
    if system == "Darwin":
        # Homebrew 自己不需要 root
        if shutil.which("brew"):
            return ["brew", "install"]
        return None

    if system == "Linux":
        # 已经是 root 就不用 sudo
        is_root = hasattr(os, "geteuid") and os.geteuid() == 0
        for exe, args in (
            ("apt-get", ["install", "-y"]),
            ("dnf", ["install", "-y"]),
            ("yum", ["install", "-y"]),
            ("pacman", ["-S", "--noconfirm"]),
            ("apk", ["add", "--no-cache"]),
        ):
            if not shutil.which(exe):
                continue
            if is_root:
                return [exe] + args
            # sudo -n:不交互要密码 —— 密码提示会挂住后台线程
            if shutil.which("sudo"):
                return ["sudo", "-n", exe] + args
            return None
        return None

    return None


def _manual_hint(name: str, system: str) -> str:
    """没找到包管理器时，给用户手动命令。"""
    if system == "Darwin":
        return f"brew install {name}"
    if system == "Linux":
        return f"sudo apt-get install -y {name}"
    return name


def install_system_binary(name: str, lang: str = "zh",
                          timeout: int = SYSTEM_INSTALL_TIMEOUT) -> Result:
    """安装一个系统软件（brew / apt / dnf / yum / pacman）。

    Args:
        name: 软件名（如 ffmpeg）
        lang: 界面语言
        timeout: 安装超时（秒）

    Returns:
        Result: 成功时 data 为软件名
    """
    system = platform.system()
    cmd = _installer_cmd(system)
    if not cmd:
        hint = _manual_hint(name, system)
        msg = (f"无法自动安装 {name}（本机没有可用的包管理器），请手动执行: {hint}"
               if lang == "zh" else
               f"Cannot auto-install {name} (no package manager available); run manually: {hint}")
        print_styled(f"{RED}{msg}{RESET}")
        return Result.fail(msg)

    full = cmd + [name]
    print_styled(f"{CYAN}正在安装 {name}...{RESET}")

    try:
        proc = subprocess.Popen(
            full,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            # 自成一个进程组 —— 超时时能连孙进程一起杀（见 _kill）
            start_new_session=True,
        )
    except Exception as e:
        msg = f"安装 {name} 失败: {e}"
        print_styled(f"{RED}{msg}{RESET}")
        return Result.fail(msg, error_type=type(e).__name__)

    lines: List[str] = []
    q: "queue.Queue[Optional[str]]" = queue.Queue()

    threading.Thread(target=pump_stdout, args=(proc, q), daemon=True).start()

    deadline = time.monotonic() + timeout
    try:
        while True:
            # ⚠️ 超时判断必须在**循环体顶部**，不能放在"等输出"之后：
            # 子进程活着但 stdout 不关时（brew/apt 卡在锁上、等着交互输入），
            # 直接迭代 proc.stdout 会**永久阻塞** —— 后面那句
            # ``proc.wait(timeout=...)`` 永远执行不到，超时形同虚设。
            if time.monotonic() > deadline:
                _kill(proc)
                msg = f"安装 {name} 超时（>{timeout}s）"
                print_styled(f"{RED}{msg}{RESET}")
                return Result.fail(msg, error_type="TimeoutError")

            try:
                line = q.get(timeout=0.2)
            except queue.Empty:
                continue
            if line is None:
                break
            if line:
                lines.append(line)
                # 实时透传：装 ffmpeg 要几分钟，屏幕不能一片死寂
                print_styled(f"  {DIM}{line}{RESET}")

        # 输出结束 ≠ 进程结束 —— 等它真正退出（给一点余量）
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            _kill(proc)
            msg = f"安装 {name} 异常: 进程未正常退出"
            print_styled(f"{RED}{msg}{RESET}")
            return Result.fail(msg, error_type="TimeoutError")
    except Exception as e:
        _kill(proc)
        msg = f"安装 {name} 异常: {e}"
        print_styled(f"{RED}{msg}{RESET}")
        return Result.fail(msg, error_type=type(e).__name__)

    if proc.returncode == 0:
        print_styled(f"{GREEN}[OK] {name} 安装成功{RESET}")
        return Result.ok(name)

    err = "\n".join(lines[-20:]).strip()[-500:] if lines else f"退出码 {proc.returncode}"
    msg = f"安装 {name} 失败: {err}"
    print_styled(f"{RED}{msg}{RESET}")
    return Result.fail(msg, error_type="CalledProcessError")


def kill_process_group(proc) -> None:
    """杀掉超时的安装进程 —— **连同它的子进程**。

    ⚠️ 两处必须成对，缺一不可：

    1. ``start_new_session=True``（见 ``install_system_binary``）——
       没有它，子进程和 fr-cli **同属一个进程组**，``os.getpgid`` 会返回
       **我们自己的 pgid**，``killpg`` 会把整个应用连人带进程一起干掉。
    2. ``killpg`` —— 只 ``proc.kill()`` 杀直接子进程，brew / apt 装包时
       自己 spawn 的孙进程（解压、configure、跑脚本）会被 reparent 到
       init 继续跑（继续占 CPU、继续往系统里写东西）。

    ⚠️ 顺带 ``wait()`` 回收 —— 否则留下僵尸进程。

    ⚠️ 本函数是 **pip 路径**（``dynamic_builder/dependency_manager.py``）、
    **系统包路径**（本模块）与**动态沙箱**（``dynamic_builder/sandbox.py``）
    共用的唯一实现 —— 进程组杀的逻辑改一处漏一处，会导致行为分叉。

    守卫 ``pgid == proc.pid``：只有当子进程**确实是进程组组长**时才整组杀。
    万一某个调用方忘了 ``start_new_session=True``，``os.getpgid`` 会返回
    **我们自己的 pgid** —— 那时整组杀会连 fr-cli 本身一起干掉。
    宁可只杀直接子进程，也不能误杀父进程所在组。
    """
    if proc is None:
        return
    try:
        pgid = os.getpgid(proc.pid)
        if pgid == proc.pid:
            # 子进程自成进程组 → 整组杀（子进程 + 孙进程）
            os.killpg(pgid, signal.SIGKILL)
        else:
            # 不是组长 → 绝不 killpg（会误伤父进程所在组），只杀直接子进程
            proc.kill()
    except Exception:
        # 进程组拿不到（进程已退出 / 权限不足 / 非 POSIX）→ 退回只杀直接子进程
        try:
            proc.kill()
        except Exception:
            pass
    # 回收僵尸
    try:
        proc.wait(timeout=5)
    except Exception:
        pass


#: 本模块历史上的内部名 —— 保留别名，测试与既有调用点不必改。
_kill = kill_process_group


def pump_stdout(proc, q) -> None:
    """把子进程 stdout 搬进队列（后台读线程里跑）。

    主线程靠这个队列判断"还在跑还是卡死了"：每读到一行 ``q.put(line)``，
    输出流结束时 ``q.put(None)`` 放哨兵。

    ⚠️ 行尾空白在这里就 ``rstrip`` 掉 —— pip / brew 的进度条用 ``\\r``，
    文本模式的 universal newlines 会把 ``\\r`` 也拆成独立行；不清理的话
    队列里全是空串，主线程的"有没有输出"判断就失真了。
    """
    try:
        if proc.stdout is not None:
            for raw in proc.stdout:
                q.put((raw or "").rstrip())
    except Exception:
        pass
    finally:
        q.put(None)  # 哨兵：输出流结束


def ensure_system_binary(candidates: Sequence[str], lang: str = "zh",
                          timeout: int = SYSTEM_INSTALL_TIMEOUT) -> Result:
    """确保某个系统软件可用 —— **告知之后直接装**。

    Args:
        candidates: 候选软件名（按优先级；装第一个装得上的）
        lang: 界面语言
        timeout: 安装超时（秒）

    Returns:
        Result: 成功时 data 为实际可用的软件名
    """
    names = [n for n in (candidates or []) if n]
    if not names:
        return Result.fail("没有指定要安装的软件")

    for name in names:
        if shutil.which(name):
            return Result.ok(name)

    announce(names, lang)
    for name in names:
        res = install_system_binary(name, lang=lang, timeout=timeout)
        if res.is_ok():
            return res
        # 装不上就试下一个候选（比如 ffmpeg 装不上就试 sox）
    return Result.fail(f"依赖安装失败: {', '.join(names)}")


if __name__ == "__main__":  # pragma: no cover - 手动调试入口
    sys.exit(0 if ensure_system_binary(["ffmpeg"]).is_ok() else 1)
