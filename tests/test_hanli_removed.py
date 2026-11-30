"""韩立 ASCII 形象**彻底移除**（v2.8.14）

背景
----
用户先说「启动不再显示韩立的形象」，随后进一步拍板：**彻底移除韩立形象**。

移除范围（全部）：

============================  ==========================================
对象                          处理
============================  ==========================================
``fr_cli/ui/hanli.py``       删除（渲染模块）
``fr_cli/assets/hanli_*``    删除（半身像 / 全身像 × ANSI / 纯文本 共 4 个素材）
``-logo`` 命令行参数          删除（``frcli -logo`` → argparse 报未识别参数）
``-noart`` 命令行参数         删除（``frcli -noart`` → argparse 报未识别参数）
``/hanli`` REPL 命令          删除（路由表、补全表一并清理）
``startup_art`` 配置项        失效（已无任何读取点）
============================  ==========================================

⚠️ ``-noart`` 一度被保留为兼容空参数 —— 但它描述的是**一个已不存在的东西**
（"启动时不显示韩立字符画"）。留着只会让人以为还有东西可关。
用户拍板：**连它一起删**。

⚠️ 历史教训（别翻回去）
------------------------
「启动不再显示韩立的形象」这条指令一度被**误读**成「韩立不显示了（故障）」，
于是做了**反向**操作 —— 把画像提到 ``init_config()`` 之前、让它更早更稳定地
出现。那恰好与指令**相反**。本文件锁死「彻底移除」的终态。

覆盖
----
- 模块与素材文件确实不在了
- ``/hanli`` 命令与补全项已注销
- ``-logo`` / ``-noart`` 参数均已删除（且 argparse 会拒绝）
- 帮助文本里不再出现这两个参数
- ``bootstrap()`` / ``print_startup_banner()`` 不再有形象相关参数
- 启动横幅里不出现韩立那种「整行几十个 ▀」的大块字符画
- **端到端**：跑完整 ``bootstrap(show_banner=True)`` 路径也不画像
  （只测 ``print_startup_banner`` 不够 —— 画像若被加回 ``bootstrap()``
  本体，那条测试照样绿）
- ``startup_art`` 在 ``fr_cli/**.py`` 里零命中（文档承诺「已无任何读取点」，
  但没断言锁 —— 有人写回 ``cfg.get("startup_art", True)`` 时无人报警）
- 发布闸门能抓到「陈旧 ``build/lib`` 残留打进产物」
"""

import io
import importlib
import pathlib
from contextlib import redirect_stdout
from unittest import mock

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
PACKAGE_DIR = REPO_ROOT / "fr_cli"


def _worst_block_run(text):
    """一行里最多的 ▀ 个数 —— 韩立画像是每行 56~72 个。"""
    return max((ln.count("▀") for ln in text.split("\n")), default=0)


class TestArtifactsRemoved:

    def test_hanli_module_gone(self):
        """渲染模块已删除。"""
        assert not (REPO_ROOT / "fr_cli" / "ui" / "hanli.py").exists()

    def test_hanli_assets_gone(self):
        """4 个素材文件（半身/全身 × ANSI/纯文本）全部删除。"""
        assets = REPO_ROOT / "fr_cli" / "assets"
        for variant in ("bust", "full"):
            for ext in ("ansi", "txt"):
                path = assets / f"hanli_{variant}.{ext}"
                assert not path.exists(), f"素材仍在: {path}"

    def test_module_cannot_be_imported(self):
        """import fr_cli.ui.hanli 会 ImportError —— 没有残留的影子模块。"""
        with pytest.raises(ImportError):
            importlib.import_module("fr_cli.ui.hanli")


class TestCommandRemoved:

    def test_route_not_registered(self):
        """`/hanli` 已从命令路由表注销。"""
        from fr_cli.repl.router import COMMAND_ROUTES
        assert "/hanli" not in COMMAND_ROUTES

    def test_handler_gone(self):
        """_cmd_hanli 处理函数已删除。"""
        from fr_cli.repl.commands import base
        assert not hasattr(base, "_cmd_hanli")

    def test_completion_entry_gone(self):
        """补全表里不再有 hanli 项。"""
        from fr_cli.ui.prompt.completer import FanRenCompleter
        assert "hanli" not in FanRenCompleter.COMMAND_EXAMPLES


class TestCliFlags:

    def test_logo_flag_removed(self):
        """`-logo` 参数已删除。"""
        from fr_cli.main import _build_parser
        actions = _build_parser()._actions
        assert "-logo" not in [a.option_strings[0] for a in actions
                               if a.option_strings]

    def test_noart_flag_removed(self):
        """`-noart` 参数已删除 —— 它描述的是一个已不存在的东西。"""
        from fr_cli.main import _build_parser
        actions = _build_parser()._actions
        assert "-noart" not in [a.option_strings[0] for a in actions
                                if a.option_strings]

    def test_logo_rejected_by_parser(self):
        """`frcli -logo` 会被 argparse 判为未识别参数。"""
        from fr_cli.main import _build_parser
        with pytest.raises(SystemExit):
            _build_parser().parse_args(["-logo"])

    def test_noart_rejected_by_parser(self):
        """`frcli -noart` 会被 argparse 判为未识别参数。"""
        from fr_cli.main import _build_parser
        with pytest.raises(SystemExit):
            _build_parser().parse_args(["-noart"])

    def test_help_text_has_no_art_flags(self):
        """帮助文本里不再出现 -logo / -noart。"""
        from fr_cli.main import _print_help
        buf = io.StringIO()
        with redirect_stdout(buf):
            _print_help()
        out = buf.getvalue()
        assert "-logo" not in out
        assert "-noart" not in out


class TestBootstrapSignature:

    def test_bootstrap_has_no_art_params(self):
        """bootstrap() 不再有 show_logo / show_art。"""
        import inspect
        from fr_cli.repl.bootstrap import bootstrap
        params = inspect.signature(bootstrap).parameters
        assert "show_logo" not in params
        assert "show_art" not in params

    def test_banner_has_no_art_params(self):
        """print_startup_banner() 不再有 show_logo / show_art。"""
        import inspect
        from fr_cli.repl.bootstrap import print_startup_banner
        params = inspect.signature(print_startup_banner).parameters
        assert "show_logo" not in params
        assert "show_art" not in params

    def test_banner_output_has_no_character_art(self):
        """启动横幅里不出现韩立那种「整行几十个 ▀」的大块字符画。

        ⚠️ 不能简单断言"没有 ▀" —— 横幅自己的 logo 小图标
        （``▐▀▀▀▀▀▀▌``）就含 6 个 ▀。韩立画像则是**每行 56~72 个**。
        """
        from fr_cli.repl.bootstrap import print_startup_banner

        state = mock.MagicMock()
        state.cfg = {"lang": "zh"}
        state.model_name = "glm-4-flash"
        state.display_provider = "zhipu"
        state.display_model = "glm-4-flash"
        state.session_id = "test-session"
        state.vfs = mock.MagicMock()
        state.vfs.cwd = "/tmp"

        buf = io.StringIO()
        with redirect_stdout(buf):
            print_startup_banner(state, state.cfg)
        out = buf.getvalue()

        worst = max((line.count("▀") for line in out.split("\n")), default=0)
        assert worst < 20, (
            f"横幅里出现了大块半块字符（最密的一行 {worst} 个 ▀）—— 韩立画像没删干净"
        )


class TestBootstrapEndToEnd:
    """端到端跑一次启动路径。

    ⚠️ 只测 ``print_startup_banner`` 不够 —— 画像若被加回 ``bootstrap()``
    本体（比如"想让它更早显示"），``test_banner_output_has_no_character_art``
    照样绿。这里把横幅本身 stub 成空函数，于是 stdout 里的任何字符都只可能
    来自 ``bootstrap()`` 自己。
    """

    def test_bootstrap_body_prints_no_art(self, monkeypatch):
        """bootstrap(show_banner=True) 自己不打印任何角色形象。"""
        from fr_cli.repl import bootstrap as bs

        monkeypatch.setattr(bs, "init_config", lambda: {
            "lang": "zh", "limit": 20000, "allowed_dirs": [],
        })
        monkeypatch.setattr(bs, "AppState", lambda cfg: type(
            "S", (), {"cfg": cfg, "vfs": object()})())
        monkeypatch.setattr(bs, "_ensure_manual_exists", lambda: None)
        monkeypatch.setattr(bs, "sync_manual_to_workspace", lambda vfs: None)
        monkeypatch.setattr(bs, "load_system_prompt", lambda state, lang: "sp")
        monkeypatch.setattr(bs, "start_history_loader", lambda state, sp: None)
        monkeypatch.setattr(bs, "start_context_loader", lambda state: None)
        monkeypatch.setattr(bs, "_autostart_background_services", lambda s, c: None)
        # 横幅 stub 成空函数 → stdout 里只剩 bootstrap 自己打印的东西
        monkeypatch.setattr(bs, "print_startup_banner", lambda *a, **k: None)
        # 更新检测会联网，stub 掉
        import fr_cli.core.update_check as uc
        monkeypatch.setattr(uc, "maybe_prompt_update", lambda state, cfg: None)

        buf = io.StringIO()
        with redirect_stdout(buf):
            bs.bootstrap(show_banner=True)
        out = buf.getvalue()

        worst = _worst_block_run(out)
        assert worst < 20, (
            f"bootstrap() 本体打印了大块半块字符（最密一行 {worst} 个 ▀）"
            f" —— 画像被加回启动路径了"
        )
        assert "韩立" not in out, "bootstrap() 输出里出现了「韩立」字样"


class TestStartupArtConfigGone:

    def test_startup_art_has_no_read_points(self):
        """``startup_art`` 在生产代码里零命中。

        CHANGELOG / AGENTS.md 都承诺这个配置项「已无任何读取点」——
        但没断言锁的话，有人写回 ``cfg.get("startup_art", True)`` 时
        不会有任何测试变红，文档就静默变成假话。
        """
        hits = []
        for path in PACKAGE_DIR.rglob("*.py"):
            if "__pycache__" in path.parts:
                continue
            for lineno, line in enumerate(
                path.read_text(encoding="utf-8", errors="ignore").splitlines(), 1
            ):
                if "startup_art" in line:
                    hits.append(f"{path.relative_to(REPO_ROOT)}:{lineno}")
        assert not hits, (
            f"startup_art 不该再有任何读取点，但这些地方还在引用它: {hits}"
        )


class TestReleaseGateCatchesStaleArtifacts:
    """发布闸门必须能抓到「陈旧 build/lib 残留打进产物」。"""

    def test_stale_member_detection(self, tmp_path):
        """造一个"产物里有源码树已不存在的文件"的场景，闸门必须报 ERROR。"""
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "_check_release_probe", REPO_ROOT / "check_release.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        # 一个源码树里**不存在**的包文件
        findings = mod.audit_stale_members(
            "fake.whl", ["fr_cli/ui/hanli.py", "fr_cli/core/core.py"])
        stale = [f for f in findings if f.level == "ERROR"]
        assert len(stale) == 1, f"应恰好报 1 条陈旧残留，实际: {findings}"
        assert "hanli.py" in stale[0].kind

        # 源码树里存在的文件不该被误报
        findings = mod.audit_stale_members("fake.whl", ["fr_cli/core/core.py"])
        assert not findings, f"现存文件被误报了: {findings}"

    def test_sdist_root_prefix_is_stripped(self):
        """sdist 成员带一层 <name>-<version>/ 根目录，映射时要剥掉。"""
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "_check_release_probe2", REPO_ROOT / "check_release.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        findings = mod.audit_stale_members(
            "fake.tar.gz", ["fr_cli-2.8.14/fr_cli/core/core.py"])
        assert not findings, f"sdist 成员被误报了: {findings}"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
