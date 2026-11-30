"""推理模型"预算吃光"场景的回归测试

背景（实测取证）：推理模型（stepfun step-5 等）的思考与答案**共享**
max_tokens 预算。预算不够时思考把额度用光，答案通道一个字都吐不出来：

    聚合阶段：reasoning 7131 字符、content **0 字符**、finish_reason=length

旧实现无条件兜底 ``text = reasoning_text`` —— 于是把整段**思考**当答案输出，
用户看到的是 ``We need answer user. They gave previous member outputs? ...``
这种思考开头的"答案"。

现在按协议层信号处理：
- ``finish_reason == "length"`` → 预算被推理吃光 → **不**把思考当答案，
  改为加大 max_tokens 重试；仍不行则如实报错。
- 其他结束原因（如 ``stop``）→ 保持旧兜底（provider 确实把答案放在
  reasoning_content 里）。
"""
from types import SimpleNamespace

import io
from contextlib import redirect_stdout

import pytest

from fr_cli.core.llm.base import BaseLLMClient
from fr_cli.core.llm.completion import (
    MAX_BUDGET_MAX_TOKENS,
    complete_text_ex,
)


class BudgetClient:
    """模拟推理模型：按预设顺序返回每一轮的分片。

    每一轮是一个 chunk 列表；``stream_chat`` 调用时取走一轮。
    """

    def __init__(self, rounds=None):
        self.api_key = "fake-key-1234567890"
        self._rounds = list(rounds or [])
        self.max_tokens_seen = []

    def stream_chat(self, model, messages, max_tokens=4096, timeout=None,
                    tools=None, tool_choice=None):
        self.max_tokens_seen.append(max_tokens)
        chunks = self._rounds.pop(0) if self._rounds else []
        for c in chunks:
            yield c


def _msg():
    return [{"role": "user", "content": "hi"}]


def _thinking_round(reasoning="模型在思考……", finish_reason="length"):
    return [
        {"content": reasoning, "reasoning": True},
        {"content": "", "usage": None},
        {"content": "", "usage": None, "finish_reason": finish_reason},
    ]


class TestYieldChunksFinishReason:
    """base.py 必须把 finish_reason 透出（协议层判定的依据）"""

    def _chunk(self, content=None, reasoning=None, finish_reason=None):
        return SimpleNamespace(
            choices=[SimpleNamespace(
                delta=SimpleNamespace(content=content, reasoning_content=reasoning),
                finish_reason=finish_reason,
            )],
            usage=None,
        )

    def test_finish_reason_is_exposed(self):
        chunks = list(BaseLLMClient._yield_chunks([
            self._chunk(content="答案", finish_reason="stop"),
        ]))
        assert chunks[0]["finish_reason"] == "stop"

    def test_absent_finish_reason_keeps_chunk_shape(self):
        """非推理/普通场景 chunk 形状不变（不引入多余键）。"""
        chunks = list(BaseLLMClient._yield_chunks([
            self._chunk(content="答案"),
        ]))
        assert "finish_reason" not in chunks[0]
        assert chunks[0]["content"] == "答案"


class TestLengthTruncation:
    """finish_reason=length 时绝不能把思考当答案"""

    def test_reasoning_is_not_treated_as_answer(self):
        client = BudgetClient([_thinking_round()])
        text, err, usage = complete_text_ex(client, "m", _msg())
        assert text is None
        assert err and "截断" in err

    def test_budget_is_doubled_and_retried(self):
        client = BudgetClient([
            _thinking_round(),
            [{"content": "真正的答案"}],
        ])
        text, err, usage = complete_text_ex(client, "m", _msg(), max_tokens=4096)
        assert err is None
        assert text == "真正的答案"
        assert client.max_tokens_seen == [4096, 8192]

    def test_gives_up_at_budget_cap(self):
        """预算翻到上限仍截断 → 如实报错，不再无限重试。"""
        rounds = [_thinking_round() for _ in range(3)]
        client = BudgetClient(rounds)
        text, err, usage = complete_text_ex(client, "m", _msg(), max_tokens=16384)
        assert text is None
        assert err and "截断" in err
        # 16384 → 32768（到顶）→ 停止重试
        assert client.max_tokens_seen == [16384, MAX_BUDGET_MAX_TOKENS]

    def test_truncated_text_also_retries(self):
        """有文本但 finish_reason=length → 答案被截断，同样要加大预算重试。"""
        client = BudgetClient([
            [{"content": "被截断的答案…"}, {"content": "", "finish_reason": "length"}],
            [{"content": "完整的答案"}],
        ])
        text, err, usage = complete_text_ex(client, "m", _msg(), max_tokens=4096)
        assert err is None
        assert text == "完整的答案"
        assert client.max_tokens_seen == [4096, 8192]

    def test_no_retry_when_not_budget_issue(self):
        """正常结束但没内容 → 不盲目重试。"""
        client = BudgetClient([[
            {"content": "", "usage": None},
            {"content": "", "usage": None, "finish_reason": "stop"},
        ]])
        text, err, usage = complete_text_ex(client, "m", _msg())
        assert text is None
        assert err and "空内容" in err
        assert client.max_tokens_seen == [4096]


class TestTruncationIsNeverSilent:
    """F1/F2/F4：截断必须**可见**，半截答案绝不能被当成完整答案交出去

    背景（发布前 diff 审查发现）：
    - ``complete_text_ex`` 此前只在"内容为空"时报截断；内容**非空但被截断**时
      直接 ``return text, None, usage`` —— err 是 None，调用方（团队聚合 /
      蜂群汇总）以为完全成功，把半截答案当成最终结论呈现给用户。
    - ``stream_cnt`` 同样：非空的截断答案既不重试也不提示，屏幕上就是一段
      断在半截的话。
    - usage 取的是**最后一轮**的，与返回的文本（最长的一轮）不同源。
    """

    def test_truncated_text_reports_error(self):
        """F1：截断但非空 → err 必须非空，同时保留已产出的内容"""
        rounds = [
            [{"content": "半截答案", "finish_reason": "length"}],
            [{"content": "半截答案更长一些", "finish_reason": "length"}],
            [{"content": "半截答案更长一些一些", "finish_reason": "length"}],
        ]
        client = BudgetClient(rounds)
        text, err, usage = complete_text_ex(client, "m", _msg(), max_tokens=4096)
        # 内容保留（最长的一轮）
        assert text == "半截答案更长一些一些"
        # 但错误必须报出来 —— 这是本次修复的核心
        assert err is not None
        assert "截断" in err

    def test_usage_matches_returned_text(self):
        """F4：usage 必须与返回的文本**同源**（同一轮调用）"""
        rounds = [
            [{"content": "A", "usage": {"total_tokens": 10}, "finish_reason": "length"}],
            [{"content": "BBBB", "usage": {"total_tokens": 20}, "finish_reason": "length"}],
            [{"content": "CC", "usage": {"total_tokens": 30}, "finish_reason": "length"}],
        ]
        client = BudgetClient(rounds)
        text, err, usage = complete_text_ex(client, "m", _msg(), max_tokens=4096)
        assert text == "BBBB"                 # 最长的一轮
        assert usage == {"total_tokens": 20}  # 且 usage 来自同一轮（不是 30）

    def test_budget_escalation_sequence_from_default(self):
        """F3：起始 4096 时实际升级序列是 4096 → 8192 → 16384。

        32768 是**上限**而不是必经的一级 —— 起始预算 ≥ 16384 时才够得到
        （见 :meth:`test_budget_cap_reachable_from_high_start`）。
        文档必须与实现一致，不能写成"4096 → 8192 → 16384 → 32768"。
        """
        rounds = [_thinking_round() for _ in range(3)]
        client = BudgetClient(rounds)
        complete_text_ex(client, "m", _msg(), max_tokens=4096)
        assert client.max_tokens_seen == [4096, 8192, 16384]

    def test_budget_cap_reachable_from_high_start(self):
        """F3：起始预算够高时，一次升级即到 32768 上限"""
        rounds = [_thinking_round() for _ in range(2)]
        client = BudgetClient(rounds)
        complete_text_ex(client, "m", _msg(), max_tokens=16384)
        assert client.max_tokens_seen == [16384, MAX_BUDGET_MAX_TOKENS]
        assert MAX_BUDGET_MAX_TOKENS == 32768

    def test_stream_marks_truncated_answer(self):
        """F2：流式路径的非空截断答案必须带标注"""
        from fr_cli.core.stream import stream_cnt

        client = BudgetClient([[{"content": "半截答案", "finish_reason": "length"}]])
        text, usage, elapsed, interrupted = stream_cnt(
            client, "m", _msg(), "zh", max_tokens=4096, silent=True,
        )
        assert "半截答案" in text
        assert "截断" in text          # 标注必须在

    def test_stream_no_stale_truncation_after_retry(self):
        """F2：预算重试成功后不能残留上一轮的"截断"标注"""
        from fr_cli.core.stream import stream_cnt

        client = BudgetClient([
            _thinking_round(),
            [{"content": "完整答案", "finish_reason": "stop"}],
        ])
        text, usage, elapsed, interrupted = stream_cnt(
            client, "m", _msg(), "zh", max_tokens=4096, silent=True,
        )
        assert text.strip() == "完整答案"
        assert "截断" not in text

    def test_stream_warning_comes_after_answer(self):
        """F2：终端告警必须排在答案**后面**（先 flush 再告警）"""
        from fr_cli.core.stream import stream_cnt

        client = BudgetClient([[{"content": "半截答案", "finish_reason": "length"}]])
        buf = io.StringIO()
        with redirect_stdout(buf):
            stream_cnt(client, "m", _msg(), "zh", max_tokens=4096, silent=False)
        out = buf.getvalue()
        assert "半截答案" in out
        assert "可能不完整" in out
        assert out.index("半截答案") < out.index("可能不完整")


class TestLegacyFallbackKept:
    """provider 确实把答案放在 reasoning_content 里 → 旧兜底必须保留"""

    def test_stop_with_reasoning_only_uses_reasoning(self):
        client = BudgetClient([[
            {"content": "答案在 reasoning 里", "reasoning": True},
            {"content": "", "usage": None, "finish_reason": "stop"},
        ]])
        text, err, usage = complete_text_ex(client, "m", _msg())
        assert err is None
        assert text == "答案在 reasoning 里"

    def test_missing_finish_reason_keeps_legacy_fallback(self):
        """provider 不给 finish_reason → 保持旧行为（兜底取 reasoning）。"""
        client = BudgetClient([[
            {"content": "只有思考", "reasoning": True},
        ]])
        text, err, usage = complete_text_ex(client, "m", _msg())
        assert err is None
        assert text == "只有思考"


class TestRealAnswerUnaffected:
    """正常回答路径完全不受影响"""

    def test_plain_answer(self):
        client = BudgetClient([[
            {"content": "答案", "usage": None},
            {"content": "", "usage": None, "finish_reason": "stop"},
        ]])
        text, err, usage = complete_text_ex(client, "m", _msg())
        assert err is None
        assert text == "答案"
        assert client.max_tokens_seen == [4096]

    def test_thinking_and_answer_separated(self):
        """思考与答案分处两个通道 → 只有答案进正文。"""
        client = BudgetClient([[
            {"content": "思考中", "reasoning": True},
            {"content": "最终答案", "usage": None},
            {"content": "", "usage": None, "finish_reason": "stop"},
        ]])
        text, err, usage = complete_text_ex(client, "m", _msg())
        assert err is None
        assert text == "最终答案"
        assert "思考中" not in text


class TestStreamPath:
    """普通对话的流式路径同样不能把思考当答案"""

    def test_length_truncation_reports_instead_of_leaking(self):
        from fr_cli.core.stream import stream_cnt

        client = BudgetClient([_thinking_round()])
        text, usage, elapsed, interrupted = stream_cnt(
            client, "m", _msg(), "zh", max_tokens=4096, silent=True,
        )
        assert "模型在思考……" not in text
        assert "截断" in text

    def test_normal_answer_passes_through(self):
        from fr_cli.core.stream import stream_cnt

        client = BudgetClient([[
            {"content": "答案", "usage": None},
            {"content": "", "usage": None, "finish_reason": "stop"},
        ]])
        text, usage, elapsed, interrupted = stream_cnt(
            client, "m", _msg(), "zh", max_tokens=4096, silent=True,
        )
        assert text.strip() == "答案"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
