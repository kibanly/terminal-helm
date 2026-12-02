# An error in what a menu item, a question or a prompt runs is said in the footer: the pane
# goes on (tmux/table.py TableApp.safely, tmux/viewer.py Viewer.safely).
import unittest
from unittest import mock

from helpers import FakeScreen, ran
import table
import tmuxlink
import viewer
from tui import Menu


def broken(*_):
    raise OSError(30, "Read-only file system")


class App(table.TableApp):
    title = "Test"
    columns = [table.Column("name", "NAME")]

    def fetch(self):
        return [{"id": "a", "name": "alpha"}, {"id": "b", "name": "beta"}]

    def menu_items(self, r):
        return [("Write it", "w", broken), ("Fine", "f", lambda: self.flash("fine"))]


class Pane(unittest.TestCase):
    def setUp(self):
        # no tmux: nothing is asked of the tmux server the tests run in
        p = mock.patch.object(tmuxlink.subprocess, "run", ran(""))
        p.start()
        self.addCleanup(p.stop)
        self.screen = FakeScreen()
        self.app = App(self.screen)
        self.app.draw()

    def check_said(self):
        self.assertIn("Read-only file system", self.app.msg)
        self.app.draw()
        self.assertIn("OSError: [Errno 30] Read-only file system", self.screen.text().splitlines()[-1])

    def test_menu_item(self):
        self.app.open_menu(self.app.rows[0], 1, 3)
        self.app.dispatch(("char", "w"))
        self.assertIsNone(self.app.menu)
        self.check_said()
        self.app.open_menu(self.app.rows[0], 1, 3)
        self.app.dispatch(("char", "f"))                  # the pane still works
        self.assertIn("fine", self.app.msg)

    def test_menu_click(self):
        self.app.open_menu(self.app.rows[0], 1, 3)
        m = self.app.menu
        self.app.dispatch(("mouse", 0, m.x + 2, m.y + 1, False))
        self.check_said()

    def test_prompt(self):
        self.app.ask_text("Why?", "", broken)
        self.app.dispatch(("char", "because"))
        self.app.dispatch(("key", "enter"))
        self.assertIsNone(self.app.prompt)
        self.check_said()

    def test_question(self):
        self.app.confirm("Sure?", broken, self.app.rows[0])
        self.app.dispatch(("char", "y"))
        self.assertIsNone(self.app.ask)
        self.check_said()

    def test_exit_still_ends(self):
        """Ctrl+c from a menu item (or anything that ends the pane on purpose) is not caught."""
        with self.assertRaises(SystemExit):
            self.app.safely(lambda: (_ for _ in ()).throw(SystemExit))


class View(viewer.Viewer):
    title = "View"
    option = "@test-view"


class Viewer(unittest.TestCase):
    def test_menu_click(self):
        with mock.patch.object(tmuxlink.subprocess, "run", ran("")):
            v = View(FakeScreen())
            v.menu = Menu("t", [("Save", "s", broken)], 1, 1, 20, 80)
            v.on_mouse(0, 3, 2, False)
            self.assertIsNone(v.menu)
            self.assertIn("OSError", v.note[0])
            self.assertIn("Read-only file system", v.note[0])


if __name__ == "__main__":
    unittest.main()
