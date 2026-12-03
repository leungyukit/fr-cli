"""方向键选择器：选中项必须用**另一种颜色**显示（v2.8.15）

背景
----
用户反馈：「通过方向键选择选项时，被选中的选项用另外的颜色显示」。

查下来发现两个层面的问题：

1. **独立会话根本没颜色** —— ``security/interactive.py::_pick_standalone``
   裸开 ``PromptSession()``（没传 ``style=``）。prompt_toolkit 的**默认**
   样式表里没有 ``class:status-selected`` / ``class:status-gray`` 这类
   **自定义**类，于是它们**全部回落成默认前景色** —— 选中的和没选中的
   长得一模一样，只剩一个 ``❯`` 标记能区分。

   实测（pty）：修复前输出里颜色序列为 0；修复后选中项 ``\x1b[0;96;1m``
   （亮青 + 加粗）、未选中 ``\x1b[0;90m``（暗灰）。

   ⚠️ "启动时的 PyPI 更新提示" 走的正是这条路径 —— 所以用户看到的
   就是一列没有颜色高亮的选项。

2. **选中项与普通高亮语义混用** —— 此前选中项用 ``class:status-cyan``，
   而 ``status-cyan`` 同时也是状态栏模型名的普通高亮（``status.py``）。
   "被选中"应该有自己独立的样式类，才不会一处改动波及别处。

覆盖
----
- ``status-selected`` 在共享样式表里定义，且**不等于** ``status-cyan``
- 三条渲染路径（主会话工具栏 / 主会话弹窗 / bootstrap 独立会话）
  都用 ``class:status-selected``
- 独立会话**必须**传 ``style=``
- 选中项与未选中项渲染出的颜色**确实不同**
- 选中项移动后，颜色跟着移动
"""

import ast
from pathlib import Path

import pytest


def _module_function_code(module, func_name):
    """按**函数名**在模块源文件里定位函数节点，返回其 AST 节点。

    ⚠️ 不用 ``inspect.getsource`` —— 它依赖 ``co_firstlineno``，文件在运行期
    被改动过就会取到**错误的代码块**（曾经因此让一条用例假失败）。
    按名字在 AST 里定位不受行号漂移影响。
    """
    src = Path(module.__file__).read_text(encoding="utf-8")
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                and node.name == func_name:
            return node
    raise AssertionError(f"{module.__name__} 里找不到函数 {func_name}")


def _code_string_literals(node):
    """函数**代码**里出现的字符串常量（排除 docstring）。

    注释与文档字符串里提一嘴类名是正常的 —— 只有真正写进代码的字面量，
    才会让「改类名」这件事漏掉某条渲染路径。
    """
    docs = set()
    for sub in ast.walk(node):
        if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            doc = ast.get_docstring(sub, clean=False)
            if doc:
                docs.add(doc)
    return [
        n.value for n in ast.walk(node)
        if isinstance(n, ast.Constant)
        and isinstance(n.value, str)
        and n.value not in docs
    ]


def _calls_function(node, func_name):
    """函数体里有没有直接调用某个名字的函数"""
    return any(
        isinstance(n, ast.Call)
        and isinstance(n.func, ast.Name)
        and n.func.id == func_name
        for n in ast.walk(node)
    )


# --------------------------------------------------------------- 样式表

def test_status_selected_defined():
    """``status-selected`` 必须在共享样式表里定义。"""
    from fr_cli.ui.prompt.styles import PROMPT_STYLE
    assert "status-selected" in PROMPT_STYLE


def test_status_selected_differs_from_status_cyan():
    """选中项样式不能等于普通高亮样式 —— 否则"被选中"没有独立语义。"""
    from fr_cli.ui.prompt.styles import PROMPT_STYLE
    assert PROMPT_STYLE["status-selected"] != PROMPT_STYLE["status-cyan"]


def test_selected_and_unselected_render_differently():
    """选中项与未选中项解析出的颜色**确实不同**（不是只靠 ❯ 标记区分）。"""
    from prompt_toolkit.styles import Style
    from fr_cli.ui.prompt.styles import PROMPT_STYLE

    style = Style.from_dict(PROMPT_STYLE)
    sel = style.get_attrs_for_style_str("class:status-selected")
    unsel = style.get_attrs_for_style_str("class:status-gray")
    assert sel.color != unsel.color, (
        f"选中项({sel.color}) 与未选中项({unsel.color}) 颜色相同 —— "
        f"用户看不出选中的是哪个"
    )


def test_tui_keeps_prompt_style_alias():
    """``tui._PROMPT_STYLE`` 这个名字要保留 —— 既有测试直接引用它。"""
    from fr_cli.ui.prompt import tui
    from fr_cli.ui.prompt.styles import PROMPT_STYLE
    assert tui._PROMPT_STYLE is PROMPT_STYLE


# --------------------------------------------------------------- 三条渲染路径

def test_selector_uses_status_selected():
    """Selector 的渲染常量指向新的选中样式。"""
    from fr_cli.ui.prompt.selector import STYLE_SELECTED, STYLE_UNSELECTED
    assert STYLE_SELECTED == "class:status-selected"
    assert STYLE_UNSELECTED == "class:status-gray"


def test_style_constants_live_in_the_shared_table():
    """类名常量必须住在 styles.py —— 样式表与类名要放在一起。"""
    from fr_cli.ui.prompt import styles
    assert styles.STYLE_SELECTED == "class:status-selected"
    assert styles.STYLE_UNSELECTED == "class:status-gray"
    # 类名对应的键必须在样式表里存在，否则会静默回落默认色
    assert styles.STYLE_SELECTED.split(":", 1)[1] in styles.PROMPT_STYLE
    assert styles.STYLE_UNSELECTED.split(":", 1)[1] in styles.PROMPT_STYLE


def test_selector_render_items_marks_selected():
    """render_items：选中的项用选中样式，其余用未选中样式。"""
    from fr_cli.ui.prompt.selector import Choice, Selector

    sel = Selector("标题", "说明", [Choice("a", "甲"), Choice("b", "乙")])
    items = sel.render_items(80)
    styles = {s for s, _t in items}
    assert "class:status-selected" in styles
    assert "class:status-gray" in styles

    # 移动选中项后，样式跟着换
    sel.move(1)
    items2 = sel.render_items(80)
    sel_idx = sel.index
    picked = [s for s, t in items2 if t.startswith("❯")]
    assert picked and picked[0] == "class:status-selected", (
        f"❯ 标记的项({sel_idx})没有用选中样式: {items2!r}"
    )


def test_render_choice_rows_marks_selected():
    """共享渲染函数：选中的项用选中样式，且 ❯ 跟着选中项走。"""
    from fr_cli.ui.prompt.selector import (
        STYLE_SELECTED, STYLE_UNSELECTED, Choice, render_choice_rows,
    )

    choices = [Choice("y", "立即更新"), Choice("n", "稍后再说")]

    rows = render_choice_rows(choices, index=0)
    assert rows[0][0] == STYLE_SELECTED
    assert rows[1][0] == STYLE_UNSELECTED
    assert rows[0][1].startswith("❯")
    assert not rows[1][1].startswith("❯")

    # 选中项移动 → 样式与标记一起移动
    rows2 = render_choice_rows(choices, index=1)
    assert rows2[0][0] == STYLE_UNSELECTED
    assert rows2[1][0] == STYLE_SELECTED
    assert rows2[1][1].startswith("❯")


def test_both_inline_paths_use_the_shared_renderer():
    """两条多行选择器路径都必须走共享渲染函数，不能把类名写死。

    ⚠️ 这两条路径**曾经**把 ``"class:status-selected"`` 硬编码在源码里 ——
    那样一来改类名时它们会**静默回落成默认前景色**，正是本次修掉的那个
    bug 的形态（颜色全丢，只剩 ❯ 标记）。
    """
    from fr_cli.security import interactive
    from fr_cli.ui.prompt import tui

    for module, func_name, where in (
        (tui, "select_choice", "主会话弹窗"),
        (interactive, "_pick_standalone", "bootstrap 独立会话"),
    ):
        node = _module_function_code(module, func_name)
        assert _calls_function(node, "render_choice_rows"), (
            f"{where}没有走共享渲染函数"
        )
        literals = _code_string_literals(node)
        assert "class:status-selected" not in literals, (
            f"{where}把选中样式类名写死了 —— 改类名时会静默回落成默认色"
        )
        assert "class:status-cyan" not in literals


# --------------------------------------------------------------- 独立会话必须有 style

def test_standalone_session_style_is_applied(monkeypatch):
    """实跑一次独立会话，断言 PromptSession 收到了 style 参数。

    并且要断言**这张表真的能区分选中/未选中** —— 只断言"传了 style"
    不够：传一张没有 ``status-selected`` 的表，等于没传。
    """
    from fr_cli.security import interactive
    from fr_cli.ui.prompt.styles import STYLE_SELECTED, STYLE_UNSELECTED

    captured = {}

    class FakeSession:
        def __init__(self, **kwargs):
            captured.update(kwargs)

        def prompt(self, *a, **k):
            return "__cancel__"

    monkeypatch.setattr("prompt_toolkit.PromptSession", FakeSession)
    # 让 isatty 检查通过
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    monkeypatch.setattr("sys.stdout.isatty", lambda: True, raising=False)

    result = interactive._pick_standalone("标题", [("y", "甲"), ("n", "乙")])

    assert result is None, "取消应返回 None"
    assert "style" in captured, f"PromptSession 没收到 style 参数: {captured.keys()}"
    style = captured["style"]
    assert style is not None
    sel = style.get_attrs_for_style_str(STYLE_SELECTED)
    unsel = style.get_attrs_for_style_str(STYLE_UNSELECTED)
    assert sel.color != unsel.color, (
        f"独立会话传进来的样式表区分不出选中项({sel.color})与未选中项({unsel.color})"
    )


def test_standalone_prompt_text_marks_selected_with_selected_style(monkeypatch):
    """独立会话**实际渲染**出来的文本里，❯ 那项用的是选中样式。

    这是行为断言 —— 不看源码，直接看渲染结果。
    """
    from fr_cli.security import interactive
    from fr_cli.ui.prompt.styles import STYLE_SELECTED, STYLE_UNSELECTED

    captured = {}

    class FakeSession:
        def __init__(self, **kwargs):
            captured.update(kwargs)

        def prompt(self, text_fn, **k):
            captured["text"] = text_fn()
            return "__cancel__"

    monkeypatch.setattr("prompt_toolkit.PromptSession", FakeSession)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    monkeypatch.setattr("sys.stdout.isatty", lambda: True, raising=False)

    interactive._pick_standalone("标题", [("y", "甲"), ("n", "乙")])

    frags = list(captured["text"])
    styles = [s for s, _t in frags]
    assert STYLE_SELECTED in styles, f"渲染结果里没有选中样式: {frags}"
    assert STYLE_UNSELECTED in styles, f"渲染结果里没有未选中样式: {frags}"

    # ❯ 标记的那一项必须用选中样式
    picked = [s for s, t in frags if t.startswith("❯")]
    assert picked == [STYLE_SELECTED], f"❯ 项用了 {picked}，应是 {STYLE_SELECTED}"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
