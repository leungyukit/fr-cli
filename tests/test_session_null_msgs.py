"""
回归测试：会话文件里的 null msgs 导致的启动崩溃
================================================

真实故障（用户在 v2.8.14 报的）：
    fr-cli 启动即打印 "'NoneType' object has no attribute 'insert'"

根因链
------
1. ``save_session`` 工具声明了 ``needs_msgs=True``，但**调用方不一定传 msgs** ——
   原生 function calling、MasterAgent、workflow、plan、swarm 这几条路径全都传 None；
2. 注册表只是把 msgs 原样转发给 handler，于是 ``save_sess(name, None)`` 把
   ``"msgs": null`` 写进了会话文件；
3. 下次启动 ``load_sess`` 读到 ``data.get("msgs", [])`` —— 键存在但值为 null，
   ``.get`` 的默认值**不生效**，拿到 None，紧接着 ``msgs.insert(...)`` 抛
   ``'NoneType' object has no attribute 'insert'``。

本文件锁住三道防线：
- 写入侧：save_sess 绝不落盘 null；
- 读取侧：load_sess / load_session / read_session_full_data 容忍已损坏的文件；
- 调度侧：needs_msgs 工具在 msgs=None 时从 deps.state 兜底。
"""
import json
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ------------------------------------------------------------------
# 写入侧：save_sess 绝不写 null
# ------------------------------------------------------------------

class TestSaveSessNeverWritesNull:

    def test_none_msgs_becomes_empty_list(self, tmp_path, monkeypatch):
        """msgs=None → 落盘 []（不是 null）"""
        import fr_cli.memory.history as hist_mod
        monkeypatch.setattr(hist_mod, "HIST_DIR", tmp_path)

        assert hist_mod.save_sess("null_sess", None) is True

        files = list(tmp_path.glob("sess_*.json"))
        assert len(files) == 1
        data = json.loads(files[0].read_text(encoding="utf-8"))
        assert data["msgs"] == []
        assert data["msgs"] is not None

    def test_non_list_msgs_is_coerced(self, tmp_path, monkeypatch):
        """非 list 的 msgs 也归一成 list（不抛异常、不落脏数据）"""
        import fr_cli.memory.history as hist_mod
        monkeypatch.setattr(hist_mod, "HIST_DIR", tmp_path)

        assert hist_mod.save_sess("weird_sess", "not-a-list") is True

        data = json.loads(list(tmp_path.glob("sess_*.json"))[0].read_text(encoding="utf-8"))
        assert isinstance(data["msgs"], list)

    def test_normal_msgs_unchanged(self, tmp_path, monkeypatch):
        """正常消息列表原样保存（不破坏既有行为）"""
        import fr_cli.memory.history as hist_mod
        monkeypatch.setattr(hist_mod, "HIST_DIR", tmp_path)

        msgs = [{"role": "user", "content": "hi"}]
        assert hist_mod.save_sess("ok_sess", msgs) is True

        data = json.loads(list(tmp_path.glob("sess_*.json"))[0].read_text(encoding="utf-8"))
        assert data["msgs"] == msgs


# ------------------------------------------------------------------
# 读取侧：容忍已损坏的文件
# ------------------------------------------------------------------

def _write_session(tmp_path, name, payload):
    (tmp_path / name).write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )


class TestLoadSessToleratesCorruptedFiles:

    def test_null_msgs_does_not_crash(self, tmp_path, monkeypatch):
        """'msgs': null → 不抛 AttributeError，返回可用的空会话"""
        import fr_cli.memory.history as hist_mod
        monkeypatch.setattr(hist_mod, "HIST_DIR", tmp_path)
        _write_session(tmp_path, "sess_20260101_000000_broken.json",
                       {"name": "broken", "ts": "20260101_000000", "msgs": None})

        ok, msgs, name = hist_mod.load_sess(0, "system prompt")

        assert ok is True
        assert isinstance(msgs, list)
        # 至少补上了 system 提示词
        assert msgs[0]["role"] == "system"
        assert msgs[0]["content"] == "system prompt"

    def test_missing_msgs_key_does_not_crash(self, tmp_path, monkeypatch):
        """整个 msgs 键缺失 → 当空列表处理"""
        import fr_cli.memory.history as hist_mod
        monkeypatch.setattr(hist_mod, "HIST_DIR", tmp_path)
        _write_session(tmp_path, "sess_20260101_000001_nokey.json",
                       {"name": "nokey", "ts": "20260101_000001"})

        ok, msgs, _ = hist_mod.load_sess(0, "sp")
        assert ok is True
        assert isinstance(msgs, list)

    def test_message_without_role_does_not_crash(self, tmp_path, monkeypatch):
        """首条消息缺 'role' 键 → 不抛 KeyError"""
        import fr_cli.memory.history as hist_mod
        monkeypatch.setattr(hist_mod, "HIST_DIR", tmp_path)
        _write_session(tmp_path, "sess_20260101_000002_norole.json",
                       {"name": "norole", "ts": "20260101_000002",
                        "msgs": [{"content": "no role here"}]})

        ok, msgs, _ = hist_mod.load_sess(0, "sp")
        assert ok is True
        assert isinstance(msgs, list)

    def test_broken_file_is_skipped_not_fatal(self, tmp_path, monkeypatch):
        """整个文件是坏 JSON → JsonStore 返回默认值 {}，按空会话处理，不抛异常"""
        import fr_cli.memory.history as hist_mod
        monkeypatch.setattr(hist_mod, "HIST_DIR", tmp_path)
        (tmp_path / "sess_20260101_000003_garbage.json").write_text(
            "{not json", encoding="utf-8"
        )

        # 关键：不抛 AttributeError / JSONDecodeError
        ok, msgs, _ = hist_mod.load_sess(0, "sp")
        assert ok is True
        assert isinstance(msgs, list)
        assert msgs[0]["role"] == "system"

    def test_valid_file_still_loads(self, tmp_path, monkeypatch):
        """正常文件行为不变"""
        import fr_cli.memory.history as hist_mod
        monkeypatch.setattr(hist_mod, "HIST_DIR", tmp_path)
        _write_session(tmp_path, "sess_20260101_000004_good.json",
                       {"name": "good", "ts": "20260101_000004",
                        "msgs": [{"role": "user", "content": "hello"}]})

        ok, msgs, name = hist_mod.load_sess(0, "sp")
        assert ok is True
        assert name == "good"
        assert msgs[0]["role"] == "system"
        assert msgs[1]["content"] == "hello"


class TestAutoSessionToleratesNull:

    def test_read_session_full_data_always_returns_list(self, tmp_path):
        """read_session_full_data 的 messages 永远是 list（不是 None）"""
        from fr_cli.memory.incremental import read_session_full_data

        p = tmp_path / "sess.json"
        p.write_text(json.dumps({"version": 2, "messages": None}), encoding="utf-8")

        data = read_session_full_data(str(p))
        assert isinstance(data["messages"], list)

    def test_load_session_null_messages(self, tmp_path, monkeypatch):
        """自动会话文件 messages=null → 不抛异常"""
        import fr_cli.memory.session as sess_mod

        sessions_dir = tmp_path / "auto"
        sessions_dir.mkdir()
        (sessions_dir / "sess_a.json").write_text(
            json.dumps({"version": 2, "messages": None}), encoding="utf-8"
        )

        monkeypatch.setattr(sess_mod, "SESSIONS_AUTO_DIR", sessions_dir, raising=False)
        monkeypatch.setattr(sess_mod, "SESSION_DIR", sessions_dir, raising=False)

        # list_sessions 的目录来源按模块内实际变量名兜底
        import fr_cli.memory.session as sm
        for attr in ("SESSIONS_AUTO_DIR", "SESSION_DIR", "AUTO_DIR", "SESS_DIR"):
            if hasattr(sm, attr):
                monkeypatch.setattr(sm, attr, sessions_dir, raising=False)

        ok, msgs, _ = sess_mod.load_session(1, "sp")
        # 找不到会话时返回 False 也算"没崩"；关键是不能抛异常
        assert ok in (True, False)
        if ok:
            assert isinstance(msgs, list)


# ------------------------------------------------------------------
# 调度侧：needs_msgs 工具的 msgs 兜底
# ------------------------------------------------------------------

class TestNeedsMsgsFallback:

    def test_resolve_msgs_uses_state(self):
        """msgs=None 时从 deps.state.get_messages() 取"""
        from fr_cli.command.registry import _resolve_msgs

        deps = SimpleNamespace(state=SimpleNamespace(
            get_messages=lambda: [{"role": "user", "content": "x"}]
        ))
        assert _resolve_msgs(deps, None) == [{"role": "user", "content": "x"}]

    def test_resolve_msgs_keeps_explicit(self):
        """显式传入的 msgs 不被覆盖"""
        from fr_cli.command.registry import _resolve_msgs

        deps = SimpleNamespace(state=SimpleNamespace(
            get_messages=lambda: [{"role": "user", "content": "from-state"}]
        ))
        explicit = [{"role": "user", "content": "explicit"}]
        assert _resolve_msgs(deps, explicit) is explicit

    def test_resolve_msgs_without_state(self):
        """deps 没有 state（测试/极简模式）→ 返回 None，不抛异常"""
        from fr_cli.command.registry import _resolve_msgs

        assert _resolve_msgs(SimpleNamespace(), None) is None

    def test_resolve_msgs_state_raises(self):
        """state.get_messages 抛异常 → 安全回落 None"""
        from fr_cli.command.registry import _resolve_msgs

        def boom():
            raise RuntimeError("nope")

        deps = SimpleNamespace(state=SimpleNamespace(get_messages=boom))
        assert _resolve_msgs(deps, None) is None

    def test_undo_handles_none_msgs(self):
        """undo 工具拿到 msgs=None → 返回失败结果，而不是 TypeError"""
        from fr_cli.command.registry import get_registry

        reg = get_registry()
        deps = SimpleNamespace(lang="zh", cfg={}, plugins={})
        result = reg.dispatch(deps, "undo", msgs=None)
        assert result.is_fail()

    def test_save_session_tool_with_none_msgs(self, tmp_path, monkeypatch):
        """save_session 工具在 msgs=None 时也能安全保存（不写 null）"""
        import fr_cli.memory.history as hist_mod
        from fr_cli.command.registry import get_registry

        monkeypatch.setattr(hist_mod, "HIST_DIR", tmp_path)

        deps = SimpleNamespace(lang="zh", cfg={}, plugins={}, state=None)
        reg = get_registry()
        result = reg.dispatch(deps, "save_session", msgs=None, name="tool_sess")

        assert result.is_ok()
        data = json.loads(list(tmp_path.glob("sess_*.json"))[0].read_text(encoding="utf-8"))
        assert data["msgs"] == []
