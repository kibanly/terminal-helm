# The ssh tab, more cases: host_names() gives what the blocks that apply say (ssh's order:
# first value wins), without going through every block for every host, and the Keys pane's
# agent calls do not freeze it.
import os
import re
import textwrap
import time
import types
import unittest
from unittest import mock

from helpers import temp_dir
import ssh_keys
import sshsrc
from table import TableApp

CONFIG = """\
    Include conf.d/*
    Host first
        User a
    Host *.corp !skip.corp
        HostName %h.inside
    Host web web2
        HostName web.example
    Host a.corp skip.corp
        HostName own.example
    Host gw
        Include inner/*.conf
    Match host whatever
        HostName from-match
    Host first
        HostName second-block-for-first
    Host neg !nope
        HostName neg.example
    Host *
        HostName %h.default
    """


def reference(alias):
    """What host_names() should say for alias: the first HostName of the blocks that apply."""
    for b in sshsrc.applying(alias):
        if b["kind"] == "match":
            continue
        name = sshsrc.block_options(b).get("hostname")
        if name:
            return re.sub(r"%(.)", lambda m: {"h": alias, "%": "%"}.get(m[1], m[0]), name)
    return None


class HostNames(unittest.TestCase):
    def setUp(self):
        self.dir = temp_dir(self)
        for sub in ("conf.d", "inner"):
            os.makedirs(os.path.join(self.dir, sub))
        self.write("config", CONFIG)
        self.write("conf.d/1", "Host fromdir\n    HostName dir.example\n")
        self.write("inner/x.conf", "HostName gw.example\nHost hidden\n    HostName hidden.example\n")
        for p in (mock.patch.object(sshsrc, "SSH_DIR", self.dir),
                  mock.patch.object(sshsrc, "CONFIG", os.path.join(self.dir, "config")),
                  mock.patch.object(sshsrc, "_blocks_cache", [(None, None)]),
                  mock.patch.object(sshsrc, "_names", [None, None])):
            p.start()
            self.addCleanup(p.stop)

    def write(self, name, text):
        with open(os.path.join(self.dir, name), "w") as f:
            f.write(textwrap.dedent(text))

    def test_same_as_the_blocks_that_apply(self):
        names = sshsrc.host_names()
        for alias, _ in sshsrc.concrete_hosts():
            self.assertEqual(names.get(alias), reference(alias), alias)
        self.assertEqual(names["first"], "second-block-for-first")   # its second block, before Host *
        self.assertEqual(names["a.corp"], "a.corp.inside")       # the wildcard block is earlier
        self.assertEqual(names["skip.corp"], "own.example")      # negated there
        self.assertEqual(names["fromdir"], "dir.example")
        self.assertEqual(names["gw"], "gw.example")
        self.assertNotIn("hidden", names)                        # Included inside Host gw only

    def test_cost_does_not_grow_with_hosts_times_blocks(self):
        """800 hosts once took ~0.4 s: applying() (and a stat of every config file) per host."""
        with open(os.path.join(self.dir, "config"), "a") as f:
            for i in range(800):
                f.write(f"Host h{i}\n    HostName 10.0.{i // 250}.{i % 250}\n")
        calls = []
        real = sshsrc._restat
        with mock.patch.object(sshsrc, "_restat", lambda s: calls.append(1) or real(s)):
            names = sshsrc.host_names()
        self.assertEqual(names["h799"], "h799.default")       # (appended after Host *)
        self.assertLess(len(calls), 10)                          # the config looked at once, not per host


class AgentCallsInTheBackground(unittest.TestCase):
    def test_remove_and_add_do_not_wait(self):
        """ssh-add on a slow agent (WSL's bridge…) once froze the pane up to 10 s."""
        app = ssh_keys.Keys.__new__(ssh_keys.Keys)
        app.busy, app.flashed = {}, []
        app.flash = lambda text, ok=True: app.flashed.append((text, ok))
        app.wake = lambda: None
        app.bg = mock.Mock()
        app.in_background = types.MethodType(TableApp.in_background, app)

        def slow(argv, timeout=10, env=None):
            time.sleep(0.5)
            return 0, "", ""
        row = {"id": "/k", "name": "k", "path": "/k", "pub": "/k.pub", "encrypted": False}
        with mock.patch.object(sshsrc, "run", slow):
            t = time.monotonic()
            app.remove(row)
            app.add(dict(row, id="/k2", name="k2", path="/k2"))
            self.assertLess(time.monotonic() - t, 0.3)
            self.assertEqual(app.busy, {"/k": "removing", "/k2": "adding"})
            for _ in range(50):
                if len(app.flashed) == 2:
                    break
                time.sleep(0.05)
        self.assertEqual(sorted(app.flashed), [("k is out of the agent", True), ("k2 is in the agent", True)])
        app.bg.forget.assert_called_with(("agent",))


if __name__ == "__main__":
    unittest.main()
