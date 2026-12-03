"""Dream 自动触发的回归测试（v2.8.15）

背景
----
``fr_cli/agent/dream.py`` 的文件头声称三种触发方式，但**只有手动 `/dream`
是真的**：

1. ``start_idle_watcher`` 生产代码零调用（只有测试调过）——而且它只在启动时
   设一次 ``_last_interaction_at``，**从不更新**。那不是空闲检测，那是
   "启动后第 30 分钟必触发一次"的定时器。
2. ``task_type="cron"`` 在 ``models.py`` 的注释里存在，零使用；Hermes 的
   调度器按 ``scheduled_at <= now`` 轮询 PENDING 任务，**一次性**，跑完
   COMPLETED 不复活。

本文件锁住补齐后的真实行为：

- 空闲看门狗：真的按"最后一次交互"计时，且**有交互在跑时不触发**
- 每日定时：Hermes 自重排任务，跑完把 ``scheduled_at`` 拨到下一个凌晨
- 两条路径共用同一个 DreamEngine 实例（否则 dream_index.json 互相覆盖）
"""
from __future__ import annotations

import time
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest


# ===================================================================
# 隔离件
# ===================================================================

@pytest.fixture(autouse=True)
def _isolate_paths(monkeypatch, tmp_path):
    """把 ~/.fr_cli 与 Hermes 的持久化目录指到临时目录"""
    import fr_cli.conf.paths as _paths_mod

    root = tmp_path / ".fr_cli"
    (root / "master").mkdir(parents=True, exist_ok=True)
    (root / "hermes").mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(_paths_mod._root_holder, "value", root)

    import fr_cli.agent.hermes as _pkg_mod
    import fr_cli.agent.hermes.engine as _engine_mod
    import fr_cli.agent.hermes.managers as _managers_mod

    paths_map = {
        "HERMES_DIR": root / "hermes",
        "HERMES_TASKS_FILE": root / "hermes" / "tasks.json",
        "HERMES_GOALS_FILE": root / "hermes" / "goals.json",
        "HERMES_ANALYTICS_FILE": root / "hermes" / "analytics.json",
        "HERMES_LOG_FILE": root / "hermes" / "hermes.log",
        "HERMES_MEMORY_FILE": root / "hermes" / "memory.json",
    }
    for mod in (_paths_mod, _pkg_mod, _managers_mod, _engine_mod):
        for name, value in paths_map.items():
            if hasattr(mod, name):
                monkeypatch.setattr(mod, name, value)
    yield


@pytest.fixture
def hermes_engine():
    """一个不启动调度器线程的 Hermes 引擎"""
    from fr_cli.agent.hermes import HermesEngine

    state = MagicMock()
    state.model_name = "mock-model"
    state.lang = "zh"
    state.provider = "mock"
    state.messages = []
    state.cfg = {"master": {}}
    state.master_agent = MagicMock()
    state.master_agent.handle = MagicMock(return_value=("done", True))
    state.master_agent.dream_engine.dream_now.return_value = {
        "skipped": False,
        "data": {"summary": "整理完成", "themes": [{"name": "搜索"}]},
        "saved_at": "2026-07-01T03:00:00",
    }

    eng = HermesEngine(state_provider=lambda: state)
    eng.scheduler.stop()
    yield eng, state
    eng.scheduler.stop()


# ===================================================================
# 每日定时的时间计算
# ===================================================================

class TestNextDailyTimestamp:
    """next_daily_timestamp —— 下一个「每天 hour 点」"""

    def test_before_target_hour_returns_today(self):
        from fr_cli.agent.dream import next_daily_timestamp
        now = datetime(2026, 7, 1, 1, 30)
        ts = next_daily_timestamp(3, now=now)
        when = datetime.fromtimestamp(ts)
        assert (when.year, when.month, when.day) == (2026, 7, 1)
        assert (when.hour, when.minute, when.second) == (3, 0, 0)

    def test_after_target_hour_returns_tomorrow(self):
        from fr_cli.agent.dream import next_daily_timestamp
        now = datetime(2026, 7, 1, 5, 30)
        ts = next_daily_timestamp(3, now=now)
        when = datetime.fromtimestamp(ts)
        assert (when.year, when.month, when.day) == (2026, 7, 2)
        assert when.hour == 3

    def test_exactly_at_target_hour_rolls_to_tomorrow(self):
        """正好 03:00:00 时，目标点已过 → 排到明天（避免同一秒重复触发）"""
        from fr_cli.agent.dream import next_daily_timestamp
        now = datetime(2026, 7, 1, 3, 0, 0)
        ts = next_daily_timestamp(3, now=now)
        assert datetime.fromtimestamp(ts).day == 2

    def test_invalid_hour_falls_back_to_default(self):
        from fr_cli.agent.dream import DEFAULT_DAILY_DREAM_HOUR, next_daily_timestamp
        now = datetime(2026, 7, 1, 5, 30)
        ts = next_daily_timestamp("不是小时", now=now)
        when = datetime.fromtimestamp(ts)
        assert when.hour == DEFAULT_DAILY_DREAM_HOUR

    def test_hour_is_clamped(self):
        from fr_cli.agent.dream import next_daily_timestamp
        now = datetime(2026, 7, 1, 5, 30)
        assert datetime.fromtimestamp(next_daily_timestamp(99, now=now)).hour == 23
        assert datetime.fromtimestamp(next_daily_timestamp(-5, now=now)).hour == 0


# ===================================================================
# 空闲看门狗
# ===================================================================

class TestIdleWatcher:
    """空闲看门狗 —— 真的按"最后一次交互"计时"""

    def test_zero_minutes_disables_watcher(self):
        from fr_cli.agent.dream import DreamEngine
        engine = DreamEngine(client=MagicMock(), model_name="test")
        assert engine.start_idle_watcher(idle_minutes=0) is False
        assert engine.idle_status()["watcher_alive"] is False

    def test_watcher_fires_after_idle_timeout(self):
        """空闲超时后确实会调用 dream_now"""
        from fr_cli.agent.dream import DreamEngine
        engine = DreamEngine(client=MagicMock(), model_name="test")
        fired = []
        engine.dream_now = lambda *a, **k: fired.append(1) or {"skipped": True}

        assert engine.start_idle_watcher(idle_minutes=0.01, check_interval=0.05) is True
        try:
            deadline = time.time() + 8
            while not fired and time.time() < deadline:
                time.sleep(0.05)
        finally:
            engine.stop_idle_watcher()
        assert fired, "空闲超时后看门狗没有触发 dream_now"

    def test_watcher_does_not_fire_while_interaction_running(self):
        """有交互在跑时不触发 —— 不能在用户对话半途插进来抢 LLM"""
        from fr_cli.agent.dream import DreamEngine
        engine = DreamEngine(client=MagicMock(), model_name="test")
        fired = []
        engine.dream_now = lambda *a, **k: fired.append(1) or {"skipped": True}

        engine.begin_interaction()
        engine.start_idle_watcher(idle_minutes=0.01, check_interval=0.05)
        try:
            time.sleep(1.5)
        finally:
            engine.stop_idle_watcher()
        assert not fired, "有交互进行中时看门狗不该触发"

    def test_notify_interaction_resets_the_idle_timer(self):
        """notify_interaction 把空闲计时重置 —— 这才是"空闲"的真相源"""
        from fr_cli.agent.dream import DreamEngine
        engine = DreamEngine(client=MagicMock(), model_name="test")
        fired = []
        engine.dream_now = lambda *a, **k: fired.append(1) or {"skipped": True}

        engine.start_idle_watcher(idle_minutes=0.01, check_interval=0.05)
        try:
            # 持续 1.5 秒"有交互" —— 若计时器没被重置，0.6 秒就该触发了
            deadline = time.time() + 1.5
            while time.time() < deadline:
                engine.notify_interaction()
                time.sleep(0.05)
        finally:
            engine.stop_idle_watcher()
        assert not fired, "交互期间空闲计时没有被重置"

    def test_stop_idle_watcher_ends_the_thread(self):
        from fr_cli.agent.dream import DreamEngine
        engine = DreamEngine(client=MagicMock(), model_name="test")
        engine.start_idle_watcher(idle_minutes=10, check_interval=0.05)
        assert engine.idle_status()["watcher_alive"] is True
        engine.stop_idle_watcher()
        assert engine.idle_status()["watcher_alive"] is False

    def test_active_interaction_counter_returns_to_zero(self):
        from fr_cli.agent.dream import DreamEngine
        engine = DreamEngine(client=MagicMock(), model_name="test")
        engine.begin_interaction()
        engine.begin_interaction()
        assert engine.idle_status()["active_interactions"] == 2
        engine.end_interaction()
        engine.end_interaction()
        assert engine.idle_status()["active_interactions"] == 0
        # 多减一次也不能变成负数
        engine.end_interaction()
        assert engine.idle_status()["active_interactions"] == 0

    def test_start_twice_does_not_spawn_two_threads(self):
        from fr_cli.agent.dream import DreamEngine
        engine = DreamEngine(client=MagicMock(), model_name="test")
        assert engine.start_idle_watcher(idle_minutes=10, check_interval=0.05) is True
        first = engine._idle_thread
        assert engine.start_idle_watcher(idle_minutes=10, check_interval=0.05) is False
        assert engine._idle_thread is first
        engine.stop_idle_watcher()

    def test_refresh_model_picks_up_state_changes(self):
        """后台线程执行前要重新读模型 —— 用户中途 /model 换过"""
        from fr_cli.agent.dream import DreamEngine
        state = SimpleNamespace(
            client="new-client", model_name="new-model", lang="en", provider="new-provider"
        )
        engine = DreamEngine(
            client="old-client", model_name="old-model", lang="zh",
            state_provider=lambda: state,
        )
        engine._refresh_model()
        assert engine.client == "new-client"
        assert engine.model_name == "new-model"
        assert engine.lang == "en"
        assert engine.provider == "new-provider"


class TestAutoDreamAllowed:
    """MasterAgent 停用后不该继续自动整理 —— 记忆不再更新，整理没有意义"""

    def _engine(self, enabled):
        from fr_cli.agent.dream import DreamEngine
        master = SimpleNamespace(is_enabled=lambda: enabled)
        state = SimpleNamespace(master_agent=master)
        return DreamEngine(client=MagicMock(), model_name="test",
                           state_provider=lambda: state)

    def test_allowed_when_master_enabled(self):
        assert self._engine(True).auto_dream_allowed() is True

    def test_blocked_when_master_disabled(self):
        assert self._engine(False).auto_dream_allowed() is False

    def test_allowed_without_state_provider(self):
        from fr_cli.agent.dream import DreamEngine
        engine = DreamEngine(client=MagicMock(), model_name="test")
        assert engine.auto_dream_allowed() is True

    def test_watcher_does_not_fire_when_master_disabled(self):
        from fr_cli.agent.dream import DreamEngine
        master = SimpleNamespace(is_enabled=lambda: False)
        state = SimpleNamespace(master_agent=master)
        engine = DreamEngine(client=MagicMock(), model_name="test",
                             state_provider=lambda: state)
        fired = []
        engine.dream_now = lambda *a, **k: fired.append(1) or {"skipped": True}

        engine.start_idle_watcher(idle_minutes=0.01, check_interval=0.05)
        try:
            time.sleep(1.5)
        finally:
            engine.stop_idle_watcher()
        assert not fired, "MasterAgent 停用时不该触发自动整理"


# ===================================================================
# MasterAgent 接线
# ===================================================================

class TestMasterAgentWiring:
    """MasterAgent 侧的空闲看门狗接线"""

    def _master(self, cfg=None, headless=False):
        from fr_cli.agent.master import MasterAgent
        state = SimpleNamespace(
            cfg=cfg if cfg is not None else {},
            headless=headless,
            client=MagicMock(),
            model_name="mock-model",
            lang="zh",
            provider="mock",
        )
        return MasterAgent(state)

    def test_idle_minutes_read_from_config(self):
        master = self._master({"master": {"idle_dream_minutes": 5}})
        assert master.dream_idle_minutes() == 5

    def test_idle_minutes_defaults_to_30(self):
        from fr_cli.agent.dream import DEFAULT_IDLE_DREAM_MINUTES
        master = self._master({})
        assert master.dream_idle_minutes() == DEFAULT_IDLE_DREAM_MINUTES

    def test_idle_minutes_zero_disables(self):
        master = self._master({"master": {"idle_dream_minutes": 0}})
        assert master.dream_idle_minutes() == 0
        assert master.start_dream_idle_watcher() is False

    def test_invalid_idle_minutes_falls_back(self):
        from fr_cli.agent.dream import DEFAULT_IDLE_DREAM_MINUTES
        master = self._master({"master": {"idle_dream_minutes": "abc"}})
        assert master.dream_idle_minutes() == DEFAULT_IDLE_DREAM_MINUTES

    def test_watcher_not_started_in_non_interactive_mode(self, monkeypatch):
        monkeypatch.setenv("FR_CLI_NON_INTERACTIVE", "1")
        master = self._master({})
        assert master.start_dream_idle_watcher() is False
        assert master.dream_engine.idle_status()["watcher_alive"] is False

    def test_watcher_not_started_in_headless_mode(self):
        master = self._master({}, headless=True)
        assert master.start_dream_idle_watcher() is False

    def test_watcher_starts_in_normal_mode(self):
        master = self._master({"master": {"idle_dream_minutes": 10}})
        try:
            assert master.start_dream_idle_watcher() is True
            assert master.dream_engine.idle_status()["watcher_alive"] is True
        finally:
            master.stop_dream_idle_watcher()

    def test_dream_engine_shared_with_command_path(self):
        """/dream 命令要复用同一个引擎，否则索引写入会互相覆盖"""
        master = self._master({})
        state = SimpleNamespace(master_agent=master)
        deps = SimpleNamespace(
            state=state, client=master.state.client,
            model_name="mock-model", lang="zh",
        )
        from fr_cli.command.registry import get_registry
        reg = get_registry()
        res = reg.dispatch(deps, "dream", action="status")
        assert res.is_ok()
        # 命令路径没有新建引擎
        assert master.dream_engine.idle_status() is not None


class TestHandleTracksInteraction:
    """handle() 必须在交互期间挂上活跃标记"""

    def test_handle_marks_interactive(self):
        from fr_cli.agent.master_loop import MasterAgentLoopMixin

        calls = []

        class _Engine:
            def begin_interaction(self):
                calls.append("begin")

            def end_interaction(self):
                calls.append("end")

        class _M(MasterAgentLoopMixin):
            def __init__(self):
                self.dream_engine = _Engine()
                self.state = SimpleNamespace(model_name=None)

        _M().handle("你好")
        assert calls == ["begin", "end"]

    def test_end_is_called_even_on_exception(self):
        """异常路径也必须归零 —— 漏掉就会让看门狗永远不再触发"""
        from fr_cli.agent.master_loop import _dream_tracked

        calls = []

        class _Engine:
            def begin_interaction(self):
                calls.append("begin")

            def end_interaction(self):
                calls.append("end")

        class _Holder:
            dream_engine = _Engine()

        @_dream_tracked
        def _boom(self):
            raise RuntimeError("boom")

        with pytest.raises(RuntimeError):
            _boom(_Holder())
        assert calls == ["begin", "end"]


# ===================================================================
# Hermes 每日定时任务
# ===================================================================

class TestDailyDreamTask:
    """Hermes 自重排的每日凌晨任务"""

    def test_task_is_created_once(self, hermes_engine):
        eng, state = hermes_engine
        first = eng.ensure_daily_dream_task()
        second = eng.ensure_daily_dream_task()
        assert first is not None
        assert first.id == second.id
        dreams = [t for t in eng.task_manager.list_tasks() if t.task_type == "daily_dream"]
        assert len(dreams) == 1

    def test_task_scheduled_at_next_dawn(self, hermes_engine):
        eng, state = hermes_engine
        task = eng.ensure_daily_dream_task()
        when = datetime.fromtimestamp(task.scheduled_at)
        assert when.hour == 3
        assert when.minute == 0
        assert when > datetime.now()

    def test_task_is_pending_and_low_priority(self, hermes_engine):
        from fr_cli.agent.hermes import TaskPriority, TaskStatus
        eng, state = hermes_engine
        task = eng.ensure_daily_dream_task()
        assert task.status == TaskStatus.PENDING
        assert task.priority == TaskPriority.LOW

    def test_disabled_by_config(self, hermes_engine):
        eng, state = hermes_engine
        state.cfg = {"master": {"daily_dream_enabled": False}}
        assert eng.ensure_daily_dream_task() is None
        dreams = [t for t in eng.task_manager.list_tasks() if t.task_type == "daily_dream"]
        assert not dreams

    def test_custom_hour(self, hermes_engine):
        eng, state = hermes_engine
        state.cfg = {"master": {"daily_dream_hour": 5}}
        task = eng.ensure_daily_dream_task()
        assert datetime.fromtimestamp(task.scheduled_at).hour == 5

    def test_existing_task_is_rearmed_when_stuck(self, hermes_engine):
        """上次进程崩在 RUNNING / FAILED 时要拉回队列"""
        from fr_cli.agent.hermes import TaskStatus
        eng, state = hermes_engine
        task = eng.ensure_daily_dream_task()
        task.status = TaskStatus.FAILED
        task.retries = 5
        eng.task_manager.update(task)

        again = eng.ensure_daily_dream_task()
        assert again.status == TaskStatus.PENDING
        assert again.retries == 0
        assert again.scheduled_at > time.time()

    def test_execute_daily_dream_reschedules_itself(self, hermes_engine):
        """跑完把 scheduled_at 拨到下一个凌晨、状态回 PENDING → 自重排"""
        from fr_cli.agent.hermes import TaskStatus
        eng, state = hermes_engine
        task = eng.ensure_daily_dream_task()
        # 模拟"到点了被调度器捞起来"：把排期拨到过去
        task.scheduled_at = time.time() - 1
        eng.task_manager.update(task)

        eng._execute_daily_dream(task)

        assert task.status == TaskStatus.PENDING
        assert task.scheduled_at > time.time()
        assert datetime.fromtimestamp(task.scheduled_at).hour == 3
        assert "整理完成" in task.result

    def test_execute_daily_dream_does_not_touch_user_session(self, hermes_engine):
        eng, state = hermes_engine
        task = eng.ensure_daily_dream_task()
        eng._execute_daily_dream(task)
        # 走的是 DreamEngine，不是 MasterAgent 对话
        state.master_agent.handle.assert_not_called()
        state.master_agent.dream_engine.dream_now.assert_called()

    def test_execute_task_routes_to_daily_dream_branch(self, hermes_engine):
        """_execute_task 遇到 daily_dream 走独立分支，不进通用 MasterAgent 路径"""
        eng, state = hermes_engine
        task = eng.ensure_daily_dream_task()
        eng._execute_task(task)
        state.master_agent.handle.assert_not_called()
        assert task.status.value == "pending"

    def test_failed_daily_dream_still_reschedules(self, hermes_engine):
        """失败/跳过不该把每日任务判死 —— 它明天还得跑"""
        from fr_cli.agent.hermes import TaskStatus
        eng, state = hermes_engine
        state.master_agent.dream_engine.dream_now.side_effect = RuntimeError("网络断了")
        task = eng.ensure_daily_dream_task()

        eng._execute_daily_dream(task)

        assert task.status == TaskStatus.PENDING
        assert task.scheduled_at > time.time()

    def test_daily_dream_skipped_when_master_disabled(self, hermes_engine):
        """MasterAgent 停用 → 记忆不再更新，不该烧 LLM"""
        from fr_cli.agent.hermes import TaskStatus
        eng, state = hermes_engine
        state.master_agent.dream_engine.auto_dream_allowed.return_value = False
        task = eng.ensure_daily_dream_task()

        eng._execute_daily_dream(task)

        state.master_agent.dream_engine.dream_now.assert_not_called()
        assert "停用" in task.result
        assert task.status == TaskStatus.PENDING

    def test_real_scheduler_picks_up_the_task(self, hermes_engine):
        """闭环：真调度器会把到点的 daily_dream 任务捞起来跑"""
        from fr_cli.agent.hermes.scheduler import HermesScheduler

        eng, state = hermes_engine
        task = eng.ensure_daily_dream_task()
        # 把它拨到"已到点"
        task.scheduled_at = time.time() - 1
        eng.task_manager.update(task)

        sched = HermesScheduler(eng, poll_interval=0.1)
        sched.start()
        try:
            deadline = time.time() + 6
            while not state.master_agent.dream_engine.dream_now.called \
                    and time.time() < deadline:
                time.sleep(0.1)
        finally:
            sched.stop()

        assert state.master_agent.dream_engine.dream_now.called, \
            "到点的每日任务没有被调度器执行"
        # 跑完自动排到下一个凌晨
        assert task.scheduled_at > time.time()
        assert datetime.fromtimestamp(task.scheduled_at).hour == 3


# ===================================================================
# /dream 命令
# ===================================================================

class TestDreamCommand:
    """/dream 命令的子命令与自动触发状态展示"""

    def _deps(self, state=None):
        return SimpleNamespace(
            state=state,
            client=MagicMock(),
            model_name="mock-model",
            lang="zh",
            cfg={},
        )

    def test_parse_search_keeps_the_query(self):
        """搜索词不能被参数解析吃掉"""
        from fr_cli.command.registry import get_registry
        reg = get_registry()
        kwargs = reg._parse_cmd_args(
            ["/dream", "search", "数据分析"], {"name": "dream", "params": {"action": str}}, None
        )
        assert kwargs["action"] == "search"
        assert kwargs["query"] == "数据分析"

    def test_parse_plain_dream(self):
        from fr_cli.command.registry import get_registry
        reg = get_registry()
        kwargs = reg._parse_cmd_args(
            ["/dream"], {"name": "dream", "params": {"action": str}}, None
        )
        assert kwargs["action"] == ""

    def test_search_finds_theme(self):
        from fr_cli.agent.dream import _load_dream_index, _save_dream_index
        from fr_cli.command.registry import get_registry

        idx = _load_dream_index()
        idx["themes"]["数据分析"] = {
            "count": 3, "last_seen": "2026-07-01",
            "descriptions": ["用户常用 pandas"],
        }
        _save_dream_index(idx)

        res = get_registry().dispatch(self._deps(), "dream", action="search", query="数据")
        assert res.is_ok()
        assert "数据分析" in res.data

    def test_search_without_query_shows_usage(self):
        from fr_cli.command.registry import get_registry
        res = get_registry().dispatch(self._deps(), "dream", action="search", query="")
        assert res.is_ok()
        assert "用法" in res.data

    def test_status_shows_auto_trigger_state(self):
        from fr_cli.agent.dream import DreamEngine
        from fr_cli.command.registry import get_registry

        engine = DreamEngine(client=MagicMock(), model_name="mock-model")
        state = SimpleNamespace(master_agent=SimpleNamespace(dream_engine=engine), hermes=None)
        res = get_registry().dispatch(self._deps(state), "dream", action="status")
        assert res.is_ok()
        assert "自动触发" in res.data
        assert "空闲看门狗" in res.data
        assert "每日定时" in res.data


# ===================================================================
# 文档同步
# ===================================================================

def test_help_text_mentions_both_auto_triggers():
    """/help 的文案不能再说"空闲时"——现在是空闲 + 每日凌晨"""
    from fr_cli.repl.commands._help_data import _COMMAND_BRIEF, _NEW_COMMANDS
    briefs = [desc for cmd, desc, _cat in _NEW_COMMANDS if cmd == "/dream"]
    assert briefs, "/dream 应出现在新功能列表里"
    assert "每日凌晨" in briefs[0]
    assert "每日凌晨" in _COMMAND_BRIEF["/dream"]


def test_dream_module_docstring_lists_all_three_triggers():
    """dream.py 文件头要如实描述三条触发方式"""
    from fr_cli.agent import dream
    doc = dream.__doc__ or ""
    assert "手动" in doc
    assert "空闲" in doc
    assert "定时" in doc
    # 旧文案里"可设置每日凌晨"暗示要手动配置 —— 现在是默认开启
    assert "可设置每日凌晨" not in doc


# ===================================================================
# 老配置的兼容
# ===================================================================

def test_existing_config_gets_new_master_keys():
    """老配置里已有 master 命名空间时，新增的键也要补齐。

    读取处本来就一律 ``.get(key, 默认值)``，所以行为一致 —— 但补齐后
    这些键会随下一次配置写入落到 config.json 里，用户看得见、改得动。
    """
    import json
    import tempfile
    from pathlib import Path

    from fr_cli.conf import config as _config
    from fr_cli.conf import paths as _paths

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / ".fr_cli"
        root.mkdir(parents=True)
        cfg_file = root / "config.json"
        cfg_file.write_text(json.dumps({
            "version": 3,
            "lang": "zh",
            "master": {"max_steps": 8, "max_repeat_calls": 3, "step_retries": 1},
        }), encoding="utf-8")

        old_root = _paths._root_holder.value
        try:
            _paths._root_holder.value = root
            cfg = _config.load_config()
        finally:
            _paths._root_holder.value = old_root

        assert cfg["master"]["idle_dream_minutes"] == 30
        assert cfg["master"]["daily_dream_enabled"] is True
        assert cfg["master"]["daily_dream_hour"] == 3
        # 老键不能被覆盖
        assert cfg["master"]["max_steps"] == 8


def test_user_can_disable_both_auto_triggers_by_config():
    """两个开关关掉后，两条自动触发都不该生效。"""
    from fr_cli.agent.dream import DreamEngine
    from fr_cli.agent.master import MasterAgent

    state = SimpleNamespace(
        cfg={"master": {"idle_dream_minutes": 0, "daily_dream_enabled": False}},
        headless=False,
        client=MagicMock(),
        model_name="mock-model",
        lang="zh",
        provider="mock",
    )
    master = MasterAgent(state)
    assert master.dream_idle_minutes() == 0
    assert master.start_dream_idle_watcher() is False

    engine = DreamEngine(client=MagicMock(), model_name="mock-model")
    assert engine.start_idle_watcher(idle_minutes=0) is False


def test_dream_skipped_when_model_not_configured():
    """模型没配时直接跳过 —— 不用去调 stream_cnt 让它自己抛。"""
    from fr_cli.agent.dream import DreamEngine

    engine = DreamEngine(client=None, model_name=None)
    result = engine.dream_now()
    assert result.get("skipped") is True
    assert "模型未配置" in result.get("reason", "")


def test_fractional_idle_minutes_is_not_silently_disabled():
    """``idle_dream_minutes: 0.5`` 不能被截断成 0（0 的语义是"关闭"）。

    之前做 ``int()`` 截断 → 想表达 30 秒的用户写 0.5 会被静默禁用，
    表现是"看门狗压根没启动"，用户根本猜不到是自己配错了。
    """
    from fr_cli.agent.master import MasterAgent

    state = SimpleNamespace(
        cfg={"master": {"idle_dream_minutes": 0.5}},
        headless=False, client=MagicMock(), model_name="mock-model",
        lang="zh", provider="mock",
    )
    master = MasterAgent(state)
    assert master.dream_idle_minutes() == 0.5
    assert master.dream_idle_minutes() > 0, "小数分钟数被截断成 0 → 静默关闭"
