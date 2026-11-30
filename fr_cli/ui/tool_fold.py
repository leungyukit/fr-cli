"""
工具调用折叠 —— 别让工具参数刷屏

背景
----
AI 回答里带工具调用时，调用参数会被**原样打印**到终端::

    【调用：write_file({"path": "output/x.md", "content": "# 标题\\n\\n整篇文档..."})】

问题：JSON 里的换行是**转义**过的（``\\n``），整个标记是**一行** ——
所以基于行数的折叠（``ui/markdown_stream.py`` 的 60 行阈值）根本不触发，
一篇几 KB 的文档就这样铺满屏幕，把输入区顶出视野。

对策
----
渲染层识别工具调用标记，超过阈值就换成一行摘要，原文登记到
``fr_cli/core/collapse.py``（REPL 里 Ctrl+O 可原样展开）。

支持的形态
=====================  ==========================================
形态                     说明
=====================  ==========================================
``【调用：t({...})】``    结构化调用（fr-cli 的规范格式）
``【并行调用：...】``     并行调用
``【命令：/cmd ...】``   命令调用
``{"tool":..,"params"..}``  裸 JSON 工具调用（整行）
=====================  ==========================================

诚实边界
--------
* **只折叠显示**，不改 AI 原文 —— 工具执行与上下文回填走的仍是原始文本，
  折叠只是"不让屏幕炸掉"，不影响语义。
* 折叠阈值以下**照常显示** —— 短调用（``【调用：ls({})】``）不该被藏起来。
* 代码块（````` `` 围栏）里的内容**不折叠**：模型显式要求展示代码。
* 摘要里的参数只挑一个"最能说明在干什么"的键；完整参数在 Ctrl+O 里。
"""

from __future__ import annotations

import json
from typing import List, NamedTuple, Optional, Tuple

from fr_cli.core.tool_protocol import normalize_tool_call, parse_tool_args

__all__ = [
    "FOLD_MIN_CHARS",
    "MARKER_PREFIXES",
    "ToolMarker",
    "build_summary",
    "detect_json_tool_call",
    "find_tool_markers",
    "human_size",
    "register_tool_fold",
    "summary_text",
]


#: 超过这么多字符的工具调用才折叠（短的照常显示，免得把正常调用藏起来）
FOLD_MIN_CHARS = 120

#: 参与折叠的标记前缀
MARKER_PREFIXES = ("【调用：", "【并行调用：", "【命令：")

#: 摘要里优先展示的参数键 —— 挑最能说明"在干什么"的那个
_KEY_PARAMS = (
    "path", "file_path", "filename", "file", "query", "command",
    "cmd", "url", "name", "target", "pattern", "subject", "title",
)

#: 裸 JSON 工具调用必须同时具备的键（避免把普通 JSON 答案误判成工具调用）
_NAME_KEYS = ("tool", "tool_name", "name")
_ARG_KEYS = ("params", "arguments", "parameters")


class ToolMarker(NamedTuple):
    """一个工具调用标记在文本中的位置与内容"""

    start: int      # 起始下标（含）
    end: int        # 结束下标（含）
    kind: str       # call / parallel / command
    name: str       # 工具名（并行时是逗号分隔的多个）
    args: str       # 参数原文
    raw: str        # 标记原文（含标记头尾）


# ------------------------------------------------------------------
# 文本扫描
# ------------------------------------------------------------------

def _scan_balanced_paren(text: str, open_idx: int) -> int:
    """从 ``open_idx`` 处的 ``(`` 开始，返回匹配 ``)`` 的下标；找不到返回 -1。

    字符串字面量内部的括号不计数 —— 与
    ``fr_cli.core.tool_protocol.extract_marker_calls`` 同口径（两边必须一致，
    否则"显示时认得出、执行时认不出"）。
    """
    depth = 1
    j = open_idx + 1
    in_string = False
    escape = False
    n = len(text)
    while j < n:
        ch = text[j]
        if escape:
            escape = False
        elif ch == "\\":
            escape = True
        elif ch == '"':
            in_string = not in_string
        elif not in_string:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    return j
        j += 1
    return -1


def _find_call_marker(text: str, start: int) -> Optional[ToolMarker]:
    """解析 ``【调用：name({...})】``"""
    paren = text.find("(", start)
    if paren == -1:
        return None
    close = _scan_balanced_paren(text, paren)
    if close == -1:
        return None
    end = text.find("】", close)
    if end == -1:
        return None
    name = text[start + len("【调用："):paren].strip()
    args = text[paren + 1:close]
    return ToolMarker(start, end, "call", name, args, text[start:end + 1])


def _split_parallel_calls(block: str) -> List[Tuple[str, str]]:
    """把 ``t1({...}),t2({...})`` 拆成 ``[(工具名, 参数原文), ...]``。

    括号里可能很大，但拆的时候不做任何拷贝以外的处理。
    """
    calls: List[Tuple[str, str]] = []
    depth = 0
    in_string = False
    escape = False
    token_start = 0
    name = ""
    arg_start = -1
    i = 0
    n = len(block)
    while i < n:
        ch = block[i]
        if escape:
            escape = False
        elif ch == "\\":
            escape = True
        elif ch == '"':
            in_string = not in_string
        elif not in_string:
            if ch == "(":
                if depth == 0:
                    name = block[token_start:i].strip()
                    arg_start = i + 1
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0 and arg_start >= 0:
                    calls.append((name, block[arg_start:i]))
                    arg_start = -1
                    token_start = i + 1
            elif ch == "," and depth == 0:
                token_start = i + 1
        i += 1
    return calls


def _split_parallel_names(block: str) -> List[str]:
    """从 ``t1({...}),t2({...})`` 里抽出工具名列表。"""
    return [name for name, _ in _split_parallel_calls(block)]


def _find_parallel_marker(text: str, start: int) -> Optional[ToolMarker]:
    """解析 ``【并行调用：t1({...}),t2({...})】``"""
    j = start + len("【并行调用：")
    bracket = 0
    in_string = False
    escape = False
    n = len(text)
    end = -1
    while j < n:
        ch = text[j]
        if escape:
            escape = False
        elif ch == "\\":
            escape = True
        elif ch == '"':
            in_string = not in_string
        elif not in_string:
            if ch == "【":
                bracket += 1
            elif ch == "】":
                if bracket == 0:
                    end = j
                    break
                bracket -= 1
        j += 1
    if end == -1:
        return None
    block = text[start + len("【并行调用："):end]
    names = _split_parallel_names(block)
    return ToolMarker(start, end, "parallel", ", ".join(names), block, text[start:end + 1])


def _find_command_marker(text: str, start: int) -> Optional[ToolMarker]:
    """解析 ``【命令：/cmd args】``"""
    end = text.find("】", start)
    if end == -1:
        return None
    body = text[start + len("【命令："):end].strip()
    name = body.split()[0] if body else ""
    return ToolMarker(start, end, "command", name, body, text[start:end + 1])


def find_tool_markers(text: str) -> List[ToolMarker]:
    """找出文本里全部工具调用标记（按出现顺序，不重叠）。

    Args:
        text: 待扫描文本（通常是**一整行**）

    Returns:
        ``[ToolMarker, ...]``；没有则空列表
    """
    if not text:
        return []
    markers: List[ToolMarker] = []
    i = 0
    n = len(text)
    while i < n:
        idx = -1
        prefix = ""
        for p in MARKER_PREFIXES:
            k = text.find(p, i)
            if k != -1 and (idx == -1 or k < idx):
                idx = k
                prefix = p
        if idx == -1:
            break
        if prefix == "【调用：":
            m = _find_call_marker(text, idx)
        elif prefix == "【并行调用：":
            m = _find_parallel_marker(text, idx)
        else:
            m = _find_command_marker(text, idx)
        if m is None:
            # 标记不完整（模型还在输出，或格式坏了）—— 跳过这一处继续找
            i = idx + 1
            continue
        markers.append(m)
        i = m.end + 1
    return markers


def detect_json_tool_call(line: str) -> Optional[ToolMarker]:
    """整行是**裸 JSON 工具调用**时返回标记；否则 None。

    判定口径刻意保守 —— 必须同时有"名字键"和"参数键"，否则模型随口吐的
    ``{"name": "张三", "age": 30}`` 会被误判成工具调用而被折叠掉。

    Returns:
        ToolMarker | None（``args`` 是参数子对象的 JSON 文本）
    """
    s = (line or "").strip()
    if not s.startswith("{") or not s.endswith("}"):
        return None
    if len(s) < 2:
        return None
    try:
        obj = json.loads(s)
    except (json.JSONDecodeError, ValueError):
        return None
    if not isinstance(obj, dict):
        return None
    if "steps" in obj:      # 计划 JSON，不是工具调用
        return None
    if not any(k in obj for k in _NAME_KEYS):
        return None
    if not any(k in obj for k in _ARG_KEYS):
        return None
    norm = normalize_tool_call(obj)
    if not norm:
        return None
    # 摘要取**参数子对象** —— 整个 JSON 里"name/tool"是重复信息
    try:
        args_text = json.dumps(norm["params"], ensure_ascii=False)
    except (TypeError, ValueError):
        args_text = s
    return ToolMarker(0, len(line) - 1, "json", norm["tool"], args_text, s)


# ------------------------------------------------------------------
# 摘要
# ------------------------------------------------------------------

def human_size(n: int) -> str:
    """把字符数压成人眼友好的尺寸（``1234`` → ``1.2k``）"""
    if n < 1024:
        return str(n)
    if n < 1024 * 1024:
        return f"{n / 1024:.1f}k"
    return f"{n / 1024 / 1024:.1f}M"


def _key_param_digest(args_text: str, max_len: int = 48) -> str:
    """从参数里挑一个最能说明"在干什么"的键值对。

    只看**一个**键 —— 摘要要的是一眼可辨，不是参数清单。
    """
    if not args_text:
        return ""
    try:
        params = parse_tool_args(args_text)
    except Exception:
        return ""
    if not isinstance(params, dict) or not params:
        return ""
    picked = None
    for k in _KEY_PARAMS:
        if k in params and params[k]:
            picked = k
            break
    if picked is None:
        picked = next(iter(params))
    val = params[picked]
    if isinstance(val, str):
        val = " ".join(val.split())
    elif isinstance(val, (dict, list)):
        try:
            val = json.dumps(val, ensure_ascii=False)
        except (TypeError, ValueError):
            val = str(val)
    else:
        val = str(val)
    if len(val) > max_len:
        val = val[:max_len] + "…"
    return f"{picked}={val}"


def build_summary(marker: ToolMarker) -> Tuple[str, str]:
    """生成工具调用摘要。

    Returns:
        ``(标题, 细节)`` —— 标题（如 ``🔧 write_file``）用青色，
        细节（``path=xxx · 5.2k 字符已折叠 · Ctrl+O 展开``）用暗色。
    """
    name = marker.name or "工具"
    head = f"🔧 {name}"
    parts: List[str] = []
    detail = _key_param_digest(_summary_args(marker))
    if detail:
        parts.append(detail)
    parts.append(f"{human_size(len(marker.raw))} 字符已折叠")
    parts.append("Ctrl+O 展开")
    return head, " · ".join(parts)


def _summary_args(marker: ToolMarker) -> str:
    """摘要用的参数原文。

    并行标记的 ``args`` 是整块（``t1({...}),t2({...})``），直接拿去解析会
    串到下一个工具的参数 —— 这里只取**第一个**工具的参数。
    """
    if marker.kind != "parallel":
        return marker.args
    calls = _split_parallel_calls(marker.args)
    return calls[0][1] if calls else ""


def summary_text(marker: ToolMarker) -> str:
    """摘要的纯文本形式（不带 ANSI）—— 供"一行里混着正文"的场景复用。"""
    head, tail = build_summary(marker)
    return f"{head} · {tail}"


def register_tool_fold(raw: str, name: str = "") -> None:
    """把折叠掉的工具调用原文登记到折叠登记表（Ctrl+O 可原样展开）。

    登记失败不影响主流程 —— 折叠只是显示层的事。
    """
    if not raw:
        return
    try:
        from fr_cli.core.collapse import register
        register(raw, meta=f"工具调用 {name or '未知'} · {human_size(len(raw))} 字符")
    except Exception:
        pass
