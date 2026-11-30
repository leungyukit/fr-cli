"""
计划执行与结果汇总：execute_step / execute_plan / summarize_execution
"""
from typing import Any, Dict, List, Optional, Tuple

from fr_cli.core.stream import stream_cnt
from fr_cli.ui.ui import CYAN, DIM, GREEN, RED, RESET, print_styled

from fr_cli.core.plan.generator import render_plan
from fr_cli.core.plan.prompts import SUMMARY_PROMPT_EN, SUMMARY_PROMPT_ZH


def _resolve_step_params(step: Dict[str, Any], step_results: List[Tuple[bool, str]]) -> Dict[str, Any]:
    """
    回填步骤参数中的依赖引用。
    支持 {{stepN.result}} 或 depends_on_step 标记。
    """
    params = dict(step.get("params", {}))
    if not params:
        return params

    # 处理 depends_on_step
    dep_idx = params.pop("depends_on_step", None)
    if dep_idx is not None:
        try:
            dep_idx = int(dep_idx) - 1  # 1-based -> 0-based
            if 0 <= dep_idx < len(step_results):
                success, result = step_results[dep_idx]
                if success:
                    # 如果步骤本身有明确的输入参数名，回填其值
                    # 否则把 result 作为通用 content/query
                    if "content" not in params and "query" not in params:
                        # 启发式：若结果不太长，作为 content；否则作为 query 摘要
                        params["content"] = result[:2000]
        except (ValueError, TypeError):
            pass

    # 处理模板变量 {{stepN.result}}
    resolved = {}
    for k, v in params.items():
        if isinstance(v, str):
            for i in range(len(step_results), 0, -1):
                placeholder = f"{{{{step{i}.result}}}}"
                if placeholder in v:
                    success, result = step_results[i - 1]
                    v = v.replace(placeholder, result[:2000] if success else "")
            resolved[k] = v
        else:
            resolved[k] = v
    return resolved


def _fold_text(text: str, max_lines: int = 30, head: int = 15, tail: int = 5) -> str:
    """长结果自动折叠"""
    lines = str(text).splitlines()
    if len(lines) <= max_lines:
        return str(text)
    head_lines = lines[:head]
    tail_lines = lines[-tail:]
    omitted = len(lines) - head - tail
    return "\n".join(head_lines) + f"\n{DIM}  ... ({omitted} lines omitted, use /cat to view full content) ...{RESET}\n" + "\n".join(tail_lines)


def execute_step(state, step: Dict[str, Any], step_idx: int,
                 step_results: List[Tuple[bool, str]], lang: str = "zh") -> Tuple[bool, str]:
    """
    执行单个计划步骤。

    Returns:
        (success, result_text)
    """
    from fr_cli.core.plan_ui import render_status_icon

    tool = step.get("tool")
    description = step.get("description", "")

    if not tool:
        # 无需工具，直接记录描述 —— 这一步是**跳过**（⊘），不是"完成"
        skip_icon = render_status_icon("skipped")
        if lang == "zh":
            print_styled(f"{skip_icon} {DIM}{description or '(无工具步骤，已跳过)'}{RESET}")
        else:
            print_styled(f"{skip_icon} {DIM}{description or '(no-tool step, skipped)'}{RESET}")
        return True, f"(info) {description}"

    params = _resolve_step_params(step, step_results)

    status_label = f"[{step_idx + 1}/{getattr(state, 'active_plan_total_steps', '?')}]"
    # v2.8.15:执行中标记（青色 ◐）—— 与计划预览/收尾清单同一套符号。
    # 注意用 print_styled 而不是裸 print：计划模式跑在 REPL 的 patch_stdout
    # 代理期, 裸打 ANSI 会被 Vt100_Output 把 ESC 换成字面 '?', 用户看到
    # ?[32m 执行步骤…?[0m 乱码（与 generator.render_plan 同一个坑）。
    running_icon = render_status_icon("running")
    if lang == "zh":
        print_styled(f"{running_icon} {CYAN}执行步骤 {status_label} {description}{RESET}")
    else:
        print_styled(f"{running_icon} {CYAN}Step {status_label} {description}{RESET}")

    try:
        if isinstance(tool, str) and tool.startswith("/"):
            # 命令形式，如 /write a.md 内容
            cmd_str = tool.lstrip("/")
            # 尝试把 params 合并成命令参数
            if params:
                # 取第一个非依赖参数作为值
                values = [str(v) for v in params.values() if isinstance(v, (str, int, float, bool))]
                if values:
                    cmd_str += " " + " ".join(f'"{v}"' if " " in str(v) else str(v) for v in values)
            exec_result = state.executor.execute(cmd_str)
            result, error = exec_result.to_tuple()
        else:
            exec_result = state.executor.invoke_tool(tool, params, source="plan")
            result, error = exec_result.to_tuple()

        if error:
            err_text = str(error)
            fail_icon = render_status_icon("failed")
            print_styled(f"{fail_icon} {RED}{status_label} 失败: {err_text}{RESET}")
            return False, err_text

        result_text = str(result) if result is not None else ""
        folded = _fold_text(result_text)
        # v2.8.15:成功也要有标记（此前成功步只有折叠结果，没有状态符号）
        done_icon = render_status_icon("completed")
        print_styled(f"{done_icon} {GREEN}{status_label} 完成{RESET}")
        print_styled(f"{DIM}{folded}{RESET}")
        return True, result_text

    except Exception as e:
        err_text = str(e)
        fail_icon = render_status_icon("failed")
        print_styled(f"{fail_icon} {RED}{status_label} 失败: {err_text}{RESET}")
        return False, err_text


def execute_plan(state, plan: Dict[str, Any], lang: str = "zh") -> List[Tuple[bool, str]]:
    """
    顺序执行计划中的所有步骤。

    Returns:
        step_results: list of (success, result_text)
    """
    steps = plan.get("steps", [])
    state.active_plan_total_steps = len(steps)
    step_results: List[Tuple[bool, str]] = []
    # v2.8.15:逐步记录状态，收尾打印"每步一个彩色符号"的完整清单
    statuses: List[str] = ["pending"] * len(steps)

    for idx, step in enumerate(steps):
        state.plan_step_idx = idx
        statuses[idx] = "running"
        success, result = execute_step(state, step, idx, step_results, lang)
        # 无工具的步骤 = **跳过**（不是"完成"）——
        # 图例里一直有"⊘ 跳过"，但执行器从不产出这个状态 → 用户看到一个
        # 永不出现的图例项。现在让"无工具步骤"真正落成 skipped。
        is_info_step = not (isinstance(step, dict) and step.get("tool"))
        if is_info_step:
            statuses[idx] = "skipped"
        else:
            statuses[idx] = "completed" if success else "failed"
        step_results.append((success, result))

    state.plan_step_idx = len(steps)

    # 收尾：完整步骤清单（每步带最终状态符号 + 结果摘要）
    _print_step_checklist(plan, statuses, step_results, lang)

    return step_results


def _print_step_checklist(plan: Dict[str, Any], statuses: List[str],
                          results: List[Tuple[bool, str]], lang: str = "zh") -> None:
    """打印带状态符号的完整步骤清单（执行收尾）。

    两条进入路径（/mode plan 与 AI 的 enter_plan_mode/exit_plan_mode）都经过
    execute_plan，所以清单只在这里打印一次，收尾汇总不再重复列一遍步骤。
    """
    try:
        from fr_cli.core.plan_ui import render_step_checklist
        text = render_step_checklist(plan, statuses, results=results, lang=lang)
        if not text:
            return
        label = "步骤状态:" if lang == "zh" else "Step status:"
        print_styled(f"{DIM}{label}{RESET}")
        print_styled(text)
        print_styled("")
    except Exception:
        # 清单渲染失败不影响执行结果返回
        pass


def summarize_execution(state, user_input: str, plan: Dict[str, Any],
                        step_results: List[Tuple[bool, str]], lang: str = "zh") -> Tuple[str, Optional[Dict[str, Any]]]:
    """
    调用 LLM 对计划执行结果进行最终汇总。

    Returns:
        (summary_text, usage_dict)
    """
    plan_text = render_plan(plan, lang)

    result_lines = []
    for i, (success, result) in enumerate(step_results, 1):
        status = "成功" if success else "失败" if lang == "zh" else "success" if success else "failed"
        result_lines.append(f"步骤 {i}: [{status}]\n{result[:1500]}")
    results_text = "\n\n".join(result_lines)

    prompt_template = SUMMARY_PROMPT_ZH if lang == "zh" else SUMMARY_PROMPT_EN
    prompt = prompt_template.format(
        user_input=user_input,
        plan_text=plan_text,
        results_text=results_text,
    )

    messages = [
        {"role": "system", "content": "You are a helpful assistant that summarizes task execution results."},
        {"role": "user", "content": prompt},
    ]

    # ⚠️ 用 print_styled 而不是裸 print：计划模式跑在 REPL 的 patch_stdout
    # 代理期，裸打 ANSI 会被 Vt100_Output 把 ESC 换成字面 '?'，
    # 用户看到 ?[2m正在汇总执行结果...?[0m 乱码（与上面 execute_step 同款坑）。
    if lang == "zh":
        print_styled(f"{DIM}正在汇总执行结果...{RESET}")
    else:
        print_styled(f"{DIM}Summarizing results...{RESET}")

    summary, usage, response_time, interrupted = stream_cnt(
        state.client,
        state.model_name,
        messages,
        lang,
        custom_prefix="",
        max_tokens=state.limit,
        silent=False,
    )

    return summary, usage
