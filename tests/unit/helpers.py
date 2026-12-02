# Shared by the unit tests: the monitor's modules on the path, no .pyc in the repo, a fixed
# time zone (log times are shown in local time) · imported first by every test file.
import os
import sys
import time

sys.dont_write_bytecode = True
os.environ["TZ"] = "UTC"
time.tzset()
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tmux"))

from tui import ANSI  # noqa: E402


def plain(s):
    """The text without its escape codes."""
    return ANSI.sub("", s)


def temp_dir(test, **kw):
    """A new folder, removed after the test."""
    import tempfile
    d = tempfile.TemporaryDirectory(**kw)
    test.addCleanup(d.cleanup)
    return d.name


class FakeScreen:
    """What a pane draws on, without a terminal: paint() keeps the lines (and the menu)."""

    def __init__(self, h=20, w=100):
        self.h, self.w, self.lines, self.menu, self.pokes = h, w, [], None, []

    def size(self):
        return self.h, self.w

    def paint(self, lines, over=None):
        self.lines, self.menu = lines, over

    def poke(self, byte):
        self.pokes.append(byte)

    def text(self):
        return "\n".join(plain(line) for line in self.lines)


def ran(stdout="", code=0):
    """A stand-in for subprocess.run (mock it with this): it 'ran', printed stdout."""
    import subprocess
    return lambda *a, **k: subprocess.CompletedProcess(a[0] if a else k.get("args"), code, stdout, "")
