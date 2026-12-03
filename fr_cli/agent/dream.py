"""
MasterAgent Dream 梦境模块 —— 空闲时的记忆整理

参考 OpenClaw/HermesAgent 的"梦境整理"机制：
  - 用户空闲时（默认 30 分钟无新交互），主动触发
  - LLM 整理最近 N 条交互记忆 → 提炼关键经验/偏好/技能
  - 归档到长期记忆（~/.fr_cli/master/dream_log.md），供后续检索

触发方式（三条都真实可用）：
  1. 手动：`/dream` 命令
  2. 空闲：空闲看门狗 —— 连续 ``master.idle_dream_minutes`` 分钟无交互后自动整理
     （默认 30 分钟；0 = 关闭）。看门狗只在**没有任何交互在跑**时触发，
     不会在用户正在对话的半途插进来抢 LLM。
  3. 定时：Hermes 自重排任务 —— 每日 ``master.daily_dream_hour`` 点自动整理一次
     （默认凌晨 3 点；``master.daily_dream_enabled`` = false 可关闭）。
     跑完把 ``scheduled_at`` 拨到下一个凌晨、状态回 PENDING → 天然自重排。

记忆层级：
  - 日志层：~/.fr_cli/master/memory.json（短期，按时间戳）
  - 长期层：~/.fr_cli/master/dream_log.md（提炼后的人类可读）
  - 长期层 JSON：~/.fr_cli/master/dream_index.json（按主题索引，便于检索）
"""
import json
import re
import threading
from datetime import datetime, timedelta
from typing import Optional

from fr_cli.conf import paths as _paths


# 空闲触发：默认 30 分钟无交互后自动整理（0 = 关闭）
DEFAULT_IDLE_DREAM_MINUTES = 30
# 定时触发：默认每日凌晨 3 点
DEFAULT_DAILY_DREAM_HOUR = 3

# Dream 日志文件
DREAM_LOG_FILE = lambda: _paths.MASTER_DIR / "dream_log.md"  # noqa
DREAM_INDEX_FILE = lambda: _paths.MASTER_DIR / "dream_index.json"  # noqa


def next_daily_timestamp(hour: int = DEFAULT_DAILY_DREAM_HOUR, now=None) -> float:
    """算出下一个「每天 hour 点」的时间戳（本地时区）。

    给 Hermes 的每日凌晨梦境整理任务做自重排用：跑完把 ``scheduled_at``
    拨到这个值，状态回 PENDING —— 调度器自然会在下一个凌晨再叫醒它。

    Args:
        hour: 目标小时（0~23，越界会被夹紧）
        now: 基准时间，默认取当前时间

    Returns:
        float: UNIX 时间戳
    """
    now = now or datetime.now()
    try:
        hour = int(hour)
    except (TypeError, ValueError):
        hour = DEFAULT_DAILY_DREAM_HOUR
    hour = max(0, min(23, hour))
    target = now.replace(hour=hour, minute=0, second=0, microsecond=0)
    if target <= now:
        target = target + timedelta(days=1)
    return target.timestamp()


def _ensure_master_dir():
    _paths.MASTER_DIR.mkdir(parents=True, exist_ok=True)


def _load_dream_index():
    """加载长期记忆索引"""
    _ensure_master_dir()
    idx_path = DREAM_INDEX_FILE()
    if not idx_path.exists():
        return {"themes": {}, "last_dream": None, "total_dreams": 0}
    try:
        return json.loads(idx_path.read_text(encoding="utf-8"))
    except Exception:
        return {"themes": {}, "last_dream": None, "total_dreams": 0}


def _save_dream_index(idx):
    _ensure_master_dir()
    DREAM_INDEX_FILE().write_text(
        json.dumps(idx, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _append_dream_log(markdown_section):
    """追加 Markdown 章节到 dream_log.md"""
    _ensure_master_dir()
    log_path = DREAM_LOG_FILE()
    if not log_path.exists():
        log_path.write_text(
            "# 长期记忆 · 梦境档案\n\n"
            "> 自动整理 MasterAgent 的长期记忆。每节梦境对应一次整理。\n\n",
            encoding="utf-8",
        )
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(markdown_section)


def _read_recent_interactions(limit=20):
    """从 memory.json 读取最近 N 条交互"""
    memory_path = _paths.MASTER_DIR / "memory.json"
    if not memory_path.exists():
        return []
    try:
        memory = json.loads(memory_path.read_text(encoding="utf-8"))
        return memory.get("interactions", [])[-limit:]
    except Exception:
        return []


def _summarize_interactions_for_prompt(interactions):
    """把交互记录格式化成 LLM 友好的摘要"""
    if not interactions:
        return "（无近期交互记录）"
    lines = []
    for item in interactions:
        time = item.get("time", "?")[:16]
        status = "[OK]" if item.get("success") else "[x]"
        err = f" ({item.get('error_type')})" if not item.get("success") and item.get("error_type") else ""
        tool = item.get("tool", "?")
        inp = (item.get("input") or "")[:60]
        detail = (item.get("detail") or "")[:60]
        lines.append(f"{status} [{time}] {tool}{err} | 输入: {inp} | 结果: {detail}")
    return "\n".join(lines)


DREAM_PROMPT_ZH = """你是核心的「梦中书」，负责在 MasterAgent 空闲时整理记忆。

# 近期交互（按时间顺序）
{interactions}

# 你的任务
1. **提炼经验**：找出反复出现的主题（用户偏好、常用工具、失败模式）
2. **识别偏好**：从输入中提取用户表达过的偏好/习惯/禁区
3. **归纳技能**：哪些工具组合用得好，可以作为最佳实践
4. **改进建议**：哪些失败应该避免，下次怎么改进

# 输出格式（严格 JSON）
```json
{{
  "themes": [
    {{"name": "主题名", "description": "一句话说明", "frequency": "高频/中频/低频"}},
    ...
  ],
  "preferences": ["用户偏好1", "用户偏好2"],
  "best_practices": ["最佳实践1", "最佳实践2"],
  "improvements": ["改进建议1", "改进建议2"],
  "summary": "本次梦境一句话总结（30字内）"
}}
```

只输出 JSON，不要其他文字。"""


class DreamEngine:
    """梦境整理引擎"""

    def __init__(self, client=None, model_name=None, lang="zh", selection_source=None,
                 state_provider=None):
        self.client = client
        self.model_name = model_name
        self.lang = lang
        self.provider = None
        # 可选：选品数据源。提供后，每次 Dream 末尾会顺带跑一次 insight_extract
        # 提炼选品爆款规律，结果自动持久化到 ~/.fr_cli/master/insights/
        # 下次 MasterAgent 启动时，这份洞察会注入到 system prompt
        self.selection_source = selection_source
        # 可选：AppState 提供者。给了它，每次执行前会重新读 client / model /
        # lang —— 空闲看门狗与每日定时都是后台线程，用户中途 /model 换了模型后，
        # 后台拿到的仍是启动时的旧模型，整理记忆该用当下生效的模型才对。
        self._state_provider = state_provider
        self._lock = threading.Lock()
        self._last_interaction_at = None
        self._idle_thread = None
        self._idle_stop = threading.Event()
        # 活动计数：空闲看门狗只在没有任何交互在跑时才触发
        self._activity_lock = threading.Lock()
        self._active_interactions = 0

    # ---------- 与 AppState 同步 ----------

    def _refresh_model(self):
        """从 state 重新读取 client / model / lang / provider"""
        if self._state_provider is None:
            return
        try:
            state = self._state_provider()
        except Exception:
            return
        if state is None:
            return
        client = getattr(state, "client", None)
        if client is not None:
            self.client = client
        model_name = getattr(state, "model_name", None)
        if model_name:
            self.model_name = model_name
        lang = getattr(state, "lang", None)
        if lang:
            self.lang = lang
        provider = getattr(state, "provider", None)
        if provider:
            self.provider = provider

    # ---------- 交互活跃度（空闲检测的真相源） ----------

    def begin_interaction(self):
        """标记一次交互开始。

        空闲看门狗只在**没有任何交互在跑**时才触发 Dream —— 否则会在用户
        正在对话的半途插进来抢 LLM，还会把半轮对话写进记忆档案。
        """
        with self._activity_lock:
            self._active_interactions += 1
            self._last_interaction_at = datetime.now()

    def end_interaction(self):
        """标记一次交互结束（顺带重置空闲计时）"""
        with self._activity_lock:
            if self._active_interactions > 0:
                self._active_interactions -= 1
            self._last_interaction_at = datetime.now()

    def notify_interaction(self):
        """仅重置空闲计时（不改变进行中的交互计数）"""
        with self._activity_lock:
            self._last_interaction_at = datetime.now()

    def idle_status(self) -> dict:
        """返回空闲看门狗状态（供 /dream status 展示）"""
        with self._activity_lock:
            last = self._last_interaction_at
            active = self._active_interactions
        idle_minutes = None
        if last is not None:
            idle_minutes = round((datetime.now() - last).total_seconds() / 60, 1)
        return {
            "watcher_alive": bool(self._idle_thread and self._idle_thread.is_alive()),
            "last_interaction_at": last.isoformat() if last else None,
            "idle_minutes": idle_minutes,
            "active_interactions": active,
        }

    # ---------- 空闲看门狗 ----------

    def auto_dream_allowed(self) -> bool:
        """自动触发是否允许。

        MasterAgent 被 ``/master off`` 关掉后，``memory.json`` 就**不再更新**了
        —— 此时自动整理只是把同一批旧交互反复重写一遍，每 30 分钟烧一次
        LLM，产出为零。所以 MasterAgent 停用时直接不触发。

        手动 ``/dream`` 不受此限制 —— 用户显式要求就该照做。
        """
        if self._state_provider is None:
            return True
        try:
            state = self._state_provider()
        except Exception:
            return True
        master = getattr(state, "master_agent", None)
        if master is None:
            return True
        try:
            return bool(master.is_enabled())
        except Exception:
            return True

    def start_idle_watcher(self, idle_minutes: int = DEFAULT_IDLE_DREAM_MINUTES,
                           on_dream=None, check_interval: Optional[float] = None):
        """启动空闲监听线程：超过 idle_minutes 无交互时触发 Dream

        Args:
            idle_minutes: 空闲分钟数（默认 30；<= 0 表示关闭）
            on_dream: Dream 完成后的回调（可选），参数为 dream_result dict
            check_interval: 检查间隔秒数。默认按 idle_minutes 自适应：
                30 分钟 → 60 秒一查；测试可用更小的 idle_minutes 缩短粒度。

        Returns:
            bool: 是否成功启动（已在运行 / idle_minutes<=0 时返回 False）
        """
        if not idle_minutes or idle_minutes <= 0:
            return False
        if self._idle_thread and self._idle_thread.is_alive():
            return False  # 已在运行
        if check_interval is None:
            check_interval = min(60.0, max(1.0, idle_minutes * 60))
        self._idle_stop.clear()

        def _watcher():
            # 启动即算「刚刚交互过」—— 否则进程刚起来就会立刻触发一次
            self.notify_interaction()
            while not self._idle_stop.wait(check_interval):
                if self._idle_stop.is_set():
                    break
                with self._activity_lock:
                    active = self._active_interactions
                    last = self._last_interaction_at
                if active > 0 or last is None:
                    continue  # 有交互在跑 / 还没开始 —— 不打扰
                elapsed = (datetime.now() - last).total_seconds() / 60
                if elapsed < idle_minutes:
                    continue
                # 触发前再确认一次：算 elapsed 的这几毫秒里，用户可能刚好开口了
                with self._activity_lock:
                    if self._active_interactions > 0:
                        continue
                # MasterAgent 停用 → 记忆不再更新，整理没有意义
                if not self.auto_dream_allowed():
                    continue
                try:
                    result = self.dream_now()
                except Exception as e:
                    result = {"skipped": True, "reason": f"异常: {e}"}
                # 无论成功与否都重置计时 —— 否则失败时会每分钟重试一次
                self.notify_interaction()
                if on_dream:
                    try:
                        on_dream(result)
                    except Exception:
                        pass

        self._idle_thread = threading.Thread(
            target=_watcher, daemon=True, name="fr-cli-dream-idle"
        )
        self._idle_thread.start()
        return True

    def stop_idle_watcher(self) -> bool:
        """停止空闲看门狗线程"""
        self._idle_stop.set()
        thread = self._idle_thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)
        self._idle_thread = None
        return True

    def dream_now(self, lookback=20):
        """立即执行一次 Dream 整理（手动 / 自动都走这里）

        Returns:
            dict: 梦境结果，结构与 DREAM_PROMPT 中的 JSON 一致
        """
        self._refresh_model()
        # 模型没配就没什么可整理的 —— 直接跳过，别去调 stream_cnt 让它
        # 自己抛（后台看门狗触发时那会白等一轮重试）。
        if not self.client or not self.model_name:
            return {"skipped": True, "reason": "模型未配置"}
        with self._lock:
            interactions = _read_recent_interactions(limit=lookback)
            if len(interactions) < 3:
                return {"skipped": True, "reason": "interactions 太少，无需整理"}

            # 1. 调用 LLM 整理
            prompt = DREAM_PROMPT_ZH.format(
                interactions=_summarize_interactions_for_prompt(interactions)
            )
            messages = [{"role": "user", "content": prompt}]
            try:
                from fr_cli.core.stream import stream_cnt
                raw, _, _, _ = stream_cnt(
                    self.client, self.model_name, messages, self.lang,
                    custom_prefix="", max_tokens=1024, silent=True,
                    provider=self.provider,
                )
            except Exception as e:
                return {"skipped": True, "reason": f"LLM 调用失败: {e}"}

            raw = raw.strip()
            if not raw:
                return {"skipped": True, "reason": "LLM 无响应"}

            # 2. 解析 JSON（容忍 Markdown 代码块）
            cleaned = raw
            if "```" in cleaned:
                m = re.search(r"```(?:json)?\s*\n?(.*?)```", cleaned, re.DOTALL)
                if m:
                    cleaned = m.group(1).strip()
            try:
                dream_data = json.loads(cleaned)
            except Exception:
                return {"skipped": True, "reason": "JSON 解析失败"}

            # 3. 写入长期记忆索引
            idx = _load_dream_index()
            now = datetime.now().isoformat()
            for theme in dream_data.get("themes", []):
                if not isinstance(theme, dict):
                    continue
                name = theme.get("name", "").strip()
                if not name:
                    continue
                t = idx["themes"].setdefault(name, {"count": 0, "last_seen": None, "descriptions": []})
                t["count"] += 1
                t["last_seen"] = now
                desc = theme.get("description", "")
                if desc and desc not in t["descriptions"]:
                    t["descriptions"].append(desc)
                    t["descriptions"] = t["descriptions"][-5:]  # 最多保留 5 条
            idx["last_dream"] = now
            idx["total_dreams"] = idx.get("total_dreams", 0) + 1
            _save_dream_index(idx)

            # 4. 写入 Markdown 档案
            md = self._render_dream_markdown(dream_data, interactions, now)
            _append_dream_log(md)

            result = {"skipped": False, "data": dream_data, "saved_at": now}

            # 5. 顺带跑一次选品洞察提炼(可选,失败不影响 Dream 主体)
            if self.selection_source is not None:
                insight_result = self._run_insight_extract()
                if insight_result:
                    result["insight_extract"] = insight_result

            return result

    def _render_dream_markdown(self, dream_data, interactions, timestamp):
        """把梦境结果格式化成 Markdown 章节"""
        lines = [f"\n## 梦境 #{datetime.fromisoformat(timestamp).strftime('%Y-%m-%d %H:%M')}"]
        lines.append(f"\n> 来源：{len(interactions)} 条近期交互\n")

        summary = dream_data.get("summary", "").strip()
        if summary:
            lines.append(f"\n**摘要**: {summary}\n")

        themes = dream_data.get("themes", [])
        if themes:
            lines.append("\n### 主题提炼\n")
            for t in themes:
                if isinstance(t, dict):
                    freq = t.get("frequency", "")
                    name = t.get("name", "")
                    desc = t.get("description", "")
                    lines.append(f"- **{name}** ({freq}): {desc}")

        prefs = dream_data.get("preferences", [])
        if prefs:
            lines.append("\n### 用户偏好\n")
            for p in prefs:
                lines.append(f"- {p}")

        bp = dream_data.get("best_practices", [])
        if bp:
            lines.append("\n### 最佳实践\n")
            for b in bp:
                lines.append(f"- {b}")

        imp = dream_data.get("improvements", [])
        if imp:
            lines.append("\n### 改进建议\n")
            for i in imp:
                lines.append(f"- {i}")

        lines.append("\n---\n")
        return "\n".join(lines)

    def _run_insight_extract(self):
        """顺带跑一次选品洞察提炼(Dream 收尾钩子)

        - 任何异常都被吞掉,确保不影响 Dream 主流程
        - 无 client / 无 selection_source 时直接返回 None
        - 返回的 dict 结构: {skipped, source_name, record_count, batch_count, saved_at, summary}
        """
        if not self.client or not self.model_name or self.selection_source is None:
            return None
        try:
            from fr_cli.agent.insight_extractor import InsightExtractor
            extractor = InsightExtractor(
                client=self.client,
                model_name=self.model_name,
                lang=self.lang,
                source=self.selection_source,
            )
            result = extractor.extract()
            if result.get("skipped"):
                return {
                    "skipped": True,
                    "reason": result.get("reason"),
                }
            insights = result.get("insights") or {}
            return {
                "skipped": False,
                "source_name": result.get("source_name"),
                "record_count": result.get("record_count"),
                "batch_count": result.get("batch_count"),
                "summary": (insights.get("summary") or "")[:80],
            }
        except Exception:
            return None


# 简易查询接口
def search_dream_memory(query, limit=5):
    """在长期梦境索引中搜索相关主题

    Returns:
        list[dict]: 匹配的主题摘要列表
    """
    idx = _load_dream_index()
    q = query.lower()
    results = []
    for name, t in idx.get("themes", {}).items():
        if q in name.lower() or any(q in d.lower() for d in t.get("descriptions", [])):
            results.append({
                "name": name,
                "count": t.get("count", 0),
                "last_seen": t.get("last_seen"),
                "descriptions": t.get("descriptions", []),
            })
    # 按 count 降序
    results.sort(key=lambda x: x["count"], reverse=True)
    return results[:limit]


def get_dream_summary():
    """获取最近 Dream 整理的简要信息"""
    idx = _load_dream_index()
    return {
        "total_dreams": idx.get("total_dreams", 0),
        "last_dream": idx.get("last_dream"),
        "top_themes": sorted(
            [
                {"name": k, "count": v.get("count", 0)}
                for k, v in idx.get("themes", {}).items()
            ],
            key=lambda x: x["count"],
            reverse=True,
        )[:5],
    }
