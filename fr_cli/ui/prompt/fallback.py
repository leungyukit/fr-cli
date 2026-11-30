"""
fr-cli TUI 降级方案 —— 非 TTY 环境（HTTP 服务 / CI / pipe）

行为：
- 用户输入 / → 打印分类命令列表（替代 TUI 弹窗）
- 用户输入 /xxx → 如果是已知命令，照常返回让 main 路由处理
- Y/n 确认在非交互环境下默认拒绝
"""
import os
from typing import Optional

from fr_cli.ui.prompt.status import StatusState


class FallbackPrompt:
    """非 TTY 环境的 fallback（HTTP 服务 / CI）

    在 fallback 模式下：
    - 用户输入 `/`→ 打印分类命令列表（替代 TUI 弹窗）
    - 用户输入 `/xxx`→ 如果是已知命令，照常返回让 main 路由处理
    """

    def __init__(self, state):
        self.state = state
        self.status = StatusState()

    def get_input(self, prefix_hint: str = "") -> Optional[str]:
        try:
            if prefix_hint:
                print(prefix_hint)
            line = input().strip()
            # 用户只输入 `/`→ 触发分类命令列表
            if line == "/":
                self._print_command_categories()
                # 让用户重新输入
                return self.get_input()
            return line
        except (EOFError, KeyboardInterrupt):
            return None

    def _print_command_categories(self):
        """打印分类命令列表（fallback 模式专属）"""
        from fr_cli.command.registry import get_registry
        from fr_cli.ui.prompt.completer import FanRenCompleter
        tools = get_registry().get_tools()
        completer = FanRenCompleter(lambda: [], lambda: [])
        # 按 cat 分组：每个工具的主名 + aliases 都展示
        categorized = {}
        seen = set()
        for t in tools:
            cat = completer._categorize(t["name"])
            for alias in [t["name"]] + t["aliases"]:
                # 去掉前缀 /，加 / 显示
                cmd = alias.lstrip("/")
                key = (cat, cmd)
                if key in seen:
                    continue
                seen.add(key)
                categorized.setdefault(cat, []).append((cmd, t.get("description", "")))
        print()
        print("命令列表")
        for cat in sorted(categorized.keys()):
            print(f"\n[{cat}]")
            for cmd, desc in sorted(categorized[cat]):
                example = FanRenCompleter.COMMAND_EXAMPLES.get(cmd, "")
                print(f"  /{cmd} | {desc} | {example}")
        print()
        print("提示: 直接输入 /xxx 回车执行  |  输入 /exit 退出")

    def confirm(self, prompt_text: str, default: bool = True) -> bool:
        """是/否确认 —— **统一方向键**（v2.8.15）

        与 TUI 版 :meth:`FanRenPrompt.confirm` **同名同参**。走统一入口
        ``ask_choice``：↑↓ 移动 + Enter 确认 + Esc 取消。

        ⚠️ 非交互环境**不读 stdin** —— 既没有方向键可按，也不该阻塞终端
        （批处理 / HTTP 服务 / bot 场景）。拿不到选择就按**拒绝**处理
        （fail-closed）。
        """
        if os.environ.get("FR_CLI_NON_INTERACTIVE"):
            return False

        from fr_cli.security.interactive import ask_choice

        lang = getattr(self.state, "lang", "zh")
        yes_label = "是" if lang == "zh" else "Yes"
        no_label = "否" if lang == "zh" else "No"
        value = ask_choice(
            prompt_text,
            [("y", yes_label), ("n", no_label)],
            lang=lang,
            default_index=0 if default else 1,
        )
        # 取消（None）→ False，fail-closed
        return str(value or "").strip().lower() in ("y", "yes")

    def select_choice(self, title: str, choices, desc: str = "",
                      default_index: int = 0) -> Optional[str]:
        """通用选项选择（v2.8.15）—— fallback 环境一律**取消**。

        与 TUI 版 :meth:`FanRenPrompt.select_choice` **同名同参**，调用方
        不用关心当前是 TUI 还是 fallback：交互统一在入口处完成分流。

        ⚠️ 这里**不读 stdin**：项目已统一为"只留方向键"，非交互环境既没有
        方向键可按，也不该阻塞终端（批处理 / HTTP 服务 / bot 场景）。
        返回 None 表示"取消"，调用方按拒绝处理（fail-closed）。

        为什么**没有**"有 TTY 就另开一个会话"的分支？
        fallback 的触发条件是「非 TTY」**或**「prompt_toolkit 不可用」
        （见 ``create_prompt``）—— 后者意味着压根开不了方向键会话。
        真要在 TTY 上交互，走的是 ``security.interactive.ask_choice``
        的第 3 档（独立开会话），那需要 prompt_toolkit 可用。
        """
        if not choices:
            return None
        if os.environ.get("FR_CLI_NON_INTERACTIVE"):
            return None
        return None

    def set_busy(self, busy: bool):
        pass

    def refresh(self):
        """请求重绘 —— fallback 没有实时面板，空实现（与 TUI 同名同参）。"""
        pass

    def update_status(self, **kwargs):
        for k, v in kwargs.items():
            if hasattr(self.status, k):
                setattr(self.status, k, v)
