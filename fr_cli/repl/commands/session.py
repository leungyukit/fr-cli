"""
REPL 命令路由处理器
从 main.py 提取的所有 / 命令实现，减轻主模块负担。
"""

from fr_cli.lang.i18n import T
from fr_cli.ui.ui import (
    CYAN, RED, YELLOW, GREEN, DIM, RESET
)
from fr_cli.memory.history import save_sess, load_sess, del_sess, get_sessions
from fr_cli.memory.context import load_context, extract_recent_turns, build_context_summary, save_context
from fr_cli.memory.session import (
    list_sessions as list_auto_sessions,
    load_session as load_auto_session,
    delete_session as delete_auto_session,
)



def _cmd_save(state, parts):
    arg1 = parts[1] if len(parts) > 1 else ""
    if arg1:
        state.update_session_name(arg1)
        if save_sess(arg1, state.messages):
            print(f"{GREEN}{T('ok_sess_save', state.lang, arg1)}{RESET}")
            recent = extract_recent_turns(state.messages, 5)
            ctx = build_context_summary(recent, state.lang)
            save_context(arg1, ctx)
    return False



def _pick_session(state, ss, prompt):
    """从会话列表里挑一个 —— 统一方向键选择（v2.8.15）。

    返回选中的下标（int）；用户取消 / 非交互环境返回 None。

    ⚠️ 选项的**值**用会话名，不用序号 —— 值会直接显示在选择器里
    （"❯ 0 会话名" 会让用户以为可以敲数字），而项目已统一为"只留方向键"。
    """
    from fr_cli.security.interactive import ask_choice
    # 同名会话要能区分 —— 值重复会让回查下标串掉；
    # 而选项列表**只显示标签**（value 是内部数据），所以标签也得去重。
    used = set()
    entries = []
    for i, s in enumerate(ss):
        name = str(s.get("name") or f"会话{i}")
        label = name
        while label in used:
            label = f"{name} #{i}"
        used.add(label)
        entries.append((label, label, i))
    choices = [(v, l) for v, l, _i in entries]
    value = ask_choice(prompt, choices, state=state, default_index=0)
    if value is None:
        return None
    for v, _label, idx in entries:
        if v == value:
            return idx
    return None


def _cmd_load(state, parts):
    ss = get_sessions()
    if not ss:
        print(T("no_sess", state.lang))
        return False
    idx = _pick_session(state, ss, "选择要加载的会话:")
    if idx is None:
        print(f"{DIM}已取消。{RESET}")
        return False
    sp = T("sys_prompt", state.lang)
    ok, m, name = load_sess(idx, sp)
    if ok:
        state.messages = m
        state.update_session_name(name)
        state.context_summary = load_context(name)
        print(f"{GREEN}{T('ok_sess_load', state.lang, name)}{RESET}")
    return False



def _cmd_del(state, parts):
    ss = get_sessions()
    if not ss:
        print(T("no_sess", state.lang))
        return False
    idx = _pick_session(state, ss, "选择要删除的会话:")
    if idx is None:
        print(f"{DIM}已取消。{RESET}")
        return False
    # 删除不可逆 → 二次确认（默认停在「取消」）。
    # ⚠️ 方向键选择器默认选中第一项，没有这道确认的话**敲一次回车就会删掉会话**。
    from fr_cli.security.interactive import ask_choice
    name = ss[idx]["name"] if 0 <= idx < len(ss) else "?"
    confirmed = ask_choice(
        f"确认删除会话 [{name}]?（不可撤销）",
        [("y", "删除"), ("n", "取消")],
        state=state,
        default_index=1,
    )
    if confirmed != "y":
        print(f"{DIM}已取消。{RESET}")
        return False
    if del_sess(idx):
        print(GREEN + T("ok_sess_del", state.lang) + RESET)
    return False



def _cmd_session_list(state, parts):
    """列出所有按日期自动保存的会话"""
    sessions = list_auto_sessions()
    if not sessions:
        print(f"{DIM}暂无自动会话存档。{RESET}")
        return False
    print(f"{CYAN}自动会话列表:{RESET}")
    for s in sessions:
        print(f"  [{s['index']}] {CYAN}{s['filename']}{RESET} | 创建: {s['created_at']} | 消息: {s['msg_count']} 条")
    return False



def _cmd_session_load(state, parts):
    """加载指定索引的自动会话并继续对话"""
    arg1 = parts[1] if len(parts) > 1 else ""
    if not arg1 or not arg1.isdigit():
        print(f"{YELLOW}用法: /session_load <编号>  (先用 /session_list 查看编号){RESET}")
        return False
    idx = int(arg1)
    sp = T("sys_prompt", state.lang)
    ok, msgs, fname = load_auto_session(idx, sp)
    if ok:
        state.messages = msgs
        print(f"{GREEN}[OK] 已加载会话 [{fname}]，共 {len(msgs)} 条消息。{RESET}")
        print(f"{DIM}   后续对话将追加到当前自动会话存档中。{RESET}")
    else:
        print(f"{RED}[x] 加载失败，编号 {idx} 无效。{RESET}")
    return False



def _cmd_session_del(state, parts):
    """删除指定索引的自动会话"""
    arg1 = parts[1] if len(parts) > 1 else ""
    if not arg1 or not arg1.isdigit():
        print(f"{YELLOW}用法: /session_del <编号>{RESET}")
        return False
    idx = int(arg1)
    if delete_auto_session(idx):
        print(f"{GREEN}[OK] 已删除编号 {idx} 的会话。{RESET}")
    else:
        print(f"{RED}[x] 删除失败，编号 {idx} 无效。{RESET}")
    return False


def _cmd_new(state, parts):
    """开启新会话 —— 重置会话、生成新 UUID、重新显示启动画面"""
    from fr_cli.repl.bootstrap import print_startup_banner
    from fr_cli.lang.i18n import T

    # 1. 保存当前会话（若已有自动存档路径则已自动保存，无需额外操作）
    # 2. 重置会话状态
    state.reset_session()

    # 3. 重新载入 system prompt
    sp = T("sys_prompt", state.lang)
    state.messages = [{"role": "system", "content": sp}]

    # 4. 重新输出启动画面
    print_startup_banner(state, state.cfg)

    # 5. 通知 TUI 重绘，避免 banner 直接写屏后补全菜单渲染异常
    prompt = getattr(state, "_prompt", None)
    if prompt and hasattr(prompt, "_invalidate"):
        try:
            prompt._invalidate()
        except Exception:
            pass

    # 6. 显示当前状态摘要
    print(f"{GREEN}[OK] 已开启新会话 —— 会话已重置，重新开始。{RESET}")
    print(f"{DIM}   Session ID: {state.session_id}{RESET}")
    print(f"{DIM}   工作目录: {getattr(state.vfs, 'cwd', '未配置')}{RESET}")
    print(f"{DIM}   模型: {state.display_provider}/{state.display_model}{RESET}")
    return False


