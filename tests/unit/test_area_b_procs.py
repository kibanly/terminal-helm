# Processes and Ports (tmux/procs.py, tmux/ports.py): a program that names itself with escape
# codes (/proc/PID/comm, its command line, what ss and lsof print) cannot colour, hide or link
# text in the pane.
import subprocess
import sys
import unittest
from unittest import mock

from helpers import FakeScreen
import ports
import procs
import tmuxlink

CHILD = ("import sys, time\n"
         "open('/proc/self/comm', 'w').write('\\x1b[8mhid')\n"
         "print('ready', flush=True)\n"
         "time.sleep(30)\n")


@unittest.skipUnless(procs.LINUX, "reads /proc")
class EscapeCodes(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(tmuxlink, "tmux", lambda *a: subprocess.CompletedProcess(a, 1, "", ""))
        p.start()
        self.addCleanup(p.stop)
        # (only this test's own child is ever stopped)
        self.child = subprocess.Popen([sys.executable, "-c", CHILD, "\x1b]8;;http://x.invalid\x07link\x1b[5G"],
                                      stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (self.child.kill(), self.child.wait(), self.child.stdout.close()))
        self.assertEqual(self.child.stdout.readline().strip(), "ready")

    def test_shown_as_question_marks(self):
        screen = FakeScreen(10, 200)
        app = procs.Procs(screen)
        app.query = f"pid={self.child.pid}"
        app.reload()
        self.assertEqual(len(app.rows), 1)
        row = app.rows[0]
        self.assertEqual(row["name"], "?[8mhid")
        self.assertNotIn("\x1b", row["cmd"])
        self.assertIn("?]8;;http://x.invalid?link?[5G", row["cmd"])
        app.draw()
        self.assertFalse(any("\x1b[8m" in line or "\x1b]8;;http" in line or "\x1b[5G" in line
                             for line in screen.lines))


class Printable(unittest.TestCase):
    def test_plain_unchanged(self):
        for text in ("python3 -m http.server", "日本語", "", "a\u200bb"):
            self.assertEqual(procs.printable(text), text)

    def test_control(self):
        self.assertEqual(procs.printable("a\tb\nc\x7f"), "a?b?c?")
        self.assertEqual(procs.printable("a\x9b31mb\x85"), "a?31mb?")          # C1: U+009B is a CSI on some terminals


class PortNames(unittest.TestCase):
    def test_ss(self):
        """ss prints the name as the program set it (seen with a real ss)."""
        line = 'tcp LISTEN 0      128         127.0.0.1:40810 0.0.0.0:* users:(("\x1b[8mhid",pid=1059161,fd=3))'
        self.assertEqual(ports.parse_ss(line), [("tcp", "127.0.0.1:40810", 1059161, "?[8mhid")])

    def test_lsof(self):
        out = "p42\nc\x1b]8;;http://x.invalid\x07a\nPTCP\nn*:8080\n"
        self.assertEqual(ports.parse_lsof(out), [("tcp", "*:8080", 42, "?]8;;http://x.invalid?a")])


if __name__ == "__main__":
    unittest.main()
