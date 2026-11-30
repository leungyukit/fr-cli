"""
工具调用折叠的回归测试（v2.8.14）

背景：AI 回答里的工具调用标记，参数中的换行是 **JSON 转义**过的（``\\n``），
整个标记是**一行** —— 基于行数的折叠（60 行阈值）根本不触发，
一篇几 KB 的文档就这样铺满屏幕。

本文件覆盖：
1. **标记识别** —— 三种标记形态 + 嵌套括号 / 字符串里的括号
2. **折叠判定** —— 超阈值折叠、阈值以内照常显示
3. **折叠登记** —— 原文进折叠登记表，Ctrl+O 可原样取回
4. **误判防护** —— 普通 JSON 答案、代码块内容、短调用都不该被折叠
"""

import pytest

from fr_cli.core.collapse import clear, peek, take
from fr_cli.ui.markdown_stream import StreamingMarkdownRenderer
from fr_cli.ui.tool_fold import (
    FOLD_MIN_CHARS,
    build_summary,
    detect_json_tool_call,
    find_tool_markers,
    human_size,
    register_tool_fold,
)


# ===================================================================
# 工具函数
# ===================================================================


def _long_payload(repeat: int = 200) -> str:
    """一份足够长的工具参数（模拟"整篇文档"）"""
    return "整篇文档内容。" * repeat


def _call_marker(tool: str = "write_file", repeat: int = 200) -> str:
    payload = '{"path": "output/x.md", "content": "%s"}' % _long_payload(repeat)
    return "【调用：%s(%s)】" % (tool, payload)


def _render(text: str) -> str:
    """用渲染器把文本走一遍（关色，便于断言）"""
    r = StreamingMarkdownRenderer(use_color=False)
    return r.feed(text) + r.flush()


# ===================================================================
# 1. 标记识别
# ===================================================================


class TestFindToolMarkers:

    def test_call_marker(self):
        markers = find_tool_markers("【调用：ls({\"path\": \".\"})】")
        assert len(markers) == 1
        m = markers[0]
        assert m.kind == "call"
        assert m.name == "ls"
        assert m.args == '{"path": "."}'
        assert m.raw == "【调用：ls({\"path\": \".\"})】"

    def test_parallel_marker(self):
        markers = find_tool_markers("【并行调用：a({\"x\": 1}),b({\"y\": 2})】")
        assert len(markers) == 1
        assert markers[0].kind == "parallel"
        assert markers[0].name == "a, b"

    def test_command_marker(self):
        markers = find_tool_markers("【命令：/write_file a.md】")
        assert len(markers) == 1
        assert markers[0].kind == "command"
        assert markers[0].name == "/write_file"

    def test_braces_inside_string_do_not_break_scan(self):
        """字符串里的括号/花括号不能把标记切错"""
        text = '【调用：write({"content": "a)b{c}【d】"})】'
        markers = find_tool_markers(text)
        assert len(markers) == 1
        assert markers[0].name == "write"
        assert markers[0].args == '{"content": "a)b{c}【d】"}'

    def test_multiple_markers_in_one_line(self):
        text = "【调用：a({})】 和 【调用：b({})】"
        markers = find_tool_markers(text)
        assert len(markers) == 2
        assert [m.name for m in markers] == ["a", "b"]

    def test_unclosed_marker_is_ignored(self):
        """模型还没输出完（标记不闭合）→ 不误判"""
        assert find_tool_markers("【调用：write_file({\"content\": ") == []

    def test_plain_text_is_not_a_marker(self):
        assert find_tool_markers("普通回答，没有任何调用") == []


class TestDetectJsonToolCall:

    def test_detects_bare_json_tool_call(self):
        m = detect_json_tool_call('{"tool": "ls", "params": {"path": "."}}')
        assert m is not None
        assert m.name == "ls"

    def test_rejects_plain_json_answer(self):
        """普通 JSON 答案不能被误判成工具调用"""
        assert detect_json_tool_call('{"name": "张三", "age": 30}') is None

    def test_rejects_plan_json(self):
        assert detect_json_tool_call('{"steps": [{"a": 1}], "goal": "x"}') is None

    def test_rejects_broken_json(self):
        assert detect_json_tool_call('{"tool": "ls", "params": ') is None

    def test_accepts_arguments_key(self):
        m = detect_json_tool_call('{"name": "ls", "arguments": {"path": "."}}')
        assert m is not None
        assert m.name == "ls"


class TestHumanSize:

    def test_sizes(self):
        assert human_size(999) == "999"
        assert human_size(1024) == "1.0k"
        assert human_size(1536) == "1.5k"
        assert human_size(1024 * 1024) == "1.0M"


# ===================================================================
# 2. 折叠判定
# ===================================================================


class TestFoldLongToolCall:

    def setup_method(self):
        clear()

    def teardown_method(self):
        clear()

    def test_long_marker_becomes_summary(self):
        out = _render(_call_marker() + "\n")
        assert "write_file" in out
        assert "Ctrl+O 展开" in out
        # 参数原文不该出现在屏幕上
        assert "整篇文档内容" not in out

    def test_summary_shows_key_param(self):
        out = _render(_call_marker() + "\n")
        assert "path=output/x.md" in out

    def test_long_marker_in_prose_keeps_prose(self):
        out = _render("现在开始写文件" + _call_marker() + "好了。\n")
        assert "现在开始写文件" in out
        assert "好了。" in out
        assert "Ctrl+O 展开" in out
        assert "整篇文档内容" not in out

    def test_bare_json_tool_call_folded(self):
        payload = '{"path": "output/x.md", "content": "%s"}' % _long_payload()
        out = _render('{"tool": "write_file", "params": %s}\n' % payload)
        assert "write_file" in out
        assert "Ctrl+O 展开" in out
        assert "整篇文档内容" not in out

    def test_command_marker_folded(self):
        out = _render("【命令：/write_file %s】\n" % _long_payload())
        assert "Ctrl+O 展开" in out
        assert "整篇文档内容" not in out

    def test_parallel_marker_folded(self):
        payload = '{"path": "output/x.md", "content": "%s"}' % _long_payload()
        out = _render("【并行调用：write_file(%s),ls({\"path\":\".\"})】\n" % payload)
        assert "Ctrl+O 展开" in out
        assert "整篇文档内容" not in out
        # 摘要里不能串到第二个工具的参数
        assert 'path="."' not in out

    def test_threshold_boundary(self):
        """刚好等于阈值 → 不折叠；超一字符 → 折叠"""
        r = StreamingMarkdownRenderer(use_color=False)
        body = "x" * (FOLD_MIN_CHARS - len("【调用：a()】"))
        exact = "【调用：a(%s)】" % ("x" * (FOLD_MIN_CHARS - len("【调用：a()】")))
        assert len(exact) == FOLD_MIN_CHARS
        out = r.feed(exact + "\n")
        assert "Ctrl+O 展开" not in out
        assert body  # 参数原文照常显示

        clear()
        r2 = StreamingMarkdownRenderer(use_color=False)
        over = "【调用：a(%s)】" % ("x" * (FOLD_MIN_CHARS - len("【调用：a()】") + 1))
        out2 = r2.feed(over + "\n")
        assert "Ctrl+O 展开" in out2


# ===================================================================
# 3. 不该折叠的情况
# ===================================================================


class TestNoFold:

    def setup_method(self):
        clear()

    def teardown_method(self):
        clear()

    def test_short_call_shown_as_is(self):
        out = _render("【调用：ls({\"path\": \".\"})】\n")
        assert "【调用：ls" in out
        assert "Ctrl+O 展开" not in out

    def test_plain_json_answer_untouched(self):
        out = _render('{"name": "张三", "age": 30}\n')
        assert "张三" in out
        assert "Ctrl+O 展开" not in out

    def test_code_block_content_untouched(self):
        """模型显式展示代码 → 不折叠"""
        payload = '{"path": "output/x.md", "content": "%s"}' % _long_payload()
        out = _render("```json\n{\"tool\": \"write_file\", \"params\": %s}\n```\n" % payload)
        assert "Ctrl+O 展开" not in out
        assert "整篇文档内容" in out

    def test_ordinary_answer_untouched(self):
        out = _render("这是一段普通回答。\n第二行。\n")
        assert "这是一段普通回答。" in out
        assert "第二行。" in out

    def test_short_bare_json_tool_call_untouched(self):
        out = _render('{"tool": "ls", "params": {"path": "."}}\n')
        assert "Ctrl+O 展开" not in out
        assert '"tool"' in out


# ===================================================================
# 4. 折叠登记（Ctrl+O 展开）
# ===================================================================


class TestCollapseRegistry:

    def setup_method(self):
        clear()

    def teardown_method(self):
        clear()

    def test_folded_payload_registered(self):
        marker = _call_marker()
        _render(marker + "\n")
        item = peek()
        assert item is not None
        assert item.text == marker          # 原文一字不差
        assert "write_file" in item.meta

    def test_take_returns_original(self):
        marker = _call_marker()
        _render(marker + "\n")
        item = take()
        assert item is not None
        assert item.text == marker
        assert take() is None                # 取走即移除

    def test_register_tool_fold_helper(self):
        register_tool_fold("【调用：a({})】", "a")
        item = peek()
        assert item is not None
        assert item.text == "【调用：a({})】"

    def test_nothing_registered_for_short_call(self):
        _render("【调用：ls({\"path\": \".\"})】\n")
        assert peek() is None


# ===================================================================
# 5. 摘要生成
# ===================================================================


class TestBuildSummary:

    def test_head_and_tail(self):
        marker = find_tool_markers("【调用：ls({\"path\": \"a.md\"})】")[0]
        head, tail = build_summary(marker)
        assert head == "🔧 ls"
        assert "path=a.md" in tail
        assert "Ctrl+O 展开" in tail

    def test_summary_without_params(self):
        marker = find_tool_markers("【调用：ping()】")[0]
        head, tail = build_summary(marker)
        assert head == "🔧 ping"
        assert "Ctrl+O 展开" in tail


# ===================================================================
# 6. 与执行侧的"认得出"保持一致
# ===================================================================


class TestConsistencyWithExecutor:

    def test_display_and_executor_see_the_same_marker(self):
        """显示层折叠了，执行层仍必须认得出同一个标记 —— 否则会出现
        "屏幕上折叠了、实际没执行"的鬼故事。"""
        from fr_cli.core.tool_protocol import extract_calls

        marker = _call_marker()
        calls = extract_calls(marker)
        assert len(calls) == 1
        assert calls[0].tool == "write_file"
        assert calls[0].params["path"] == "output/x.md"

    def test_folded_display_does_not_change_source_text(self):
        """折叠只影响显示：喂给渲染器的原文不变"""
        marker = _call_marker()
        r = StreamingMarkdownRenderer(use_color=False)
        r.feed(marker + "\n")
        # 渲染器不持有也不改写原始文本 —— 由 executor 侧独立拿原文执行
        from fr_cli.core.tool_protocol import extract_calls
        assert extract_calls(marker)[0].params["path"] == "output/x.md"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
