"""
回归测试：计划模式的步骤状态符号
================================

需求：每个计划的步骤完成状态要用**不同颜色的符号**标记出来，让用户一眼分清
"还没开始 / 正在跑 / 已完成 / 失败 / 跳过"。

实现落点
--------
- ``fr_cli/core/plan_ui.py::STEP_STATUS_SPECS`` —— 符号与颜色的**单一真相源**
  （○ 待执行 / ◐ 执行中 / ● 完成 / ✗ 失败 / ⊘ 跳过）
- ``render_plan_beautiful``（审批前的计划预览）—— 每步带 ○
- ``render_plan``（基础版，/mode plan 走这条）—— 每步带 ○
- ``render_execution_progress`` —— 此前 pending/running 的图标是**空字符串**，
  未开始与进行中的步骤在终端上完全看不出区别；现在补齐
- ``render_step_checklist`` —— 执行收尾的完整清单，每步一个彩色符号
- ``fr_cli/core/plan/executor.py`` —— 执行过程中逐步标记（◐ → ● / ✗），
  且改用 ``print_styled``（裸 print 打 ANSI 会在 patch_stdout 代理期变成
  ``?[32m`` 乱码）
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


@pytest.fixture(autouse=True)
def _no_color(monkeypatch):
    """测试期间禁用颜色 —— 断言纯符号更稳"""
    monkeypatch.setenv("NO_COLOR", "1")


class TestStatusSpecs:
    """状态符号表本身"""

    def test_five_states_defined(self):
        from fr_cli.core.plan_ui import STEP_STATUS_SPECS

        assert set(STEP_STATUS_SPECS) == {
            "pending", "running", "completed", "failed", "skipped"
        }

    def test_each_state_has_distinct_icon(self):
        """五个状态的符号互不相同"""
        from fr_cli.core.plan_ui import STEP_STATUS_SPECS

        icons = [spec[0] for spec in STEP_STATUS_SPECS.values()]
        assert len(set(icons)) == len(icons)

    def test_each_state_has_distinct_color(self, monkeypatch):
        """五个状态的**颜色**互不相同 —— 需求核心

        注意：``fr_cli.ui.ui`` 的颜色常量是**活引用**（关色后实时解析成空串），
        所以必须在"开色"状态下比较解析后的实际颜色值。
        """
        from fr_cli.ui import ui as ui_mod
        from fr_cli.core.plan_ui import STEP_STATUS_SPECS

        monkeypatch.delenv("NO_COLOR", raising=False)
        monkeypatch.setenv("FORCE_COLOR", "1")
        old_no_color = ui_mod._NO_COLOR
        try:
            ui_mod.set_no_color(False)
            colors = [str(spec[1]) for spec in STEP_STATUS_SPECS.values()]
        finally:
            ui_mod.set_no_color(old_no_color)

        assert len(set(colors)) == len(colors)
        assert all(c for c in colors), f"有状态没配颜色: {colors}"

    def test_known_symbols(self):
        """符号固定为约定的几何字符（终端普遍有，且不占两格）"""
        from fr_cli.core.plan_ui import STEP_STATUS_SPECS

        assert STEP_STATUS_SPECS["pending"][0] == "○"
        assert STEP_STATUS_SPECS["running"][0] == "◐"
        assert STEP_STATUS_SPECS["completed"][0] == "●"
        assert STEP_STATUS_SPECS["failed"][0] == "✗"
        assert STEP_STATUS_SPECS["skipped"][0] == "⊘"

    def test_unknown_status_does_not_raise(self):
        """未知状态回退成 '?'，不抛异常"""
        from fr_cli.core.plan_ui import step_status_spec

        icon, _color, _label = step_status_spec("不存在的状态")
        assert icon == "?"

    def test_render_status_icon_plain(self):
        """无色时只返回纯符号"""
        from fr_cli.core.plan_ui import render_status_icon

        assert render_status_icon("completed", use_color=False) == "●"
        assert render_status_icon("failed", use_color=False) == "✗"

    def test_legend_lists_all_states(self):
        """图例列出全部五个状态"""
        from fr_cli.core.plan_ui import render_status_legend

        legend = render_status_legend("zh")
        for icon in ("○", "◐", "●", "✗", "⊘"):
            assert icon in legend

    def test_legend_english(self):
        """英文图例不崩"""
        from fr_cli.core.plan_ui import render_status_legend

        legend = render_status_legend("en")
        assert "●" in legend
        assert "failed" in legend


class TestPlanPreviewSymbols:
    """计划预览（审批前）每步都带状态符号"""

    def _plan(self):
        return {
            "goal": "目标",
            "summary": "摘要",
            "steps": [
                {"tool": "read_file", "description": "读文件"},
                {"tool": "shell", "description": "跑命令"},
            ],
        }

    def test_beautiful_render_has_pending_icon(self):
        from fr_cli.core.plan_ui import render_plan_beautiful

        out = render_plan_beautiful(self._plan(), lang="zh", use_color=False)
        assert "○" in out
        # 每一步都带符号（两行步骤 → 两个 ○）
        assert out.count("○") >= 2

    def test_beautiful_render_has_legend(self):
        from fr_cli.core.plan_ui import render_plan_beautiful

        out = render_plan_beautiful(self._plan(), lang="zh", use_color=False)
        assert "图例" in out

    def test_basic_render_has_pending_icon(self):
        """基础版 render_plan（/mode plan 走这条）也带符号"""
        from fr_cli.core.plan.generator import render_plan

        out = render_plan(self._plan(), "zh")
        assert "○" in out

    def test_basic_render_english_has_icon(self):
        from fr_cli.core.plan.generator import render_plan

        out = render_plan(self._plan(), "en")
        assert "○" in out


class TestExecutionProgressIcons:
    """单步进度图标 —— pending/running 此前是空字符串"""

    def test_pending_has_icon(self):
        from fr_cli.core.plan_ui import render_execution_progress

        out = render_execution_progress(1, 3, "read_file", "pending", use_color=False)
        assert "○" in out

    def test_running_has_icon(self):
        from fr_cli.core.plan_ui import render_execution_progress

        out = render_execution_progress(1, 3, "shell", "running", use_color=False)
        assert "◐" in out

    def test_completed_has_icon(self):
        from fr_cli.core.plan_ui import render_execution_progress

        out = render_execution_progress(1, 3, "shell", "completed", use_color=False)
        assert "●" in out

    def test_failed_has_icon(self):
        from fr_cli.core.plan_ui import render_execution_progress

        out = render_execution_progress(1, 3, "shell", "failed", use_color=False)
        assert "✗" in out

    def test_skipped_has_icon(self):
        from fr_cli.core.plan_ui import render_execution_progress

        out = render_execution_progress(1, 3, "shell", "skipped", use_color=False)
        assert "⊘" in out


class TestStepChecklist:
    """执行收尾的完整清单"""

    def _plan(self):
        return {
            "steps": [
                {"tool": "read_file", "description": "读文件"},
                {"tool": "shell", "description": "跑命令"},
                {"tool": "write_file", "description": "写文件"},
            ]
        }

    def test_each_step_gets_its_own_icon(self):
        from fr_cli.core.plan_ui import render_step_checklist

        out = render_step_checklist(
            self._plan(),
            ["completed", "failed", "pending"],
            use_color=False,
        )
        assert "●" in out
        assert "✗" in out
        assert "○" in out

    def test_missing_status_defaults_to_pending(self):
        from fr_cli.core.plan_ui import render_step_checklist

        out = render_step_checklist(self._plan(), [], use_color=False)
        assert out.count("○") == 3

    def test_results_preview_included(self):
        from fr_cli.core.plan_ui import render_step_checklist

        out = render_step_checklist(
            self._plan(),
            ["completed", "failed", "pending"],
            results=[(True, "写入了 3 个文件"), (False, "命令退出码 1"), (True, "")],
            use_color=False,
        )
        assert "写入了 3 个文件" in out
        assert "命令退出码 1" in out

    def test_handles_non_dict_step(self):
        """步骤不是 dict 时不崩"""
        from fr_cli.core.plan_ui import render_step_checklist

        out = render_step_checklist({"steps": [None, "x"]}, ["pending", "failed"],
                                    use_color=False)
        assert "○" in out
        assert "✗" in out


class TestExecutePlanMarksStatus:
    """execute_plan / execute_step 的逐步标记与收尾清单"""

    def _make_state(self, fail_tools=()):
        from types import SimpleNamespace
        from fr_cli.core.result import Result

        class FakeExecutor:
            def invoke_tool(self, tool, params, source=None):
                if tool in fail_tools:
                    return Result.fail("工具炸了")
                return Result.ok(f"{tool} 的输出")

            def execute(self, cmd, **kwargs):
                return Result.ok("命令输出")

        state = SimpleNamespace(executor=FakeExecutor())
        return state

    def test_success_step_marked_completed(self, capsys):
        from fr_cli.core.plan.executor import execute_plan

        state = self._make_state()
        plan = {"steps": [{"tool": "read_file", "description": "读文件"}]}

        results = execute_plan(state, plan, lang="zh")

        assert results == [(True, "read_file 的输出")]
        out = capsys.readouterr().out
        # 执行中有 ◐，完成后有 ●
        assert "◐" in out
        assert "●" in out

    def test_failed_step_marked_failed(self, capsys):
        from fr_cli.core.plan.executor import execute_plan

        state = self._make_state(fail_tools={"shell"})
        plan = {"steps": [{"tool": "shell", "description": "跑命令"}]}

        results = execute_plan(state, plan, lang="zh")

        assert results[0][0] is False
        out = capsys.readouterr().out
        assert "✗" in out

    def test_checklist_printed_at_end(self, capsys):
        """收尾打印完整清单（每步一个状态符号）"""
        from fr_cli.core.plan.executor import execute_plan

        state = self._make_state(fail_tools={"shell"})
        plan = {
            "steps": [
                {"tool": "read_file", "description": "读文件"},
                {"tool": "shell", "description": "跑命令"},
            ]
        }

        execute_plan(state, plan, lang="zh")

        out = capsys.readouterr().out
        assert "步骤状态" in out
        assert "●" in out
        assert "✗" in out

    def test_no_raw_ansi_escape_in_output(self, capsys):
        """输出里不能有裸 ESC 序列 —— patch_stdout 代理期会变成 ?[32m 乱码"""
        from fr_cli.core.plan.executor import execute_plan

        state = self._make_state()
        plan = {"steps": [{"tool": "read_file", "description": "读文件"}]}

        execute_plan(state, plan, lang="zh")

        out = capsys.readouterr().out
        assert "\x1b[" not in out


class TestSummaryOnlyListsFailures:
    """收尾汇总不再重复刷一遍全部步骤（清单已由执行器打印）"""

    def test_failed_step_listed(self):
        from fr_cli.core.plan_ui import render_execution_summary

        out = render_execution_summary(
            [(True, "好"), (False, "炸了")],
            {"steps": [{"tool": "a"}, {"tool": "b"}]},
            lang="zh",
        )
        assert "✗" in out
        assert "炸了" in out

    def test_all_success_no_failure_section(self):
        from fr_cli.core.plan_ui import render_execution_summary

        out = render_execution_summary(
            [(True, "好"), (True, "也好")],
            {"steps": [{"tool": "a"}, {"tool": "b"}]},
            lang="zh",
        )
        assert "完美执行" in out
        # 全部成功时不再重复列步骤
        assert "✗" not in out
