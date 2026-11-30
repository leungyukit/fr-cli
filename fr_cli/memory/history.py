"""
会话会话管理引擎
负责对话历史的本地保存、加载、删除与 Markdown 导出
"""
import os
from fr_cli.conf.paths import SESSIONS_MANUAL_DIR
from datetime import datetime
from fr_cli.lang.i18n import T
from fr_cli.ui.ui import RED, YELLOW, RESET, print_styled
from fr_cli.core.store import JsonStore

HIST_DIR = SESSIONS_MANUAL_DIR  # from fr_cli.conf.paths


def _normalize_msgs(msgs):
    """把待保存的消息列表归一成 list —— 绝不把 null 写进会话文件。

    历史坑(v2.8.15 修)：调用方（原生 function calling / MasterAgent / workflow /
    plan / swarm 这些**不传 msgs** 的路径）可能传进来 None，save_sess 直接落盘成
    ``"msgs": null``。下次启动 load_sess 读到 null 再 ``.insert()`` 就抛
    ``'NoneType' object has no attribute 'insert'`` —— 表现为"一启动就报这个错"。
    """
    if isinstance(msgs, list):
        return msgs
    if msgs is None:
        return []
    try:
        return list(msgs)
    except Exception:
        return []

def init_history():
    """确保历史目录存在"""
    HIST_DIR.mkdir(parents=True, exist_ok=True)

def _fpath(name):
    return HIST_DIR / f"{name}.json"

def get_sessions():
    """获取所有会话列表"""
    init_history()
    sess = []
    for f in sorted(HIST_DIR.glob("sess_*.json"), key=os.path.getmtime, reverse=True):
        try:
            data = JsonStore(f, default=dict).read()
            sess.append({"file": f.name, "name": data.get("name", f.stem)})
        except Exception:
            pass
    return sess

def save_sess(name, msgs):
    """保存当前对话到会话石"""
    init_history()
    safe_name = "".join(c for c in name if c.isalnum() or c in ('_', '-'))
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    fname = f"sess_{ts}_{safe_name}"
    fp = _fpath(fname)
    try:
        JsonStore(fp, default=dict).write(
            {"name": name, "ts": ts, "msgs": _normalize_msgs(msgs)}
        )
        return True
    except Exception as e:
        print_styled(f"{RED}[!] 会话保存失败: {fname} — {e}{RESET}")
        return False


def load_sess(index, sp):
    """从会话石中加载指定索引的会话"""
    ss = get_sessions()
    if not ss or index >= len(ss): return False, None, None
    fp = HIST_DIR / ss[index]["file"]
    try:
        data = JsonStore(fp, default=dict).read()
    except Exception as e:
        # 过去这里只有一句裸的 str(e)，用户看到的是"'NoneType' object has no
        # attribute 'insert'"这种没有上下文的裸消息（v2.8.15 补上下文）。
        print_styled(f"{YELLOW}[!] 会话文件读取失败: {fp.name} — {e}{RESET}")
        return False, None, None

    # msgs 可能是 null / 非 list（历史损坏文件）—— 归一成 list，
    # 别让后面的 .insert() 在用户启动时炸掉。
    msgs = data.get("msgs")
    if not isinstance(msgs, list):
        msgs = []
    try:
        # 强制覆盖第一条为最新的系统提示词
        if msgs and isinstance(msgs[0], dict) and msgs[0].get("role") == "system":
            msgs[0]["content"] = sp
        else:
            msgs.insert(0, {"role": "system", "content": sp})
    except Exception as e:
        print_styled(f"{YELLOW}[!] 会话内容损坏，已跳过: {fp.name} — {e}{RESET}")
        return False, None, None
    return True, msgs, data.get("name")

def del_sess(index):
    """删除一段会话"""
    ss = get_sessions()
    if not ss or index >= len(ss): return
    fp = HIST_DIR / ss[index]["file"]
    try:
        JsonStore(fp).delete()
        return True
    except Exception:
        return False

def export_md(msgs, lang, out_dir=None):
    """将当前会话导出为 Markdown 文件
    :param out_dir: 用户设定的工作目录，若提供且存在则保存到该目录，否则保存到当前运行目录
    """
    if not msgs: return False, T("empty", lang)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    fname = f"glm_export_{ts}.md"
    try:
        target_dir = out_dir if out_dir and os.path.isdir(out_dir) else "."
        fpath = os.path.join(target_dir, fname)
        with open(fpath, 'w', encoding='utf-8') as f:
            for m in msgs:
                role = m.get("role", "unknown")
                content = m.get("content", "")
                if role == "system": continue
                tag = "### 用户" if role == "user" else "### AI"
                f.write(f"{tag}\n\n{content}\n\n---\n\n")
        return True, fpath
    except Exception as e: return False, str(e)
