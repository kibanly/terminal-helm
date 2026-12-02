# The core every pane is drawn with (tmux/tui.py, tmux/table.py) and the helpers they share
# (tmux/common.py, tmux/logfmt.py): what a narrow pane, a long text or two works on one row do.
import os
import random
import threading
import unittest
from unittest import mock

from helpers import FakeScreen, plain, ran
import common
import logfmt
import table
import tmuxlink
from tui import ANSI, tail, vlen, wrap


class WrapEmoji(unittest.TestCase):
    def test_never_wider_with_variation_selectors(self):
        # ❤️ is ❤ + U+FE0F (2 cells): a piece cut at a space used to count the selector as 0
        self.assertTrue(all(vlen(p) <= 5 for p in wrap("日 ❤️❤️", 5)), wrap("日 ❤️❤️", 5))
        rnd = random.Random(1)
        alpha = list("ab c ") + ["❤️", "✔", "️", "日", "é", "\x1b[31m", "\x1b[0m", "👍", "\t"]
        for _ in range(3000):
            line = "".join(rnd.choice(alpha) for _ in range(rnd.randint(0, 60)))
            width, indent = rnd.randint(1, 25), rnd.choice(["", "  ", "      "])
            for piece in wrap(line, width, indent):
                self.assertLessEqual(vlen(piece), max(width, len(indent) + 2), repr((line, width, indent, piece)))

    def test_emoji_keeps_its_selector(self):
        pieces = wrap("ab ❤️❤️", 5)
        self.assertFalse(any(ANSI.sub("", p).strip().startswith("️") for p in pieces), pieces)
        self.assertEqual(pieces, ["ab", "  ❤️", "  ❤️"])


class Tail(unittest.TestCase):
    def test_tail(self):
        self.assertEqual(tail("hello world", 20), "hello world")
        self.assertEqual(tail("hello world", 6), "…world")
        self.assertEqual(tail("日本語", 4), "…語")
        self.assertEqual(tail("abc", 0), "")


class App(table.TableApp):
    title = "Test"
    columns = [table.Column("name", "NAME")]

    def fetch(self):
        return [{"id": "a", "name": "alpha"}, {"id": "b", "name": "beta"}]


class Pane(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(tmuxlink.subprocess, "run", ran(""))
        p.start()
        self.addCleanup(p.stop)

    def app(self, w=70):
        self.screen = FakeScreen(20, w)
        return App(self.screen)

    def test_typed_text_stays_in_sight(self):
        a = self.app(70)
        a.ask_text("Folder to look for repos in (and how deep, default 4):", "~/", lambda t: None)
        a.dispatch(("char", "work/projects/clients 3"))
        a.draw()
        foot = self.screen.text().splitlines()[-1]
        self.assertIn("clients 3▏", foot)
        self.assertLessEqual(vlen(foot), 70)

    def test_long_filter_end_and_clear_button_in_sight(self):
        a = self.app(70)
        a.dispatch(("char", "some long filter words that keep going and going"))
        a.draw()
        self.assertIn("and going▏", self.screen.text().splitlines()[0])
        x = a.buttons["clear"][1] + 1
        a.dispatch(("mouse", 0, x, 1, False))
        self.assertEqual(a.query, "")

    def test_narrow_title_row_has_no_bad_column_move(self):
        for w in range(1, 12):
            a = self.app(w)
            a.draw()
            self.assertNotIn("\x1b[-", self.screen.lines[0], w)
            self.assertNotIn("\x1b[0G", self.screen.lines[0], w)
            self.assertLessEqual(vlen(plain(self.screen.lines[0])), w)


class Busy(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(tmuxlink.subprocess, "run", ran(""))
        p.start()
        self.addCleanup(p.stop)
        self.app = App(FakeScreen())

    def test_two_works_on_one_row(self):
        row = self.app.rows[0]
        first, second, woke = threading.Event(), threading.Event(), threading.Semaphore(0)
        self.app.wake = woke.release                  # (called once a work is over)
        self.app.in_background(row, "stopping", first.wait, lambda _: None)
        self.app.in_background(row, "starting", second.wait, lambda _: None)
        first.set()
        self.assertTrue(woke.acquire(timeout=2))      # the first one ended…
        self.assertEqual(self.app.busy.get("a"), "starting")   # …the second still runs: still tagged
        second.set()
        self.assertTrue(woke.acquire(timeout=2))
        self.assertNotIn("a", self.app.busy)

    def test_tag_stays_until_done_ran(self):
        row, seen, ended = self.app.rows[0], [], threading.Event()

        def done(_):
            seen.append(self.app.busy.get("a"))
            ended.set()
        self.app.in_background(row, "testing", lambda: 1, done)
        ended.wait(2)
        self.assertEqual(seen, ["testing"])           # a redraw meanwhile shows it still working

    def test_errors_clear_the_tag(self):
        ended = threading.Event()

        def boom():
            raise OSError(5, "I/O error")
        self.app.wake = ended.set
        self.app.in_background(self.app.rows[0], "x", boom, lambda _: None)
        ended.wait(2)
        self.assertNotIn("a", self.app.busy)
        self.assertIn("I/O error", self.app.msg)


class Helpers(unittest.TestCase):
    def test_editor_blank(self):
        with mock.patch.dict(os.environ, {"VISUAL": " ", "EDITOR": ""}):
            self.assertTrue(common.editor_cmd())

    def test_epochs_in_any_unit(self):
        for stamp in (1730000000, 1730000000123, 1730000000123456, 1730000000123456789):
            self.assertEqual(logfmt.short_time(stamp), logfmt.short_time(1730000000), stamp)
        self.assertEqual(logfmt.short_time(float("inf")), "inf")
        lvl, _ = logfmt.parse('{"ts": 1730000000123456789, "level": "error", "msg": "x"}')
        self.assertEqual(lvl, "error")


if __name__ == "__main__":
    unittest.main()
