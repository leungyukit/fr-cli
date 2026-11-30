"""
动态构建 —— 依赖管理

负责检查、提示并安装 Python 第三方依赖。
v2.8.14 起：**告知之后直接安装** —— 不再问"要装吗?"
（用户的要求需要额外组件时，AI 说完就装；`install_package` 工具自身的
四阶安全确认仍在，那是安全层，与"多问一次"不是一回事。）

v2.8.15：安装过程不再"看起来像假死"
------------------------------------------------
两处改动，指向同一个症状（用户看到终端卡住不动）：

1. **确认不再用裸 ``input()``**
   安装跑在 REPL 的**后台 worker 线程**里，而主线程的 prompt_toolkit 正占着
   stdin（raw 模式）—— 两边抢同一个 fd：用户敲的 Y 被输入框吞掉，
   ``input()`` 永远等不到；两边同时重绘还会把提示切碎成
   "确认安装? [Y/n?[93m需要安装依赖: python-pptx?[0m"。
   （v2.8.14 起这一层确认已整体移除 —— 见上。）

2. **pip 的输出实时透传**
   此前是 ``subprocess.run(capture_output=True)`` —— 整个安装过程屏幕上一行
   输出都没有，用户看到"正在安装…"之后就是一片死寂。现在用 ``Popen`` +
   读线程把 pip 的输出实时打出来（Downloading… / Installing… / Successfully…），
   屏幕持续滚动，用户看得见进展。
"""
import importlib
import queue
import subprocess
import sys
import threading
import time
from typing import List, Optional, Tuple

from fr_cli.core.dependency import kill_process_group, pump_stdout
from fr_cli.core.result import Result
from fr_cli.ui.ui import CYAN, GREEN, RED, RESET, print_styled

#: 安装超时（秒）
INSTALL_TIMEOUT = 300


def is_installed(package: str) -> bool:
    """检查包是否已安装（支持包名和 import 名不同的情况）"""
    package = package.strip().lower()
    # 常见映射：pip 包名 -> import 名
    mapping = {
        "pillow": "PIL",
        "pymupdf": "fitz",
        "opencv-python": "cv2",
        "opencv-python-headless": "cv2",
        "scikit-learn": "sklearn",
        "beautifulsoup4": "bs4",
        "paddleocr": "paddleocr",
        "paddlepaddle": "paddle",
        # pip 名与 import 名不一致的常见包（装之前先查，省掉一次白跑的 pip）
        "python-pptx": "pptx",
        "python-docx": "docx",
        "python-jose": "jose",
        "pyyaml": "yaml",
        "pillow-simd": "PIL",
    }
    import_name = mapping.get(package, package.replace("-", "_"))
    try:
        importlib.import_module(import_name)
        return True
    except ImportError:
        return False


def check_dependencies(packages: List[str]) -> Tuple[List[str], List[str]]:
    """
    检查依赖列表。

    Returns:
        (installed, missing)
    """
    installed = []
    missing = []
    for pkg in packages:
        if is_installed(pkg):
            installed.append(pkg)
        else:
            missing.append(pkg)
    return installed, missing


def install_dependency(package: str, lang: str = "zh", confirm: bool = True) -> Result:
    """
    安装单个 pip 依赖，返回 Result。

    v2.8.14：**告知之后直接装**（不再问"要装吗?"）

    用户的要求需要额外组件时，AI 说完"需要安装 xxx"就该把事做完 ——
    再问一句只是把活儿推回给用户（用户其实已经用自然语言把需求说清楚了）。

    ⚠️ ``install_package`` 工具本身声明了 ``security="sec_exec"`` ——
    AI 调用它仍然会走**四阶安全确认**（y/a/f/n）。这里去掉的是"多问一次
    要装吗"这一层，安全层不动。

    Args:
        package: pip 包名
        lang: 界面语言
        confirm: 保留参数仅为兼容旧调用；现在**恒为"告知后安装"**，
            不再询问用户
    """
    if is_installed(package):
        return Result.ok(f"{package} 已安装")

    # 先告知 —— 用户要看得见"正在往系统里装什么"
    from fr_cli.core.dependency import announce
    announce([package], lang)

    return _install_one(package, lang)


def _install_one(package: str, lang: str = "zh") -> Result:
    """装一个包（**不再重复告知** —— 告知由调用方统一做，避免刷屏）。"""
    return _pip_install_streaming(package, lang)


def _echo_install_line(text: str) -> None:
    """把 pip 的一行输出实时透传给用户。

    走 ``print_styled`` —— stdout 被 prompt_toolkit 代理时它会剥掉 ANSI，
    不会漏出 ``?[93m`` 乱码。pip 自身的转义序列也一并剥掉。
    """
    try:
        from fr_cli.ui.ansi import strip_ansi
        text = strip_ansi(text)
    except Exception:
        pass
    if not text:
        return
    from fr_cli.ui.ui import DIM, print_styled
    print_styled(f"  {DIM}{text}{RESET}")


def _kill(proc) -> None:
    """杀掉超时的 pip 进程 —— **连同它的子进程**。

    ⚠️ 只 ``proc.kill()`` 是不够的：pip 装源码包时会 spawn
    ``python setup.py bdist_wheel`` 之类的**孙进程**，直接子进程被杀后
    孙进程会被 reparent 到 init 并继续跑（继续占 CPU、继续往构建目录写文件）。

    所以这里用**进程组**：``Popen(start_new_session=True)`` 让子进程自成
    一个进程组，超时时 ``killpg`` 整组一起杀。

    顺带 ``wait()`` 回收 —— 否则留下僵尸进程。

    实现与系统包路径（``core/dependency.py``）**共用同一份** —— 进程组杀的
    逻辑改一处漏一处，会导致「pip 路径修了、系统包路径没修」的行为分叉。
    """
    kill_process_group(proc)


def _pip_install_streaming(package: str, lang: str = "zh",
                           timeout: int = INSTALL_TIMEOUT,
                           cmd: Optional[List[str]] = None) -> Result:
    """跑 ``pip install``，**边装边把 pip 的输出打出来**。

    为什么不用 ``subprocess.run(capture_output=True)``：
    那样整个安装过程（可能几十秒到几分钟）屏幕上一行输出都没有 ——
    用户看到"正在安装 python-pptx..."之后就是一片死寂，**像假死**。

    实现：``Popen`` + 一个后台读线程把子进程输出搬进队列，
    当前线程负责显示与超时监视（读线程读，主线程等 —— 互不阻塞）。

    Args:
        package: 包名（用于提示文案）
        cmd: 实际执行的命令；None → ``pip install <package>``（测试可注入）
    """
    cmd = list(cmd) if cmd else [sys.executable, "-m", "pip", "install", package]
    print_styled(f"{CYAN}正在安装 {package}...{RESET}")

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            encoding="utf-8",
            errors="replace",
            # 自成一个进程组 —— 超时时能连孙进程一起杀（见 _kill）
            start_new_session=True,
        )
    except Exception as e:
        return Result.fail(f"安装异常: {e}", error_type=type(e).__name__)

    lines: List[str] = []
    q: "queue.Queue[Optional[str]]" = queue.Queue()

    def _reader():
        """后台读线程 —— 把 pip 的输出搬进队列（只搬运，不打印）"""
        pump_stdout(proc, q)

    threading.Thread(target=_reader, daemon=True).start()

    deadline = time.monotonic() + timeout
    while True:
        # ⚠️ 超时判断必须在**循环体顶部**，不能只放在 queue.Empty 分支里：
        # pip 的进度条用 \r，Python 文本模式的 universal newlines 会把 \r
        # 也拆成独立行 → 读线程持续往队列塞数据 → 永远走不到 Empty 分支
        # → deadline 从不被检查 → 安装可以无限跑下去。
        if time.monotonic() > deadline:
            _kill(proc)
            return Result.fail(f"安装超时（{timeout}秒）")

        try:
            line = q.get(timeout=0.2)
        except queue.Empty:
            continue
        if line is None:
            break
        text = line.rstrip()
        if not text:
            continue
        lines.append(text)
        _echo_install_line(text)

    try:
        proc.wait(timeout=10)
    except Exception:
        _kill(proc)
        return Result.fail("安装异常: 进程未正常退出", error_type="TimeoutError")

    if proc.returncode == 0:
        print_styled(f"{GREEN}[OK] {package} 安装成功{RESET}")
        return Result.ok(f"{package} 安装成功")
    err = "\n".join(lines[-20:]).strip()[-500:] if lines else "未知错误"
    print_styled(f"{RED}[x] {package} 安装失败: {err}{RESET}")
    return Result.fail(f"安装失败: {err}")


def ensure_dependencies(packages: List[str], lang: str = "zh", confirm: bool = True) -> Result:
    """
    确保所有依赖已安装，缺失时**告知后直接安装**。

    Returns:
        Result，成功时 data 为 []，失败时 data 为失败的包列表
    """
    installed, missing = check_dependencies(packages)
    if not missing:
        return Result.ok([])

    # 一次性告知整批要装什么，再逐个装（避免每个包重复报一次）
    from fr_cli.core.dependency import announce
    announce(missing, lang)

    failed = []
    for pkg in missing:
        result = _install_one(pkg, lang)
        if result.is_fail():
            failed.append(pkg)

    if failed:
        return Result.fail(f"依赖安装失败: {', '.join(failed)}")
    return Result.ok([])
