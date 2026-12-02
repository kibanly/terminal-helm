# The disk tab: which folders Delete / Trash never offer (disk_folders.protected), the trash
# (disksrc.trash_freedesktop, trash_problem) and df's output (disksrc.parse_df).
import os
import unittest
import urllib.parse
from unittest import mock

from helpers import temp_dir
import disk_folders
import disksrc
from disk_folders import protected

H = disksrc.HOME


class Protected(unittest.TestCase):
    CASES = [
        # the system's folders and everything in them
        ("/", True), ("/usr", True), ("/usr/local", True), ("/usr/local/bin", True), ("/usr/lib", True),
        ("/usr/lib/x86_64-linux-gnu", True), ("/etc", True), ("/etc/ssh", True), ("/etc/apt/sources.list", True),
        ("/var", True), ("/var/lib/docker", True), ("/var/log/syslog", True), ("/bin", True), ("/sbin/x", True),
        ("/lib", True), ("/lib64", True), ("/lib32/x", True), ("/libx32/y", True), ("/boot/grub", True),
        ("/opt", True), ("/opt/homebrew", True), ("/opt/homebrew/bin", True), ("/opt/homebrew/Cellar/x", True),
        ("/home/linuxbrew", True), ("/home/linuxbrew/.linuxbrew", True), ("/home/linuxbrew/.linuxbrew/bin", True),
        ("/nix/store/abc", True), ("/snap/core/1", True), ("/System/Library", True), ("/Library/Caches", True),
        ("/private/etc", True), ("/proc/1", True), ("/sys/kernel", True), ("/run/user", True),
        # your home, its parent and what must stay in it
        (H, True), (os.path.dirname(H), True), (H + "/.ssh", True), (H + "/.ssh/id_ed25519", True),
        (H + "/.gnupg", True), (H + "/.gnupg/private-keys-v1.d", True), (H + "/.password-store/x.gpg", True),
        (H + "/.local", True), (H + "/.local/bin", True), (H + "/.local/share", True), (H + "/.config", True),
        (H + "/Library", True),
        # yours to delete
        (H + "/.cache", False), (H + "/.cache/pip", False), (H + "/.cache/x/y", False), (H + "/projects/x", False),
        (H + "/projects/app/node_modules", False), (H + "/.local/share/pnpm", False), (H + "/.local/bin/tool", False),
        (H + "/.config/app", False), (H + "/.sshx", False), (H + "/Downloads/big.iso", False), (H + "/.npm", False),
        ("/opt/someapp", False), ("/tmp/a/x", False), ("/srv/www/site", False),
    ]

    def test_table(self):
        for path, want in self.CASES:
            with self.subTest(path=path):
                self.assertEqual(protected(path), want)

    def test_trailing_slash(self):
        self.assertTrue(protected("/usr/local/"))
        self.assertFalse(protected(H + "/projects/x/"))

    def test_through_a_link(self):
        """A link to /etc reached as ~/somewhere/etc-link/ssh: protected by where it really is."""
        d = temp_dir(self, dir=H)
        os.symlink("/etc", os.path.join(d, "etc"))
        self.assertTrue(protected(os.path.join(d, "etc", "ssh")))
        self.assertFalse(protected(os.path.join(d, "mine")))

    def test_homebrew_prefix(self):
        with mock.patch.dict(os.environ, {"HOMEBREW_PREFIX": "/srv/brew"}):
            self.assertTrue(protected("/srv/brew/bin"))
            self.assertTrue(protected("/srv/brew"))
            self.assertFalse(protected("/srv/www"))

    def test_home_through_a_link(self):
        """A home reached through a link (Fedora Silverblue: /home → /var/home): what is in it stays
        yours, not /var's, and its keys are kept whichever path reaches them."""
        d = os.path.realpath(temp_dir(self))
        real = os.path.join(d, "var", "home", "me")
        os.makedirs(os.path.join(real, "projects"))
        os.makedirs(os.path.join(real, ".ssh"))
        os.symlink(os.path.join(d, "var", "home"), os.path.join(d, "home"))
        linked = os.path.join(d, "home", "me")
        with mock.patch.object(disksrc, "HOME", linked), \
                mock.patch("disk_folders.SYSTEM", disk_folders.SYSTEM + (os.path.join(d, "var"),)):
            self.assertFalse(protected(os.path.join(linked, "projects")))
            self.assertFalse(protected(os.path.join(real, "projects")))
            self.assertTrue(protected(os.path.join(linked, ".ssh")))
            self.assertTrue(protected(os.path.join(real, ".ssh")))       # the real path: still a key
            self.assertTrue(protected(os.path.join(d, "var", "other")))  # the rest of "/var" stays

    def test_home_under_var(self):
        """A home under /var (a service user) is still yours: only its keys are kept."""
        with mock.patch.object(disksrc, "HOME", "/var/lib/me"):
            self.assertFalse(protected("/var/lib/me/projects"))
            self.assertTrue(protected("/var/lib/me/.ssh"))
            self.assertTrue(protected("/var/lib/docker"))

    def test_macos(self):
        with mock.patch.object(disksrc, "MACOS", True), mock.patch.object(disksrc, "HOME", "/Users/me"):
            for path, want in [("/Users", True), ("/Users/other", True), ("/Applications", True),
                               ("/System/Volumes/Data", True), ("/System/Volumes/Data/Users/me", True),
                               ("/System/Volumes/Data/Users/me/.ssh", True), ("/System/Volumes/Data/opt/homebrew/x", True),
                               ("/System/Volumes/Data/Users/me/projects", False), ("/Users/me/Library", True),
                               ("/Users/me/Library/Caches/x", False), ("/Applications/Some.app", False),
                               ("/private/tmp/x", False)]:
                with self.subTest(path=path):
                    self.assertEqual(protected(path), want)


class Trash(unittest.TestCase):
    def setUp(self):
        self.tmp = temp_dir(self)
        self.trash = os.path.join(self.tmp, "Trash")
        self.src = os.path.join(self.tmp, "my files")
        os.mkdir(self.src)

    def make(self, name, text="x"):
        p = os.path.join(self.src, name)
        with open(p, "w") as f:
            f.write(text)
        return p

    def info(self, name):
        with open(os.path.join(self.trash, "info", name + ".trashinfo"), encoding="utf-8") as f:
            return f.read()

    def test_moved_with_its_info(self):
        p = self.make("a b%#é.txt", "hello")
        target = disksrc.trash_freedesktop(p, self.trash, now=0)
        self.assertEqual(target, os.path.join(self.trash, "files", "a b%#é.txt"))
        self.assertFalse(os.path.exists(p))
        with open(target) as f:
            self.assertEqual(f.read(), "hello")
        info = self.info("a b%#é.txt").splitlines()
        self.assertEqual(info[0], "[Trash Info]")
        self.assertEqual(info[1], "Path=" + urllib.parse.quote(p, safe="/"))
        self.assertIn("/my%20files/a%20b%25%23%C3%A9.txt", info[1])
        self.assertEqual(urllib.parse.unquote(info[1][5:]), p)
        self.assertRegex(info[2], r"^DeletionDate=\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d$")
        self.assertEqual(info[2], "DeletionDate=1970-01-01T00:00:00")       # (TZ=UTC in the tests)
        self.assertEqual(os.stat(os.path.join(self.trash, "files")).st_mode & 0o777, 0o700)

    def test_name_taken(self):
        first = disksrc.trash_freedesktop(self.make("x.txt", "1"), self.trash)
        second = disksrc.trash_freedesktop(self.make("x.txt", "2"), self.trash)
        third = disksrc.trash_freedesktop(self.make("x.txt", "3"), self.trash)
        self.assertEqual([os.path.basename(p) for p in (first, second, third)], ["x.txt", "x.txt.2", "x.txt.3"])
        self.assertEqual(sorted(os.listdir(os.path.join(self.trash, "info"))),
                         ["x.txt.2.trashinfo", "x.txt.3.trashinfo", "x.txt.trashinfo"])
        with open(second) as f:
            self.assertEqual(f.read(), "2")

    def test_stray_info_file_is_not_reused(self):
        """An info file left without its file (another program's half move) keeps its name."""
        os.makedirs(os.path.join(self.trash, "info"))
        open(os.path.join(self.trash, "info", "y.trashinfo"), "w").close()
        self.assertTrue(disksrc.trash_freedesktop(self.make("y"), self.trash).endswith("/files/y.2"))

    def test_folder(self):
        d = os.path.join(self.src, "dir")
        os.makedirs(os.path.join(d, "sub"))
        target = disksrc.trash_freedesktop(d + "/", self.trash)
        self.assertTrue(os.path.isdir(os.path.join(target, "sub")))
        self.assertIn("Path=" + urllib.parse.quote(d), self.info("dir"))

    def test_failed_move_leaves_no_info(self):
        with self.assertRaises(OSError):
            disksrc.trash_freedesktop(os.path.join(self.src, "missing"), self.trash)
        self.assertEqual(os.listdir(os.path.join(self.trash, "info")), [])

    def test_macos_names(self):
        os.mkdir(self.trash)
        a = disksrc.trash_macos(self.make("r.txt", "1"), self.trash)
        b = disksrc.trash_macos(self.make("r.txt", "2"), self.trash)
        self.assertEqual((os.path.basename(a), os.path.basename(b)), ("r.txt", "r 2.txt"))

    def test_problems(self):
        p = self.make("z")
        self.assertEqual(disksrc.trash_problem(p, self.trash), "")             # same disk, trash not made yet
        self.assertIn("in the trash", disksrc.trash_problem(os.path.join(self.trash, "files", "q"), self.trash))
        self.assertIn("in the trash", disksrc.trash_problem(self.trash, self.trash))
        self.assertIn("inside it", disksrc.trash_problem(self.tmp, self.trash))
        self.assertTrue(disksrc.trash_problem(os.path.join(self.src, "missing"), self.trash))

    def test_other_disk_is_refused(self):
        p = self.make("w")
        real = os.lstat

        class Other:
            st_dev = -1
        with mock.patch.object(os, "lstat", lambda q: Other if q == p else real(q)):
            why = disksrc.trash_problem(p, self.trash)
        self.assertIn("another disk", why)
        self.assertIn("copy", why)
        with mock.patch.object(disksrc, "trash_dir", lambda: self.trash), \
                mock.patch.object(disksrc, "trash_problem", lambda *_: "nope"), self.assertRaises(OSError):
            disksrc.move_to_trash(p)
        self.assertTrue(os.path.exists(p))

    def test_move_to_trash_without_gio(self):
        p = self.make("v")
        with mock.patch.object(disksrc, "trash_dir", lambda: self.trash), mock.patch.object(disksrc, "MACOS", False), \
                mock.patch.object(disksrc.shutil, "which", lambda _: None):
            disksrc.move_to_trash(p)
        self.assertTrue(os.path.exists(os.path.join(self.trash, "files", "v")))


class Df(unittest.TestCase):
    LINUX = """\
Filesystem     Type      1024-blocks      Used Available Capacity Mounted on
none           overlay       8126272         0   8126272       0% /usr/lib/modules/6.6.87.2-microsoft-standard-WSL2
none           tmpfs         8126272         4   8126268       1% /mnt/wsl
drivers        9p          998896636 712388760 286507876      72% /usr/lib/wsl/drivers
/dev/sdd       ext4       1055762868 147385244 854674152      15% /
none           tmpfs         8126272       100   8126172       1% /run
rootfs         rootfs        8122716      2708   8120008       1% /init
tmpfs          tmpfs         8126272         0   8126272       0% /dev/shm
C:\\             9p          998896636 712388760 286507876      72% /mnt/c
D:\\             9p          488384000 100000000 388384000      21% /mnt/d
E:\\             9p          488384000 100000000 388384000      21% /mnt/e/backups
/dev/sdd       ext4       1055762868 147385244 854674152      15% /home/me/bind again
/dev/sde1      ext4          1000000    500000    500000      50% /media/me/My Disk
/dev/loop3     squashfs        65536     65536         0     100% /snap/core20/2318
/dev/sdf1      vfat           523248      6220    517028       2% /boot/efi
tmpfs          tmpfs         1000000      1000    999000       1% /tmp/space
"""
    MAC_DF = """\
Filesystem     1024-blocks      Used Available Capacity  Mounted on
/dev/disk3s1s1   482797652  10288472 175237324     6%    /
devfs                  205       205         0   100%    /dev
/dev/disk3s6     482797652   6291500 175237324     4%    /System/Volumes/VM
/dev/disk3s2     482797652   6585392 175237324     4%    /System/Volumes/Preboot
/dev/disk3s4     482797652      1528 175237324     1%    /System/Volumes/Update
/dev/disk3s5     482797652 282826628 175237324    62%    /System/Volumes/Data
map auto_home            0         0         0   100%    /System/Volumes/Data/home
/dev/disk5s1      30298432  12500000  17798432    42%    /Volumes/My USB
//me@nas/share  1953514584 976757292 976757292    50%    /Volumes/share
"""
    MAC_MOUNT = """\
/dev/disk3s1s1 on / (apfs, sealed, local, read-only, journaled)
devfs on /dev (devfs, local, nobrowse)
/dev/disk3s6 on /System/Volumes/VM (apfs, local, noexec, journaled, noatime, nobrowse)
/dev/disk3s2 on /System/Volumes/Preboot (apfs, local, journaled, nobrowse)
/dev/disk3s4 on /System/Volumes/Update (apfs, local, journaled, nobrowse)
/dev/disk3s5 on /System/Volumes/Data (apfs, local, journaled, nobrowse, protect, root data)
map auto_home on /System/Volumes/Data/home (autofs, automounted, nobrowse)
/dev/disk5s1 on /Volumes/My USB (msdos, local, nodev, nosuid, noowners, noatime, fskit)
//me@nas/share on /Volumes/share (smbfs, nodev, nosuid, mounted by me)
"""

    def test_linux_wsl(self):
        with mock.patch.object(disksrc, "WSL", True), mock.patch.object(disksrc, "MACOS", False):
            rows = disksrc.parse_df(self.LINUX)
        self.assertEqual([r["mount"] for r in rows], ["/", "/media/me/My Disk", "/mnt/c", "/mnt/d"])
        root = rows[0]
        self.assertEqual((root["device"], root["type"], root["label"]), ("/dev/sdd", "ext4", "WSL disk"))
        self.assertEqual((root["size"], root["used"], root["free"]),
                         (1055762868 * 1024, 147385244 * 1024, 854674152 * 1024))
        self.assertEqual(rows[2]["label"], "Windows C:")
        self.assertEqual(rows[1]["label"], "My Disk")                      # a space in the mount point

    def test_overlay_root_kept(self):
        """In a container / is an overlay: still shown."""
        text = "Filesystem Type 1024-blocks Used Available Capacity Mounted on\n" \
               "overlay overlay 100 50 50 50% /\n"
        with mock.patch.object(disksrc, "MACOS", False):          # (Linux's df: macOS leaves out its sealed /)
            self.assertEqual([r["mount"] for r in disksrc.parse_df(text)], ["/"])

    def test_macos(self):
        types = disksrc.parse_mount(self.MAC_MOUNT)
        self.assertEqual(types["/Volumes/My USB"], "msdos")
        self.assertEqual(types["/System/Volumes/Data"], "apfs")
        with mock.patch.object(disksrc, "MACOS", True), mock.patch.object(disksrc, "WSL", False):
            rows = disksrc.parse_df(self.MAC_DF, types)
        self.assertEqual([r["mount"] for r in rows], ["/System/Volumes/Data", "/Volumes/My USB", "/Volumes/share"])
        self.assertEqual([r["label"] for r in rows], ["Macintosh HD", "My USB", "share"])
        self.assertEqual([r["type"] for r in rows], ["apfs", "msdos", "smbfs"])
        self.assertEqual(rows[0]["used"], 282826628 * 1024)

    def test_garbage(self):
        self.assertEqual(disksrc.parse_df(""), [])
        self.assertEqual(disksrc.parse_df("header\nnot a df line\n"), [])


if __name__ == "__main__":
    unittest.main()
