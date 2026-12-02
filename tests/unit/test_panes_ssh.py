# The ssh tab: ~/.ssh/config as ssh reads it (blocks, Include inside Host / Match, quotes,
# wildcards, negation), host names for the git tab, tokens, known_hosts targets, ssh's errors,
# and which history hosts are probed.
import os
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from unittest import mock

from helpers import plain
import gitsrc
import ssh_host
import ssh_hosts
import sshsrc

CONFIG = """\
    User everyone
    Host web "quoted name" db1 db2   # comment
        HostName %h.corp.example
    Host db2
        HostName other.example
    Host *.prod !bad.prod
        User prod
    Host gw
        Include inc/*.conf
    Match host matched
        HostName from-match
    Host plain
        HostName = 10.0.0.1
    Host neg !nope
        HostName neg.example
    Host star*
        HostName never
    """
INCLUDED = """\
    HostName gw.example
    Host inner
        HostName inner.example
    """


class SshConfig(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.dir, "inc"))
        with open(os.path.join(self.dir, "config"), "w") as f:
            f.write(textwrap.dedent(CONFIG))
        with open(os.path.join(self.dir, "inc", "a.conf"), "w") as f:
            f.write(textwrap.dedent(INCLUDED))
        self.patches = [mock.patch.object(sshsrc, "SSH_DIR", self.dir),
                        mock.patch.object(sshsrc, "CONFIG", os.path.join(self.dir, "config")),
                        mock.patch.object(sshsrc, "_blocks_cache", [(None, None)]),
                        mock.patch.object(sshsrc, "_names", [None, None])]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        shutil.rmtree(self.dir)

    def test_blocks(self):
        b = sshsrc.blocks()
        kinds = [(x["kind"], x["patterns"]) for x in b]
        self.assertEqual(kinds[0], ("top", []))
        self.assertIn(("host", ["web", "quoted name", "db1", "db2"]), kinds)      # quotes, a comment after
        self.assertIn(("match", ["host matched"]), kinds)
        inner = next(x for x in b if x["patterns"] == ["inner"])
        self.assertEqual(inner["within"], (("host", ["gw"]),))                      # Include inside Host gw
        top_of_inc = next(x for x in b if x["kind"] == "top" and x["file"].endswith("a.conf"))
        self.assertEqual(top_of_inc["within"], (("host", ["gw"]),))

    def test_concrete_hosts(self):
        names = [a for a, _ in sshsrc.concrete_hosts()]
        self.assertEqual(names, ["web", "quoted name", "db1", "db2", "gw", "plain", "neg"])
        # inner sits in a file included inside Host gw: it never applies to the host inner

    def test_within_and_applying(self):
        inner = next(x for x in sshsrc.blocks() if x["patterns"] == ["inner"])
        self.assertFalse(sshsrc.within_ok(inner, "inner"))
        self.assertTrue(sshsrc.within_ok(inner, "gw"))
        self.assertEqual(sshsrc.within_text(inner), "Host gw")
        lines = lambda alias: [(b["kind"], b["patterns"]) for b in sshsrc.applying(alias)]
        self.assertEqual(lines("x.prod"), [("top", []), ("host", ["*.prod", "!bad.prod"]), ("match", ["host matched"])])
        self.assertNotIn(("host", ["*.prod", "!bad.prod"]), lines("bad.prod"))         # negated
        self.assertIn(("top", []), [(b["kind"], b["patterns"]) for b in sshsrc.applying("gw")
                                    if b["file"].endswith("a.conf")])
        self.assertIn(("host", ["neg", "!nope"]), lines("root@neg"))                     # user@ dropped

    def test_host_names(self):
        names = sshsrc.host_names()
        self.assertEqual(names["web"], "web.corp.example")                 # %h expanded
        self.assertEqual(names["quoted name"], "quoted name.corp.example")
        self.assertEqual(names["db2"], "db2.corp.example")                 # the first value wins
        self.assertEqual(names["gw"], "gw.example")                        # from the Included file
        self.assertEqual(names["plain"], "10.0.0.1")                       # Key = value
        self.assertNotIn("inner", names)
        self.assertEqual(gitsrc.ssh_aliases(), names)                      # the git tab reads it the same way
        self.assertEqual(gitsrc.parse_remote("web:me/x.git", names)[0], "web.corp.example")

    def test_config_change_is_seen(self):
        self.assertEqual(sshsrc.host_names()["plain"], "10.0.0.1")
        path = os.path.join(self.dir, "config")
        with open(path, "a") as f:
            f.write("Host later\n    HostName later.example\n")
        os.utime(path, (1, 1))                                             # another mtime for sure
        self.assertEqual(sshsrc.host_names()["later"], "later.example")


class Colour(unittest.TestCase):
    def test_without_bat(self):
        with mock.patch.object(ssh_host, "bat_lines", return_value=None):
            lines = ssh_host.Host.colour(None, "Host a\n  User b", 7, 80)
        self.assertEqual([plain(l) for l in lines], ["     7  Host a", "     8    User b"])


class Tokens(unittest.TestCase):
    def test_expand(self):
        cfg = {"hostname": "h.example", "user": "deploy", "port": "2222", "host": "h"}
        self.assertEqual(sshsrc.expand_tokens("~/.ssh/%r@%h:%p-%%", cfg), "~/.ssh/deploy@h.example:2222-%")
        self.assertEqual(sshsrc.expand_tokens("%d/x", cfg), os.path.expanduser("~") + "/x")
        self.assertEqual(sshsrc.expand_tokens("%n", cfg), "h")
        self.assertEqual(sshsrc.expand_tokens("%Z", cfg), "%Z")            # unknown: left as written
        self.assertEqual(sshsrc.expand_tokens("plain", cfg), "plain")


class KnownHosts(unittest.TestCase):
    def test_target(self):
        self.assertEqual(sshsrc.known_host_target({"hostname": "h", "port": "22"}), "h")
        self.assertEqual(sshsrc.known_host_target({"hostname": "h", "port": "2222"}), "[h]:2222")
        self.assertEqual(sshsrc.known_host_target({"hostname": "10.0.0.1"}), "10.0.0.1")
        self.assertEqual(sshsrc.known_host_target({"hostname": "::1", "port": "2200"}), "[::1]:2200")
        # HostKeyAlias: written as is, never with the port
        self.assertEqual(sshsrc.known_host_target({"hostname": "h", "port": "2222", "hostkeyalias": "box"}), "box")
        self.assertEqual(sshsrc.known_host_target({"hostname": "h", "hostkeyalias": "none"}), "h")
        self.assertEqual(sshsrc.known_host_target({}), "")

    def test_files(self):
        cfg = {"userknownhostsfile": "~/.ssh/known_hosts ~/.ssh/known_hosts2", "globalknownhostsfile": "/etc/ssh/k",
               "hostname": "h"}
        home = os.path.expanduser("~")
        self.assertEqual(sshsrc.known_hosts_files(cfg, user_only=True),
                         [f"{home}/.ssh/known_hosts", f"{home}/.ssh/known_hosts2"])
        self.assertEqual(sshsrc.known_hosts_files(cfg)[-1], "/etc/ssh/k")
        self.assertEqual(sshsrc.known_hosts_files({"userknownhostsfile": "none"}, user_only=True), [])

    @unittest.skipUnless(shutil.which("ssh-keygen"), "no ssh-keygen")
    def test_forget(self):
        with tempfile.TemporaryDirectory() as d:
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", os.path.join(d, "k")], check=True,
                           stdin=subprocess.DEVNULL)
            with open(os.path.join(d, "k.pub")) as f:
                key = " ".join(f.read().split()[:2])
            known = os.path.join(d, "known_hosts")
            with open(known, "w") as f:
                f.write(f"[h.example]:2222 {key}\nh.example {key}\nbox {key}\n")
            cfg = {"hostname": "h.example", "port": "2222", "userknownhostsfile": known}
            self.assertEqual(sshsrc.known_host(cfg), "ED25519")
            files, problem = sshsrc.forget_host_key(cfg)
            self.assertEqual((files, problem), ([known], ""))
            with open(known) as f:
                left = f.read()
            self.assertNotIn("[h.example]:2222", left)
            self.assertIn("h.example ", left)                               # port 22's key is another entry
            self.assertIn("box ", left)
            self.assertEqual(sshsrc.forget_host_key(cfg), ([], "no key for [h.example]:2222 in your known_hosts"))
            files, _ = sshsrc.forget_host_key({**cfg, "hostkeyalias": "box"})
            self.assertEqual(files, [known])


class LoginProblem(unittest.TestCase):
    def test_messages(self):
        changed = ("@@@@@@@\n@    WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED!     @\n@@@@@@@\n"
                   "Host key for h has changed and you have requested strict checking.\nHost key verification failed.\n")
        self.assertTrue(sshsrc.login_problem(changed).startswith("HOST KEY CHANGED"))   # not "unknown host key"
        self.assertTrue(sshsrc.login_problem("Host key verification failed.\n").startswith("unknown host key"))
        self.assertEqual(sshsrc.login_problem("git@h: Permission denied (publickey)."), "key not accepted")
        self.assertEqual(sshsrc.login_problem("ssh: Could not resolve hostname x: Name or service not known"),
                         "unknown name")
        self.assertEqual(sshsrc.login_problem("ssh: connect to host h port 22: Connection timed out"), "no answer")
        self.assertEqual(sshsrc.login_problem("ssh: connect to host h port 22: Connection refused"), "refused")
        self.assertEqual(sshsrc.login_problem("Enter passphrase for key"), "the key needs its passphrase: add it to the agent")
        self.assertEqual(sshsrc.login_problem("first\nsomething odd\n"), "something odd")
        self.assertEqual(sshsrc.login_problem(""), "failed")


class Probes(unittest.TestCase):
    def test_history_hosts_probed(self):
        now = 1_800_000_000
        day = 86400
        used = {f"h{i}": (1, now - i * 3600) for i in range(30)}          # 30 hosts used in the last day
        used["old"] = (5, now - 40 * day)                                   # more than 30 days ago
        used["untimed"] = (1, None)                                         # a history without times
        latest = {d: n for n, d in enumerate(sorted(used, key=lambda d: used[d][1] or 0))}
        picked = ssh_hosts.probed_history(sorted(used), used, latest, now=now)
        self.assertEqual(len(picked), ssh_hosts.PROBE_HISTORY_MAX)
        self.assertEqual(picked[:3], ["h0", "h1", "h2"])                   # the most recent first
        self.assertNotIn("old", picked)
        few = ssh_hosts.probed_history(["old", "untimed", "h1"], used, latest, now=now)
        self.assertEqual(few, ["h1", "untimed"])


if __name__ == "__main__":
    unittest.main()
