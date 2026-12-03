"""
启动引导
- 加载系统提示词
- 历史会话后台加载
- 上下文懒加载
- 同步 MANUAL.md 到工作空间
- 打印启动画面
"""
import os
import shutil
import threading
from pathlib import Path

# 先触发路径迁移（必须在导入任何用 paths 的模块之前）
from fr_cli.conf.paths import migrate as _paths_migrate
_paths_migrate()

from fr_cli.conf.config import init_config, ConfigError
from fr_cli.lang.i18n import T
from fr_cli import __version__
from fr_cli.memory.history import load_sess
from fr_cli.memory.context import load_context
from fr_cli.core.core import AppState
from fr_cli.ui.ui import DIM, RESET


def sync_manual_to_workspace(vfs):
    """将项目根目录的 MANUAL.md 复制到工作空间，使 AI 可通过 read_file 读取"""
    if not vfs.cwd:
        return
    try:
        manual_src = Path(__file__).parent.parent / "MANUAL.md"
        if not manual_src.exists():
            return
        manual_dst = Path(vfs.cwd) / "MANUAL.md"
        if not manual_dst.exists():
            shutil.copy2(manual_src, manual_dst)
    except Exception:
        pass


def _ensure_manual_exists():
    """如果项目根目录没有 MANUAL.md，则创建一个默认版本"""
    manual_path = Path(__file__).parent.parent / "MANUAL.md"
    if manual_path.exists():
        return
    default_content = """# fr-cli 使用手册

## 快速开始

- 输入 `/help` 查看所有命令
- 输入 `/tutorial` 开始交互式教程
- 直接输入问题即可与 AI 对话

## 常用命令

- `/model <模型名>` — 切换大模型
- `/key <api_key>` — 设置 API Key
- `/dir <目录>` — 设置工作目录
- `/save <名称>` — 保存当前会话
- `/load <名称>` — 加载历史会话

## 内置 Agent

- `@local <需求>` — 本地系统操作
- `@remote <别名> <需求>` — 远程 SSH 操作
- `@db <别名> <查询>` — 数据库查询
- `@RAG <问题>` — 知识库问答
"""
    try:
        manual_path.write_text(default_content, encoding="utf-8")
    except Exception:
        pass


def load_system_prompt(state, lang: str):
    """初始化或恢复 system prompt"""
    sp = T("sys_prompt", lang)
    if not state.messages:
        state.messages = [{"role": "system", "content": sp}]
    return sp


def start_history_loader(state, sp: str):
    """后台线程加载历史会话"""
    if not state.sn:
        return
    def _load_history():
        try:
            ok, m, _ = load_sess(0, sp)
            if ok and m and (not state.messages or state.messages[0].get("role") != "system" or len(state.messages) == 1):
                state.messages = m
        except Exception:
            pass
    threading.Thread(target=_load_history, daemon=True, name="history-loader").start()


def start_context_loader(state):
    """后台线程加载上下文摘要"""
    if not state.sn:
        return
    state._context_pending = True

    def _load_context():
        try:
            state.context_summary = load_context(state.sn)
            state._context_pending = False
        except Exception:
            state._context_pending = False
    threading.Thread(target=_load_context, daemon=True, name="context-loader").start()


def print_simple_banner(state, version: str):
    """圆角框线启动画面 —— Kimi Code CLI 风格"""
    from fr_cli.ui.ui import CYAN, BOLD, DIM, RESET, MAROON, get_display_width

    inner_width = 110  # 内容区宽度（不含左右框线）

    def _pad(text: str, width: int) -> str:
        w = get_display_width(text)
        return text + " " * max(width - w, 0)

    # 信息准备
    model = f"{state.display_provider}/{state.display_model}" if state.cfg.get("provider") else "未配置"
    allowed_dirs = state.cfg.get("allowed_dirs", [])
    directory = allowed_dirs[0] if allowed_dirs else "未配置"
    cwd = getattr(state.vfs, "cwd", None) or directory
    session_id = getattr(state, "session_id", None) or "全新"

    # 框线
    top = "╭" + "─" * inner_width + "╮"
    bot = "╰" + "─" * inner_width + "╯"
    empty = "│" + " " * inner_width + "│"

    # Logo + 标题
    title = f"   {MAROON}▐▀▀▀▀▀▀▌{RESET}  {CYAN}{BOLD}凡人打字机{RESET}  {DIM}fr-cli v{version}{RESET}"
    # subtitle 区分:首次(start_wizard_done=False)提示 /start,否则 /help
    start_done = state.cfg.get("start_wizard_done", False)
    if start_done:
        subtitle = f"   {MAROON}▐██████▌{RESET}  {DIM}Send /help for help information{RESET}"
    else:
        subtitle = f"   {MAROON}▐██████▌{RESET}  {DIM}首次使用? 输 {CYAN}/start{RESET}{DIM} 跑 5 步快速开始向导{RESET}"

    # 信息行
    dir_line = f"  Directory: {cwd}"
    sess_line = f"  Session:   {session_id}"
    model_line = f"  Model:     {model}"

    print()
    print(top)
    print(empty)
    print("│" + _pad(title, inner_width) + "│")
    print("│" + _pad(subtitle, inner_width) + "│")
    print(empty)
    print("│" + _pad(dir_line, inner_width) + "│")
    print("│" + _pad(sess_line, inner_width) + "│")
    print("│" + _pad(model_line, inner_width) + "│")
    print(empty)
    print(bot)
    print()


def print_onboarding_card(state, cfg):
    """首次启动的"快速上手"卡片（v2.8.7 UX）

    只在**第一次**进入交互式 REPL 时打印一次，之后不再打扰。
    卡片内容是"怎么用"而不是"有什么命令" —— 命令清单交给 /help。

    Args:
        state: AppState
        cfg: 配置字典（用于读取/写入"是否已看过"标志）

    Returns:
        bool: 是否打印了卡片
    """
    if cfg.get("onboarding_card_shown"):
        return False

    from fr_cli.ui.ui import CYAN, BOLD, DIM, GREEN, RESET, get_display_width

    rows = [
        ("/help", "全部命令清单"),
        ("/start", "5 步快速开始向导"),
        ("@local", "召唤本地 Agent（@也能补全文件路径）"),
        ("!ls -la", "直接执行 shell 命令"),
        ("Shift+Enter", "生成途中追加指令（转向本轮，需终端支持）"),
        ("Ctrl+S", "同上，终端不支持修饰键时用这个"),
        ("Ctrl+O", "展开被折叠的长内容"),
        ("Ctrl+E / R / U", "编辑 / 重试 / 撤销上一轮"),
        ("示例", "@local 帮我总结 README.md"),
    ]

    def _pad(text: str, width: int) -> str:
        return text + " " * max(width - get_display_width(text), 0)

    def _trunc(text: str, width: int) -> str:
        """按显示宽度截断（超长时以 … 结尾），保证框线不被撑破"""
        if get_display_width(text) <= width:
            return text
        out = ""
        used = 0
        for ch in text:
            w = get_display_width(ch)
            if used + w > width - 1:
                break
            out += ch
            used += w
        return out + "…"

    # 框线总宽 = 终端宽 - 2（留 1 列边距），夹在 [44, 72]
    try:
        import shutil
        term_w = shutil.get_terminal_size(fallback=(80, 24)).columns
    except Exception:
        term_w = 80
    max_total = max(44, min(term_w - 2, 72))

    key_w = max(get_display_width(k) for k, _ in rows) + 2
    desc_w = max(get_display_width(d) for _, d in rows) + 2
    # 内部宽度 = 2(左边距) + key 列 + desc 列；总宽 = 内部宽度 + 2(左右框线)
    inner_w = 2 + key_w + desc_w
    if inner_w + 2 > max_total:
        desc_w = max(14, desc_w - (inner_w + 2 - max_total))
        inner_w = 2 + key_w + desc_w

    # 顶边：╭ + 标题头 + 补齐的 ─ ；底边：╰ + 等宽 ─ ；两者与内容行等宽
    head = "─ 快速上手 "
    top = "╭" + head + "─" * max(0, inner_w - get_display_width(head)) + "╮"
    bot = "╰" + "─" * inner_w + "╯"

    print()
    print(f"{CYAN}{top}{RESET}")
    for key, desc in rows:
        line = (
            f"│  {GREEN}{BOLD}{_pad(_trunc(key, key_w), key_w)}{RESET}"
            f"{DIM}{_pad(_trunc(desc, desc_w), desc_w)}{RESET}│"
        )
        print(line)
    print(f"{CYAN}{bot}{RESET}")
    print(f"{DIM}  随时输入 /help 查看更多{RESET}")
    print()

    # 标记已看过（失败不影响使用）
    # 用合并式保存：绝不能因为"只想置一个标志"就整份覆盖用户配置
    try:
        cfg["onboarding_card_shown"] = True
        from fr_cli.conf.config import save_config_merge
        save_config_merge({"onboarding_card_shown": True})
    except Exception:
        pass
    return True


def print_startup_banner(state, cfg):
    """打印启动画面 —— 信息框 + 首次启动的快速上手卡片

    ⚠️ 启动画面**不含任何角色形象**：韩立 ASCII 画像已随
       ``fr_cli/ui/hanli.py`` 与素材一起移除（v2.8.14）。
    """
    # 信息框(模型 / 目录 / 会话)
    print_simple_banner(state, __version__)

    # v2.8.7(UX)：首次启动的快速上手卡片（只出现一次）
    try:
        print_onboarding_card(state, cfg)
    except Exception:
        pass


def _autostart_background_services(state, cfg):
    """v2.5+: 启动时自动拉起后台服务(MasterAgent / Gatekeeper / Hermes)。

    - MasterAgent: 通过 toggle() 启用(若已 enabled 则跳过)
    - Gatekeeper / Hermes: 启动独立守护进程(若已在运行则跳过)

    任意一项启动失败都不阻塞主流程,仅打印提示。
    """
    # 用户偏好:autostart_on_launch=False 时只启用 MasterAgent,不拉起守护进程
    autostart_daemons = cfg.get("autostart_on_launch", True)

    # 1. MasterAgent
    try:
        if not state.master_agent.is_enabled():
            state.master_agent.toggle(True)
            print(f"  {DIM}[OK] MasterAgent 已启用{RESET}")
    except Exception as e:
        print(f"  {DIM}[!] MasterAgent 启用失败: {e}{RESET}")

    if not autostart_daemons:
        return

    # 2. Hermes 独立守护进程
    try:
        from fr_cli.agent.hermes_manager import HermesManager
        mgr = HermesManager()
        if not mgr.is_running():
            res = mgr.start(port=8765, host="127.0.0.1", lang=state.lang)
            if res.ok:
                print(f"  {DIM}[OK] Hermes 守护进程: {res.data}{RESET}")
            else:
                print(f"  {DIM}[!] Hermes 启动失败: {res.error}{RESET}")
    except Exception as e:
        print(f"  {DIM}[!] Hermes 启动异常: {e}{RESET}")

    # 3. Gatekeeper 守护进程
    try:
        if not state.gatekeeper.is_running():
            # 同步当前 cron 配置后启动
            state._sync_gatekeeper_config()
            res = state.gatekeeper.start()
            if res.ok:
                print(f"  {DIM}[OK] Gatekeeper 守护进程: {res.data}{RESET}")
            else:
                print(f"  {DIM}[!] Gatekeeper 启动失败: {res.error}{RESET}")
    except Exception as e:
        print(f"  {DIM}[!] Gatekeeper 启动异常: {e}{RESET}")


def bootstrap(show_banner: bool = True, non_interactive: bool = False):
    """启动引导主入口：返回 (cfg, state)

    Args:
        show_banner: False 时跳过启动画面（用于批处理 / 非交互模式）
        non_interactive: True 时整个进程按**非交互**对待（批处理模式）。

    ⚠️ 启动画面**不含角色形象** —— 韩立 ASCII 画像已彻底移除（v2.8.14）。
    """
    # 批处理模式：整个进程都是非交互的 —— 必须在建 AppState **之前**置位。
    # 否则引导阶段还会试图问用户：
    #   - 首次运行的模型向导（init_config 看 batch_mode 决定要不要弹）
    #   - 梦境整理的空闲看门狗（没有"用户在不在"这回事，后台线程抢 LLM
    #     也毫无意义）
    # 置位语义与 repl/batch.py 一致：用户自己设过就不覆盖。
    if non_interactive and "FR_CLI_NON_INTERACTIVE" not in os.environ:
        os.environ["FR_CLI_NON_INTERACTIVE"] = "1"

    # v3.0+:app.starting 事件
    try:
        from fr_cli.core.events import dispatch_event, V2Events
        dispatch_event(V2Events.APP_STARTING, data={"show_banner": show_banner}, source="bootstrap")
    except Exception:
        pass

    try:
        cfg = init_config()
    except ConfigError:
        from fr_cli.ui.ui import RED, RESET
        print(f"{RED}配置初始化失败，退出。{RESET}")
        return None, None
    state = AppState(cfg)
    # 确保 MANUAL.md 存在(不存在则创建默认版), 再同步到工作空间
    _ensure_manual_exists()
    sync_manual_to_workspace(state.vfs)
    sp = load_system_prompt(state, cfg.get("lang", "zh"))
    start_history_loader(state, sp)
    start_context_loader(state)

    # v2.5+: 自动启动后台服务(批处理模式跳过)
    if show_banner:  # 只有交互式 REPL 才拉起后台服务
        _autostart_background_services(state, cfg)

    if show_banner:
        # v2.8.14:启动画面只保留信息框 —— 韩立 ASCII 画像已彻底移除
        # （模块 fr_cli/ui/hanli.py 与 assets/hanli_* 素材一并删除）。
        print_startup_banner(state, cfg)
        # 启动横幅显示完后,若使用了 backup 模型,在下方追加一行提示
        if getattr(state, '_fallback_notice', None):
            from fr_cli.ui.ui import YELLOW, RESET
            print(f"  {YELLOW}[!] {state._fallback_notice}{RESET}")
            print()

        # v2.8.14: 启动时自动检测 PyPI 新版本
        # —— 已是最新版本时**完全静默**（用户明确要求）；有新版才问一句
        # "现在更新？"，用户选「立即更新」才真的升。
        # 放在横幅之后：这个检查会开一个独立的方向键选择器
        # （此时 REPL 的主 prompt 还没建），横幅先出来体验更顺。
        # 批处理 / -q 模式走不到这里 —— show_banner=False，自然不提示。
        try:
            from fr_cli.core.update_check import maybe_prompt_update
            maybe_prompt_update(state, cfg)
        except Exception:
            pass  # 更新检测绝不影响启动

    # v3.0+:app.started 事件
    try:
        from fr_cli.core.events import dispatch_event, V2Events
        dispatch_event(
            V2Events.APP_STARTED,
            data={
                "provider": cfg.get("provider"),
                "model": cfg.get("model"),
                "session": getattr(state, "sn", None),
                "interactive": show_banner,
            },
            source="bootstrap",
        )
    except Exception:
        pass

    return cfg, state
