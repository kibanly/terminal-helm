# The disk tab, second round: names that are not UTF-8 in the trash, WSL's kernel headers in
# Disks, file names with control characters in Folders (disk_folders.shown), /tmp as a disk of
# its own, du's errors for files deleted while it ran, and a second delete of the same row.
import io
import os
import subprocess
import time
import unittest
import urllib.parse
from unittest import mock

from helpers import FakeScreen, temp_dir
import disk_folders
import disksrc
import tmuxlink


class TrashNotUtf8(unittest.TestCase):
    def test_latin1_name(self):
        """café in Latin-1 (one byte é): a valid name, which a file manager can put back · was a
        UnicodeEncodeError (urllib.parse.quote of a str with surrogates) and nothing moved."""
        tmp = temp_dir(self)
        raw = os.path.join(os.fsencode(tmp), b"caf\xe9.txt")
        try:
            with open(raw, "w") as f:
                f.write("x")
        except OSError as e:                             # macOS (APFS): only UTF-8 names exist there
            self.skipTest(f"this filesystem has no such names: {e}")
        path = os.fsdecode(raw)
        trash = os.path.join(tmp, "Trash")
        target = disksrc.trash_freedesktop(path, trash, now=0)
        self.assertFalse(os.path.lexists(raw))
        self.assertTrue(os.path.exists(target))
        with open(os.path.join(trash, "info", os.path.basename(target) + ".trashinfo"), encoding="utf-8") as f:
            line = f.read().splitlines()[1]
        self.assertTrue(line.endswith("/caf%E9.txt"), line)
        self.assertEqual(urllib.parse.unquote_to_bytes(line[5:]), raw)


class WslHeaders(unittest.TestCase):
    DF = """\
Filesystem     Type          1024-blocks       Used Available Capacity Mounted on
/dev/sdb       ext4                99148      99148         0     100% /usr/src/linux-headers-6.18.58.1-microsoft-standard-WSL2
/dev/sdd       ext4           1055762868   34633720 967425676       4% /
C:\\            9p             1952362492 1066612152 885750340      55% /mnt/c
/dev/sde1      ext4              1000000     500000    500000      50% /usr/src/mine
"""

    def test_kernel_headers_are_not_a_disk(self):
        """WSL mounts its kernel headers read-only (100% full: a red row) · /usr/src/mine stays."""
        with mock.patch.object(disksrc, "WSL", True), mock.patch.object(disksrc, "MACOS", False):
            rows = disksrc.parse_df(self.DF)
        self.assertEqual([r["mount"] for r in rows], ["/", "/mnt/c", "/usr/src/mine"])


class DeadNetworkMount(unittest.TestCase):
    """A df stuck on a dead NFS/SMB mount: was waited for forever (subprocess.run waits for the
    killed df), so the Disks pane never updated again. Now: killed and left, the local disks
    (df -l) keep updating, the network one keeps its last sizes marked stale, and the whole df is
    only tried again after DF_RETRY."""
    HEAD = "Filesystem Type 1024-blocks Used Available Capacity Mounted on\n"

    def setUp(self):
        self.tmp = temp_dir(self)
        self.log = os.path.join(self.tmp, "calls")
        self.hang = os.path.join(self.tmp, "hang")
        df = os.path.join(self.tmp, "df")
        with open(df, "w") as f:
            f.write(f"""#!/bin/sh
echo "$*" >> {self.log}
case " $* " in
  *" -l "*) printf '%s' '{self.HEAD}'; echo "/dev/sda ext4 1000 $(cat {self.tmp}/used) 500 50% /" ;;
  *) [ -e {self.hang} ] && exec sleep 30
     printf '%s' '{self.HEAD}'; echo "/dev/sda ext4 1000 100 900 10% /"
     echo "srv:/x nfs 2000 1000 1000 50% /mnt/nfs" ;;
esac
""")
        os.chmod(df, 0o755)
        with open(os.path.join(self.tmp, "used"), "w") as f:
            f.write("700")
        for name, value in (("MACOS", False), ("DF_TIMEOUT", 0.5),
                            ("C_ENV", {**os.environ, "PATH": self.tmp + os.pathsep + os.environ["PATH"]}),
                            ("_df", {"stuck": None, "until": 0.0, "last": []})):
            p = mock.patch.object(disksrc, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.kill_stuck)

    def kill_stuck(self):
        stuck = disksrc._df["stuck"]
        if stuck is not None and stuck.poll() is None:
            stuck.kill()

    def calls(self):
        with open(self.log) as f:
            return f.read().split()

    def test_hung_df(self):
        first = {r["mount"]: r for r in disksrc.mounts()}
        self.assertEqual(sorted(first), ["/", "/mnt/nfs"])
        open(self.hang, "w").close()
        t = time.monotonic()
        rows = {r["mount"]: r for r in disksrc.mounts()}
        self.assertLess(time.monotonic() - t, 5)
        self.assertEqual(rows["/"]["used"], 700 * 1024)            # the local disk: up to date
        self.assertFalse(rows["/"].get("stale"))
        self.assertTrue(rows["/mnt/nfs"]["stale"])                 # the network one: its last sizes
        self.assertEqual(rows["/mnt/nfs"]["used"], 1000 * 1024)
        self.assertEqual(disksrc.mounts()[0]["mount"], "/")        # (the system disk first)
        n = len(self.calls())
        with open(os.path.join(self.tmp, "used"), "w") as f:
            f.write("800")
        rows = {r["mount"]: r for r in disksrc.mounts()}           # within DF_RETRY: df -l only
        self.assertEqual(self.calls()[n:], ["-kPT", "-l"])
        self.assertEqual(rows["/"]["used"], 800 * 1024)
        self.kill_stuck()
        os.remove(self.hang)
        disksrc._df["stuck"].wait()
        disksrc._df["until"] = 0.0                                 # DF_RETRY passed: the whole df again
        rows = disksrc.mounts()
        self.assertFalse(any(r.get("stale") for r in rows))
        self.assertEqual(sorted(r["mount"] for r in rows), ["/", "/mnt/nfs"])

    def test_never_answered(self):
        """Stuck from the first read: the local disks still show."""
        open(self.hang, "w").close()
        self.assertEqual([r["mount"] for r in disksrc.mounts()], ["/"])


class Shown(unittest.TestCase):
    def test_control_characters(self):
        self.assertEqual(disk_folders.shown("a\nb\x1b[31mc\x7fd\te"), "a?b?[31mc?d?e")

    def test_plain_names_unchanged(self):
        for name in ("plain.txt", "a b", "café", "日本語", "emoji 🎉", "", "\u200bzero width"):
            self.assertEqual(disk_folders.shown(name), name)

    def test_not_utf8(self):
        name = os.fsdecode(b"caf\xe9")             # (a surrogate: drawn as ?, by tui.cut)
        self.assertEqual(disk_folders.shown(name), name)


class BrewCache(unittest.TestCase):
    def test_no_ruby_on_the_pane_thread(self):
        """Cleanup reads disksrc.items() on its own thread: `brew --cache` there froze the pane
        (Ruby starting, about a second) when it first came into sight and on every Measure again."""
        tmp = temp_dir(self)
        called = os.path.join(tmp, "called")
        brew = os.path.join(tmp, "brew")
        with open(brew, "w") as f:
            f.write(f"#!/bin/sh\ntouch '{called}'\necho /somewhere/else\n")
        os.chmod(brew, 0o755)
        env = {"PATH": tmp, "HOMEBREW_CACHE": os.path.join(tmp, "cache")}
        with mock.patch.dict(os.environ, env):
            items = {i.id: i for i in disksrc.items()}
        self.assertFalse(os.path.exists(called))
        self.assertEqual(items["brew"].path, os.path.join(tmp, "cache"))

    def test_default_places(self):
        with mock.patch.dict(os.environ, {"HOMEBREW_CACHE": "", "XDG_CACHE_HOME": ""}), \
                mock.patch.object(disksrc, "HOME", "/home/me"):
            with mock.patch.object(disksrc, "MACOS", False):
                self.assertEqual(disksrc.brew_cache(), "/home/me/.cache/Homebrew")
            with mock.patch.object(disksrc, "MACOS", True):
                self.assertEqual(disksrc.brew_cache(), "/home/me/Library/Caches/Homebrew")


class TmpOnItsOwnDisk(unittest.TestCase):
    def test_files_in_tmp(self):
        """/tmp a tmpfs (WSL): its files were "right under a disk", so Delete and Trash were never
        offered there · /tmp itself stays protected, and so do other disks' top folders."""
        mounts = ("/", "/tmp", "/mnt/c", "/media/me/USB")
        with mock.patch.object(disksrc, "mount_points", lambda: mounts), \
                mock.patch.object(os.path, "ismount", lambda p: p in mounts):
            self.assertFalse(disk_folders.protected("/tmp/big.iso"))
            self.assertFalse(disk_folders.protected("/tmp/build"))
            self.assertTrue(disk_folders.protected("/tmp"))
            self.assertTrue(disk_folders.protected("/media/me/USB/photos"))
            self.assertTrue(disk_folders.protected("/mnt/c/Windows"))


class WindowsFolders(unittest.TestCase):
    """WSL: only /mnt/c/Windows/X itself was protected (5 parts deep): Delete was offered on
    C:\\Windows\\System32\\drivers, on Program Files' apps, on a user's AppData."""
    CASES = [
        ("/mnt/c/Windows", True), ("/mnt/c/Windows/System32", True), ("/mnt/c/Windows/System32/drivers", True),
        ("/mnt/c/windows/system32/drivers/etc/hosts", True), ("/mnt/d/Program Files/App/bin", True),
        ("/mnt/c/Program Files (x86)/Steam/steamapps", True), ("/mnt/c/ProgramData/Microsoft/Windows", True),
        ("/mnt/c/$Recycle.Bin/S-1-5-21", True), ("/mnt/c/Windows/Temp", True),
        ("/mnt/c/Users", True), ("/mnt/c/Users/me", True), ("/mnt/c/Users/me/AppData", True),
        ("/mnt/c/Users/me/AppData/Local", True), ("/mnt/c/Users/me/appdata/roaming", True),
        ("/mnt/c/Users/Default/NTUSER.DAT", True), ("/mnt/c/Documents and Settings/me", True),
        # yours (or Windows' temporary files): can go
        ("/mnt/c/Windows/Temp/setup123", False), ("/mnt/c/Users/me/Downloads/big.iso", False),
        ("/mnt/c/Users/me/AppData/Local/Temp", False), ("/mnt/c/Users/me/AppData/Local/pip/cache", False),
        ("/mnt/c/Users/Public/Videos/x.mp4", False), ("/mnt/c/games/old", False), ("/mnt/d/backups/2019", False),
        ("/mnt/wsl/x/y", False),
    ]

    def test_table(self):
        mounts = ("/", "/mnt/c", "/mnt/d")
        with mock.patch.object(disksrc, "WSL", True), mock.patch.object(disksrc, "mount_points", lambda: mounts), \
                mock.patch.object(os.path, "ismount", lambda p: p in mounts):
            for path, want in self.CASES:
                with self.subTest(path=path):
                    self.assertEqual(disk_folders.protected(path), want)

    def test_not_wsl(self):
        """Elsewhere /mnt/c/Windows/x is just a folder (a mounted backup, say)."""
        with mock.patch.object(disksrc, "WSL", False), mock.patch.object(disksrc, "mount_points", lambda: ("/",)):
            self.assertFalse(disk_folders.protected("/mnt/c/Windows/System32/drivers"))


class MeasureErrors(unittest.TestCase):
    def errors(self, *lines):
        m = disksrc.Measure.__new__(disksrc.Measure)          # (no du: its stderr only)
        m.unreadable, m.short = set(), set()
        m.proc = mock.Mock(stderr=io.BytesIO(b"".join(line.encode() + b"\n" for line in lines)))
        m.errors()
        return m

    def test_vanished_is_not_unreadable(self):
        """Files deleted while du runs (seen with a real du on a folder a build churns): the
        folder was marked "some folders unreadable (no permission): it is at least this big"."""
        m = self.errors("du: cannot read directory '/h/me/build/d1': No such file or directory",
                        "du: cannot access '/h/me/build/d2/f': No such file or directory",
                        "du: /h/me/x/y: No such file or directory")
        self.assertFalse(m.partial("/h/me/build"))
        self.assertFalse(m.partial("/h/me"))

    def test_permission_denied(self):
        m = self.errors("du: cannot read directory '/h/me/root-owned': Permission denied",
                        'du: cannot read directory "/h/me/it\'s/locked": Permission denied',
                        "du: /h/me/mac/locked: Permission denied")
        for p in ("/h/me/root-owned", "/h/me", "/h", "/", "/h/me/it's", "/h/me/mac/locked"):
            self.assertTrue(m.partial(p), p)
        self.assertFalse(m.partial("/h/me/other"))


class DeleteTwice(unittest.TestCase):
    def setUp(self):
        home = temp_dir(self)
        os.mkdir(os.path.join(home, "a"))
        for p in (mock.patch.object(tmuxlink, "tmux", lambda *a: subprocess.CompletedProcess(a, 1, "", "")),
                  mock.patch.object(disksrc, "HOME", home)):
            p.start()
            self.addCleanup(p.stop)
        self.app = disk_folders.Folders(FakeScreen(20, 100))
        self.addCleanup(lambda: [m.cancel() for m in self.app.measures])
        self.row = next(r for r in self.app.rows if r["name"] == "a")

    def test_second_delete_while_the_first_runs(self):
        """Del · y on a big folder, then Del · y again while rm still runs: both rm -rf succeed
        and its size came off the folders above twice (the folder showed 0B in its parent)."""
        app = self.app
        app.cur_id = self.row["id"]
        app.busy[self.row["id"]] = "deleting"
        for ask in (lambda: app.dispatch(("key", "delete")), lambda: app.ask_delete(self.row),
                    lambda: app.ask_trash(self.row)):
            ask()
            self.assertIsNone(app.ask)
            self.assertIn("still deleting", app.msg)

    def test_not_busy_asks(self):
        self.app.ask_delete(self.row)
        self.assertIsNotNone(self.app.ask)


class CleanupTrash(unittest.TestCase):
    def test_the_trash_things_are_moved_to(self):
        """With $XDG_DATA_HOME set, Move to the trash puts things in $XDG_DATA_HOME/Trash, while
        Cleanup measured and emptied ~/.local/share/Trash ("freed once you empty it" never was)."""
        tmp = temp_dir(self)
        os.makedirs(os.path.join(tmp, "data", "Trash"))
        with mock.patch.dict(os.environ, {"XDG_DATA_HOME": os.path.join(tmp, "data"), "PATH": tmp}), \
                mock.patch.object(disksrc, "HOME", os.path.join(tmp, "home")), mock.patch.object(disksrc, "MACOS", False):
            items = {i.id: i for i in disksrc.items()}
            self.assertEqual(items["trash"].path, disksrc.trash_dir())
        self.assertEqual(items["trash"].path, os.path.join(tmp, "data", "Trash"))
        self.assertIn(os.path.join(tmp, "data", "Trash"), items["trash"].command())


if __name__ == "__main__":
    unittest.main()
