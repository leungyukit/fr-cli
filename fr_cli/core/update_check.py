"""
启动时自动检测 PyPI 新版本（v2.8.14）

为什么
----
PyPI 上发了新版，用户常常过很久才知道 —— 得自己记得去敲
``pip install -U fr-cli``。启动时顺手查一下，发现有新版就问一句
"现在更新？"，用户选「是」就直接升。

和既有 `breakthrough/update.py` 的区别
------------------------------------
那个模块查的是**第三方更新服务**（``up.seeknew.cn``），走的是「下载源码 ZIP →
覆盖安装目录」的路线，适合源码分发。这里查的是 **PyPI 官方 JSON API**，
走的是**标准 pip 升级**路线 —— 对绝大多数用户（``pip install fr-cli``）
来说这才是真正能用的那条路。

安全边界
--------
* **只提示，不偷偷更新** —— 用户不选「立即更新」就什么都不发生；
* **已是最新版本时完全静默** —— 不打扰（用户明确要求）；
* **非交互环境一律不提示** —— bot / 批处理 / CI 里没人能按方向键，
  自动跳过，绝不阻塞终端；
* **网络失败静默跳过** —— 查不到更新不是错误，绝不让启动卡住；
* **节流** —— 默认 24 小时最多查一次，别每次启动都打 PyPI；
* **只升级本项目自己** —— 不碰用户环境里的其它包；
* **editable 安装不自动升级** —— 开发者的 `pip install -e .` 会被
  PyPI 的正式包顶掉，那不是他想要的（改为提示用 git 更新）。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from typing import Optional

from fr_cli.core.result import Result

#: PyPI 上的**包名**（不是启动命令名 —— 那是 console script `frcli`）
PACKAGE_NAME = "fr-cli"

#: PyPI JSON API
PYPI_JSON_URL = "https://pypi.org/pypi/{package}/json"

#: 网络超时（秒）—— 启动时不能被网络拖住
REQUEST_TIMEOUT = 3.0

#: 默认节流间隔（小时）—— 别每次启动都打 PyPI
DEFAULT_INTERVAL_HOURS = 24

#: 上一次检查**失败**时的重试间隔（小时）—— 网络不通时别 24 小时都不再试
RETRY_INTERVAL_HOURS = 1

#: pip 升级超时（秒）—— 装包可能要下载一会儿
PIP_TIMEOUT = 300


# ------------------------------------------------------------------
# 版本号
# ------------------------------------------------------------------

def local_version() -> str:
    """当前安装的版本号。"""
    try:
        from fr_cli import __version__
        return str(__version__)
    except Exception:
        return "0.0.0"


def _is_newer(remote: str, local: str) -> bool:
    """远端版本是否比本地新（语义化版本的三元组比较）。"""
    from fr_cli.breakthrough.update import _parse_version_tuple
    return _parse_version_tuple(remote) > _parse_version_tuple(local)


# ------------------------------------------------------------------
# 查询 PyPI
# ------------------------------------------------------------------

def fetch_latest_version(package: str = PACKAGE_NAME,
                         timeout: float = REQUEST_TIMEOUT) -> Result:
    """查 PyPI 上的最新版本号。

    Args:
        package: PyPI 包名
        timeout: 网络超时（秒）

    Returns:
        Result: 成功时 data 是版本号字符串
    """
    import urllib.request

    url = PYPI_JSON_URL.format(package=package)
    req = urllib.request.Request(
        url,
        method="GET",
        headers={
            "Accept": "application/json",
            "User-Agent": f"fr-cli/{local_version()} (PyPI update check)",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="ignore"))
        version = (payload.get("info") or {}).get("version")
        if not version:
            return Result.fail("PyPI 返回的 JSON 里没有 info.version")
        return Result.ok(str(version))
    except Exception as e:
        return Result.fail(f"查询 PyPI 失败: {e}", error_type=type(e).__name__)


def check_update(package: str = PACKAGE_NAME,
                 local: Optional[str] = None,
                 timeout: float = REQUEST_TIMEOUT) -> Result:
    """检查有没有新版本。

    Returns:
        Result: 成功时 data 是 ``(是否有新版, 最新版本号)``
    """
    current = local or local_version()
    res = fetch_latest_version(package, timeout)
    if res.is_fail():
        return res
    latest = res.unwrap()
    try:
        has_update = _is_newer(latest, current)
    except Exception:
        has_update = False
    return Result.ok((has_update, latest))


# ------------------------------------------------------------------
# 节流状态
# ------------------------------------------------------------------

def _state_store():
    """更新检查的状态文件（运行时状态，不是配置）。"""
    from fr_cli.core.store import JsonStore
    try:
        from fr_cli.conf.paths import UPDATE_CHECK_FILE
        path = UPDATE_CHECK_FILE
    except Exception:
        from pathlib import Path
        path = Path.home() / ".fr_cli" / "update_check.json"
    return JsonStore(path, default=dict)


def _read_state() -> dict:
    try:
        data = _state_store().read()
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_state(**kwargs) -> None:
    try:
        state = _read_state()
        state.update(kwargs)
        _state_store().write(state)
    except Exception:
        pass


def should_check(cfg=None, package: str = PACKAGE_NAME,
                 now: Optional[float] = None) -> bool:
    """这次启动要不要查？

    判据（任一为假就不查）：

    * 配置 ``update_check`` 没被关掉；
    * 距离上次检查还没到间隔（默认 24 小时；上次**失败**时只要 1 小时）。

    Args:
        cfg: 配置字典（None 则从 state/config 读不到，默认开启）
        package: PyPI 包名
        now: 当前时间戳（测试可注入）

    Returns:
        bool: 该不该查
    """
    if cfg is not None and cfg.get("update_check") is False:
        return False

    interval_hours = DEFAULT_INTERVAL_HOURS
    if cfg is not None:
        raw = cfg.get("update_check_interval_hours", DEFAULT_INTERVAL_HOURS)
        try:
            interval_hours = float(raw)
        except (TypeError, ValueError):
            interval_hours = DEFAULT_INTERVAL_HOURS
    if interval_hours <= 0:
        return True   # 0 = 每次启动都查

    ts = now if now is not None else time.time()
    state = _read_state()
    last_check = state.get("last_check")
    try:
        last_check = float(last_check)
    except (TypeError, ValueError):
        return True    # 从没查过 → 查

    if state.get("last_ok") is False:
        interval_hours = min(interval_hours, RETRY_INTERVAL_HOURS)

    return (ts - last_check) >= interval_hours * 3600


def record_check(ok: bool, version: str = "") -> None:
    """记下"刚才查过了"，下次别再马上查。"""
    _write_state(last_check=time.time(), last_ok=bool(ok),
                 last_seen_version=str(version or ""))


# ------------------------------------------------------------------
# 安装方式
# ------------------------------------------------------------------

def is_editable_install(package: str = PACKAGE_NAME) -> bool:
    """当前是不是「开发版」安装（``pip install -e .``）。

    开发者的 editable 安装被 PyPI 的正式包顶掉的话，他改的是 git 仓库、
    不是 site-packages —— 那样升级等于**丢掉他的本地改动**。
    所以这种情况不自动升级，改为提示用 git 更新。

    Args:
        package: PyPI 包名

    Returns:
        bool: 是 editable 安装返回 True
    """
    try:
        from importlib.metadata import distribution
        dist = distribution(package)
        raw = dist.read_text("direct_url.json")
        if not raw:
            return False
        info = json.loads(raw)
        return bool((info.get("dir_info") or {}).get("editable"))
    except Exception:
        return False


# ------------------------------------------------------------------
# 执行更新
# ------------------------------------------------------------------

def perform_pip_upgrade(package: str = PACKAGE_NAME,
                        timeout: int = PIP_TIMEOUT) -> Result:
    """用**当前解释器**把本项目升到 PyPI 上的最新版。

    用 ``sys.executable -m pip`` 而不是裸 ``pip`` —— 保证装进的是运行着
    它的那个环境（venv / conda / 系统 Python），不会装到别的 Python 里去。

    Args:
        package: PyPI 包名
        timeout: pip 超时（秒）

    Returns:
        Result: 成功时 data 是 pip 的输出摘要
    """
    cmd = [sys.executable, "-m", "pip", "install", "--upgrade", package]
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return Result.fail(f"更新超时（>{timeout}s）", error_type="TimeoutError")
    except Exception as e:
        return Result.fail(f"更新失败: {e}", error_type=type(e).__name__)

    output = (proc.stdout or "").strip()
    if proc.returncode != 0:
        tail = "\n".join(output.splitlines()[-10:])[-800:]
        return Result.fail(f"更新失败（退出码 {proc.returncode}）: {tail}",
                           error_type="CalledProcessError")
    return Result.ok(output)


def restart_with_new_code() -> None:
    """用新代码重启当前进程。

    只在**启动阶段**调用 —— 那时还没开始对话，重启不丢任何会话状态。

    用 ``os.execv`` 而不是 ``Popen`` + 退出：execv 直接**替换**当前进程
    映像，不留孤儿进程，也不用等旧进程回收。
    """
    os.execv(sys.executable, [sys.executable, "-m", "fr_cli.main", *sys.argv[1:]])


# ------------------------------------------------------------------
# 启动时的完整流程
# ------------------------------------------------------------------

def is_interactive() -> bool:
    """当前是不是能跟人对话的交互式终端。

    非交互环境（bot / 批处理 / CI / 管道）里**没人能按方向键**，
    所以连"发现新版本"这句话都不该打印 —— 那只是噪声，不是提示。

    Returns:
        bool: stdin 与 stdout 都是 TTY 才返回 True
    """
    try:
        return bool(sys.stdin.isatty() and sys.stdout.isatty())
    except Exception:
        return False


def maybe_prompt_update(state=None, cfg=None, package: str = PACKAGE_NAME,
                        restart: bool = True) -> Optional[str]:
    """启动时调用：检测 → 有新版才问 → 用户选「立即更新」才升。

    **已是最新版本时完全静默**（用户明确要求）。

    Args:
        state: AppState（用于取语言与 prompt）
        cfg: 配置字典
        package: PyPI 包名
        restart: 更新成功后是否重启（测试可关掉）

    Returns:
        str | None: ``"updated"`` / ``"up_to_date"`` / ``"skipped"`` / None(没跑)
    """
    try:
        from fr_cli.lang.i18n import T
        from fr_cli.ui.ui import CYAN, DIM, GREEN, RED, YELLOW, RESET, print_styled

        lang = "zh"
        if cfg is not None:
            lang = str(cfg.get("lang", "zh"))
        elif state is not None:
            lang = str(getattr(state, "lang", "zh") or "zh")

        if not should_check(cfg, package=package):
            return None

        # 非交互环境：连提示都不打 —— 没人能回答，噪声只会污染输出。
        # ⚠️ 这里**不记检查时间**：压根没查 PyPI（下面才查），不该消耗掉
        # 交互式启动的节流窗口 —— 否则用户随后手动跑一次 frcli 就会被
        # "24 小时内查过了"挡掉。
        if not is_interactive():
            return "skipped"

        current = local_version()
        res = check_update(package, local=current)
        if res.is_fail():
            # 查不到不是错误 —— 静默跳过，别让启动报错
            record_check(ok=False)
            return None

        has_update, latest = res.unwrap()
        record_check(ok=True, version=latest)
        if not has_update:
            return "up_to_date"       # 已是最新 → 完全静默

        print_styled(
            f"{YELLOW}{T('update_available', lang, latest, current)}{RESET}"
        )

        # 提示：默认停在「稍后再说」—— 回车**不会**升级（fail-closed）
        # 选项值用 y/n —— 与项目其余确认一致（选择器会显示 "y 立即更新"）
        from fr_cli.security.interactive import ask_choice
        answer = ask_choice(
            T("update_prompt", lang, latest),
            [("y", T("update_now", lang)),
             ("n", T("update_later", lang))],
            state=state,
            lang=lang,
            default_index=1,
        )
        if answer != "y":
            return "skipped"           # 用户没选更新 → 什么都不做

        if is_editable_install(package):
            print_styled(
                f"{YELLOW}{T('update_editable_hint', lang)}{RESET}"
            )
            return "skipped"

        print_styled(f"{CYAN}{T('update_running', lang)}{RESET}")
        up = perform_pip_upgrade(package)
        if up.is_fail():
            print_styled(f"{RED}{T('update_failed', lang, up.error)}{RESET}")
            return "skipped"

        print_styled(f"{GREEN}{T('update_done', lang, latest)}{RESET}")
        print_styled(f"{DIM}{T('update_restart_hint', lang)}{RESET}")
        if restart:
            time.sleep(0.3)
            restart_with_new_code()
        return "updated"
    except Exception:
        # 启动路径上的任何异常都不该影响启动
        return None
