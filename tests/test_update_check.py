"""启动时自动检测 PyPI 新版本的回归测试（v2.8.14）

需求
----
启动时自动检测 PyPI 上有没有新版本：

* **有** → 提示用户选要不要更新，选「是」就自动更新；
* **已是最新** → **不提示**（完全静默）。

覆盖
----
- PyPI JSON API 查询（成功 / 网络失败 / 返回体不含版本号）
- 版本号比较（远端更新 / 相同 / 远端更旧）
- **节流**：默认 24 小时查一次；失败 1 小时后可重试；配置可关；间隔设 0 = 每次都查
- **editable（开发版）安装不自动升级** —— 升级会把开发者的本地改动顶掉
- pip 升级（成功 / 非零退出 / 超时；必须用当前解释器）
- 启动流程：最新→静默；有新版→提示；选「稍后」→什么都不做；选「立即更新」→升级并重启
- **非交互环境不提示、不联网**；网络失败静默跳过；任何异常都不影响启动
"""

import json
import time
import urllib.request

import pytest

from fr_cli.core import update_check as uc


# ------------------------------------------------------------------
# 测试替身
# ------------------------------------------------------------------

class _FakeResp:
    """假装是 urlopen 的返回值。"""

    def __init__(self, payload: str):
        self._payload = payload.encode("utf-8")

    def read(self):
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _patch_pypi(monkeypatch, payload=None, error=None):
    """把 PyPI 查询换成假的。"""
    calls = []

    def _fake_urlopen(req, timeout=None, context=None):
        calls.append({"url": req.full_url, "timeout": timeout})
        if error is not None:
            raise error
        return _FakeResp(payload if payload is not None else "{}")

    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen)
    return calls


def _pypi_payload(version="9.9.9"):
    return json.dumps({"info": {"version": version}})


@pytest.fixture
def isolated_state(tmp_path, monkeypatch):
    """把更新检测的状态文件指到临时目录。"""
    from fr_cli.conf import paths as paths_mod

    holder = paths_mod._RootHolder(tmp_path / ".fr_cli")
    monkeypatch.setattr(paths_mod, "_root_holder", holder)
    return tmp_path / ".fr_cli" / "update_check.json"


# ==================================================================
# 1. PyPI 查询
# ==================================================================

class TestFetchLatestVersion:

    def test_success(self, monkeypatch):
        calls = _patch_pypi(monkeypatch, payload=_pypi_payload("2.9.0"))
        res = uc.fetch_latest_version()
        assert res.is_ok()
        assert res.unwrap() == "2.9.0"
        assert calls[0]["url"].endswith("/pypi/fr-cli/json")
        assert calls[0]["timeout"] == uc.REQUEST_TIMEOUT

    def test_network_error_is_a_failure_not_an_exception(self, monkeypatch):
        _patch_pypi(monkeypatch, error=OSError("网络不通"))
        res = uc.fetch_latest_version()
        assert res.is_fail()
        assert "网络不通" in res.error
        assert res.error_type == "OSError"

    def test_missing_version_field(self, monkeypatch):
        _patch_pypi(monkeypatch, payload=json.dumps({"info": {}}))
        res = uc.fetch_latest_version()
        assert res.is_fail()

    def test_malformed_json(self, monkeypatch):
        _patch_pypi(monkeypatch, payload="not json at all")
        res = uc.fetch_latest_version()
        assert res.is_fail()


# ==================================================================
# 2. 版本比较
# ==================================================================

class TestCheckUpdate:

    def test_remote_newer(self, monkeypatch):
        _patch_pypi(monkeypatch, payload=_pypi_payload("3.0.0"))
        res = uc.check_update(local="2.8.14")
        assert res.is_ok()
        has_update, latest = res.unwrap()
        assert has_update is True
        assert latest == "3.0.0"

    def test_same_version_is_not_an_update(self, monkeypatch):
        _patch_pypi(monkeypatch, payload=_pypi_payload("2.8.14"))
        has_update, _ = uc.check_update(local="2.8.14").unwrap()
        assert has_update is False

    def test_remote_older_is_not_an_update(self, monkeypatch):
        _patch_pypi(monkeypatch, payload=_pypi_payload("2.0.0"))
        has_update, _ = uc.check_update(local="2.8.14").unwrap()
        assert has_update is False

    def test_network_failure_propagates_as_fail(self, monkeypatch):
        _patch_pypi(monkeypatch, error=OSError("boom"))
        assert uc.check_update(local="2.8.14").is_fail()


# ==================================================================
# 3. 节流
# ==================================================================

class TestThrottle:

    def test_first_time_always_checks(self, isolated_state):
        assert uc.should_check({}) is True

    def test_recent_successful_check_is_throttled(self, isolated_state):
        uc.record_check(ok=True, version="2.8.14")
        assert uc.should_check({}) is False

    def test_old_check_is_allowed_again(self, isolated_state):
        uc._write_state(last_check=time.time() - 25 * 3600, last_ok=True)
        assert uc.should_check({}) is True

    def test_config_switch_disables(self, isolated_state):
        assert uc.should_check({"update_check": False}) is False

    def test_interval_zero_means_always_check(self, isolated_state):
        uc.record_check(ok=True)
        assert uc.should_check({"update_check_interval_hours": 0}) is True

    def test_failed_check_retries_after_one_hour(self, isolated_state):
        """网络失败不该把检查锁死 24 小时 —— 1 小时后就重试。"""
        uc._write_state(last_check=time.time() - 3601, last_ok=False)
        assert uc.should_check({}) is True

    def test_failed_check_still_throttled_within_the_hour(self, isolated_state):
        uc._write_state(last_check=time.time() - 60, last_ok=False)
        assert uc.should_check({}) is False

    def test_record_check_persists(self, isolated_state):
        uc.record_check(ok=True, version="2.9.0")
        state = uc._read_state()
        assert state["last_ok"] is True
        assert state["last_seen_version"] == "2.9.0"
        assert state["last_check"] > 0


# ==================================================================
# 4. 安装方式
# ==================================================================

class TestEditableInstall:

    def test_editable_detected(self, monkeypatch):
        import importlib.metadata as md

        class _Dist:
            @staticmethod
            def read_text(name):
                assert name == "direct_url.json"
                return json.dumps({"dir_info": {"editable": True}})

        monkeypatch.setattr(md, "distribution", lambda pkg: _Dist())
        assert uc.is_editable_install() is True

    def test_regular_install(self, monkeypatch):
        import importlib.metadata as md

        class _Dist:
            @staticmethod
            def read_text(name):
                return json.dumps({"dir_info": {"editable": False}})

        monkeypatch.setattr(md, "distribution", lambda pkg: _Dist())
        assert uc.is_editable_install() is False

    def test_no_metadata_is_not_editable(self, monkeypatch):
        import importlib.metadata as md

        class _Dist:
            @staticmethod
            def read_text(name):
                return None

        monkeypatch.setattr(md, "distribution", lambda pkg: _Dist())
        assert uc.is_editable_install() is False


# ==================================================================
# 5. pip 升级
# ==================================================================

class TestPipUpgrade:

    def test_success(self, monkeypatch):
        import subprocess

        class _Proc:
            returncode = 0
            stdout = "Successfully installed fr-cli-3.0.0"

        captured = {}

        def _run(cmd, **kw):
            captured["cmd"] = cmd
            captured["kw"] = kw
            return _Proc()

        monkeypatch.setattr(subprocess, "run", _run)
        res = uc.perform_pip_upgrade()
        assert res.is_ok()
        assert "Successfully installed" in res.unwrap()
        # 必须用当前解释器 —— 装进跑着它的那个环境
        assert captured["cmd"][:3] == [uc.sys.executable, "-m", "pip"]
        assert "--upgrade" in captured["cmd"]
        assert captured["cmd"][-1] == "fr-cli"

    def test_nonzero_exit(self, monkeypatch):
        import subprocess

        class _Proc:
            returncode = 1
            stdout = "ERROR: Could not find a version\nmore output"

        monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: _Proc())
        res = uc.perform_pip_upgrade()
        assert res.is_fail()
        assert res.error_type == "CalledProcessError"

    def test_timeout(self, monkeypatch):
        import subprocess

        def _boom(cmd, **kw):
            raise subprocess.TimeoutExpired(cmd, 1)

        monkeypatch.setattr(subprocess, "run", _boom)
        res = uc.perform_pip_upgrade()
        assert res.is_fail()
        assert res.error_type == "TimeoutError"


# ==================================================================
# 6. 启动流程
# ==================================================================

@pytest.fixture
def prompt_answer(monkeypatch):
    """替换方向键选择器，记录它被问过没有。"""
    calls = []
    holder = {"answer": None}

    def _fake_ask(desc, choices, **kw):
        calls.append({"desc": desc, "choices": choices, "kw": kw})
        return holder["answer"]

    import fr_cli.security.interactive as si
    monkeypatch.setattr(si, "ask_choice", _fake_ask)
    calls_and = holder
    calls_and["calls"] = calls
    return calls_and


class TestStartupFlow:

    def _prep(self, monkeypatch, version="3.0.0", error=None, interactive=True):
        _patch_pypi(monkeypatch,
                    payload=None if error else _pypi_payload(version),
                    error=error)
        monkeypatch.setattr(uc, "is_interactive", lambda: interactive)
        # 编辑版安装（pip install -e .）在生产代码里是**故意**不自动升级的
        # —— 那会顶掉开发者的本地改动。但本用例断言的是"选了立即更新就真的
        # 跑 pip"，所以必须把这一层判定固定住：否则在 editable 装的开发环境
        # 里跑测试，用例会因为**环境**而不是被测行为而失败。
        monkeypatch.setattr(
            uc, "is_editable_install", lambda package=uc.PACKAGE_NAME: False
        )
        pip_calls = []
        monkeypatch.setattr(
            uc, "perform_pip_upgrade",
            lambda package=uc.PACKAGE_NAME, timeout=uc.PIP_TIMEOUT:
                pip_calls.append(package) or uc.Result.ok("ok"),
        )
        return pip_calls

    def test_up_to_date_is_completely_silent(self, monkeypatch, isolated_state,
                                             prompt_answer, capsys):
        """已是最新版本 → **不提示**（这是用户明确要求的）。"""
        self._prep(monkeypatch, version="2.8.14")
        out = uc.maybe_prompt_update(state=None, cfg={})
        assert out == "up_to_date"
        assert not prompt_answer["calls"], "已是最新版本不该问用户"
        assert capsys.readouterr().out == "", "已是最新版本不该有任何输出"

    def test_new_version_asks_user(self, monkeypatch, isolated_state,
                                   prompt_answer, capsys):
        """有新版 → 提示用户选。"""
        self._prep(monkeypatch, version="3.0.0")
        prompt_answer["answer"] = "n"

        out = uc.maybe_prompt_update(state=None, cfg={})

        assert out == "skipped"
        assert len(prompt_answer["calls"]) == 1, "有新版必须问用户"
        call = prompt_answer["calls"][0]
        assert call["choices"][0][0] == "y"
        assert call["choices"][1][0] == "n"
        # 默认停在「稍后」—— 回车**不会**升级（fail-closed）
        assert call["kw"]["default_index"] == 1
        assert "3.0.0" in capsys.readouterr().out

    def test_user_picks_later_nothing_happens(self, monkeypatch, isolated_state,
                                               prompt_answer):
        """用户选「稍后」→ 什么都不发生（不装、不重启）。"""
        pip_calls = self._prep(monkeypatch, version="3.0.0")
        prompt_answer["answer"] = "n"

        out = uc.maybe_prompt_update(state=None, cfg={})

        assert out == "skipped"
        assert not pip_calls, "用户没选更新就不该执行 pip"

    def test_user_picks_update_actually_updates(self, monkeypatch, isolated_state,
                                                prompt_answer):
        """用户选「立即更新」→ 真的执行升级。"""
        pip_calls = self._prep(monkeypatch, version="3.0.0")
        prompt_answer["answer"] = "y"

        out = uc.maybe_prompt_update(state=None, cfg={}, restart=False)

        assert out == "updated"
        assert pip_calls == ["fr-cli"]

    def test_update_failure_is_reported_not_raised(self, monkeypatch,
                                                   isolated_state, prompt_answer):
        pip_calls = []

        def _fail(package=uc.PACKAGE_NAME, timeout=uc.PIP_TIMEOUT):
            pip_calls.append(package)
            return uc.Result.fail("pip 炸了")

        _patch_pypi(monkeypatch, payload=_pypi_payload("3.0.0"))
        monkeypatch.setattr(uc, "is_interactive", lambda: True)
        # 同 _prep：editable 判定要固定住，否则开发环境里这条用例会因为
        # **环境**（本地是 pip install -e .）而到不了被测的 pip 失败分支。
        monkeypatch.setattr(
            uc, "is_editable_install", lambda package=uc.PACKAGE_NAME: False
        )
        monkeypatch.setattr(uc, "perform_pip_upgrade", _fail)
        prompt_answer["answer"] = "y"

        out = uc.maybe_prompt_update(state=None, cfg={}, restart=False)

        assert out == "skipped"
        assert pip_calls == ["fr-cli"]

    def test_editable_install_is_not_upgraded(self, monkeypatch, isolated_state,
                                              prompt_answer):
        """开发版（editable）不自动升级 —— 会顶掉开发者的本地改动。"""
        pip_calls = self._prep(monkeypatch, version="3.0.0")
        monkeypatch.setattr(uc, "is_editable_install", lambda package="fr-cli": True)
        prompt_answer["answer"] = "y"

        out = uc.maybe_prompt_update(state=None, cfg={}, restart=False)

        assert out == "skipped"
        assert not pip_calls, "editable 安装不该被 pip 覆盖"

    def test_network_failure_is_silent(self, monkeypatch, isolated_state,
                                        prompt_answer, capsys):
        """查不到更新不是错误 —— 静默跳过，绝不影响启动。"""
        self._prep(monkeypatch, error=OSError("网络不通"))
        out = uc.maybe_prompt_update(state=None, cfg={})
        assert out is None
        assert not prompt_answer["calls"]
        assert capsys.readouterr().out == ""

    def test_non_interactive_never_prompts(self, monkeypatch, isolated_state,
                                           prompt_answer, capsys):
        """非交互环境（bot / 批处理 / CI）→ 不提示、不联网。"""
        calls = self._prep(monkeypatch, version="3.0.0", interactive=False)
        out = uc.maybe_prompt_update(state=None, cfg={})
        assert out == "skipped"
        assert not prompt_answer["calls"]
        assert capsys.readouterr().out == ""
        assert not calls, "非交互环境不该执行 pip"

    def test_config_disabled_never_checks(self, monkeypatch, isolated_state,
                                          prompt_answer):
        """配置关掉 → 一次网络请求都不发。"""
        calls = _patch_pypi(monkeypatch, payload=_pypi_payload("3.0.0"))
        monkeypatch.setattr(uc, "is_interactive", lambda: True)

        out = uc.maybe_prompt_update(state=None, cfg={"update_check": False})

        assert out is None
        assert not calls, "关掉后不该打 PyPI"
        assert not prompt_answer["calls"]

    def test_throttled_never_checks(self, monkeypatch, isolated_state,
                                    prompt_answer):
        """24 小时内查过了 → 不再打 PyPI。"""
        calls = _patch_pypi(monkeypatch, payload=_pypi_payload("3.0.0"))
        monkeypatch.setattr(uc, "is_interactive", lambda: True)
        uc.record_check(ok=True)

        out = uc.maybe_prompt_update(state=None, cfg={})

        assert out is None
        assert not calls
        assert not prompt_answer["calls"]

    def test_any_exception_does_not_break_startup(self, monkeypatch,
                                                   isolated_state):
        """更新检测的任何异常都不该影响启动。"""
        def _boom(*a, **kw):
            raise RuntimeError("炸了")

        monkeypatch.setattr(uc, "should_check", _boom)
        assert uc.maybe_prompt_update(state=None, cfg={}) is None

    def test_cancelling_the_prompt_does_nothing(self, monkeypatch,
                                                isolated_state, prompt_answer):
        """用户按 Esc 取消 → 当作「不更新」。"""
        pip_calls = self._prep(monkeypatch, version="3.0.0")
        prompt_answer["answer"] = None

        out = uc.maybe_prompt_update(state=None, cfg={})

        assert out == "skipped"
        assert not pip_calls


# ==================================================================
# 7. 配置项与 i18n
# ==================================================================

class TestConfigAndI18n:

    def test_default_config_enables_update_check(self):
        from fr_cli.conf.config import _default_config

        cfg = _default_config()
        assert cfg.get("update_check") is True
        assert cfg.get("update_check_interval_hours") == 24

    def test_i18n_keys_exist_in_both_languages(self):
        from fr_cli.lang.i18n import I18N

        for key in ("update_available", "update_prompt", "update_now",
                    "update_later", "update_running", "update_done",
                    "update_failed", "update_restart_hint",
                    "update_editable_hint"):
            assert I18N["zh"].get(key), f"zh 缺 {key}"
            assert I18N["en"].get(key), f"en 缺 {key}"

    def test_update_prompt_has_a_placeholder(self):
        from fr_cli.lang.i18n import I18N

        assert "{}" in I18N["zh"]["update_prompt"]
        assert "{}" in I18N["en"]["update_prompt"]


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
