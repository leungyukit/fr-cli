"""
回归测试：2026-11 审查发现的缺陷（v2.8.15）
===========================================

本文件锁住本轮 4 个并行审查发现并已修复的缺陷。**每一条都对应一个真实缺陷**
（审查报告里带复现步骤），不是"为了覆盖率"的测试。

分组：
1. 确认通道   —— 默认项被反转成"放行"（高危）、worker 线程驱动主会话
2. 工具执行   —— undo 报成功但不撤销
3. 安装流程   —— 超时永不触发、只杀直接子进程
4. 截断可见性 —— 团队聚合丢掉标注、备用 provider 绕过标注、漏斗行为不一致
5. 用量记账   —— record_usage 签名不匹配 ⇒ /usage 恒为 0
6. TUI        —— 选择器丢标题、把"敲 n"变成"确认是"、Shift+Enter 注册失败即崩
7. 计划模式   —— 工具结果丢成功步骤、图例中英混排、tool: None 渲染成 "None"
8. 其它       —— 无头模式候选列表消失、团队 token 预算无视 /limit
"""
import ast
import os
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest


# ==================================================================
# 1. 确认通道
# ==================================================================


class TestConfirmChannelDefaults:
    """``ask_choice`` 的 ``default_index`` 必须一路传到底"""

    @pytest.fixture(autouse=True)
    def _reset(self):
        from fr_cli.security.interactive import BROKER

        BROKER.disable()
        yield
        BROKER.disable()

    def test_broker_path_keeps_default_index(self):
        """高危：中转站路径曾把 ``default_index=1``（默认"取消"）丢掉 → 索引恒为 0

        后果：用户一路回车就会"覆盖已有 Agent"/"授权 autonomous 系统级操作"。
        """
        from fr_cli.security.interactive import BROKER, ask_choice

        BROKER.enable()
        result = {}

        def worker():
            result["v"] = ask_choice(
                "Agent [x] 已存在，是否覆盖?",
                [("y", "覆盖"), ("n", "取消")],
                default_index=1,
            )

        t = threading.Thread(target=worker, daemon=True)
        t.start()
        deadline = time.time() + 3
        while not BROKER.has_pending() and time.time() < deadline:
            time.sleep(0.01)
        assert BROKER.has_pending()

        # 默认选中项必须是"取消"
        assert BROKER.pending_index() == 1
        assert BROKER.deliver_current() is True
        t.join(timeout=3)
        assert result.get("v") == "n"

    def test_pending_confirm_default_index_is_kept(self):
        from fr_cli.security.interactive import PendingConfirm

        p = PendingConfirm("sec_read", "x", [("y", "是"), ("n", "否")], index=1)
        assert p.index == 1
        assert p.current_value == "n"

    def test_default_index_out_of_range_is_clamped(self):
        from fr_cli.security.interactive import PendingConfirm

        p = PendingConfirm("k", "x", [("y", "是")], index=9)
        assert p.index == 0

    def test_worker_thread_does_not_drive_main_session(self):
        """worker 线程不得驱动主线程的 PromptSession（两个读者抢 stdin = 假死）"""
        from fr_cli.security import interactive

        class FakePrompt:
            def __init__(self):
                self.called = False

            def select_choice(self, *a, **k):
                self.called = True
                return "y"

        prompt = FakePrompt()
        out = {}

        def worker():
            out["v"] = interactive.ask_choice("问", [("y", "是")], state=None)

        # 登记进程级 prompt（模拟 REPL 有主会话）
        interactive.set_active_prompt(prompt)
        try:
            t = threading.Thread(target=worker, daemon=True)
            t.start()
            t.join(timeout=3)
        finally:
            interactive.set_active_prompt(None)
        assert prompt.called is False, "后台线程驱动了主会话"
        assert out.get("v") is None      # fail-closed


# ==================================================================
# 2. 工具执行：undo
# ==================================================================


class TestUndoActuallyUndoes:
    """``undo`` 曾"报成功但什么都没撤销"（弹的是消息列表的**副本**）"""

    def _deps(self, messages):
        lock = threading.RLock()
        state = SimpleNamespace(messages=list(messages), message_lock=lambda: lock)
        deps = SimpleNamespace(
            cfg={}, client=None, model_name=None, lang="zh", state=state
        )
        return deps, state

    def test_undo_removes_last_message(self):
        from fr_cli.command.registry import get_registry

        msgs = [
            {"role": "system", "content": "s"},
            {"role": "user", "content": "u"},
            {"role": "assistant", "content": "a"},
        ]
        deps, state = self._deps(msgs)
        res = get_registry().dispatch(deps, "undo")
        assert res.is_ok(), res.error
        assert len(state.messages) == 2, "撤销后消息数没变 —— undo 是假的"
        assert state.messages[-1]["role"] == "user"

    def test_undo_on_empty_history_fails(self):
        from fr_cli.command.registry import get_registry

        deps, state = self._deps([{"role": "system", "content": "s"}])
        res = get_registry().dispatch(deps, "undo")
        assert res.is_fail()


# ==================================================================
# 3. 安装流程
# ==================================================================


class TestInstallTimeout:

    def test_timeout_triggers_while_subprocess_keeps_outputting(self):
        """超时判定必须在循环体顶部

        回归：pip 进度条用 \\r，文本模式会拆成独立行 → 队列一直非空
        → 永远走不到 queue.Empty 分支 → deadline 从不被检查 → 无限跑。
        """
        from fr_cli.dynamic_builder import dependency_manager as dm

        cmd = [
            sys.executable, "-u", "-c",
            "import time\n"
            "while True:\n"
            "    print('X', flush=True)\n"
            "    time.sleep(0.01)\n",
        ]
        t0 = time.time()
        res = dm._pip_install_streaming("fake", lang="zh", timeout=2, cmd=cmd)
        elapsed = time.time() - t0
        assert res.is_fail()
        assert "超时" in (res.error or "")
        assert elapsed < 20, f"超时没有及时生效（跑了 {elapsed:.1f}s）"

    def test_kill_terminates_grandchildren(self):
        """超时必须杀掉**整个进程组**（孙进程也要死）

        回归：只 ``proc.kill()`` 时孙进程会被 reparent 到 init 继续跑，
        继续占 CPU、继续往构建目录写文件。
        """
        from fr_cli.dynamic_builder import dependency_manager as dm

        script = (
            "import subprocess, sys, time\n"
            "g = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
            "print(g.pid, flush=True)\n"
            "time.sleep(60)\n"
        )
        proc = subprocess.Popen(
            [sys.executable, "-u", "-c", script],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            start_new_session=True,
        )
        try:
            gpid = int(proc.stdout.readline().strip())
            dm._kill(proc)
            # 孙进程应当被一起带走
            deadline = time.time() + 5
            alive = True
            while time.time() < deadline:
                try:
                    os.kill(gpid, 0)
                except OSError:
                    alive = False
                    break
                time.sleep(0.1)
            assert alive is False, "孙进程在超时后仍然存活"
        finally:
            try:
                proc.kill()
            except Exception:
                pass

    def test_result_fail_keeps_error_type(self):
        """Result.fail 必须带 error_type（项目契约）"""
        from fr_cli.dynamic_builder import dependency_manager as dm

        res = dm._pip_install_streaming("fake", lang="zh", cmd=["/nonexistent-binary-xyz"])
        assert res.is_fail()
        assert res.error_type, "error_type 丢了 —— 错误账本无法分类"


# ==================================================================
# 4. 截断可见性
# ==================================================================


class TestTruncationVisibility:

    def test_team_aggregate_keeps_truncation_marker(self):
        """多成员聚合时，成员被截断 → 最终答案**自己**也要带标注

        回归：标注只进了 prompt，LLM 复述与否全看它心情 ——
        实测它直接给"综合结论：一切正常。"，"截断"二字完全消失。
        """
        import fr_cli.core.llm.completion as completion
        from fr_cli.agent.team import MAIN_MEMBER, AgentTeam

        monkey = pytest.MonkeyPatch()
        monkey.setattr(
            completion, "complete_text_ex",
            lambda *a, **k: ("最终答案", None, {}),
        )
        try:
            team = AgentTeam(SimpleNamespace(cfg={}, lang="zh", limit=8192))
            out = team._aggregate("任务", [
                {"title": "a", "member": MAIN_MEMBER, "ok": True,
                 "output": "甲产出", "error": None},
                {"title": "b", "member": "coder", "ok": False, "truncated": True,
                 "output": "半截产出", "error": "模型输出被 token 预算截断"},
            ])
        finally:
            monkey.undo()
        assert "最终答案" in out
        assert "截断" in out, "聚合结果丢掉了截断标注"

    def test_team_budget_respects_user_limit(self):
        """团队 token 预算要尊重 /limit（此前硬编码 8192）"""
        from fr_cli.agent.team import TEAM_MAX_TOKENS, team_max_tokens

        # 用户设了更大的上限 → 不该被压回 8192
        assert team_max_tokens(SimpleNamespace(limit=32000)) == 32000
        # 没设 / 非法值 → 用默认值
        assert team_max_tokens(SimpleNamespace(limit=None)) == TEAM_MAX_TOKENS
        assert team_max_tokens(SimpleNamespace(limit="垃圾")) == TEAM_MAX_TOKENS
        # 设得更小 → 仍有推理模型的安全下限
        assert team_max_tokens(SimpleNamespace(limit=1024)) == TEAM_MAX_TOKENS


# ==================================================================
# 5. 用量记账
# ==================================================================


class TestUsageAccounting:
    """``record_usage`` 曾传 ``usage=`` 关键字 → TypeError → 被 except 吞掉

    后果：主对话路径的 token 用量**一条都没记上**，``/usage`` 永远显示 0。
    """

    def test_record_usage_actually_records(self, tmp_path, monkeypatch):
        import fr_cli.core.chat.helpers as helpers

        tracker = SimpleNamespace(records=[])

        def fake_record(provider, model, prompt_tokens, completion_tokens,
                        total_tokens=None, cost=None):
            tracker.records.append({
                "provider": provider, "model": model,
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": total_tokens,
            })

        tracker.record = fake_record
        state = SimpleNamespace(
            usage=tracker, provider="zhipu", model_name="glm-4-flash",
        )
        helpers.record_usage(state, {
            "prompt_tokens": 60, "completion_tokens": 40, "total_tokens": 100,
        })
        assert tracker.records, "usage 没有被记录 —— /usage 会一直是 0"
        rec = tracker.records[0]
        assert rec["prompt_tokens"] == 60
        assert rec["completion_tokens"] == 40
        assert rec["total_tokens"] == 100

    def test_record_usage_accepts_input_output_aliases(self):
        import fr_cli.core.chat.helpers as helpers

        tracker = SimpleNamespace(records=[])

        def fake_record(provider, model, prompt_tokens, completion_tokens,
                        total_tokens=None, cost=None):
            tracker.records.append((prompt_tokens, completion_tokens, total_tokens))

        tracker.record = fake_record
        state = SimpleNamespace(usage=tracker, provider="p", model_name="m")
        helpers.record_usage(state, {"input_tokens": 7, "output_tokens": 3})
        assert tracker.records == [(7, 3, None)]


# ==================================================================
# 6. TUI 选择器
# ==================================================================


class _FakeSession:
    """够用的 PromptSession 桩"""

    def __init__(self, result):
        self.result = result
        self.key_bindings = None
        self.prompt_texts = []

    def prompt(self, text, **kw):
        self.prompt_texts.append(text)
        return self.result


def _tui(result):
    from fr_cli.ui.prompt.tui import FanRenPrompt

    p = FanRenPrompt.__new__(FanRenPrompt)
    p._session = _FakeSession(result)
    p.state = SimpleNamespace(lang="zh")
    return p


class TestSelectChoice:

    def test_typed_answer_wins_over_highlighted_item(self):
        """安全：用户敲 "n" 回车，不得被当成"确认默认高亮项（是）"

        回归：``select_choice`` 只看高亮项，把用户键入的**拒绝**静默丢弃，
        默认的**放行**被确认。
        """
        p = _tui("n")
        value = p.select_choice("是否覆盖?", [("y", "覆盖"), ("n", "取消")])
        assert value == "n"

    def test_typed_answer_is_case_insensitive(self):
        p = _tui("N")
        assert p.select_choice("?", [("y", "覆盖"), ("n", "取消")]) == "n"

    def test_cancel_returns_none(self):
        p = _tui(None)
        assert p.select_choice("?", [("y", "是")]) is None

    def test_escape_cancel_returns_none(self):
        p = _tui("__cancel__")
        assert p.select_choice("?", [("y", "是")]) is None

    def test_empty_text_falls_back_to_highlight(self):
        """没敲任何东西 → 用高亮项（方向键交互的正常路径）"""
        p = _tui("")
        assert p.select_choice("?", [("y", "是"), ("n", "否")]) == "y"

    def test_title_is_rendered(self):
        """标题必须显示出来（此前只渲染选项，用户不知道在问什么）"""
        p = _tui("y")
        p.select_choice("是否覆盖 Agent?", [("y", "覆盖")], desc="xx")
        rendered = p._session.prompt_texts[0]()
        texts = [t for _style, t in rendered]
        assert any("是否覆盖 Agent?" in t for t in texts)
        assert any("xx" in t for t in texts)

    def test_default_index_selects_expected_option(self):
        p = _tui("")
        assert p.select_choice("?", [("y", "是"), ("n", "否")], default_index=1) == "n"


class TestShiftEnterRegistration:

    def test_registration_failure_does_not_crash(self):
        """ensure_shift_enter() 失败时不能崩（应降级为只有 Ctrl+S）

        回归：``kb.add("s-enter")`` 在 Keys 枚举里没有该成员时抛
        ValueError → 整条 _init_tty 链崩掉 → **整个 REPL 起不来**。
        """
        from fr_cli.ui.prompt.tui import FanRenPrompt

        p = FanRenPrompt.__new__(FanRenPrompt)
        p._shift_enter_ok = False
        kb = p._build_keybindings()      # 不该抛
        assert kb is not None
        assert kb.get_bindings_for_keys(("c-s",))

    def test_registration_success_registers_shift_enter(self):
        from fr_cli.ui.prompt.keys import SHIFT_ENTER, ensure_shift_enter
        from fr_cli.ui.prompt.tui import FanRenPrompt

        assert ensure_shift_enter() is True, "Shift+Enter 注册失败"
        p = FanRenPrompt.__new__(FanRenPrompt)
        p._shift_enter_ok = True
        kb = p._build_keybindings()
        assert kb.get_bindings_for_keys((SHIFT_ENTER,))


# ==================================================================
# 7. 计划模式
# ==================================================================


class TestPlanSummary:

    def test_summary_includes_successful_steps(self):
        """工具结果必须含**成功**步骤（AI 才知道哪些工具成功了）"""
        from fr_cli.core.plan_ui import render_execution_summary

        out = render_execution_summary(
            [(True, "写文件完成"), (False, "炸了")],
            {"steps": [{"tool": "write_file"}, {"tool": "web_search"}]},
            lang="zh",
        )
        assert "write_file" in out, "成功步骤从工具结果里消失了"
        assert "web_search" in out

    def test_tool_none_renders_as_question_mark(self):
        """``tool: None`` 不能渲染成 "None"（显式存在时 .get 默认值不生效）"""
        from fr_cli.core.plan_ui import render_plan_beautiful, render_step_checklist

        out = render_plan_beautiful({"steps": [{"tool": None, "description": "说明"}]})
        assert "None" not in out
        assert "?" in out

        out = render_step_checklist(
            {"steps": [{"tool": None, "description": "说明"}]},
            ["pending"],
        )
        assert "None" not in out

    def test_legend_prefix_is_localized(self):
        """英文界面不该出现中文"图例:" """
        from fr_cli.core.plan.generator import render_plan

        out = render_plan({"steps": [{"tool": "x", "description": "d"}]}, lang="en")
        assert "图例" not in out
        assert "Legend" in out


# ==================================================================
# 8. 其它
# ==================================================================


class TestHeadlessCandidateList:
    """无头模式（bot）下候选命令列表不能消失"""

    def test_candidates_printed_in_headless_mode(self, capsys):
        from fr_cli.repl.router import dispatch

        state = SimpleNamespace(headless=True, cfg={}, aliases={})
        dispatch(state, "/a")
        out = capsys.readouterr().out
        assert "个命令以" in out or "命令以" in out
        # 候选名必须列出来（bot 靠它把列表发回聊天窗口）
        assert "/agent" in out or "agent" in out


class TestProxyAnsiLeak:
    """REPL 的 AI 对话期跑在 ``prompt_toolkit.patch_stdout`` 代理里 ——
    代理会把 ANSI 的 ESC 字节替换成字面 '?'，用户看到 ``?[93m…`` 乱码。

    项目用 ``ui.print_styled()`` 解决（颜色不可用时自动剥序列）。
    **裸 print + 颜色常量**会绕过这层保护。

    ⚠️ 本守卫只盯**本次改动新增的行** —— 老代码里本来就有一批同类问题
    （db.py / remote.py / runner.py 等），那是历史债，不该在本次 diff 里
    混进来。要清历史债请单独开一次改动。
    """

    #: 会在 worker 线程里执行（因而落在代理期）的模块
    WORKER_MODULES = (
        "fr_cli/core/stream.py",
        "fr_cli/core/plan/executor.py",
        "fr_cli/core/chat/pipeline.py",
        "fr_cli/core/chat/pipeline_post.py",
        "fr_cli/core/chat/pipeline_intent.py",
        "fr_cli/dynamic_builder/dependency_manager.py",
        "fr_cli/dynamic_builder/runner.py",
        "fr_cli/memory/history.py",
        "fr_cli/memory/session.py",
        "fr_cli/memory/incremental.py",
        "fr_cli/agent/artifact_detector.py",
        "fr_cli/agent/team.py",
        "fr_cli/agent/swarm.py",
        "fr_cli/agent/builtins/db.py",
        "fr_cli/agent/builtins/remote.py",
        "fr_cli/weapon/fs.py",
        "fr_cli/weapon/fs_diff.py",
    )

    #: 颜色常量名（出现在 print 的参数里就是"打了色"）
    COLOR_NAMES = {"RED", "GREEN", "YELLOW", "CYAN", "MAGENTA", "DIM", "RESET", "BOLD"}

    @staticmethod
    def _added_lines(repo, rel):
        """该文件在 ``git diff HEAD`` 里**新增行**的行号集合。

        解析 hunk 头 ``@@ -a,b +c,d @@`` → 新文件从 c 行开始。
        没有 git / 不是仓库时返回空集（守卫跳过）。
        """
        import re
        import subprocess

        try:
            out = subprocess.run(
                ["git", "diff", "HEAD", "--", rel],
                cwd=str(repo), capture_output=True, text=True, timeout=20,
            ).stdout
        except Exception:
            return set()
        added = set()
        new_line = 0
        for line in out.split("\n"):
            m = re.match(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@", line)
            if m:
                new_line = int(m.group(1))
                continue
            if line.startswith("+") and not line.startswith("+++"):
                added.add(new_line)
                new_line += 1
            elif line.startswith("-"):
                continue
            elif line.startswith(" "):
                new_line += 1
        return added

    def test_no_new_bare_colored_print_in_worker_modules(self):
        """本次新增的代码里不允许出现"裸 print + 颜色常量" """
        import pathlib

        repo = pathlib.Path(__file__).resolve().parent.parent
        offenders = []
        for rel in self.WORKER_MODULES:
            path = repo / rel
            if not path.exists():
                continue
            added = self._added_lines(repo, rel)
            if not added:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                fn = node.func
                if not (isinstance(fn, ast.Name) and fn.id == "print"):
                    continue
                if node.lineno not in added:
                    continue          # 老代码，不算本次引入
                names = set()
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Name):
                        names.add(sub.id)
                    elif isinstance(sub, ast.Attribute):
                        names.add(sub.attr)
                if names & self.COLOR_NAMES:
                    offenders.append(f"{rel}:{node.lineno}")
        assert not offenders, (
            "这些模块会在 patch_stdout 代理期执行，裸 print 打色会泄漏成 "
            f"'?[93m' 乱码（改用 ui.print_styled）：{offenders}"
        )


class TestProviderFinishReason:
    """截断检测依赖 finish_reason —— 这两个 provider 曾从不透出它"""

    def test_anthropic_maps_max_tokens_to_length(self):
        import json

        from fr_cli.core.llm.anthropic_compat import AnthropicCompatibleClient

        events = [
            {"type": "content_block_delta", "delta": {"text": "半截"}},
            {"type": "message_delta", "delta": {"stop_reason": "max_tokens"},
             "usage": {"input_tokens": 5, "output_tokens": 7}},
            {"type": "message_stop"},
        ]
        payload = "".join(f"data: {json.dumps(e)}\n\n" for e in events)

        class FakeResponse:
            def iter_lines(self):
                for line in payload.split("\n"):
                    if line:
                        yield line.encode("utf-8")

        client = AnthropicCompatibleClient(api_key="k" * 12, base_url="http://x")
        chunks = list(client._parse_sse(FakeResponse(), None))
        assert any(c.get("finish_reason") == "length" for c in chunks), \
            "Anthropic 的 max_tokens 没映射成 length"

    def test_wenxin_passes_finish_reason(self):
        """文心客户端要透出 finish_reason（否则截断检测对它完全失效）"""
        import inspect

        from fr_cli.core.llm.wenxin import WenxinLLMClient

        src = inspect.getsource(WenxinLLMClient)
        assert "finish_reason" in src


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
