# The git tab: git status (porcelain v2 -z) of real throwaway repos, settings from one git config,
# the folders file, and the network side of Repos (env, fetch every repo grouped by host) · all
# local: a bare repo in a temp folder is the remote, nothing reaches the network.
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from unittest import mock

from helpers import plain  # noqa: F401  (sets the path up)
import git_repo
import git_repos
import gitsrc

ENV = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t", "LC_ALL": "C"}


def sh(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, env=ENV, check=True, capture_output=True, text=True,
                          stdin=subprocess.DEVNULL).stdout


def new_repo(path, bare=False):
    os.makedirs(path, exist_ok=True)
    sh(path, "init", "-q", *(["--bare"] if bare else []))
    sh(path, "symbolic-ref", "HEAD", "refs/heads/main")     # whatever init.defaultBranch says
    return path


def commit(repo, name, text, msg=None):
    with open(os.path.join(repo, name), "w") as f:
        f.write(text)
    sh(repo, "add", "--", name)
    sh(repo, "commit", "-q", "-m", msg or f"add {name}")


@unittest.skipUnless(shutil.which("git"), "no git")
class Status(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def test_initial(self):
        repo = new_repo(os.path.join(self.tmp, "empty"))
        st = gitsrc.status(repo, entries=True)
        self.assertEqual((st["branch"], st["initial"], st["gone"], st["last"]), ("main", True, False, None))
        self.assertEqual(st["entries"], [])

    def test_changes_and_renames(self):
        repo = new_repo(os.path.join(self.tmp, "r"))
        commit(repo, "a", "1\n")
        commit(repo, "keep", "1\n")
        sh(repo, "mv", "a", "b c")                                    # a rename, with a space
        with open(os.path.join(repo, "keep"), "w") as f:
            f.write("2\n")                                           # changed, not staged
        with open(os.path.join(repo, "new\nline"), "w") as f:
            f.write("x")                                             # untracked, a newline in its name
        st = gitsrc.status(repo, entries=True)
        self.assertEqual((st["staged"], st["modified"], st["untracked"]), (1, 1, 1))
        self.assertIn(("R ", "b c", "a"), st["entries"])
        self.assertIn((" M", "keep", ""), st["entries"])
        self.assertIn(("??", "new\nline", ""), st["entries"])
        self.assertEqual(len(st["short"]) >= 7 and st["oid"].startswith(st["short"]), True)
        text = [plain(l) for l in git_repo.Repo.changes(st["entries"])]
        self.assertIn("    renamed    a → b c", text)
        self.assertIn("    new?line", text)                         # a control character cannot move the cursor

    def test_conflict(self):
        repo = new_repo(os.path.join(self.tmp, "c"))
        commit(repo, "f", "base\n")
        sh(repo, "checkout", "-q", "-b", "other")
        commit(repo, "f", "theirs\n")
        sh(repo, "checkout", "-q", "main")
        commit(repo, "f", "ours\n")
        subprocess.run(["git", "merge", "-q", "other"], cwd=repo, env=ENV, capture_output=True)
        st = gitsrc.status(repo, entries=True)
        self.assertEqual(st["conflicts"], 1)
        self.assertEqual(st["entries"], [("UU", "f", "")])
        self.assertEqual(st["doing"], "merging")

    def test_detached(self):
        repo = new_repo(os.path.join(self.tmp, "d"))
        commit(repo, "a", "1\n")
        commit(repo, "a", "2\n")
        sh(repo, "checkout", "-q", "--detach", "HEAD~1")
        st = gitsrc.status(repo)
        self.assertEqual(st["branch"], "")
        self.assertEqual(st["detached"], st["oid"][:8])

    def test_upstream_ahead_behind_gone(self):
        remote = new_repo(os.path.join(self.tmp, "remote.git"), bare=True)
        repo = new_repo(os.path.join(self.tmp, "local"))
        commit(repo, "a", "1\n")
        sh(repo, "remote", "add", "origin", remote)
        sh(repo, "push", "-q", "-u", "origin", "main")
        other = os.path.join(self.tmp, "other")
        sh(self.tmp, "clone", "-q", remote, other)
        commit(other, "b", "1\n")
        sh(other, "push", "-q", "origin", "main")
        commit(repo, "c", "1\n")
        commit(repo, "d", "1\n")
        sh(repo, "fetch", "-q")
        st = gitsrc.status(repo)
        self.assertEqual((st["upstream"], st["ahead"], st["behind"], st["gone"]), ("origin/main", 2, 1, False))
        self.assertIsNotNone(st["fetched"])
        # the branch deleted on the remote (merged): its upstream is gone
        sh(repo, "push", "-q", "origin", "main:side")
        sh(repo, "checkout", "-q", "-b", "side", "--track", "origin/side")
        sh(repo, "push", "-q", "origin", ":side")
        sh(repo, "fetch", "-q", "--prune")
        st = gitsrc.status(repo)
        self.assertEqual((st["branch"], st["upstream"], st["gone"]), ("side", "origin/side", True))


@unittest.skipUnless(shutil.which("git"), "no git")
class Settings(unittest.TestCase):
    def test_one_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = new_repo(os.path.join(tmp, "r"))
            sh(repo, "remote", "add", "upstream", "https://example.org/u/x.git")
            sh(repo, "remote", "add", "origin", "git@github.com:me/x.git")
            sh(repo, "config", "user.email", "first@x")
            sh(repo, "config", "--add", "user.email", "last@x")       # the last one wins, as with --get
            sh(repo, "config", "remote.Work.url", "ssh://h/w")         # a subsection keeps its case
            s = gitsrc.settings(repo)
            self.assertEqual(s["remotes"], {"upstream": "https://example.org/u/x.git", "origin": "git@github.com:me/x.git",
                                            "Work": "ssh://h/w"})
            self.assertEqual((s["remote"], s["url"]), ("origin", "git@github.com:me/x.git"))
            self.assertEqual(s["email"], "last@x")
            self.assertEqual(s["email_from"], os.path.join(repo, ".git", "config"))   # absolute, not .git/config

    def test_parse_config(self):
        out = "file:/h/.gitconfig\0user.name\nA\0file:.git/config\0user.name\nB\0file:.git/config\0core.flag\0"
        cfg = gitsrc.parse_config(out, "/r")
        self.assertEqual(cfg["user.name"], ("B", "/r/.git/config"))
        self.assertEqual(cfg["core.flag"], ("", "/r/.git/config"))   # a key with no value


class Roots(unittest.TestCase):
    def test_parse_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            dated = os.path.join(tmp, "Projects 2024")
            os.makedirs(dated)
            os.makedirs(os.path.join(tmp, "p 24"))
            self.assertEqual(gitsrc.parse_root(dated), (dated, gitsrc.DEFAULT_DEPTH))            # a folder
            self.assertEqual(gitsrc.parse_root(f"{tmp}/clients 2"), (f"{tmp}/clients", 2))      # a depth
            self.assertEqual(gitsrc.parse_root(f"{tmp}/gone 2024"), (f"{tmp}/gone 2024", gitsrc.DEFAULT_DEPTH))
            self.assertEqual(gitsrc.parse_root(f"{dated}  # work"), (dated, gitsrc.DEFAULT_DEPTH))
            self.assertIsNone(gitsrc.parse_root("   # only a comment"))
            self.assertEqual(gitsrc.parse_root("~/x 3"), (os.path.expanduser("~/x"), 3))
            # written so that reading it back gives the same folder and depth
            for path, depth in ((dated, 4), (os.path.join(tmp, "p 24"), 4), (os.path.join(tmp, "x"), 2)):
                line = gitsrc.root_line(path, depth)
                self.assertEqual(gitsrc.parse_root(line), (path, depth), line)
            self.assertEqual(gitsrc.root_line(os.path.join(tmp, "p 24"), 4), f"{tmp}/p 24 4")


class Network(unittest.TestCase):
    def test_env(self):
        with mock.patch.object(gitsrc, "git_out", return_value=""):
            self.assertEqual(git_repos.net_env("/r", {})["GIT_SSH_COMMAND"], git_repos.NET_SSH)
            self.assertEqual(git_repos.net_env("/r", {"GIT_SSH_COMMAND": "mine"})["GIT_SSH_COMMAND"], "mine")
            self.assertNotIn("GIT_SSH_COMMAND", git_repos.net_env("/r", {"GIT_SSH": "/bin/myssh"}))
            self.assertNotIn("DISPLAY", git_repos.net_env("/r", {"GIT_SSH_COMMAND": "mine", "DISPLAY": ":0"}))
        with mock.patch.object(gitsrc, "git_out", return_value="ssh -i ~/.ssh/work\n"):    # core.sshCommand
            self.assertNotIn("GIT_SSH_COMMAND", git_repos.net_env("/r", {}))
        self.assertIn("ConnectTimeout=10", git_repos.NET_SSH)
        self.assertIn("BatchMode=yes", git_repos.NET_SSH)

    def test_summary(self):
        timeout = "ssh: connect to host git.corp port 22: Connection timed out\nfatal: Could not read from remote"
        denied = "git@github.com: Permission denied (publickey).\nfatal: Could not read from remote repository."
        self.assertEqual(git_repos.fetch_summary(5, [], {}), "fetched 5 repos")
        # could not reach it: the host is down · slow, or our time limit: only that repo
        self.assertTrue(git_repos.unreachable("ssh: connect to host git.corp port 22: Connection timed out"))
        self.assertTrue(git_repos.unreachable("fatal: unable to access 'https://h/x/': Failed to connect to h port 443"))
        self.assertTrue(git_repos.unreachable("ssh: Could not resolve hostname git.corp: Name or service not known"))
        self.assertFalse(git_repos.unreachable("error: RPC failed; curl 28 Operation too slow. Less than 1000 bytes/sec"))
        self.assertFalse(git_repos.unreachable("no answer after 2 min"))
        self.assertFalse(git_repos.unreachable("git@github.com: Permission denied (publickey)."))
        text = git_repos.fetch_summary(20, [("a", "git.corp", timeout), ("b", "git.corp", timeout)], {"git.corp": 10})
        self.assertEqual(text, "fetched 8 of 20 repos · no answer from git.corp: 12 repos · VPN?")
        text = git_repos.fetch_summary(3, [("a", "github.com", denied), ("b", "github.com", denied)], {})
        self.assertTrue(text.startswith("fetched 1 of 3 repos · github.com: 2 repos · github.com: Permission denied"), text)
        text = git_repos.fetch_summary(2, [("x", "", "fatal: '/gone' does not appear to be a git repository")], {})
        self.assertEqual(text, "fetched 1 of 2 repos · x: '/gone' does not appear to be a git repository")

    def repos_app(self):
        """A Repos pane without a screen: what net() and fetch_all() need, run at once in threads."""
        app = git_repos.Repos.__new__(git_repos.Repos)
        app.net_slots = threading.Semaphore(1)
        app.bg = mock.Mock()
        app.busy, app.fetch_failed, app.flashed = {}, {}, []
        app.flash = lambda text, ok=True: app.flashed.append((text, ok))
        threads = []

        def in_background(row, doing, fn, done):
            t = threading.Thread(target=lambda: done(fn()))
            threads.append(t)
            t.start()
        app.in_background = in_background
        app.join = lambda: [t.join(30) for t in list(threads)]
        return app

    @unittest.skipUnless(shutil.which("git"), "no git")
    def test_fetch_local_remote(self):
        with tempfile.TemporaryDirectory() as tmp:
            remote = new_repo(os.path.join(tmp, "remote.git"), bare=True)
            repo = new_repo(os.path.join(tmp, "r"))
            commit(repo, "a", "1\n")
            sh(repo, "remote", "add", "origin", "file://" + remote)
            sh(repo, "push", "-q", "origin", "main")
            app = self.repos_app()
            got = []
            app.net({"id": repo, "path": repo}, "fetching", ["fetch", "--prune", "--quiet"], lambda ok, out: got.append(ok))
            app.join()
            self.assertEqual(got, [True])
            self.assertTrue(os.path.exists(os.path.join(repo, ".git", "FETCH_HEAD")))

    def test_fetch_all_skips_a_dead_host(self):
        calls = []

        def fake_run(argv, timeout, **kw):
            calls.append(argv)
            return subprocess.CompletedProcess(argv, 128, "", "ssh: connect to host git.corp port 22: Connection timed out")
        app = self.repos_app()
        app.all = [{"id": f"/r{i}", "path": f"/r{i}", "repo": f"r{i}", "has_remote": True, "host": "git.corp"}
                   for i in range(5)]
        with mock.patch.object(git_repos.tmuxlink, "run_group", fake_run), \
                mock.patch.object(git_repos, "net_env", lambda repo, base=None: {}):
            app.fetch_all()
            app.join()
        self.assertEqual(len(calls), 1)                         # one slot: the first said enough
        self.assertIn("-c", calls[0])
        self.assertIn("core.fsmonitor=false", calls[0])
        self.assertEqual(app.flashed[-1], ("fetched 0 of 5 repos · no answer from git.corp: 5 repos · VPN?", False))


if __name__ == "__main__":
    unittest.main()
