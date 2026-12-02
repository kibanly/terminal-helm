# tmuxlink against a private tmux server (its own TMUX_TMPDIR): values come back as they were set.
import os
import shutil
import subprocess
import unittest
from unittest import mock

from helpers import temp_dir
import tmuxlink


@unittest.skipUnless(shutil.which("tmux"), "needs tmux")
class PaneView(unittest.TestCase):
    def setUp(self):
        tmp = temp_dir(self, prefix="thl")              # (short: a socket path has a length limit)
        env = {k: v for k, v in os.environ.items() if k not in ("TMUX", "TMUX_PANE")}
        env["TMUX_TMPDIR"] = tmp
        p = mock.patch.dict(os.environ, env, clear=True)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(lambda: subprocess.run(["tmux", "kill-server"], capture_output=True))
        subprocess.run(["tmux", "-f", "/dev/null", "new-session", "-d", "-s", "t"], check=True)

    def test_tab_in_a_value(self):
        """A tab inside one value once shifted every value after it ({'@t': 'a', '@u': 'b\\t'})."""
        subprocess.run(["tmux", "set", "-g", "@t", "a\tb"], check=True)
        subprocess.run(["tmux", "set", "-g", "@u", "c d"], check=True)
        _, _, opts = tmuxlink.pane_view("@t", "@u", "@unset")
        self.assertEqual(opts, {"@t": "a\tb", "@u": "c d", "@unset": None})


if __name__ == "__main__":
    unittest.main()
