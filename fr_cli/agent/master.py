"""
主控 Agent（MasterAgent）—— 自我进化型全能助手
类似 OpenClaw 的中央控制器，负责理解用户意图、规划执行、调用工具、反思进化。

通过 mixin 模式将不同职责拆分到独立子模块：
  master_storage.py        配置文件路径、默认值、文件 I/O、错误分类
  master_prompt.py         默认 system prompt 模板（中文/英文/规划/反思）
  master_prompt_builder.py  System Prompt 组装 mixin
  master_loop.py           ReAct 主循环 mixin
  master_planner.py        强制规划步 mixin（任务型输入先出计划再执行）
  master_reflect.py        反思进化 mixin

配置文件体系（~/.fr_cli/master/）：
  persona.md     — 人设文件（自定义系统人设，覆盖默认 prompt）
  skills.md      — 技能装备文件（特殊能力、高级用法描述）
  memory.json    — 交互记忆（成功/失败记录）
  evolution.json — 进化记录（prompt 追加、成功/失败模式统计）
  session.json   — 会话状态（当前任务、上下文延续）
  status.json    — 状态文件（启用状态、统计、时间戳）
"""
from datetime import datetime
import os

from fr_cli.agent.dream import DEFAULT_IDLE_DREAM_MINUTES, DreamEngine
from fr_cli.agent.master_storage import (
    EVOLUTION_FILE,
    MEMORY_FILE,
    PERSONA_FILE,
    SESSION_FILE,
    SKILLS_FILE,
    STATUS_FILE,
    _DEFAULT_EVOLUTION,
    _DEFAULT_MEMORY,
    _DEFAULT_PERSONA,
    _DEFAULT_SESSION,
    _DEFAULT_SKILLS,
    _DEFAULT_STATUS,
    _ensure_all_master_files,
    _load_json,
    _load_text,
    _save_json,
)

# 旧式兼容：保留模块级 MASTER_DIR 引用，便于测试 monkeypatch.setattr(master, "MASTER_DIR", ...)
from fr_cli.conf.paths import MASTER_DIR  # noqa: E402,F401

# Mixin 组件
from fr_cli.agent.master_loop import MasterAgentLoopMixin
from fr_cli.agent.master_planner import MasterAgentPlannerMixin
from fr_cli.agent.master_prompt_builder import MasterAgentPromptMixin
from fr_cli.agent.master_reflect import MasterAgentReflectMixin


class MasterAgent(
    MasterAgentLoopMixin,
    MasterAgentPlannerMixin,
    MasterAgentReflectMixin,
    MasterAgentPromptMixin,
):
    """
    主控 Agent —— 统一入口，自我进化

    核心循环（见 master_loop.MasterAgentLoopMixin.handle）：
      1. 接收用户输入
      2. 分析意图 → 判断是否需要工具
      3. 如需工具：规划 → 执行 → 观察 → 综合回答
      4. 记录交互 → 反思 → 进化
    """

    def __init__(self, state):
        self.state = state
        # 确保所有配置文件存在（有漏即补）
        _ensure_all_master_files()
        self.persona = _load_text(PERSONA_FILE, _DEFAULT_PERSONA)
        self.skills = _load_text(SKILLS_FILE, _DEFAULT_SKILLS)
        self.evolution = _load_json(EVOLUTION_FILE, _DEFAULT_EVOLUTION)
        self.memory = _load_json(MEMORY_FILE, _DEFAULT_MEMORY)
        self.session = _load_json(SESSION_FILE, _DEFAULT_SESSION)
        self._status_data = _load_json(STATUS_FILE, _DEFAULT_STATUS)
        self._step_count = 0
        # 梦境整理引擎 —— 空闲看门狗与每日定时任务共用这一个实例。
        # 必须共用：dream_index.json 是「读-改-写」，两个实例并发写会互相覆盖。
        self.dream_engine = DreamEngine(state_provider=lambda: self.state)

    # ---------- 梦境整理（Dream） ----------

    def _dream_config(self) -> dict:
        """读 master 命名空间配置（缺失或损坏时回落到空 dict）"""
        cfg = getattr(self.state, "cfg", None) or {}
        master_cfg = cfg.get("master") if isinstance(cfg, dict) else None
        return master_cfg if isinstance(master_cfg, dict) else {}

    def dream_idle_minutes(self) -> float:
        """空闲多少分钟后自动整理长期记忆（0 = 关闭）

        ⚠️ 允许小数 —— 之前这里做 ``int()`` 截断，写 ``0.5``（想表达 30 秒）
        会被截成 0，而 0 的语义是"关闭" → **静默失效**，用户根本看不出来。
        """
        raw = self._dream_config().get("idle_dream_minutes", DEFAULT_IDLE_DREAM_MINUTES)
        try:
            value = float(raw)
        except (TypeError, ValueError):
            return float(DEFAULT_IDLE_DREAM_MINUTES)
        if value < 0:
            return float(DEFAULT_IDLE_DREAM_MINUTES)
        return value

    def start_dream_idle_watcher(self, idle_minutes=None, on_dream=None) -> bool:
        """启动空闲看门狗 —— 长时间无交互时自动整理长期记忆。

        Returns:
            bool: 是否启动成功（配置关闭 / 非交互环境返回 False）
        """
        if idle_minutes is None:
            idle_minutes = self.dream_idle_minutes()
        if idle_minutes <= 0:
            return False
        # 无头 / 批处理环境不启动：那里根本没有"用户在不在"这回事，
        # 而且后台线程去抢 LLM 会与主流程并发。
        if getattr(self.state, "headless", False):
            return False
        if os.environ.get("FR_CLI_NON_INTERACTIVE"):
            return False
        return self.dream_engine.start_idle_watcher(
            idle_minutes=idle_minutes,
            on_dream=on_dream or self._on_dream_finished,
        )

    def stop_dream_idle_watcher(self) -> bool:
        """停止空闲看门狗"""
        return self.dream_engine.stop_idle_watcher()

    def notify_interaction(self):
        """用户有交互 —— 重置空闲计时"""
        engine = getattr(self, "dream_engine", None)
        if engine is not None:
            engine.notify_interaction()

    def _on_dream_finished(self, result):
        """空闲看门狗触发后的回调 —— 只落日志，不往终端打印。

        后台线程往 REPL 终端 print 会和 prompt_toolkit 的渲染打架，
        所以这里只写 Hermes 日志；用户可用 ``/dream status`` 查看结果。
        """
        if result.get("skipped"):
            message = f"Dream skipped (idle): {result.get('reason')}"
        else:
            data = result.get("data") or {}
            message = f"Dream done (idle): {str(data.get('summary', ''))[:120]}"
        try:
            hermes = getattr(self.state, "hermes", None)
            if hermes is not None:
                hermes._log(message)
                return
        except Exception:
            pass
        try:
            from fr_cli.conf.paths import HERMES_DIR, HERMES_LOG_FILE
            HERMES_DIR.mkdir(parents=True, exist_ok=True)
            with open(HERMES_LOG_FILE, "a", encoding="utf-8") as f:
                f.write(f"[{datetime.now().isoformat()}] {message}\n")
        except Exception:
            pass

    # ---------- 状态管理 ----------

    def toggle(self, enabled=None):
        """启用/禁用 MasterAgent"""
        if enabled is None:
            enabled = not self._status_data.get("enabled", False)
        self._status_data["enabled"] = enabled
        # 同步到配置文件（兼容旧逻辑）
        self.state.cfg["master_agent_enabled"] = enabled
        self.state.save_cfg()
        _save_json(STATUS_FILE, self._status_data)
        return enabled

    def is_enabled(self):
        # 优先从 status.json 读取，兼容旧配置
        return self._status_data.get("enabled", self.state.cfg.get("master_agent_enabled", False))

    def status(self):
        """返回当前状态摘要"""
        total = len(self.memory.get("interactions", []))
        success = sum(1 for i in self.memory.get("interactions", []) if i["success"])
        failure = total - success
        addon = self.evolution.get("prompt_addon", "")[:80]
        return {
            "enabled": self.is_enabled(),
            "total_interactions": total,
            "success": success,
            "failure": failure,
            "evolution_count": self._status_data.get("evolution_count", 0),
            "evolution_addon": addon + "..." if len(addon) > 80 else addon,
            "last_active": self._status_data.get("last_active"),
            "created_at": self._status_data.get("created_at"),
            "current_task": self.session.get("current_task"),
        }
