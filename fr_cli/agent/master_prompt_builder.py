"""
MasterAgent System Prompt 组装 Mixin

从 master.py 抽离出来，负责：
  - 工具描述动态生成（注册表 + MCP + Agent 列表）
  - System Prompt 完整组装（人设 + 技能 + 工具 + 进化追加 + 自治模式）
  - 插件/Agent 自动产物检测（辅助 handle 后处理）

通过 mixin 模式挂载到 MasterAgent 类，调用方代码（master._build_system_prompt()）保持不变。
"""
from fr_cli.agent.master_storage import (
    _DEFAULT_PERSONA,
    _DEFAULT_SKILLS,
    cfg_flag,
    read_master_config,
)


class MasterAgentPromptMixin:
    """System Prompt 组装 mixin。

    需要 MasterAgent 提供：
      - self.state（含 .lang / .security / .client / .model_name / .messages / .context_summary
                  / .auto_session_path / .session_id / .save_cfg() / .sn / .cfg）
      - self.persona / self.skills / self.evolution / self.session
    """

    # ---------- 工具描述生成 ----------

    def _build_tools_desc(self):
        """从注册表动态生成工具描述文本，同时包含可用Agent列表"""
        from fr_cli.command.registry import get_registry
        from fr_cli.agent.client import discover_all_agents
        reg = get_registry()
        lines = []
        for t in reg.get_tools():
            params_str = ", ".join(f"{k}:{v.__name__ if hasattr(v, '__name__') else str(v)}"
                                    for k, v in t.get("params", {}).items())
            lines.append(f"- {t['name']}: {t['description']}  参数: {params_str or '无'}")

        # 追加 MCP 外部工具
        mcp_manager = getattr(self.state, "mcp", None)
        if mcp_manager:
            try:
                mcp_tools = mcp_manager.list_all_tools()
                if mcp_tools:
                    lines.append("\n=== MCP 外部工具 ===")
                    for t in mcp_tools:
                        lines.append(f"- {t['name']}: {t['description']}  (服务器: {t['server']})")
                    lines.append("\n调用方式: mcp_call({\"server\": \"服务器名\", \"tool\": \"工具名\", \"arguments\": {...}})")
            except Exception:
                pass

        # 追加可用 Agent 列表（本地 + 远程）
        agents = discover_all_agents()
        if agents:
            lines.append("\n=== 可协作的独立Agent ===")
            for a in agents:
                lines.append(f"- [{a['type']}] {a['name']}: {a['description']}")
            lines.append("\n调用方式: agent_call({\"name\": \"Agent名\", \"user_input\": \"任务描述\"})")
        return "\n".join(lines)

    # ---------- System Prompt 组装 ----------

    def _build_system_prompt(self, lang):
        """组装完整的 system prompt：人设 + 技能 + 工具 + 进化追加"""
        from fr_cli.agent.master_prompt import MASTER_SYSTEM_PROMPT_ZH, MASTER_SYSTEM_PROMPT_EN
        base_prompt = MASTER_SYSTEM_PROMPT_ZH if lang == "zh" else MASTER_SYSTEM_PROMPT_EN

        parts = [base_prompt.format(tools_desc=self._build_tools_desc())]

        # 自定义人设（去重：如果 persona.md 内容与默认不同才追加）
        custom_persona = self.persona.strip()
        if custom_persona and custom_persona != _DEFAULT_PERSONA.strip():
            parts.append(f"\n[自定义人设]\n{custom_persona}")

        # 技能装备
        skills_text = self.skills.strip()
        if skills_text and skills_text != _DEFAULT_SKILLS.strip():
            parts.append(f"\n[技能装备]\n{skills_text}")

        # 进化追加
        if self.evolution.get("prompt_addon"):
            parts.append(f"\n[进化补充提示]\n{self.evolution['prompt_addon']}")

        # 结构化失败提示
        failure_hints = self.evolution.get("failure_hints", [])
        if failure_hints:
            hint_lines = [f"- {h.get('tool')} ({h.get('error_type')}): {h.get('hint', '')}" for h in failure_hints[-5:]]
            parts.append("\n[高频失败与恢复提示]\n" + "\n".join(hint_lines))

        # 选品经验(从 ~/.fr_cli/master/insights/latest.json 读取)
        insights_section = self._build_insights_section()
        if insights_section:
            parts.append(insights_section)

        # 长期梦境记忆(dream 的读回端)
        dream_section = self._build_dream_section()
        if dream_section:
            parts.append(dream_section)

        # 自治模式提示
        try:
            mode = getattr(self.state.security, "autonomous_mode", "manual")
            if mode == "sandbox_auto":
                if lang == "zh":
                    parts.append("\n[自治模式：沙盒内文件读写与网络搜索会自动执行；系统命令、安装包、发送邮件、MCP 等仍会询问或拒绝。]")
                else:
                    parts.append("\n[Autonomous mode: sandbox read/write/web fetch auto-execute; system commands, package install, email, MCP will still ask or be denied.]")
            elif mode == "full_auto":
                if lang == "zh":
                    parts.append("\n[自治模式：完全自动。所有工具调用都会自动执行，请谨慎决策。]")
                else:
                    parts.append("\n[Autonomous mode: full auto. All tool calls will execute automatically; decide carefully.]")
        except Exception:
            pass

        # 会话上下文延续
        if self.session.get("context_notes"):
            parts.append(f"\n[会话上下文]\n{self.session['context_notes']}")

        # 项目记忆(.frcli.md / AGENTS.md / CLAUDE.md 自动加载)
        try:
            from fr_cli.agent.project_memory import build_project_memory_section
            from pathlib import Path
            cwd = Path(getattr(self.state, "vfs", None) and self.state.vfs.cwd or ".").resolve()
            memory_section = build_project_memory_section(cwd)
            if memory_section:
                parts.append(f"\n{memory_section}")
        except Exception:
            pass

        return "\n".join(parts)

    # ---------- 选品经验注入 ----------

    def _build_insights_section(self):
        """从选品洞察档案读取最新提炼,格式化为 prompt 段落。

        任何异常都被吞掉——选品经验只是辅助,不能影响主流程。
        """
        try:
            from fr_cli.agent.insight_storage import load_latest
            from fr_cli.agent.insight_extractor import InsightExtractor
            payload = load_latest()
            if not payload:
                return ""
            insights = payload.get("insights") or {}
            if not insights:
                return ""
            extractor = InsightExtractor(lang=getattr(self.state, "lang", "zh"))
            section = extractor.format_for_prompt(insights)
            if not section:
                return ""
            # 加上来源元信息(可选,便于 LLM 知道时效)
            created_at = payload.get("created_at", "")
            source_name = payload.get("source_name", "")
            meta_bits = []
            if source_name:
                meta_bits.append(f"数据源:{source_name}")
            if created_at:
                meta_bits.append(f"提炼:{created_at[:10]}")
            if meta_bits:
                section = section + f"\n(选品经验元信息: {' | '.join(meta_bits)})"
            return "\n" + section
        except Exception:
            return ""

    # ---------- 长期梦境记忆注入 ----------

    def _build_dream_section(self):
        """长期梦境记忆注入 —— dream 的**读回**端。

        dream 写出的长期记忆（用户偏好 / 最佳实践 / 改进建议 / 常见主题）
        必须读回 system prompt，否则 Agent 整理出来的经验只有**人**看得到
        （``/dream search``），Agent 自己永远看不到 —— 记忆闭环就断在
        「写」这一侧。

        开关与限量都在 ``master`` 命名空间：
          - ``dream_prompt_enabled``（默认开）—— 关掉就完全不注入
          - ``dream_prompt_max_items``（默认 3）—— 每个分类最多注入几条，
            控制每轮 prompt 的 token 成本

        任何异常都被吞掉 —— 长期记忆只是辅助，不能影响主流程。
        但**吞掉不等于无声无息**：失败会写一行 Hermes 日志，否则长期记忆
        100% 失效都没人知道（代码注释里自己写着"偶发的、很难查"）。
        """
        try:
            master_cfg = read_master_config(self.state)
        except Exception as e:
            self._log_dream_injection_error(f"read config: {e}")
            master_cfg = {}
        if not cfg_flag(master_cfg.get("dream_prompt_enabled", True)):
            return ""
        try:
            from fr_cli.agent.dream import (
                DEFAULT_DREAM_PROMPT_MAX_ITEMS,
                build_dream_prompt_section,
            )
        except Exception as e:
            self._log_dream_injection_error(f"import dream: {e}")
            return ""
        try:
            max_items = int(master_cfg.get(
                "dream_prompt_max_items", DEFAULT_DREAM_PROMPT_MAX_ITEMS))
        except (TypeError, ValueError):
            max_items = DEFAULT_DREAM_PROMPT_MAX_ITEMS
        if max_items <= 0:
            return ""
        try:
            return build_dream_prompt_section(
                max_items=max_items,
                lang=getattr(self.state, "lang", "zh"),
            )
        except Exception as e:
            self._log_dream_injection_error(f"build section: {e}")
            return ""

    def _log_dream_injection_error(self, detail: str):
        """长期记忆注入失败 —— 写一行 Hermes 日志（不往终端打印）。

        后台线程往 REPL 终端 print 会和 prompt_toolkit 的渲染打架，
        所以只落日志。
        """
        message = f"Dream prompt injection failed: {detail}"
        try:
            hermes = getattr(self.state, "hermes", None)
            if hermes is not None:
                hermes._log(message)
                return
        except Exception:
            pass
        try:
            from datetime import datetime

            from fr_cli.conf.paths import HERMES_DIR, HERMES_LOG_FILE
            HERMES_DIR.mkdir(parents=True, exist_ok=True)
            with open(HERMES_LOG_FILE, "a", encoding="utf-8") as f:
                f.write(f"[{datetime.now().isoformat()}] {message}\n")
        except Exception:
            pass

    # ---------- 插件 / Agent 自动检测 ----------

    def _detect_artifacts(self, txt, lang, background=False):
        """检测 AI 回复中的插件/Agent 代码结构，提示用户保存"""
        if not txt:
            return
        from fr_cli.agent.artifact_detector import detect_plugin_artifact, detect_agent_artifact
        detect_plugin_artifact(txt, lang, self.state, interactive=not background)
        detect_agent_artifact(txt, lang, self.state, interactive=not background)
