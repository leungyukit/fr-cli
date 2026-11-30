"""会话自动恢复测试"""
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fr_cli.memory.resume import (
    find_latest_auto_session, is_resumable, format_resume_prompt,
    load_last_n_turns, ask_resume_choice, RESUME_WINDOW_SECONDS,
)


class TestFindLatest(unittest.TestCase):
    def setUp(self):
        from fr_cli.conf.paths import SESSIONS_AUTO_DIR
        self.real_dir = SESSIONS_AUTO_DIR
        self.tmp = tempfile.mkdtemp(prefix="test_resume_")
        self.patcher = patch("fr_cli.memory.resume.SESSIONS_AUTO_DIR", Path(self.tmp))
        self.patcher.start()

    def tearDown(self):
        self.patcher.stop()
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_no_dir(self):
        # 没有 .json
        result = find_latest_auto_session()
        self.assertIsNone(result)

    def test_empty_dir(self):
        result = find_latest_auto_session()
        self.assertIsNone(result)

    def test_finds_latest(self):
        from fr_cli.core.store import JsonStore
        # 写 2 个会话
        path1 = os.path.join(self.tmp, "2026-01-01_01.json")
        JsonStore(path1, default=dict).write({
            "messages": [{"role": "user", "content": "old"}],
        })
        time.sleep(0.1)
        path2 = os.path.join(self.tmp, "2026-06-28_01.json")
        JsonStore(path2, default=dict).write({
            "messages": [
                {"role": "user", "content": "你好"},
                {"role": "assistant", "content": "你好!"},
            ],
        })
        result = find_latest_auto_session()
        self.assertIsNotNone(result)
        self.assertEqual(result["filename"], "2026-06-28_01.json")
        self.assertEqual(result["msg_count"], 2)


class TestResumable(unittest.TestCase):
    def test_fresh_session(self):
        s = {"updated_at": time.time() - 60}
        self.assertTrue(is_resumable(s))

    def test_old_session(self):
        s = {"updated_at": time.time() - (RESUME_WINDOW_SECONDS + 100)}
        self.assertFalse(is_resumable(s))

    def test_future_session(self):
        s = {"updated_at": time.time() + 100}
        self.assertFalse(is_resumable(s))

    def test_none(self):
        self.assertFalse(is_resumable(None))


class TestFormatPrompt(unittest.TestCase):
    def test_zh(self):
        s = {"filename": "2026-06-28_01.json", "updated_at": time.time() - 600, "msg_count": 10}
        out = format_resume_prompt(s, lang="zh")
        self.assertIn("检测到上次会话", out)
        self.assertIn("2026-06-28_01.json", out)

    def test_en(self):
        s = {"filename": "x.json", "updated_at": time.time() - 60, "msg_count": 5}
        out = format_resume_prompt(s, lang="en")
        self.assertIn("Previous session", out)


class TestLoadLastN(unittest.TestCase):
    def test_load_basic(self):
        msgs = [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "1"},
            {"role": "assistant", "content": "1r"},
            {"role": "user", "content": "2"},
            {"role": "assistant", "content": "2r"},
        ]
        result = load_last_n_turns(msgs, n_turns=2)
        self.assertEqual(len(result), 4)
        self.assertEqual(result[0]["content"], "1")
        self.assertEqual(result[-1]["content"], "2r")

    def test_load_excludes_system(self):
        msgs = [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": "hello"},
        ]
        result = load_last_n_turns(msgs, n_turns=5)
        self.assertEqual(len(result), 2)
        # 不应包含 system
        for m in result:
            self.assertNotEqual(m["role"], "system")

    def test_load_more_than_available(self):
        msgs = [
            {"role": "user", "content": "1"},
            {"role": "assistant", "content": "1r"},
        ]
        result = load_last_n_turns(msgs, n_turns=10)
        self.assertEqual(len(result), 2)


class TestAskChoice(unittest.TestCase):
    """会话恢复的选择入口（v2.8.15：统一方向键，不再读 stdin）

    此前是裸 ``input()`` 敲 ``[y/n/s]``；现在走统一入口 ``ask_choice``，
    交互是 ↑↓ 移动 + Enter 确认。
    """

    @staticmethod
    def _asker(value):
        """造一个注入用的选择函数（记录调用参数）"""

        def _fn(desc, choices, **kwargs):
            _fn.calls.append((desc, choices, kwargs))
            return value

        _fn.calls = []
        return _fn

    def test_y(self):
        self.assertEqual(ask_resume_choice(asker=self._asker("y")), "y")

    def test_n(self):
        self.assertEqual(ask_resume_choice(asker=self._asker("n")), "n")

    def test_s(self):
        self.assertEqual(ask_resume_choice(asker=self._asker("s")), "s")

    def test_cancel_returns_none(self):
        """取消（Esc / Ctrl+C / 非交互）→ None，调用方按跳过处理"""
        self.assertIsNone(ask_resume_choice(asker=self._asker(None)))

    def test_unknown_value_returns_none(self):
        """无法识别的选择 → None（不猜）"""
        self.assertIsNone(ask_resume_choice(asker=self._asker("zzz")))

    def test_choices_are_the_three_options(self):
        asker = self._asker("y")
        ask_resume_choice(asker=asker)
        desc, choices, kwargs = asker.calls[0]
        self.assertEqual([v for v, _label in choices], ["y", "n", "s"])
        # 默认选中第一项（继续上次会话）
        self.assertEqual(kwargs["default_index"], 0)
        self.assertTrue(desc)

    def test_english_labels(self):
        asker = self._asker("y")
        ask_resume_choice(asker=asker, lang="en")
        _desc, choices, _kwargs = asker.calls[0]
        self.assertIn("resume", choices[0][1].lower())

    def test_eof(self):
        def raise_eof(*_a, **_k):
            raise EOFError
        self.assertIsNone(ask_resume_choice(asker=raise_eof))

    def test_keyboard_interrupt(self):
        def raise_kb(*_a, **_k):
            raise KeyboardInterrupt
        self.assertIsNone(ask_resume_choice(asker=raise_kb))


if __name__ == "__main__":
    unittest.main()
