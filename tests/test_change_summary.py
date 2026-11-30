"""文件变更摘要的回归测试（v2.8.14）

需求
----
用户让 AI 改文件时，最想看到的一句话是：**改了哪个文件、加了几行、减了几行**。

此前只有"新建文件: xxx" / "覆盖文件: xxx"这类**没有量**的提示 —— 用户得自己
数 diff 才 know 这次改动有多大。现在每次文件变更都有一行摘要：

    新建 /path/a.py  +45
    修改 /path/b.py  +12 -3
    删除 /path/c.txt  -120
    重命名 /path/d.py

``+N`` 用**绿色**，``-N`` 用**红色**；零的行不显示。

覆盖
----
- ``line_stats`` 行级配对统计（上下文行不计入）
- ``render_change_summary`` 的格式与配色
- VFS 各变更入口（新建 / 修改 / 追加 / 删除 / 重命名 / 文本替换）
- Result 里也带增删行数（**模型**要能看到影响面，终端摘要只给用户看）
"""
import re

import pytest


# ==================================================================
# 1. 纯函数
# ==================================================================


class TestLineStats:

    def test_same_content_is_zero(self):
        from fr_cli.weapon.fs_diff import line_stats

        lines = ["a\n", "b\n"]
        assert line_stats(lines, lines) == (0, 0)

    def test_one_line_replaced(self):
        from fr_cli.weapon.fs_diff import line_stats

        assert line_stats(["a\n", "b\n"], ["a\n", "c\n"]) == (1, 1)

    def test_pure_insert(self):
        from fr_cli.weapon.fs_diff import line_stats

        assert line_stats(["a\n"], ["a\n", "b\n"]) == (1, 0)

    def test_pure_delete(self):
        from fr_cli.weapon.fs_diff import line_stats

        assert line_stats(["a\n", "b\n"], ["a\n"]) == (0, 1)

    def test_context_lines_not_counted(self):
        """没动的上下文行不计入增删 —— 只数真正改的那几行"""
        from fr_cli.weapon.fs_diff import line_stats

        old = [f"line{i}\n" for i in range(20)]
        new = list(old)
        new[10] = "changed\n"
        assert line_stats(old, new) == (1, 1)


class TestLineStatsAutojunk:
    """``difflib`` 的 autojunk 启发式会让增删行数**完全错算**。

    autojunk 会把"出现次数超过 1%"的行从锚点表里剔掉，于是文件 ≥200 行
    且含重复行时**找不到任何锚点** —— 整块内容都被算成替换。明明只改了
    1 行，却报成 +250 -250。

    ⚠️ 这个数字会经 Result 进入**模型上下文** —— 模型会据此对用户宣称
    "我改了 250 行"，所以必须算对。
    """

    def test_change_at_head_with_repeated_tail(self):
        from fr_cli.weapon.fs_diff import line_stats

        old = ["OLD\n"] + ["same\n"] * 249
        new = ["NEW\n"] + ["same\n"] * 249
        assert line_stats(old, new) == (1, 1)

    def test_change_inside_repeated_block(self):
        from fr_cli.weapon.fs_diff import line_stats

        old = ["same\n"] * 120 + ["OLD\n"] + ["same\n"] * 130
        new = ["same\n"] * 120 + ["NEW\n"] + ["same\n"] * 130
        assert line_stats(old, new) == (1, 1)

    def test_autojunk_threshold_boundary(self):
        """恰好 200 行 —— autojunk 的生效阈值。"""
        from fr_cli.weapon.fs_diff import line_stats

        old = ["OLD\n"] + ["s\n"] * 199
        new = ["NEW\n"] + ["s\n"] * 199
        assert line_stats(old, new) == (1, 1)

    def test_large_repeated_file(self):
        from fr_cli.weapon.fs_diff import line_stats

        old = [f"dup{i % 50}\n" for i in range(10000)] + ["MID\n"] + \
              [f"dup{i % 50}\n" for i in range(10000)]
        new = [f"dup{i % 50}\n" for i in range(10000)] + ["MID2\n"] + \
              [f"dup{i % 50}\n" for i in range(10000)]
        assert line_stats(old, new) == (1, 1)

    def test_interleaved_replacement_is_correct(self):
        """两边共享大量重复行、但重复行本身被换掉 —— 数量仍要算对。

        ⚠️ 这个形状是 difflib 精确匹配的**最坏输入**：旧文件是 X/Y 交替、
        新文件是 X/Z 交替 —— 共享的 X 行出现上千次，difflib 会对它的每个出现
        位置都试探延伸，反复递归重扫。实测 n=800 要 **27 秒**，n=400 要 3.3 秒。

        所以这里既断言**结果对**，也断言**不卡死**。
        """
        import time

        from fr_cli.weapon.fs_diff import line_stats

        old = [x for _ in range(1000) for x in ("X\n", "Y\n")]
        new = [x for _ in range(1000) for x in ("X\n", "Z\n")]

        t0 = time.monotonic()
        added, deleted = line_stats(old, new)
        elapsed = time.monotonic() - t0

        assert (added, deleted) == (1000, 1000)
        assert elapsed < 2.0, f"统计耗时 {elapsed:.2f}s —— 精确匹配在卡死"

    def test_many_moderately_repeated_lines(self):
        """多种行各自重复上百次 —— 单行配对数没爆，但总量很大。"""
        import time

        from fr_cli.weapon.fs_diff import line_stats

        old = []
        new = []
        for i in range(100):
            old += [f"L{i}\n"] * 100
            new += [f"L{i}\n"] * 100
        old[len(old) // 2] = "CHANGED\n"

        t0 = time.monotonic()
        added, deleted = line_stats(old, new)
        elapsed = time.monotonic() - t0

        assert (added, deleted) == (1, 1)
        assert elapsed < 2.0, f"统计耗时 {elapsed:.2f}s，太慢"


class TestLineStatsPerformance:
    """精确匹配在"两边共享大量重复行"时是 O(n²) —— 必须有上界。

    实测：2 万行全重复、autojunk=False 要 **70 秒**，会把 REPL 卡死。
    """

    def test_huge_repeated_file_is_fast(self):
        import time

        from fr_cli.weapon.fs_diff import line_stats

        old = ["HEAD\n"] + [f"d{i % 50}\n" for i in range(19999)]
        new = ["HEAD2\n"] + [f"d{i % 50}\n" for i in range(19999)]

        t0 = time.monotonic()
        added, deleted = line_stats(old, new)
        elapsed = time.monotonic() - t0

        assert (added, deleted) == (1, 1)
        assert elapsed < 2.0, f"统计耗时 {elapsed:.2f}s，太慢"

    def test_whole_block_replaced_is_fast(self):
        import time

        from fr_cli.weapon.fs_diff import line_stats

        old = ["A\n"] * 20000
        new = ["B\n"] * 20000

        t0 = time.monotonic()
        added, deleted = line_stats(old, new)
        elapsed = time.monotonic() - t0

        assert (added, deleted) == (20000, 20000)
        assert elapsed < 2.0, f"统计耗时 {elapsed:.2f}s，太慢"


class TestDiffMatchesSummary:
    """摘要里的数字与 diff 展示必须**一致** —— 不能各说各话。"""

    def _strip(self, s):
        return re.sub(r"\x1b\[[0-9;]*m", "", s)

    def test_diff_line_counts_match_summary(self):
        from fr_cli.weapon.fs_diff import _format_diff, line_stats

        old = ["OLD\n"] + ["same\n"] * 249
        new = ["NEW\n"] + ["same\n"] * 249

        added, deleted = line_stats(old, new)
        text = self._strip(_format_diff(old, new, "/tmp/x.py"))

        plus = sum(1 for ln in text.split("\n")
                   if ln.startswith("+") and not ln.startswith("+++"))
        minus = sum(1 for ln in text.split("\n")
                    if ln.startswith("-") and not ln.startswith("---"))
        assert (plus, minus) == (added, deleted)

    def test_diff_has_no_blank_lines_between_rows(self):
        """每一行 diff 之间不该有多余空行（keepends 的行尾被 join 又加了一次）。"""
        from fr_cli.weapon.fs_diff import _format_diff

        text = _format_diff(["a\n", "b\n", "c\n"], ["a\n", "X\n", "c\n"], "/tmp/y.py")
        assert "\n\n" not in text, f"diff 里有空行: {text!r}"

    def test_diff_hunk_header_line_numbers(self):
        """hunk 头的行号必须是**原文件**的行号，不是裁剪后的中间段行号。"""
        from fr_cli.weapon.fs_diff import _format_diff

        old = [f"line{i}\n" for i in range(30)]
        new = list(old)
        new[20] = "CHANGED\n"
        text = _format_diff(old, new, "/tmp/z.py")
        assert "@@ -" in text
        # 变更在第 21 行 → hunk 从第 18 行开始（3 行上下文）
        assert "-18," in text, f"hunk 行号不对: {text!r}"


class TestLineCountConsistency:
    """同一个文件，"新建/追加"与"删除"必须用**同一个行数口径**。

    ``str.splitlines()`` 会把 ``\\x0b`` / ``\\x0c`` / ``\\u2028`` 当成换行，
    而 ``count_file_lines``（按 ``\\n`` 数）不认 —— 同一个文件先建后删，
    摘要会自相矛盾（+6 / -4）。
    """

    def test_count_text_lines_matches_file_semantics(self):
        from fr_cli.weapon.fs_diff import count_text_lines

        assert count_text_lines("") == 0
        assert count_text_lines("a") == 1
        assert count_text_lines("a\n") == 1
        assert count_text_lines("a\nb") == 2
        assert count_text_lines("a\nb\n") == 2
        assert count_text_lines("\n") == 1

    def test_odd_line_terminators_counted_consistently(self):
        """``\\x0b`` / ``\\u2028`` 这类字符**不算**换行。"""
        from fr_cli.weapon.fs_diff import count_text_lines

        text = "a\x0bb\x0cc d\n"
        assert count_text_lines(text) == 1
        assert len(text.splitlines()) != count_text_lines(text), (
            "若 splitlines 与 count_text_lines 口径一致，本用例就失去意义"
        )


class TestRenderChangeSummary:

    def _strip(self, s):
        return re.sub(r"\x1b\[[0-9;]*m", "", s)

    def test_contains_action_path_and_counts(self):
        from fr_cli.weapon.fs_diff import render_change_summary

        out = render_change_summary("/tmp/a.py", 12, 3, "modify", "zh")
        text = self._strip(out)
        assert "修改" in text
        assert "/tmp/a.py" in text
        assert "+12" in text
        assert "-3" in text

    def test_added_is_green_and_deleted_is_red(self, monkeypatch):
        """增加用绿色加号，减少用红色减号"""
        from fr_cli.ui import ui
        from fr_cli.weapon.fs_diff import render_change_summary

        # pytest 捕获 stdout → 颜色常量是空串；强制开色才能断言 ANSI
        monkeypatch.setenv("FORCE_COLOR", "1")
        monkeypatch.setattr(ui, "_NO_COLOR", False)
        ui.set_no_color(False)

        out = render_change_summary("/tmp/a.py", 12, 3, "modify", "zh")
        assert "\x1b[92m+12" in out, out
        assert "\x1b[91m-3" in out, out

    def test_zero_counts_omitted(self):
        from fr_cli.weapon.fs_diff import render_change_summary

        created = self._strip(render_change_summary("/tmp/a.py", 45, 0, "create", "zh"))
        assert "+45" in created
        assert "-0" not in created
        deleted = self._strip(render_change_summary("/tmp/a.py", 0, 120, "delete", "zh"))
        assert "-120" in deleted
        assert "+0" not in deleted

    def test_action_words(self):
        from fr_cli.weapon.fs_diff import render_change_summary

        for action, word in (("create", "新建"), ("modify", "修改"),
                             ("append", "追加"), ("delete", "删除"),
                             ("rename", "重命名")):
            text = self._strip(render_change_summary("/tmp/a.py", 1, 1, action, "zh"))
            assert word in text, f"{action} 缺动作词 {word}: {text}"

    def test_english_labels(self):
        from fr_cli.weapon.fs_diff import render_change_summary

        text = self._strip(render_change_summary("/tmp/a.py", 1, 0, "create", "en"))
        assert "New" in text


# ==================================================================
# 2. VFS 集成
# ==================================================================


@pytest.fixture
def vfs(tmp_path):
    from fr_cli.weapon.fs import VFS

    return VFS([str(tmp_path)])


def _plain(text):
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


class TestVFSChangeSummary:

    def test_new_file(self, vfs, capsys, tmp_path):
        result = vfs.write("new.py", "a\nb\nc\n", "zh")
        out = _plain(capsys.readouterr().out)
        assert result.is_ok()
        assert "新建" in out
        assert "new.py" in out
        assert "+3" in out

    def test_overwrite(self, vfs, capsys, tmp_path):
        target = tmp_path / "f.py"
        target.write_text("a\nb\nc\n", encoding="utf-8")
        result = vfs.write("f.py", "a\nX\nc\n", "zh")
        out = _plain(capsys.readouterr().out)
        assert result.is_ok()
        assert "修改" in out
        assert "+1" in out and "-1" in out

    def test_append(self, vfs, capsys, tmp_path):
        target = tmp_path / "f.py"
        target.write_text("a\n", encoding="utf-8")
        result = vfs.write("f.py", "b\nc\n", "zh", mode="a")
        out = _plain(capsys.readouterr().out)
        assert result.is_ok()
        assert "追加" in out
        assert "+2" in out

    def test_delete(self, vfs, capsys, tmp_path):
        target = tmp_path / "f.py"
        target.write_text("a\nb\nc\n", encoding="utf-8")
        result = vfs.delete("f.py", "zh")
        out = _plain(capsys.readouterr().out)
        assert result.is_ok()
        assert "删除" in out
        assert "f.py" in out
        assert "-3" in out

    def test_rename(self, vfs, capsys, tmp_path):
        target = tmp_path / "old.py"
        target.write_text("a\n", encoding="utf-8")
        result = vfs.rename("old.py", "new.py", "zh")
        out = _plain(capsys.readouterr().out)
        assert result.is_ok()
        assert "重命名" in out
        assert "new.py" in out

    def test_replace_text(self, vfs, capsys, tmp_path):
        target = tmp_path / "f.py"
        target.write_text("a\nb\nc\n", encoding="utf-8")
        result = vfs.replace_text("f.py", "b", "X", False, "zh")
        out = _plain(capsys.readouterr().out)
        assert result.is_ok()
        # 替换是**独立**的动作 —— 不该跟"整体覆盖"共用"修改"这个词
        assert "替换" in out
        assert "+1" in out and "-1" in out

    def test_identical_content_shows_no_counts(self, vfs, capsys, tmp_path):
        """内容没变 → 不该报"改了 N 行"（否则是假信号）"""
        target = tmp_path / "f.py"
        target.write_text("a\nb\n", encoding="utf-8")
        vfs.write("f.py", "a\nb\n", "zh")
        out = _plain(capsys.readouterr().out)
        assert "+0" not in out and "-0" not in out

    def test_binary_file_has_no_line_counts(self, vfs, capsys, tmp_path):
        """二进制没有"行"的概念 —— 只报动作与文件"""
        target = tmp_path / "b.bin"
        target.write_bytes(b"\x00\x01\x02")
        result = vfs.write("b.bin", "text", "zh")
        out = _plain(capsys.readouterr().out)
        assert result.is_ok()
        assert "修改" in out
        assert "+" not in out.replace("++", "")


class TestResultCarriesStats:

    """Result 里也要带增删行数 —— **模型**看不到终端摘要行。"""

    def _plain(self, s):
        return re.sub(r"\x1b\[[0-9;]*m", "", s)

    def test_write_result_has_counts(self, vfs, tmp_path):
        result = vfs.write("f.py", "a\nb\nc\n", "zh")
        text = self._plain(result.unwrap())
        assert "+3" in text

    def test_delete_result_has_counts(self, vfs, tmp_path):
        target = tmp_path / "f.py"
        target.write_text("a\nb\nc\n", encoding="utf-8")
        result = vfs.delete("f.py", "zh")
        text = self._plain(result.unwrap())
        assert "-3" in text

    def test_replace_result_has_counts(self, vfs, tmp_path):
        target = tmp_path / "f.py"
        target.write_text("a\nb\nc\n", encoding="utf-8")
        result = vfs.replace_text("f.py", "b", "X", False, "zh")
        text = self._plain(result.unwrap())
        assert "+1" in text and "-1" in text


# ==================================================================
# 3. i18n 完整性
# ==================================================================


class TestI18nKeysExist:
    """新增/补齐的 key 必须在 zh 与 en 里都在（漏一个 → T() 返回空串）。"""

    def test_change_action_keys(self):
        from fr_cli.lang.i18n import I18N

        for key in ("diff_action_create", "diff_action_modify", "diff_action_append",
                    "diff_action_delete", "diff_action_rename", "diff_action_replace"):
            assert I18N["zh"].get(key), f"zh 缺 {key}"
            assert I18N["en"].get(key), f"en 缺 {key}"

    def test_previously_missing_keys_are_filled(self):
        """这些 key 此前**根本不存在** → T() 返回空串（提示信息整条消失）"""
        from fr_cli.lang.i18n import I18N

        for key in ("grep_header", "grep_truncated", "ok_rename",
                    "ok_replace", "stats_model", "stats_seconds", "stats_time",
                    "unconfirm_none"):
            assert I18N["zh"].get(key), f"zh 缺 {key}"
            assert I18N["en"].get(key), f"en 缺 {key}"

    def test_no_dead_diff_keys(self):
        """旧的 ``diff_*`` 标签词条不该留在翻译表里当死条目。

        文件变更摘要改用 ``render_change_summary`` 后，
        ``diff_new_file`` / ``diff_overwrite`` / ``diff_append`` /
        ``diff_replace`` 已经没有任何调用点 —— 留着只会让后来的人
        以为它们还在用。
        """
        from fr_cli.lang.i18n import I18N

        for key in ("diff_new_file", "diff_overwrite", "diff_append", "diff_replace"):
            assert key not in I18N["zh"], f"zh 里的 {key} 已无调用点，应删除"
            assert key not in I18N["en"], f"en 里的 {key} 已无调用点，应删除"

    def test_zh_and_en_key_sets_match(self):
        from fr_cli.lang.i18n import I18N

        assert set(I18N["zh"]) == set(I18N["en"])

    def test_no_literal_t_key_is_missing(self):
        """全仓扫一遍 T("key") 的字面量 key —— 不能再有缺失"""
        import pathlib
        import re as _re

        from fr_cli.lang.i18n import I18N

        pat = _re.compile(r"""T\(\s*['"]([a-zA-Z0-9_]+)['"]""")
        root = pathlib.Path(__file__).resolve().parents[1] / "fr_cli"
        missing = set()
        for p in root.rglob("*.py"):
            text = p.read_text(encoding="utf-8")
            for m in pat.finditer(text):
                key = m.group(1)
                if key not in I18N["zh"] or key not in I18N["en"]:
                    missing.add(key)
        assert not missing, f"缺失的 i18n key: {sorted(missing)}"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
