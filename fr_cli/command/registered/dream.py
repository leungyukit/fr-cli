"""
注册表分组:梦境整理命令（dream）

(从 services.py 按功能拆分,registry 目录扫描自动加载)
"""
from datetime import datetime

from fr_cli.command.registry import register
from fr_cli.core.result import Result


# ============== 梦境整理（Dream） ==============

@register(
    name="dream",
    description="手动触发 MasterAgent 梦境整理（提炼长期记忆）",
    params={"action": str},
    aliases=["/dream"],
)
def _dream(deps, **kwargs):
    """手动触发梦境整理。

    子命令：
      /dream            立即整理一次
      /dream search <关键词>  搜索长期记忆
      /dream status     显示梦境统计与自动触发状态
    """
    from fr_cli.agent.dream import (
        DreamEngine, get_dream_summary, search_dream_memory,
    )

    action = (kwargs.get("action") or "").strip()
    query = (kwargs.get("query") or "").strip()

    # 复用 MasterAgent 上的共享引擎 —— 手动 /dream 与后台自动触发
    # （空闲看门狗 / 每日定时）必须共用同一个实例：dream_index.json 是
    # 「读-改-写」，两个实例并发写会互相覆盖，把对方刚提炼的主题丢掉。
    state = getattr(deps, "state", None)
    master = getattr(state, "master_agent", None)
    engine = getattr(master, "dream_engine", None)
    if engine is None:
        engine = DreamEngine(client=deps.client, model_name=deps.model_name, lang=deps.lang)

    if action == "search":
        if not query:
            return Result.ok("用法: /dream search <关键词>")
        hits = search_dream_memory(query, limit=5)
        if not hits:
            return Result.ok(f"梦境档案里没有匹配「{query}」的主题")
        lines = [f"梦境档案匹配「{query}」:"]
        for h in hits:
            lines.append(f"  - {h['name']}（{h['count']} 次）")
            for d in h.get("descriptions", [])[:3]:
                lines.append(f"      {d}")
        return Result.ok("\n".join(lines))

    if action == "status":
        s = get_dream_summary()
        msg = "梦境档案\n"
        msg += f"  总次数: {s['total_dreams']}\n"
        msg += f"  最近: {s['last_dream'] or '从未'}\n"
        if s["top_themes"]:
            msg += "  热门主题:\n"
            for t in s["top_themes"]:
                msg += f"    - {t['name']}: {t['count']} 次\n"
        msg += _auto_trigger_lines(engine, state)
        return Result.ok(msg)

    # 立即整理一次
    try:
        result = engine.dream_now()
    except Exception as e:
        return Result.fail(f"梦境整理失败: {e}")
    if result.get("skipped"):
        return Result.ok(f"[>>] 跳过梦境整理: {result.get('reason', '?')}")
    data = result.get("data", {})
    summary = data.get("summary", "")
    themes = data.get("themes", [])
    msg = f"梦境整理完成 ({result.get('saved_at', '?')[:16]})\n"
    if summary:
        msg += f"  摘要: {summary}\n"
    if themes:
        msg += "  提炼主题:\n"
        for t in themes:
            if isinstance(t, dict):
                msg += f"    - {t.get('name', '?')} ({t.get('frequency', '?')}): {t.get('description', '')}\n"
    msg += "  档案已写入 ~/.fr_cli/master/dream_log.md"
    return Result.ok(msg)


def _auto_trigger_lines(engine, state) -> str:
    """拼出两条自动触发的当前状态（/dream status 展示用）"""
    lines = ["  自动触发:"]
    try:
        idle = engine.idle_status()
        if idle.get("watcher_alive"):
            lines.append(
                f"    - 空闲看门狗: 运行中"
                f"（已空闲 {idle.get('idle_minutes')} 分钟）"
            )
        else:
            lines.append("    - 空闲看门狗: 未运行")
    except Exception:
        lines.append("    - 空闲看门狗: 状态未知")
    try:
        hermes = getattr(state, "hermes", None)
        task = None
        if hermes is not None:
            for t in hermes.task_manager.list_tasks():
                if t.task_type == "daily_dream":
                    task = t
                    break
        if task is not None:
            when = (
                datetime.fromtimestamp(task.scheduled_at).strftime("%m-%d %H:%M")
                if task.scheduled_at else "?"
            )
            lines.append(f"    - 每日定时: 已排期，下次 {when}")
        else:
            lines.append("    - 每日定时: 未启用")
    except Exception:
        lines.append("    - 每日定时: 状态未知")
    return "\n".join(lines) + "\n"
