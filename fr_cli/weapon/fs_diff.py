"""
VFS 变更展示 —— diff / 预览渲染(纯函数)

从 fr_cli.weapon.fs 拆出(原文件 415 行)。
只负责把文件变更渲染成终端输出,不做任何 IO:
- _is_binary_content: 空字节 / utf-8 解码失败 → 二进制
- _format_diff:       统一格式 diff + 颜色 + 截断
- _preview_content:   新文件 / 追加内容的绿色预览
- line_stats:         统计增删行数
- render_change_summary: 渲染"改了哪个文件、加了几行、减了几行"
"""
from __future__ import annotations

import difflib
from collections import Counter
from pathlib import Path

from fr_cli.lang.i18n import T
from fr_cli.ui.ui import GREEN, RED, CYAN, YELLOW, RESET


#: 变更动作 → i18n 词条后缀
_CHANGE_ACTION_KEYS = {
    "create": "create",
    "modify": "modify",
    "append": "append",
    "delete": "delete",
    "rename": "rename",
    "replace": "replace",
}

#: 精确行级匹配的成本上限（两个指标，任一超了就降级）
#:
#: difflib 的精确匹配在"两边共享大量重复行"时是 O(n²) —— 实测 2 万行全重复
#: 要 **70 秒**，会把 REPL 卡死。这两个上限把最坏耗时压到 ~0.3 秒。
#:
#: ⚠️ **"候选配对总数"不是好指标**：5 万行**唯一**行的文件配对总数 5 万，
#: 实测只要 0.06 秒；而"两行交替重复"的文件配对总数才 4 万，却要 0.4 秒。
#: 真正的成本驱动是**单行最大配对数** —— difflib 会对同一行的每个出现位置
#: 都试探延伸，重复行越多越慢。两行交替重复时 max 是 4 万，唯一行时 max 是 1。
_MAX_REPEAT_PAIRS = 10_000
_MAX_TOTAL_PAIRS = 500_000


def _action_color(action: str) -> str:
    """按动作取颜色。

    ⚠️ 颜色在**调用时**从模块全局取（而不是存进常量表）—— 两点原因：
    1. ``ui.ui`` 的颜色常量是**活引用**，全局关色时要跟着变；
    2. 测试可以 ``monkeypatch.setattr(fs_diff, "GREEN", ...)`` 复现生产环境
       的真 ESC 序列（存进字典就 patch 不到了）。
    """
    if action in ("create", "append"):
        return GREEN
    if action == "delete":
        return RED
    return CYAN


def _is_binary_content(data: bytes) -> bool:
    """简单启发式判断内容是否为二进制"""
    if not data:
        return False
    # 若包含空字节，则认为是二进制
    if b"\x00" in data:
        return True
    # 尝试用 utf-8 解码，失败则视为二进制
    try:
        data.decode("utf-8")
        return False
    except UnicodeDecodeError:
        return True


def _trim_with_context(old_lines: list, new_lines: list, ctx: int = 3):
    """裁掉公共前缀/后缀（各留 ``ctx`` 行上下文），返回中间段与偏移量。

    为什么裁
    --------
    ① **性能**：大多数编辑只动局部，裁完中间段往往小到能精确匹配；
    ② **正确性**："改一行 + 后面一大段重复行一直到文件尾"这种形态，
       裁掉公共尾巴后中间段只剩 1 行 —— 既绕开了 difflib 的 autojunk
       错算，也让精确匹配变得很快。

    ``ctx`` 行上下文要留着，否则 diff 展示会丢掉变更点前后的几行。

    Args:
        old_lines: 变更前的行
        new_lines: 变更后的行
        ctx: 保留多少行公共上下文

    Returns:
        tuple: ``(old 中间段, new 中间段, old 偏移量, new 偏移量)``
    """
    n, m = len(old_lines), len(new_lines)
    lim = min(n, m)

    p = 0
    while p < lim and old_lines[p] == new_lines[p]:
        p += 1

    s = 0
    while s < lim - p and old_lines[n - 1 - s] == new_lines[m - 1 - s]:
        s += 1

    keep_p = max(0, p - ctx)
    keep_s = max(0, s - ctx)
    return (
        old_lines[keep_p:n - keep_s],
        new_lines[keep_p:m - keep_s],
        keep_p,
        keep_p,
    )


def _diff_cost(old_lines: list, new_lines: list) -> tuple:
    """估算 difflib 精确匹配的成本（O(n)，纯计数，**不跑匹配**）。

    返回 ``(候选配对总数, 单行最大配对数)``：

    * **配对总数** —— 共享的行按出现次数相乘求和；
    * **单行最大配对数** —— 同一行在两边各出现多少次，相乘。

    第二个数字才是真正的成本驱动：difflib 会对同一行的每个出现位置都试探
    延伸，重复行越多越慢。实测"两行交替重复"的形状 max 是 4 万（0.4 秒），
    而"5 万行唯一行"的形状配对总数高达 5 万但 max 只有 1（0.06 秒）。

    Args:
        old_lines: 旧行
        new_lines: 新行

    Returns:
        tuple[int, int]: (配对总数, 单行最大配对数)
    """
    old_c = Counter(old_lines)
    new_c = Counter(new_lines)
    total = 0
    max_pair = 0
    for line, count in old_c.items():
        other = new_c.get(line)
        if not other:
            continue
        pairs = count * other
        total += pairs
        if pairs > max_pair:
            max_pair = pairs
    return total, max_pair


def _too_expensive(old_lines: list, new_lines: list) -> bool:
    """精确匹配会不会太慢？超预算就降级到多重集口径。"""
    total, max_pair = _diff_cost(old_lines, new_lines)
    return max_pair > _MAX_REPEAT_PAIRS or total > _MAX_TOTAL_PAIRS


def _multiset_stats(old_lines: list, new_lines: list) -> tuple:
    """降级口径：多重集差集（O(n)，恒定快）。

    与精确口径的**唯一差异**：纯"移动/重排"算 0 增删（多重集没变），
    精确口径会算成 N 增 N 删。对"这次改动有多大"这个问题，
    多重集口径反而更贴近直觉。

    Args:
        old_lines: 旧行
        new_lines: 新行

    Returns:
        tuple[int, int]: (增加行数, 删除行数)
    """
    old_c = Counter(old_lines)
    new_c = Counter(new_lines)
    matched = sum(min(old_c[line], new_c[line]) for line in old_c if line in new_c)
    return len(new_lines) - matched, len(old_lines) - matched


def _matcher_stats(old_lines: list, new_lines: list) -> tuple:
    """精确口径：difflib 行级配对（``autojunk=False``）。

    ⚠️ **必须关掉 autojunk**：它会把"出现次数超过 1%"的行从锚点表里剔掉，
    于是在"文件 ≥200 行 + 有重复行"时找不到任何锚点，整块内容都被算成
    替换 —— 明明只改了 1 行，却报成 +250 -250。

    Args:
        old_lines: 旧行
        new_lines: 新行

    Returns:
        tuple[int, int]: (增加行数, 删除行数)
    """
    added = deleted = 0
    matcher = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag in ("replace", "delete"):
            deleted += i2 - i1
        if tag in ("replace", "insert"):
            added += j2 - j1
    return added, deleted


def _format_range_unified(start: int, stop: int) -> str:
    """把行号区间转成 diff 的 "ed" 格式（与 difflib 同口径）。"""
    beginning = start + 1
    length = stop - start
    if length == 1:
        return f"{beginning}"
    if not length:
        beginning -= 1
    return f"{beginning},{length}"


def _unified_from_matcher(matcher, a: list, b: list, a_off: int, b_off: int,
                          fromfile: str, tofile: str, n: int = 3) -> list:
    """用给定的 matcher 生成 unified diff 行（行号带偏移量）。

    ``difflib.unified_diff`` 内部固定用 ``autojunk=True`` 的 matcher，
    这里自己拼一遍，好让**摘要数字**和**diff 展示**用同一个匹配器 ——
    否则会出现"摘要说改了 1 行、diff 却显示整个文件都变了"的自相矛盾。

    Args:
        matcher: 已构造好的 SequenceMatcher
        a: 旧行（中间段）
        b: 新行（中间段）
        a_off: 旧行偏移量
        b_off: 新行偏移量
        fromfile: 旧文件标签
        tofile: 新文件标签
        n: 上下文行数

    Returns:
        list[str]: diff 行（不带行尾）
    """
    out: list = []
    started = False
    for group in matcher.get_grouped_opcodes(n):
        if not started:
            started = True
            out.append(f"--- {fromfile}")
            out.append(f"+++ {tofile}")

        first, last = group[0], group[-1]
        out.append(
            "@@ -{} +{} @@".format(
                _format_range_unified(first[1] + a_off, last[2] + a_off),
                _format_range_unified(first[3] + b_off, last[4] + b_off),
            )
        )

        for tag, i1, i2, j1, j2 in group:
            if tag == "equal":
                out.extend(" " + line.rstrip("\n") for line in a[i1:i2])
                continue
            if tag in ("replace", "delete"):
                out.extend("-" + line.rstrip("\n") for line in a[i1:i2])
            if tag in ("replace", "insert"):
                out.extend("+" + line.rstrip("\n") for line in b[j1:j2])
    return out


def _format_diff(old_lines: list, new_lines: list, path: str, l: str = "zh", max_lines: int = 80) -> str:
    """生成带颜色的统一格式 diff 文本"""
    # path 可能是绝对路径，使用文件名作为 diff 标签更简洁
    label = Path(path).name
    old_mid, new_mid, old_off, new_off = _trim_with_context(old_lines, new_lines, ctx=3)

    # 改动量太大 → 不渲染 diff（逐行 diff 会把屏幕刷爆，摘要行已经说明改了多少）
    if _too_expensive(old_mid, new_mid):
        return ""

    matcher = difflib.SequenceMatcher(None, old_mid, new_mid, autojunk=False)
    diff = _unified_from_matcher(
        matcher, old_mid, new_mid, old_off, new_off, f"a/{label}", f"b/{label}"
    )
    if not diff:
        return ""

    truncated = False
    if len(diff) > max_lines:
        diff = diff[:max_lines]
        truncated = True

    lines = []
    for line in diff:
        if line.startswith("+++") or line.startswith("---") or line.startswith("@@"):
            lines.append(f"{CYAN}{line}{RESET}")
        elif line.startswith("+"):
            lines.append(f"{GREEN}{line}{RESET}")
        elif line.startswith("-"):
            lines.append(f"{RED}{line}{RESET}")
        else:
            lines.append(line)

    if truncated:
        lines.append(f"{YELLOW}{T('diff_truncated', l)}{RESET}")

    return "\n".join(lines)


def _preview_content(content: str, l: str = "zh", max_lines: int = 20) -> str:
    """生成新文件/追加内容的颜色预览"""
    lines = content.splitlines()
    if not lines:
        return ""
    truncated = len(lines) > max_lines
    preview = lines[:max_lines]
    result = "\n".join(f"{GREEN}+{line}{RESET}" for line in preview)
    if truncated:
        result += f"\n{YELLOW}{T('diff_preview_truncated', l, len(preview))}{RESET}"
    return result


def line_stats(old_lines: list, new_lines: list) -> tuple:
    """统计一段变更的增删行数。

    用 :class:`difflib.SequenceMatcher` 做**行级配对** —— 只有真正被替换的
    那几行才算删除 + 增加；上下文行（没动的）不计入。

    ⚠️ **必须关掉 autojunk**：它会把"出现次数超过 1%"的行从锚点表里剔掉，
    于是文件 ≥200 行且含重复行时找不到任何锚点，整块内容都被算成替换 ——
    明明只改了 1 行，却报成 +250 -250。**这个数字会进模型上下文**，
    模型会据此对用户宣称"我改了 250 行"，所以必须算对。

    同时用 :func:`_too_expensive` 兜住性能：精确匹配在"两边共享大量重复行"
    时是 O(n²)（实测 2 万行要 70 秒），超预算就降级到多重集口径。

    Args:
        old_lines: 变更前的行列表（通常带行尾符）
        new_lines: 变更后的行列表

    Returns:
        tuple[int, int]: (增加行数, 删除行数)
    """
    old_mid, new_mid, _, _ = _trim_with_context(old_lines, new_lines, ctx=0)
    if _too_expensive(old_mid, new_mid):
        return _multiset_stats(old_mid, new_mid)
    return _matcher_stats(old_mid, new_mid)


def _short_path(path: str) -> str:
    """把 home 目录缩成 ``~`` —— 绝对路径在终端里能省一大截。

    例：``/Users/me/work/a.py`` → ``~/work/a.py``
    """
    try:
        home = str(Path.home())
        if home and home != "/" and path.startswith(home + "/"):
            return "~" + path[len(home):]
    except Exception:
        pass
    return path


def render_change_summary(path: str, added: int = 0, deleted: int = 0,
                           action: str = "modify", l: str = "zh") -> str:
    """渲染一行**文件变更摘要**：动作 + 文件 + 绿 ``+N`` / 红 ``-N``。

    这是"用户让 AI 改文件时最想看到的一句话" —— 改了哪个文件、净增删几行。
    行数只在非零时显示：纯新增就是 ``+45``，纯删除就是 ``-120``。

    Args:
        path: 文件路径（显示用，home 目录会缩成 ``~``）
        added: 增加行数
        deleted: 删除行数
        action: create / modify / append / delete / rename
        l: 界面语言

    Returns:
        str: 带颜色的摘要行（未着色时不含 ANSI 序列）
    """
    key = _CHANGE_ACTION_KEYS.get(action, "modify")
    color = _action_color(action)
    label = T(f"diff_action_{key}", l) or key
    parts = [f"{color}{label}{RESET} {_short_path(path)}"]
    if added:
        parts.append(f" {GREEN}+{added}{RESET}")
    if deleted:
        parts.append(f" {RED}-{deleted}{RESET}")
    return "".join(parts)


def count_file_lines(path) -> int:
    """数一个文件的行数（二进制模式流式读，内存友好）。

    删文件前要知道"删了多少行" —— 文件可能很大，不能整个读进内存。

    Args:
        path: 文件路径（Path 或 str）

    Returns:
        int: 行数；读失败返回 0
    """
    try:
        with open(path, "rb") as f:
            return sum(1 for _ in f)
    except Exception:
        return 0


def count_text_lines(text: str) -> int:
    """数一段**文本**的行数 —— 口径与 :func:`count_file_lines` 完全一致。

    ⚠️ 不能用 ``len(text.splitlines())``：``str.splitlines`` 还会把
    ``\\x0b`` / ``\\x0c`` / ``\\x85`` / ``\\u2028`` / ``\\u2029`` 当成换行，
    而 POSIX 文本文件和 ``readlines()`` 不认 —— 同一个文件"新建"报 +6、
    "删除"报 -4，摘要自相矛盾。这里只按 ``\\n`` 数，和文件口径对齐。

    Args:
        text: 文本内容

    Returns:
        int: 行数（空文本为 0）
    """
    if not text:
        return 0
    count = text.count("\n")
    if not text.endswith("\n"):
        count += 1
    return count
