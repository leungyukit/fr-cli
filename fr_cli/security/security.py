"""
四阶安全确认引擎

v2.4.4 行为变更：
- `auto_confirm_forever` 从单一 bool 拆为 `auto_confirm` 字典，按 sec_* 类别独立放行
  （如只对 sec_read 永久放行，不会顺带放过 sec_write/sec_exec）
- 新增 `clear_all_auto_confirm()` 全局撤销（供 /unconfirm 命令使用）
"""
import os
import threading
from fr_cli.ui.ui import RED, BOLD, YELLOW, DIM, RESET, print_styled
from fr_cli.lang.i18n import T
from fr_cli.conf.config import save_config


def _ask_choice(desc, choices, lang: str = "zh", default_index: int = 0):
    """薄封装：统一的方向键选择入口。

    单独包一层是为了让测试可以 patch ``fr_cli.security.security._ask_choice``
    来模拟用户选择，而不必真的去驱动终端。
    """
    from fr_cli.security.interactive import ask_choice
    return ask_choice(desc, choices, lang=lang, default_index=default_index)

#: 安全确认的**全局互斥锁**（v2.8.7 P2-3）。
#:
#: 并行工具调用（【并行调用】标记路径 / 原生 function calling 多 tool_calls）
#: 会在多个线程里同时走到这里。若不串行化，两个线程会同时 ``input()`` ——
#: 终端输入被抢走，**用户回答的 Y/A/F/N 可能落到另一个工具上**
#: （"允许读文件"被当成"允许执行命令"），这是安全问题，不只是显示问题。
#:
#: 用 RLock 而非 Lock：同一个工具内部再触发一次确认时不能自锁死。
_CONFIRM_LOCK = threading.RLock()


def clear_all_auto_confirm(config):
    """清除所有 sec_* 的永久放行设置（/unconfirm 入口）。"""
    if "auto_confirm" in config:
        del config["auto_confirm"]
    # 兼容旧字段
    if "auto_confirm_forever" in config:
        del config["auto_confirm_forever"]
    save_config(config)


def confirm_lock():
    """全局确认锁 —— 同一时刻只允许一个确认问句。

    并行工具调用（【并行调用】标记路径 / 原生 function calling 多 tool_calls）
    会在多个线程里同时走到确认。用户的答案若落到另一个工具上
    （"允许装包"被当成"允许执行命令"），这是安全问题，不只是显示问题。

    「是/否」型确认（``security/interactive.py::ask_yes_no``）也用这把锁 ——
    两套确认通道并存，必须共用一把，否则仍会串台。

    Returns:
        上下文管理器（RLock）
    """
    return _CONFIRM_LOCK


def ask(k, d, l, fconfirm, sconfirm, config):
    """
    安全询问逻辑
    :param k: 操作类型键名 (如 sec_read, sec_exec)
    :param d: 具体操作描述 (如文件名或命令)
    :param l: 当前语言
    :param fconfirm: 永久放行状态（v2.4.4 起为 dict，按 sec_* 类别；旧版 bool 自动迁移）
    :param sconfirm: 本次会话放行状态（dict 或 bool）
    :param config: 配置字典对象 (用于持久化永久放行状态)
    :return: tuple (是否放行:bool, 更新后的sconfirm, 更新后的fconfirm)
    注：security 返回的是内部状态三元组，不适用 Result 成功/失败语义，保持元组以兼容现有调用方。
    """
    # 批量确认模式（用于脚本/自动化场景）
    if os.environ.get("FR_CLI_BATCH_CONFIRM") == "1":
        return True, sconfirm, fconfirm

    # 兼容旧版 fconfirm = bool 的情况
    fconfirm = _migrate_fconfirm(fconfirm)
    sconfirm = _migrate_sconfirm(sconfirm)

    # 如果当前 sec_* 类别已永久放行，直接放行
    if fconfirm.get(k, False):
        return True, sconfirm, fconfirm
    # 本次会话放行状态（仅对当前 sec_* 类别生效）
    if isinstance(sconfirm, dict) and sconfirm.get(k, False):
        return True, sconfirm, fconfirm
    # 旧版 sconfirm = True（全类别放行）—— 保留兼容
    if sconfirm is True:
        return True, sconfirm, fconfirm

    # 非交互环境（如 Agent HTTP 服务、CI）默认拒绝，避免阻塞或崩溃
    if os.environ.get("FR_CLI_NON_INTERACTIVE"):
        return False, sconfirm, fconfirm

    # ReAct 工具执行跑在 prompt_toolkit patch_stdout 代理里(queue.py), 裸 print
    # 打色会把 ESC 替换成 '?' 泄漏 ?[91m 乱码; 统一走 print_styled(色关自动剥序列)
    #
    # 整段提示 + 读输入放进全局锁 —— 并行工具调用时**同一时刻只会有一个确认问句**,
    # 用户的 Y/A/F/N 不会串到别的工具上（见 _CONFIRM_LOCK 注释）。
    with _CONFIRM_LOCK:
        # v2.8.7：后台线程发起确认时**不能**用裸 input() ——
        # 主线程的 prompt_toolkit 正占着 stdin（raw 模式），两边抢同一个 fd：
        # 用户敲的 Y/A/F/N 全被输入框吞掉，input() 永远等不到 → 终端假死。
        # 改由主线程代读，答案经确认中转站送回（详见 security/interactive.py）。
        #
        # ⚠️ 顺序很关键：**先注册请求，再打印提示**。
        # 用户看到提示就可能立刻敲答案 —— 若先打印后注册，主线程读到的答案
        # 会早于请求注册，答案被当成普通聊天消息丢掉，确认永远等不到
        # （终端表现为"敲了 Y 毫无反应"，比假死更难查）。
        use_broker = _use_confirm_broker()
        pending = _register_confirm(k, d, _confirm_choices(l)) if use_broker else None
        if pending is None:
            # 中转站此刻不可用（未启用 / 注册失败）→ 落回裸 input() 路径
            use_broker = False

        print_styled(f"\n{RED}{BOLD}{T('sec_title', l)}{RESET}")
        print_styled(f"{YELLOW}  >> {T(k, l)}: {d}{RESET}")

        if use_broker:
            # broker 模式（TUI）：选项由**输入区下方的选择器**渲染（带 ❯ 当前项标记
            # 与「↑↓ 选择 · Enter 确认」提示）。这里再打印一份旧的 "[Y]仅此 [A]本轮…"
            # 只会让人分不清哪份才是能操作的 —— 所以不再重复打印选项，只留一行指路。
            print_styled(f"  {DIM}↳ 选项见输入框下方：↑↓ 选择，Enter 确认{RESET}")
            c = _wait_confirm(pending)
            if c is None:
                # 超时 / 取消 / 中转站被关闭 —— 按"拒绝"处理（fail-closed）
                return False, sconfirm, fconfirm
            decision = _resolve_answer(c, k, sconfirm, fconfirm, config)
            if decision is None:
                # 答案无法识别 → 按"拒绝"处理（fail-closed）。
                #
                # ⚠️ 这里**不能**像以前那样"重新提示一次"：等待句柄是一次性的
                # （threading.Event 一旦置位就再也等不到新答案），再 wait 会
                # **立刻返回同一个答案** → 死循环，REPL 永久卡死。
                #
                # 正常路径也到不了这里：选项只有 y/a/f/n 四个，方向键选择器
                # 投递的永远是选项值；文本通道 deliver_if_confirm 只放行
                # VALID_ANSWERS。走到这里说明有异常投递 —— 拒绝比死循环安全。
                return False, sconfirm, fconfirm
            return decision

        # 主线程 / 非交互 —— v2.8.15：统一走 ask_choice（方向键选择）。
        #
        # 此前这里是**裸 input() 敲 Y/A/F/N**，与后台线程的方向键选择器是两套
        # 操作方式 —— 同一件事，用户得先记住该敲哪个键。现在统一成方向键：
        #   * 主线程 + 有 REPL 会话 → 复用主会话弹方向键选择器
        #   * 无方向键可按的环境（批处理 / HTTP / bot）→ 自动拒绝（fail-closed）
        #
        # 默认项选"拒绝"（index 3）：高危操作不该默认放行。
        c = _ask_choice(
            f"{T(k, l)}: {d}",
            _confirm_choices(l),
            lang=l,
            default_index=3,
        )
        decision = _resolve_answer(c, k, sconfirm, fconfirm, config)
        if decision is None:
            # 取消（Esc / Ctrl+C / 非交互）—— 按"拒绝"处理（fail-closed）
            return False, sconfirm, fconfirm
        return decision


def _use_confirm_broker() -> bool:
    """本次确认是否走「主线程代读」通道。

    判定口径收口在 ``security/interactive.py::broker_usable``（单一真相源）——
    「是/否」型确认（``ask_yes_no``）用的是同一套判定。
    """
    try:
        from fr_cli.security.interactive import broker_usable
        return broker_usable()
    except Exception:
        return False


def _confirm_choices(l):
    """四阶确认的可选项 [(value, label), ...] —— 供方向键选择器渲染。"""
    return [
        ("y", T("sec_choice_y", l)),
        ("a", T("sec_choice_a", l)),
        ("f", T("sec_choice_f", l)),
        ("n", T("sec_choice_n", l)),
    ]


def _register_confirm(k, d, choices=None):
    """向中转站**注册**一次确认请求（不等待）。

    必须在打印确认提示**之前**调用 —— 否则用户可能在我们注册之前就做了
    选择（选择会早于注册到达 → 被当成聊天消息丢掉，确认永远等不到）。

    Args:
        choices: 可选项 [(value, label), ...]；给了就走方向键选择模式

    Returns:
        PendingConfirm | None: None 表示中转站不可用（调用方回落裸 input()）
    """
    try:
        from fr_cli.security.interactive import BROKER
        return BROKER.register(k, d, choices)
    except Exception:
        return None


def _wait_confirm(pending, timeout=None):
    """等待已注册的确认请求返回答案（阻塞）。

    Returns:
        str | None: 答案；超时 / 取消返回 None（调用方按拒绝处理）
    """
    try:
        from fr_cli.security.interactive import BROKER, DEFAULT_TIMEOUT
        return BROKER.wait_for(pending, timeout if timeout is not None else DEFAULT_TIMEOUT)
    except Exception:
        return None


def _resolve_answer(c, k, sconfirm, fconfirm, config):
    """把一次 Y/A/F/N 输入落成放行决策。

    Returns:
        tuple | None: (是否放行, sconfirm, fconfirm)；``None`` 表示输入无法识别，
                      调用方应重新提示。
    """
    c = (c or "").strip().lower()
    if c in ('y', 'yes'):
        return True, sconfirm, fconfirm
    elif c == 'a':
        # 仅对当前 sec_* 类别标记本次会话放行
        sconfirm[k] = True
        return True, sconfirm, fconfirm
    elif c == 'f':
        # 仅对当前 sec_* 类别永久放行（v2.4.4 关键修复：不波及其他类别）
        sconfirm[k] = True
        fconfirm[k] = True
        config["auto_confirm"] = dict(fconfirm)
        # 兼容清理：如果旧版 bool 字段存在且为 True，但新版 dict 已细粒度化，删除旧字段
        if "auto_confirm_forever" in config:
            del config["auto_confirm_forever"]
        save_config(config)
        return True, sconfirm, fconfirm
    elif c in ('n', 'no', ''):
        return False, sconfirm, fconfirm
    return None


def _migrate_fconfirm(fconfirm):
    """把旧版 fconfirm = bool 迁移为 v2.4.4 的 dict 形式。

    - bool True → {"sec_read": True, "sec_write": True, "sec_exec": True, ...所有已知 sec_*}
      （保守策略：旧版一键放行所有类别，迁移时维持语义）
    - bool False → {}
    - dict → 原样返回
    """
    if isinstance(fconfirm, dict):
        return fconfirm
    if fconfirm is True:
        # 列出所有已知 sec_* 类别，迁移时全部置 True 维持旧语义
        # 类别表与 fr_cli/lang/translations/*.py 中 help_detail_security 保持一致
        return {
            "sec_read": True,
            "sec_write": True,
            "sec_exec": True,
            "sec_set_key": True,
            "sec_set_model": True,
            "sec_set_limit": True,
            "sec_set_lang": True,
            "sec_set_alias": True,
            "sec_mcp_call": True,
            "sec_read_mail": True,
            "sec_open_file": True,
            "sec_launch_app": True,
            "sec_create_agent": True,
            "sec_update": True,
            "sec_m365_config": True,
            "sec_mount": True,
            "sec_gen_img": True,
            "sec_send_mail": True,
            "sec_fetch_web": True,
            "sec_upload_disk": True,
            "sec_download_disk": True,
            "sec_shell": True,
        }
    return {}


def _migrate_sconfirm(sconfirm):
    """把旧版 sconfirm = bool 迁移为 dict 形式（仅本次会话，不持久化）。"""
    if isinstance(sconfirm, dict):
        return sconfirm
    if sconfirm is True:
        return _migrate_fconfirm(True)
    return {}
