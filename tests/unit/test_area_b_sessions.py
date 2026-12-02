# The session picker (tmux/sessions.py) against a private tmux server (its own TMUX_TMPDIR:
# the tmux the tests run in is not touched): a description goes to that session only, and a
# file that cannot be written is said, not a crash.
import os
import shutil
import subprocess
import sys
import time
import unittest
from unittest import mock

from helpers import FakeScreen, plain, temp_dir
import sessions


@unittest.skipUnless(shutil.which("tmux"), "needs tmux")
class Picker(unittest.TestCase):
    def setUp(self):
        tmp = temp_dir(self, prefix="thb")              # (short: a socket path has a length limit)
        env = {k: v for k, v in os.environ.items() if k not in ("TMUX", "TMUX_PANE")}
        env["TMUX_TMPDIR"] = tmp
        p = mock.patch.dict(os.environ, env, clear=True)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(lambda: subprocess.run(["tmux", "kill-server"], capture_output=True))
        for name in ("foobar", "work"):
            subprocess.run(["tmux", "-f", "/dev/null", "new-session", "-d", "-s", name], check=True)
        for attr, path in (("DESCRIPTIONS", os.path.join(tmp, "descriptions.tsv")),
                           ("START", os.path.join(tmp, "start-session"))):
            p = mock.patch.object(sessions, attr, path)
            p.start()
            self.addCleanup(p.stop)
        self.screen = FakeScreen(20, 100)
        self.picker = sessions.Picker(self.screen)

    def description(self, name):
        return subprocess.run(["tmux", "show", "-t", f"={name}:", "-v", "@description"],
                              capture_output=True, text=True).stdout.strip()

    def describe(self, name, text):
        self.picker.mode, self.picker.target, self.picker.text = "describe", name, text
        self.picker.dispatch(("key", "enter"))

    def test_described(self):
        self.describe("work", "the day job")
        self.assertEqual(self.description("work"), "the day job")
        self.assertEqual(self.description("foobar"), "")

    def test_gone_session_is_not_another(self):
        """«foo» closed from another terminal while its description was typed: tmux would take
        `foo:` for «foobar» (a prefix) · was described instead."""
        self.describe("foo", "a description")
        self.assertEqual(self.description("foobar"), "")

    def test_cannot_write(self):
        """Enter on the description with a file that cannot be written: said in the footer, the
        picker goes on (was an exception out of the event loop: the picker closed)."""
        with mock.patch.object(sessions, "DESCRIPTIONS", os.path.join(temp_dir(self), "no", "such", "x.tsv")):
            self.describe("work", "text")
        self.assertEqual(self.picker.mode, "list")
        self.picker.draw()
        self.assertIn("FileNotFoundError", plain(self.screen.lines[-1]))

    def read_file(self):
        with open(sessions.DESCRIPTIONS) as f:
            return f.read()

    def test_waits_for_the_hook(self):
        """A session-closed hook (terminal.zsh forget_description: zsystem flock, an fcntl lock)
        has read the file and writes it back without «gone» a moment later · the picker once
        read-changed-wrote meanwhile without the lock, and one of the two writes was lost."""
        with open(sessions.DESCRIPTIONS, "w") as f:
            f.write("gone\tclosed meanwhile\nwork\told\n")
        flag = sessions.DESCRIPTIONS + ".held"
        hook = subprocess.Popen([sys.executable, "-c", """
import fcntl, sys, time
path, flag = sys.argv[1], sys.argv[2]
with open(path + ".lock", "a") as lock:
    fcntl.lockf(lock, fcntl.LOCK_EX)
    lines = open(path).read().splitlines(True)
    open(flag, "w").close()
    time.sleep(0.7)
    with open(path, "w") as f:
        f.writelines(l for l in lines if not l.startswith("gone\t"))
""", sessions.DESCRIPTIONS, flag])
        self.addCleanup(hook.wait)
        for _ in range(100):
            if os.path.exists(flag):
                break
            time.sleep(0.05)
        self.describe("work", "the day job")
        hook.wait()
        self.assertEqual(self.read_file(), "work\tthe day job\n")

    def test_lock_given_up(self):
        """A lock held for good (a stuck hook): the picker goes on after LOCK_WAIT, never frozen."""
        holder = subprocess.Popen([sys.executable, "-c", "import fcntl, sys, time\n"
                                   "f = open(sys.argv[1], 'a'); fcntl.lockf(f, fcntl.LOCK_EX); print(flush=True); time.sleep(30)",
                                   sessions.DESCRIPTIONS + ".lock"], stdout=subprocess.PIPE)
        self.addCleanup(holder.stdout.close)
        self.addCleanup(holder.wait)
        self.addCleanup(holder.kill)
        holder.stdout.readline()
        t = time.monotonic()
        with mock.patch.object(sessions, "LOCK_WAIT", 0.5):
            self.describe("work", "text")
        self.assertLess(time.monotonic() - t, 3)
        self.assertEqual(self.read_file(), "work\ttext\n")

    def test_gone_is_not_kept(self):
        """Described after it closed: not written (it would pass to the next session of that name)."""
        self.describe("foo", "a description")
        self.assertFalse(os.path.exists(sessions.DESCRIPTIONS) and "foo" in self.read_file())
        self.picker.draw()
        self.assertIn("not open any more", plain(self.screen.lines[-1]))


if __name__ == "__main__":
    unittest.main()
