"""
会话恢复 —— 启动时提示用户继续上次会话

策略:
- 检查 ~/.fr_cli/sessions/auto/ 下的最新会话
- 如果最后一条消息距离现在 < 24 小时,提示用户是否继续
- 用户选择（v2.8.15 起统一**方向键**）:
  - y:加载最后 N 条消息到 messages
  - n:跳过,开始新会话
  - s:完整列出最近会话选一条
"""
import time
from typing import Optional, List, Dict, Any

from fr_cli.conf.paths import SESSIONS_AUTO_DIR


RESUME_WINDOW_SECONDS = 24 * 3600  # 24h 内提示
DEFAULT_LOAD_TURNS = 5  # 默认加载最近 5 轮(10 条)

#: 三个固定选项 [(value, 中文标签, 英文标签), ...]
RESUME_CHOICES = (
    ("y", "继续上次会话", "resume previous session"),
    ("n", "开始新会话", "start a new session"),
    ("s", "选择其他会话", "pick another session"),
)


def find_latest_auto_session() -> Optional[Dict[str, Any]]:
    """找最新的自动存档会话

    Returns:
        None 或 {path, filename, updated_at, msg_count}
    """
    if not SESSIONS_AUTO_DIR.exists():
        return None

    files = sorted(SESSIONS_AUTO_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not files:
        return None

    latest = files[0]
    try:
        mtime = latest.stat().st_mtime
        from fr_cli.core.store import JsonStore
        data = JsonStore(str(latest), default=dict).read()
        msgs = data.get("messages", [])
        return {
            "path": str(latest),
            "filename": latest.name,
            "updated_at": mtime,
            "msg_count": len(msgs),
            "messages": msgs,
        }
    except Exception:
        return None


def is_resumable(session_info: Dict[str, Any]) -> bool:
    """判断会话是否在恢复时间窗内"""
    if not session_info:
        return False
    now = time.time()
    age = now - session_info.get("updated_at", 0)
    return 0 <= age <= RESUME_WINDOW_SECONDS


def format_resume_prompt(session_info: Dict[str, Any], lang: str = "zh") -> str:
    """格式化恢复提示"""
    age_min = (time.time() - session_info["updated_at"]) / 60
    if age_min < 60:
        age_text = f"{int(age_min)} 分钟前"
    elif age_min < 24 * 60:
        age_text = f"{int(age_min / 60)} 小时前"
    else:
        age_text = f"{int(age_min / 60 / 24)} 天前"

    msg_count = session_info.get("msg_count", 0)
    filename = session_info.get("filename", "?")

    if lang == "zh":
        return (
            f"\n{CYAN_BOLD}检测到上次会话{RESET}\n"
            f"  文件: {filename}\n"
            f"  时间: {age_text}\n"
            f"  消息: {msg_count} 条\n"
            f"\n{DIM}选项见下方：↑↓ 选择，Enter 确认{RESET}"
        )
    return (
        f"\n{CYAN_BOLD}Previous session detected{RESET}\n"
        f"  File: {filename}\n"
        f"  Time: {age_text}\n"
        f"  Messages: {msg_count}\n"
        f"\n{DIM}Options below: ↑↓ to move, Enter to confirm{RESET}"
    )


def load_last_n_turns(messages: List[Dict[str, Any]], n_turns: int = DEFAULT_LOAD_TURNS) -> List[Dict[str, Any]]:
    """从 messages 中加载最近 N 轮(user+assistant 配对)

    排除 system 消息,只取 user/assistant
    """
    # 过滤掉 system,只保留 user/assistant
    conv_msgs = [m for m in messages if m.get("role") in ("user", "assistant")]
    # 每轮 = user + assistant
    turns = len(conv_msgs) // 2
    n = min(n_turns, turns)
    start = -(n * 2)  # 取最后 n*2 条
    return conv_msgs[start:]


def ask_resume_choice(asker=None, lang: str = "zh") -> Optional[str]:
    """询问用户选择 —— **统一方向键**（v2.8.15）

    三个固定选项（继续 / 新会话 / 选其他会话）。此前是裸 ``input()`` 敲
    ``[y/n/s]`` —— 与项目其余部分的方向键交互不一致，用户得先记住该敲哪个键。

    现在走统一入口 :func:`fr_cli.security.interactive.ask_choice`：
    ↑↓ 移动 + Enter 确认 + Esc 取消；非交互环境自动取消（fail-closed）。

    Args:
        asker: 可注入的选择函数（测试用）；默认走统一入口 ``ask_choice``
        lang: 界面语言

    Returns:
        str | None: 'y' / 'n' / 's'；取消 / 非交互返回 None
    """
    if asker is None:
        from fr_cli.security.interactive import ask_choice
        asker = ask_choice

    is_zh = lang != "en"
    choices = [
        (value, zh_label if is_zh else en_label)
        for value, zh_label, en_label in RESUME_CHOICES
    ]
    desc = "检测到上次会话，要继续吗？" if is_zh else "Previous session detected — resume?"
    try:
        value = asker(desc, choices, lang=lang, default_index=0)
    except (EOFError, KeyboardInterrupt):
        return None
    if value is None:
        return None
    value = str(value).strip().lower()
    return value if value in ("y", "n", "s") else None


# ANSI color shortcuts(避免循环 import)
try:
    from fr_cli.ui.ui import RESET, BOLD, DIM, CYAN
    CYAN_BOLD = f"{CYAN}{BOLD}"
except ImportError:
    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    CYAN = "\033[36m"
    CYAN_BOLD = f"{CYAN}{BOLD}"
