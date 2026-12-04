"""Dream 长期记忆的**读回**与 prompt 注入回归测试（v2.8.15）

背景
----
dream 负责把 MasterAgent 的短期交互记忆整理成长期记忆（用户偏好 / 最佳实践 /
改进建议 / 常见主题），写进 ``dream_index.json`` 与 ``dream_log.md``。

但整理完就没人再读它 —— 只有 ``/dream search`` / ``/dream status`` 这两个
**人工**命令会看。整个仓库里没有任何一处把它注回 system prompt。

后果很具体：Agent 辛辛苦苦提炼出"用户偏好用 pandas 读 Excel"，用户自己
用 ``/dream search`` 能查到，**Agent 下一轮却完全不知道** —— 等于给 Agent
建了个笔记本却从来不翻。记忆闭环断在「写」这一侧。

本文件锁住补齐后的读回端：

- dream 把最近一次提炼结果**结构化**存进索引（不去解析 Markdown）
- 索引是**原子写**的（后台线程写、正文线程每轮读，不能读到半截 JSON）
- 长期记忆被注进 system prompt，Agent 自己看得到
- 有开关（``master.dream_prompt_enabled``）和限量（``dream_prompt_max_items``）
"""
from __future__ import annotations

import json
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest


@pytest.fixture(autouse=True)
def _isolate(monkeypatch, tmp_path):
    """把 ~/.fr_cli 指向临时目录"""
    import fr_cli.conf.paths as _paths_mod

    root = tmp_path / ".fr_cli"
    (root / "master").mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(_paths_mod._root_holder, "value", root)
    yield


def _seed_index(**overrides):
    """写一份长期记忆索引。

    ⚠️ 主题的**插入顺序刻意与频次相反**（选品 5 次在前、数据分析 2 次在后）——
    否则「按频次排序」这条断言是恒真的：字典的插入顺序本来就等于频次顺序，
    把 ``ranked.sort()`` 删掉测试照样通过。
    """
    from fr_cli.agent.dream import _save_dream_index

    idx = {
        "themes": {
            "选品": {
                "count": 5,
                "last_seen": "2026-07-01T03:00:00",
                "descriptions": ["反复做竞品价格对比"],
            },
            "数据分析": {
                "count": 2,
                "last_seen": "2026-07-01T03:00:00",
                "descriptions": ["用户常用 pandas 读 Excel"],
            },
        },
        "last_dream": "2026-07-01T03:00:00",
        "total_dreams": 3,
        "latest": {
            "saved_at": "2026-07-01T03:00:00",
            "summary": "用户主要在做电商选品",
            "preferences": ["偏好简短直接的回答", "习惯用 pandas 处理表格"],
            "best_practices": ["搜索时用具体关键词更准"],
            "improvements": ["别再问是否需要确认，直接执行读操作"],
            "themes": [{"name": "数据分析", "description": "x", "frequency": "高频"}],
        },
    }
    idx.update(overrides)
    _save_dream_index(idx)
    return idx


def _master(cfg=None):
    """一个够用的 MasterAgent（只为调 _build_system_prompt）"""
    from fr_cli.agent.master import MasterAgent

    state = SimpleNamespace(
        cfg=cfg if cfg is not None else {},
        headless=False,
        client=MagicMock(),
        model_name="mock-model",
        lang="zh",
        provider="mock",
        security=SimpleNamespace(autonomous_mode="manual"),
        mcp=None,
        vfs=SimpleNamespace(cwd="."),
    )
    return MasterAgent(state)


# ===================================================================
# 写入端：索引要存结构化数据
# ===================================================================

class TestIndexStoresStructuredData:
    """dream 写索引时要把最近一次结果结构化存下来"""

    def test_dream_now_stores_latest_entry(self):
        from fr_cli.agent.dream import DreamEngine, _load_dream_index

        # 造够 3 条交互（少于 3 条 dream 会跳过）
        memory = {
            "interactions": [
                {"time": datetime.now().isoformat(), "input": f"输入{i}",
                 "tool": "search_web", "success": True, "detail": "结果", "error_type": None}
                for i in range(5)
            ]
        }
        from fr_cli.conf import paths as _paths
        (_paths.MASTER_DIR / "memory.json").write_text(
            json.dumps(memory, ensure_ascii=False), encoding="utf-8"
        )

        payload = json.dumps({
            "themes": [{"name": "数据分析", "description": "常用 pandas", "frequency": "高频"}],
            "preferences": ["偏好简短回答"],
            "best_practices": ["读文件前先列目录"],
            "improvements": ["别重复问路径"],
            "summary": "主要在做数据分析",
        }, ensure_ascii=False)

        with pytest.MonkeyPatch.context() as mp:
            import fr_cli.core.stream as _stream
            mp.setattr(_stream, "stream_cnt", lambda *a, **k: (payload, None, None, None))
            result = DreamEngine(client=MagicMock(), model_name="test").dream_now()

        assert result.get("skipped") is False
        idx = _load_dream_index()
        assert idx["latest"]["summary"] == "主要在做数据分析"
        assert idx["latest"]["preferences"] == ["偏好简短回答"]
        assert idx["latest"]["best_practices"] == ["读文件前先列目录"]
        assert idx["latest"]["improvements"] == ["别重复问路径"]
        assert idx["latest"]["themes"][0]["name"] == "数据分析"

    def test_latest_is_backward_compatible(self):
        """老索引文件里没有 latest 键 —— 读的时候不能炸。"""
        from fr_cli.agent.dream import _load_dream_index

        from fr_cli.conf import paths as _paths
        (_paths.MASTER_DIR / "dream_index.json").write_text(
            json.dumps({"themes": {"x": {"count": 1, "descriptions": []}},
                        "total_dreams": 2}),
            encoding="utf-8",
        )
        idx = _load_dream_index()
        assert idx["latest"] is None
        assert idx["total_dreams"] == 2


# ===================================================================
# 原子写
# ===================================================================

class TestAtomicIndexWrite:
    """后台线程写、正文线程每轮读 —— 不能读到写了一半的 JSON。

    ⚠️ 这几条测试是**变异测试验过的**：把 ``_save_dream_index`` 退回非原子写
    （``path.write_text(...)``）、或把唯一临时名退回固定名，下面每一条都会
    失败。改之前先确认它们真的会红。
    """

    def test_no_tmp_file_left_behind(self):
        from fr_cli.agent.dream import DREAM_INDEX_FILE, _save_dream_index

        _save_dream_index({"themes": {}, "last_dream": None, "total_dreams": 0})
        assert DREAM_INDEX_FILE().exists()
        leftovers = list(DREAM_INDEX_FILE().parent.glob(DREAM_INDEX_FILE().name + "*.tmp"))
        assert not leftovers, f"残留临时文件: {leftovers}"

    def test_target_untouched_until_replace(self):
        """原子写的要害：内容**不能先落到目标文件上**。

        让 ``os.replace`` 失败 → 目标文件必须保持原样。退回非原子写的话，
        目标文件在 replace 之前就被覆盖了，这条会红。
        """
        import fr_cli.agent.dream as dream_mod
        from fr_cli.agent.dream import DREAM_INDEX_FILE, _save_dream_index

        _save_dream_index({"themes": {}, "total_dreams": 1})
        original = DREAM_INDEX_FILE().read_text(encoding="utf-8")

        def _boom(*_args, **_kwargs):
            raise OSError("replace 失败")

        mp = pytest.MonkeyPatch()
        mp.setattr(dream_mod.os, "replace", _boom)
        try:
            with pytest.raises(OSError):
                _save_dream_index({"themes": {}, "total_dreams": 2})
        finally:
            mp.undo()

        assert DREAM_INDEX_FILE().read_text(encoding="utf-8") == original, \
            "replace 之前目标文件就被改了 —— 这不是原子写"

    def test_tmp_name_is_unique_per_writer(self):
        """临时名必须带进程号/线程号 —— 固定名的话两个进程同时写会踩同一个
        .tmp，一个把对方写了一半的内容 replace 走，另一个直接 FileNotFoundError。"""
        import os

        import fr_cli.agent.dream as dream_mod
        from fr_cli.agent.dream import _save_dream_index

        seen = []
        real_replace = os.replace

        def _record(src, dst):
            seen.append(str(src))
            return real_replace(src, dst)

        mp = pytest.MonkeyPatch()
        mp.setattr(dream_mod.os, "replace", _record)
        try:
            _save_dream_index({"themes": {}})
        finally:
            mp.undo()

        assert seen, "没有走到 os.replace"
        assert seen[0].endswith(".tmp")
        assert str(os.getpid()) in seen[0], \
            f"临时名 {seen[0]} 不含进程号 —— 固定名实现会在这里挂"

    def test_concurrent_writers_do_not_raise(self):
        """多个 writer 同时写 —— 不能抛异常、不能留残留。"""
        import threading

        import fr_cli.agent.dream as dream_mod
        from fr_cli.agent.dream import DREAM_INDEX_FILE

        errors = []

        def _writer(n):
            try:
                for _ in range(20):
                    dream_mod._save_dream_index(
                        {"themes": {}, "total_dreams": n, "pad": "x" * 3000})
            except Exception as e:  # noqa: BLE001
                errors.append(e)

        threads = [threading.Thread(target=_writer, args=(i,)) for i in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert not errors, f"并发写抛异常: {errors}"
        leftovers = list(DREAM_INDEX_FILE().parent.glob(DREAM_INDEX_FILE().name + "*.tmp"))
        assert not leftovers, f"残留临时文件: {leftovers}"
        # 落地的必须是完整 JSON
        json.loads(DREAM_INDEX_FILE().read_text(encoding="utf-8"))

    def test_corrupt_index_does_not_crash_reader(self):
        """索引写坏了 —— 读回端要返回空串，不能把主流程带崩。"""
        from fr_cli.agent.dream import build_dream_prompt_section
        from fr_cli.conf import paths as _paths

        (_paths.MASTER_DIR / "dream_index.json").write_text("{ 这不是 json", encoding="utf-8")
        assert build_dream_prompt_section() == ""


# ===================================================================
# 读回端：格式化 prompt 片段
# ===================================================================

class TestBuildDreamPromptSection:
    """build_dream_prompt_section —— 把索引变成 prompt 片段"""

    def test_empty_index_returns_empty_string(self):
        from fr_cli.agent.dream import build_dream_prompt_section
        assert build_dream_prompt_section() == ""

    def test_section_contains_all_four_categories(self):
        from fr_cli.agent.dream import build_dream_prompt_section
        _seed_index()
        section = build_dream_prompt_section()
        assert "[长期记忆]" in section
        assert "偏好简短直接的回答" in section
        assert "搜索时用具体关键词更准" in section
        assert "别再问是否需要确认" in section
        assert "数据分析" in section

    def test_themes_sorted_by_frequency(self):
        from fr_cli.agent.dream import build_dream_prompt_section
        _seed_index()
        section = build_dream_prompt_section(max_items=5)
        # 只在「常见主题」块内比顺序 —— 整段里别处（如概览）也可能出现同名
        block = section.split("常见主题:", 1)[-1]
        # 种子里「选品」(5 次) 插在「数据分析」(2 次) 前面 —— 频次倒序才对
        assert block.index("选品") < block.index("数据分析"), \
            "高频主题应该排在前面"

    def test_summary_is_injected(self):
        """dream 存了 summary 就得用 —— 存了不读等于白存。"""
        from fr_cli.agent.dream import build_dream_prompt_section
        _seed_index()
        section = build_dream_prompt_section()
        assert "概览" in section
        assert "用户主要在做电商选品" in section

    def test_saved_at_is_injected(self):
        """模型得知道这些偏好有多新 —— 否则会把几个月前的偏好当当前指令。"""
        from fr_cli.agent.dream import build_dream_prompt_section
        _seed_index()
        section = build_dream_prompt_section()
        assert "2026-07-01" in section

    def test_newlines_are_flattened(self):
        """LLM 产出的换行会破坏 ``- `` 列表结构（第二行看着像上一条的续行），
        顺带也是一道注入面 —— 内容直接进 system prompt。"""
        from fr_cli.agent.dream import build_dream_prompt_section
        _seed_index(latest={
            "saved_at": "2026-07-01T03:00:00", "summary": "",
            "preferences": ["第一行\n第二行"],
            "best_practices": [], "improvements": [], "themes": [],
        })
        section = build_dream_prompt_section()
        # 只取「用户偏好」这一块（到下一个空行为止）
        block = section.split("用户偏好:", 1)[-1].split("\n\n", 1)[0]
        lines = [ln for ln in block.splitlines() if ln.strip()]
        assert len(lines) == 1, f"换行没被压平: {lines}"
        assert lines[0].startswith("- ")
        assert "第一行 第二行" in lines[0]

    def test_long_theme_name_is_truncated(self):
        """超长主题名会把其它分类整个挤掉 —— 名字也要限长。"""
        from fr_cli.agent.dream import build_dream_prompt_section
        _seed_index(themes={"主" * 300: {"count": 1, "descriptions": []}})
        section = build_dream_prompt_section(max_items=5)
        assert len(section) <= 600
        assert "主" * 100 not in section

    def test_max_items_limits_each_category(self):
        from fr_cli.agent.dream import build_dream_prompt_section
        _seed_index()
        section = build_dream_prompt_section(max_items=1)
        # 每个分类只留 1 条
        assert "偏好简短直接的回答" in section
        assert "习惯用 pandas 处理表格" not in section
        assert "搜索时用具体关键词更准" in section
        assert "读文件前先列目录" not in section

    def test_zero_max_items_disables_section(self):
        from fr_cli.agent.dream import build_dream_prompt_section
        _seed_index()
        assert build_dream_prompt_section(max_items=0) == ""

    def test_english_headers(self):
        from fr_cli.agent.dream import build_dream_prompt_section
        _seed_index()
        section = build_dream_prompt_section(lang="en")
        assert "[Long-term memory]" in section
        assert "User preferences" in section

    def test_index_without_latest_still_shows_themes(self):
        """只有主题、没有 latest 条目时也该能注入。"""
        from fr_cli.agent.dream import build_dream_prompt_section
        _seed_index(latest=None)
        section = build_dream_prompt_section()
        assert "数据分析" in section


class TestTokenBudget:
    """这段是**每轮**都要背的 —— 必须有预算，且优先保住高价值内容。"""

    def _seed_worst_case(self):
        """每条都写满长度，把预算顶爆"""
        _seed_index(
            themes={
                f"主题{i}": {"count": 9 - i, "descriptions": ["很长的主题描述" * 15]}
                for i in range(8)
            },
            latest={
                "saved_at": "2026-07-01T03:00:00",
                "summary": "s" * 200,
                "preferences": ["偏好" * 40] * 8,
                "best_practices": ["实践" * 40] * 8,
                "improvements": ["改进" * 40] * 8,
                "themes": [],
            },
        )

    def test_section_respects_char_budget(self):
        from fr_cli.agent.dream import build_dream_prompt_section
        self._seed_worst_case()
        section = build_dream_prompt_section(max_items=3, max_chars=600)
        # 预算管的是**整段**（含标题行）—— 标题行也是每轮都要背的 token
        assert len(section) <= 600, f"整段 {len(section)} 字符，超出预算"

    def test_preferences_survive_the_budget(self):
        """预算不够时丢的是**低价值**分类 —— 偏好永远保留。"""
        from fr_cli.agent.dream import build_dream_prompt_section
        self._seed_worst_case()
        section = build_dream_prompt_section(max_items=3, max_chars=600)
        assert "用户偏好" in section, "预算不够时把用户偏好丢了 —— 优先级反了"
        # 低价值分类被丢掉
        assert "常见主题" not in section

    def test_typical_content_keeps_every_category(self):
        """内容正常时不该丢东西。"""
        from fr_cli.agent.dream import build_dream_prompt_section
        _seed_index()
        section = build_dream_prompt_section(max_items=3, max_chars=600)
        for key in ("用户偏好", "最佳实践", "改进建议", "常见主题"):
            assert key in section, f"{key} 被丢了"

    def test_single_item_is_truncated(self):
        """单条超长 → 截断到 80 字左右（再长就不是"偏好"了）。"""
        from fr_cli.agent.dream import build_dream_prompt_section
        _seed_index(latest={
            "saved_at": "x", "summary": "",
            "preferences": ["很" * 500],
            "best_practices": [], "improvements": [], "themes": [],
        })
        section = build_dream_prompt_section(max_items=3)
        line = [ln for ln in section.splitlines() if ln.startswith("- ")][0]
        assert len(line) <= 85, f"单条 {len(line)} 字符，没截断"

    def test_no_config_switch_needed_for_budget(self):
        """默认预算就是安全的（不用配就能用）。"""
        from fr_cli.agent.dream import (
            DEFAULT_DREAM_PROMPT_MAX_CHARS, build_dream_prompt_section,
        )
        self._seed_worst_case()
        section = build_dream_prompt_section(max_items=3)
        assert len(section) <= DEFAULT_DREAM_PROMPT_MAX_CHARS


# ===================================================================
# 索引字段类型不可信 —— 不能因为类型不对就整段消失
# ===================================================================

class TestIndexTypeRobustness:
    """索引文件是人写的/旧版本写的 —— 字段类型不可信。

    这里的失败模式很阴：``build_dream_prompt_section`` 抛异常 →
    调用方 ``_build_dream_section`` 把异常吞掉 → **长期记忆整段消失**，
    而且是偶发的、很难查。所以读回端必须逐个收敛类型，绝不抛。
    """

    def _write(self, idx):
        from fr_cli.agent.dream import DREAM_INDEX_FILE
        DREAM_INDEX_FILE().write_text(
            json.dumps(idx, ensure_ascii=False), encoding="utf-8")

    @pytest.mark.parametrize("bad", [
        {"themes": "abc"},
        {"themes": [1, 2, 3]},
        {"themes": None},
        {"latest": "abc"},
        {"latest": 123},
        {"latest": {"preferences": {"a": 1}}},
        {"themes": {"A": {"count": "5", "descriptions": []}}},
        {"themes": {"A": {"count": None, "descriptions": []}}},
        {"themes": {"A": {"count": 2, "descriptions": "xyz"}}},
    ])
    def test_bad_types_do_not_raise(self, bad):
        from fr_cli.agent.dream import build_dream_prompt_section
        self._write(bad)
        section = build_dream_prompt_section()
        assert isinstance(section, str)

    def test_bad_type_in_themes_still_yields_usable_section(self):
        """count 是字符串 —— 要能当数字排序，不能整段抛掉。"""
        from fr_cli.agent.dream import build_dream_prompt_section
        self._write({"themes": {"数据分析": {"count": "5", "descriptions": []}}})
        section = build_dream_prompt_section()
        assert "数据分析" in section
        assert "5" in section

    def test_string_count_does_not_break_sorting(self):
        """count 是字符串时也要能排序（不能 TypeError）。"""
        from fr_cli.agent.dream import build_dream_prompt_section
        self._write({"themes": {
            "低频": {"count": "1", "descriptions": []},
            "高频": {"count": "9", "descriptions": []},
        }})
        section = build_dream_prompt_section(max_items=5)
        block = section.split("常见主题:", 1)[-1]
        assert block.index("高频") < block.index("低频")

    @pytest.mark.parametrize("fn_name,args", [
        ("get_dream_summary", ()),
        ("search_dream_memory", ("a",)),
    ])
    @pytest.mark.parametrize("bad", [
        {"themes": "abc"},
        {"themes": [1, 2]},
        {"themes": {"A": "bad"}},
        {"themes": {"A": {"count": "5", "descriptions": "xyz"}}},
    ])
    def test_read_commands_survive_bad_index(self, fn_name, args, bad):
        """``/dream status`` 与 ``/dream search`` 读的是同一份索引 ——
        索引坏了不能把命令搞崩。"""
        import fr_cli.agent.dream as dream_mod
        self._write(bad)
        fn = getattr(dream_mod, fn_name)
        result = fn(*args)
        assert isinstance(result, (dict, list))


# ===================================================================
# 注入端：真的进 system prompt
# ===================================================================

class TestPromptInjection:
    """长期记忆必须真的进 system prompt —— 这是整个闭环的关键一环。"""

    def test_system_prompt_contains_long_term_memory(self):
        _seed_index()
        master = _master()
        prompt = master._build_system_prompt("zh")
        assert "[长期记忆]" in prompt
        assert "偏好简短直接的回答" in prompt

    def test_agent_can_actually_see_the_preference(self):
        """端到端：Agent 的 system prompt 里真的带着这条偏好。"""
        _seed_index()
        master = _master()
        prompt = master._build_system_prompt("zh")
        assert "习惯用 pandas 处理表格" in prompt

    def test_disabled_by_config(self):
        _seed_index()
        master = _master(cfg={"master": {"dream_prompt_enabled": False}})
        prompt = master._build_system_prompt("zh")
        assert "[长期记忆]" not in prompt

    def test_enabled_by_default(self):
        """没配就是开 —— 默认就该让 Agent 看得到。"""
        _seed_index()
        master = _master(cfg={})
        assert "[长期记忆]" in master._build_system_prompt("zh")

    def test_max_items_from_config(self):
        _seed_index()
        master = _master(cfg={"master": {"dream_prompt_max_items": 1}})
        prompt = master._build_system_prompt("zh")
        assert "偏好简短直接的回答" in prompt
        assert "习惯用 pandas 处理表格" not in prompt

    def test_zero_max_items_in_config_disables(self):
        _seed_index()
        master = _master(cfg={"master": {"dream_prompt_max_items": 0}})
        assert "[长期记忆]" not in master._build_system_prompt("zh")

    def test_invalid_max_items_falls_back(self):
        _seed_index()
        master = _master(cfg={"master": {"dream_prompt_max_items": "abc"}})
        assert "[长期记忆]" in master._build_system_prompt("zh")

    @pytest.mark.parametrize("raw", ["false", "False", "0", "off", "no", ""])
    def test_disabled_by_string_value(self, raw):
        """config.json 是人手写的 —— ``"dream_prompt_enabled": "false"``
        必须是「关」，否则用户以为关掉了其实还在注入。"""
        _seed_index()
        master = _master(cfg={"master": {"dream_prompt_enabled": raw}})
        prompt = master._build_system_prompt("zh")
        assert "[长期记忆]" not in prompt, f'"{raw}" 应该关掉注入'

    @pytest.mark.parametrize("raw", ["true", "True", "1", "on", "yes"])
    def test_enabled_by_string_value(self, raw):
        _seed_index()
        master = _master(cfg={"master": {"dream_prompt_enabled": raw}})
        prompt = master._build_system_prompt("zh")
        assert "[长期记忆]" in prompt, f'"{raw}" 应该开着'

    def test_no_dream_yet_means_no_section(self):
        """还没跑过 dream → 没有长期记忆 → 不该注入空段。"""
        master = _master()
        prompt = master._build_system_prompt("zh")
        assert "[长期记忆]" not in prompt

    def test_broken_index_does_not_break_prompt(self):
        """索引坏了也不能把主流程带崩。"""
        from fr_cli.conf import paths as _paths
        (_paths.MASTER_DIR / "dream_index.json").write_text("{ 坏掉的 json", encoding="utf-8")
        master = _master()
        prompt = master._build_system_prompt("zh")
        assert isinstance(prompt, str)
        assert "[长期记忆]" not in prompt


# ===================================================================
# 配置默认值
# ===================================================================

def test_config_has_dream_prompt_defaults():
    from fr_cli.conf.config import _default_config
    master_cfg = _default_config()["master"]
    assert master_cfg["dream_prompt_enabled"] is True
    assert master_cfg["dream_prompt_max_items"] == 3


def test_write_side_limit_does_not_cap_read_side():
    """写端限量不能比读端还狠 —— 否则用户把 ``dream_prompt_max_items``
    调到 50 也读不出更多条（写的时候就被砍到 8 了）。"""
    from fr_cli.agent.dream import _build_latest_entry, _load_dream_index

    many = [f"偏好{i}" for i in range(20)]
    entry = _build_latest_entry({"preferences": many}, "2026-07-01T03:00:00")
    assert len(entry["preferences"]) == 20, \
        f"写端只存了 {len(entry['preferences'])} 条 —— 读端调大也白搭"
    _save_latest(entry)
    idx = _load_dream_index()
    assert len(idx["latest"]["preferences"]) == 20


def _save_latest(entry):
    """把 latest 条目写进索引（测试用）"""
    from fr_cli.agent.dream import _load_dream_index, _save_dream_index
    idx = _load_dream_index()
    idx["latest"] = entry
    _save_dream_index(idx)


def test_read_master_config_returns_a_copy():
    """读到的配置是**副本** —— 调用方不该能顺手改掉 AppState 的配置。"""
    from fr_cli.agent.master_storage import read_master_config
    from types import SimpleNamespace

    cfg = {"master": {"dream_prompt_max_items": 3}}
    state = SimpleNamespace(cfg=cfg)
    got = read_master_config(state)
    got["dream_prompt_max_items"] = 999
    assert cfg["master"]["dream_prompt_max_items"] == 3, \
        "read_master_config 返回的是活引用 —— 调用方改得到 AppState 的配置"


def test_cfg_flag_semantics():
    """字符串开关要认 —— config.json 是人手写的。"""
    from fr_cli.agent.master_storage import cfg_flag

    assert cfg_flag(None, default=True) is True
    assert cfg_flag(None, default=False) is False
    assert cfg_flag(True) is True
    assert cfg_flag(False) is False
    for raw in ("false", "False", "0", "off", "no", "", "  false  "):
        assert cfg_flag(raw) is False, f'"{raw}" 应该算关'
    for raw in ("true", "True", "1", "on", "yes"):
        assert cfg_flag(raw) is True, f'"{raw}" 应该算开'


def test_existing_config_gets_new_dream_prompt_keys():
    """老配置里已有 master 命名空间时，新键也要补齐。"""
    import tempfile
    from pathlib import Path

    from fr_cli.conf import config as _config
    from fr_cli.conf import paths as _paths

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / ".fr_cli"
        root.mkdir(parents=True)
        (root / "config.json").write_text(json.dumps({
            "version": 3, "lang": "zh",
            "master": {"max_steps": 8, "max_repeat_calls": 3, "step_retries": 1},
        }), encoding="utf-8")

        old_root = _paths._root_holder.value
        try:
            _paths._root_holder.value = root
            cfg = _config.load_config()
        finally:
            _paths._root_holder.value = old_root

        assert cfg["master"]["dream_prompt_enabled"] is True
        assert cfg["master"]["dream_prompt_max_items"] == 3
        assert cfg["master"]["max_steps"] == 8
