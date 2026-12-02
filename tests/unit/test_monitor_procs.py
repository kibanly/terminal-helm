# Stopping a process from Processes / Ports (common.signal_checked) and what Ports reads
# (ports.parse_ss, parse_lsof, container_for, where).
import os
import shutil
import signal
import subprocess
import time
import unittest
from unittest import mock

from helpers import ran
import common
import ports
import procs


class SignalChecked(unittest.TestCase):
    def spawn(self):
        p = subprocess.Popen(["sleep", "30"])
        self.addCleanup(lambda: (p.poll() is None and p.kill(), p.wait()))
        return p

    def test_sent(self):
        p = self.spawn()
        self.assertEqual(common.signal_checked(p.pid, common.start_of(p.pid), signal.SIGTERM), "sent")
        self.assertEqual(p.wait(5), -signal.SIGTERM)

    def test_start_mismatch_sends_nothing(self):
        """The pid now belongs to another process (it started at another time): left alone."""
        p = self.spawn()
        start = common.start_of(p.pid)
        other = start + 1 if isinstance(start, int) else start + "x"
        self.assertEqual(common.signal_checked(p.pid, other, signal.SIGKILL), "gone")
        self.assertEqual(common.signal_checked(p.pid, None, signal.SIGKILL), "gone")
        time.sleep(0.05)
        self.assertIsNone(p.poll())

    def test_gone(self):
        p = self.spawn()
        start = common.start_of(p.pid)
        p.kill()
        p.wait()
        self.assertIsNone(common.start_of(p.pid))
        self.assertEqual(common.signal_checked(p.pid, start, signal.SIGTERM), "gone")

    def test_stopped_process_ends(self):
        """A process stopped with Ctrl+Z gets SIGCONT after the SIGTERM, so it ends now."""
        p = self.spawn()
        os.kill(p.pid, signal.SIGSTOP)
        for _ in range(100):
            if common.state_of(p.pid) in ("T", "t"):
                break
            time.sleep(0.01)
        self.assertEqual(common.signal_checked(p.pid, common.start_of(p.pid), signal.SIGTERM), "sent")
        self.assertEqual(p.wait(5), -signal.SIGTERM)

    def test_calls(self):
        sent = []
        with mock.patch.object(common, "start_of", lambda pid: "T0"), \
                mock.patch.object(common, "state_of", lambda pid: "T"), \
                mock.patch.object(common.os, "kill", lambda pid, sig: sent.append((pid, sig))):
            self.assertEqual(common.signal_checked(42, "T0", signal.SIGTERM), "sent")
            self.assertEqual(sent, [(42, signal.SIGTERM), (42, signal.SIGCONT)])
            sent.clear()
            self.assertEqual(common.signal_checked(42, "T0", signal.SIGKILL), "sent")
            self.assertEqual(sent, [(42, signal.SIGKILL)])                 # no SIGCONT after a KILL
            sent.clear()
            self.assertEqual(common.signal_checked(42, "T1", signal.SIGTERM), "gone")
            self.assertEqual(sent, [])

    def test_denied(self):
        def refuse(pid, sig):
            raise PermissionError(1, "Operation not permitted")
        with mock.patch.object(common, "start_of", lambda pid: 7), mock.patch.object(common.os, "kill", refuse):
            self.assertEqual(common.signal_checked(1, 7, signal.SIGTERM), "denied")

    def test_lstart_spaces(self):
        """ps pads the day ("Nov  4"): the row and the check must read the same text."""
        self.assertEqual(common.lstart("Tue Nov  4 10:12:33 2026"), "Tue Nov 4 10:12:33 2026")
        self.assertIsNone(common.lstart("  "))

    def test_starts_of_many(self):
        p = self.spawn()
        got = common.starts([p.pid, os.getpid(), None])
        self.assertEqual(got[p.pid], common.start_of(p.pid))
        self.assertIn(os.getpid(), got)


class MacPs(unittest.TestCase):
    BASE = """\
    1     0     0 Ss      12345   0.0 /sbin/launchd
  612     1   501 S       81234   1,5 /Applications/Visual Studio Code.app/Contents/MacOS/Electron
  700   612   501 T        4096   0.0 /bin/sleep
"""
    ARGS = """\
    1 Tue Nov  4 10:12:33 2026     /sbin/launchd
  612 Wed Nov 26 09:01:02 2026     /Applications/Visual Studio Code.app/Contents/MacOS/Electron --type=x
  700 Sun Nov 30 23:59:59 2026     sleep 100
"""

    def test_rows_carry_their_start(self):
        def run(argv, **k):
            return subprocess.CompletedProcess(argv, 0, self.ARGS if "args=" in argv[2] else self.BASE, "")
        with mock.patch.object(procs.subprocess, "run", run):
            rows = {r[0]: r for r in procs.ps_processes()}
        self.assertEqual(rows[1], (1, 0, 0, "S", 12345 * 1024, 0.0, "launchd", "/sbin/launchd", "Tue Nov 4 10:12:33 2026"))
        self.assertEqual(rows[612][5:8], (1.5, "Electron",
                                          "/Applications/Visual Studio Code.app/Contents/MacOS/Electron --type=x"))
        self.assertEqual(rows[612][8], "Wed Nov 26 09:01:02 2026")
        self.assertEqual(rows[700][3], "T")
        self.assertEqual(rows[700][7], "sleep 100")


class WithoutProc(unittest.TestCase):
    """macOS has no /proc: the row's start (ps_processes, one ps -axo) and the check before the
    signal (start_of, another ps -p) must read the same text, or nothing could ever be stopped
    there · the real ps, with /proc hidden."""

    def setUp(self):
        if not os.path.isdir("/proc/self"):
            self.skipTest("no /proc here: the real path is this one already")
        if not shutil.which("ps"):
            self.skipTest("no ps here (a slim container)")
        real_open, real_isdir = open, os.path.isdir

        def no_proc_open(path, *a, **k):
            if str(path).startswith("/proc"):
                raise FileNotFoundError(2, "No such file or directory", path)
            return real_open(path, *a, **k)
        for p in (mock.patch("builtins.open", no_proc_open),
                  mock.patch.object(os.path, "isdir", lambda p: False if str(p).startswith("/proc") else real_isdir(p))):
            p.start()
            self.addCleanup(p.stop)

    def spawn(self):
        p = subprocess.Popen(["sleep", "30"])
        self.addCleanup(lambda: (p.poll() is None and p.kill(), p.wait()))
        return p

    def test_row_start_stops_it(self):
        p, other = self.spawn(), self.spawn()
        rows = {r[0]: r for r in procs.ps_processes()}
        start = rows[p.pid][8]
        self.assertRegex(start, r"^\w{3} \w{3} \d{1,2} \d\d:\d\d:\d\d \d{4}$")
        self.assertEqual(common.start_of(p.pid), start)
        self.assertEqual(common.starts([p.pid, other.pid]), {p.pid: start, other.pid: rows[other.pid][8]})
        self.assertEqual(common.signal_checked(p.pid, "Mon Jan 1 00:00:00 2001", signal.SIGTERM), "gone")
        self.assertIsNone(p.poll())
        self.assertEqual(common.signal_checked(p.pid, start, signal.SIGTERM), "sent")
        self.assertEqual(p.wait(5), -signal.SIGTERM)
        self.assertEqual(common.signal_checked(p.pid, start, signal.SIGTERM), "gone")

    def test_stopped_one_ends(self):
        p = self.spawn()
        start = {r[0]: r for r in procs.ps_processes()}[p.pid][8]
        os.kill(p.pid, signal.SIGSTOP)
        for _ in range(100):
            if common.state_of(p.pid) in ("T", "t"):
                break
            time.sleep(0.01)
        self.assertEqual(common.state_of(p.pid), "T")
        self.assertEqual(common.signal_checked(p.pid, start, signal.SIGTERM), "sent")
        self.assertEqual(p.wait(5), -signal.SIGTERM)


SS = """\
udp   UNCONN 0      0          127.0.0.54:53         0.0.0.0:*
udp   UNCONN 0      0       127.0.0.53%lo:53         0.0.0.0:*
udp   UNCONN 0      0               [::1]:323           [::]:*
udp   UNCONN 0      0                   *:5353              *:*    users:(("avahi-daemon",pid=812,fd=12))
tcp   LISTEN 0      4096        127.0.0.1:6379       0.0.0.0:*
tcp   LISTEN 0      511           0.0.0.0:80         0.0.0.0:*    users:(("nginx",pid=1236,fd=6),("nginx",pid=1234,fd=6),("nginx",pid=1235,fd=6))
tcp   LISTEN 0      4096             [::]:22            [::]:*    users:(("sshd",pid=900,fd=4))
tcp   LISTEN 0      511    [fe80::1]%eth0:8080          [::]:*    users:(("my app",pid=4321,fd=20))
garbage
"""

LSOF = """\
p512
cControlCe
f9
PTCP
n*:7000
f10
PTCP
n[::]:5000
p4321
cnode
f23
PTCP
n127.0.0.1:3000
p88
cmDNSRespo
f7
PUDP
n*:5353
f8
PUDP
n127.0.0.1:5000->127.0.0.1:6000
"""


class PortsParsers(unittest.TestCase):
    def test_ss(self):
        rows = ports.parse_ss(SS)
        self.assertEqual(rows[0], ("udp", "127.0.0.54:53", None, "?"))
        self.assertEqual(rows[1], ("udp", "127.0.0.53%lo:53", None, "?"))
        self.assertEqual(rows[3], ("udp", "*:5353", 812, "avahi-daemon"))
        self.assertEqual(rows[5], ("tcp", "0.0.0.0:80", 1234, "nginx"))          # the master: lowest pid
        self.assertEqual(rows[6], ("tcp", "[::]:22", 900, "sshd"))
        self.assertEqual(rows[7], ("tcp", "[fe80::1]%eth0:8080", 4321, "my app"))
        self.assertEqual(len(rows), 8)

    def test_lsof(self):
        self.assertEqual(ports.parse_lsof(LSOF), [("tcp", "*:7000", 512, "ControlCe"), ("tcp", "[::]:5000", 512, "ControlCe"),
                                                  ("tcp", "127.0.0.1:3000", 4321, "node"), ("udp", "*:5353", 88, "mDNSRespo")])

    def test_where(self):
        for addr, want in [("0.0.0.0", "everyone"), ("[::]", "everyone"), ("*", "everyone"), ("127.0.0.1", "this machine"),
                           ("127.0.0.53%lo", "this machine"), ("[::1]", "this machine"), ("127.0.0.54", "this machine"),
                           ("[fe80::1]%eth0", "fe80::1"), ("192.168.1.5", "192.168.1.5")]:
            self.assertEqual(ports.where(addr), want, addr)

    def test_container_for(self):
        dock = {("tcp", 8080): [("0.0.0.0", "web"), ("::", "web6")], ("tcp", 5432): [("127.0.0.1", "db")],
                ("udp", 53): [("", "dns")]}
        self.assertEqual(ports.container_for(dock, "tcp", "0.0.0.0", 8080), "web")
        self.assertEqual(ports.container_for(dock, "tcp", "[::]", 8080), "web6")
        self.assertEqual(ports.container_for(dock, "tcp", "*", 8080), "web")
        self.assertEqual(ports.container_for(dock, "tcp", "[::1]", 8080), "web6")    # its family's "all of them"
        self.assertIsNone(ports.container_for({("tcp", 8080): [("0.0.0.0", "web")]}, "tcp", "[::1]", 8080))
        self.assertEqual(ports.container_for(dock, "tcp", "127.0.0.1", 5432), "db")
        self.assertIsNone(ports.container_for(dock, "tcp", "0.0.0.0", 5432))
        self.assertEqual(ports.container_for(dock, "udp", "0.0.0.0", 53), "dns")
        self.assertIsNone(ports.container_for(dock, "udp", "0.0.0.0", 54))

    def test_sockets_note_the_start(self):
        """The start time is read with the rows (not when the question opens)."""
        with mock.patch.object(ports.shutil, "which", lambda _: "/usr/bin/ss"), \
                mock.patch.object(ports.subprocess, "run", ran(SS)), \
                mock.patch.object(ports, "starts", lambda pids: {p: f"t{p}" for p in pids}):
            rows = ports.sockets()
        self.assertEqual(rows[5], ("tcp", "0.0.0.0:80", 1234, "nginx", "t1234"))
        self.assertEqual(rows[0][4], None)


if __name__ == "__main__":
    unittest.main()
