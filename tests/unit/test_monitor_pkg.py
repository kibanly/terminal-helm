# The packages tab: notes (~/.apt-notes.tsv) that are not all UTF-8, a note that cannot be
# written, and `apt list --upgradable` read by Apt._updates.
import os
import unittest
from unittest import mock

from helpers import temp_dir
import pkgsrc

APT_UPGRADABLE = """\
Listing...
bash/noble-updates 5.2.21-2ubuntu4.1 amd64 [upgradable from: 5.2.21-2ubuntu4]
libc6/noble-updates,noble-security 2.39-0ubuntu8.4 amd64 [upgradable from: 2.39-0ubuntu8.3]
libc6/noble-updates,noble-security 2.39-0ubuntu8.4 i386 [upgradable from: 2.39-0ubuntu8.3]
tzdata/noble-updates,noble-security 2025a-0ubuntu0.24.04 all [upgradable from: 2024a-3ubuntu1.1]
docker-ce/noble 5:28.0.1-1~ubuntu.24.04~noble amd64 [upgradable from: 5:27.5.1-1~ubuntu.24.04~noble]
linux-image-generic/noble-updates 6.8.0-55.57 amd64 [upgradable from: 6.8.0-54.56]
code/stable 1.98.0-1741124844 amd64 [upgradable from: 1.97.2-1739406807]
N: There is 1 additional version. Please use the '-a' switch to see it
"""


class Notes(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(temp_dir(self), "notes.tsv")
        p = mock.patch.object(pkgsrc, "NOTES", self.path)
        p.start()
        self.addCleanup(p.stop)

    def test_not_utf8(self):
        """One Latin-1 byte (a note typed elsewhere) must not break every package pane."""
        with open(self.path, "wb") as f:
            f.write(b"htop\tsee the processes\nvim\tcaf\xe9 editor\nsnap:hello\tdemo \xc3\xa9\n")
        notes = pkgsrc.read_notes()
        self.assertEqual(notes["htop"], "see the processes")
        self.assertEqual(notes["vim"], "caf� editor")
        self.assertEqual(notes["snap:hello"], "demo é")

    def test_written_back_whole(self):
        with open(self.path, "wb") as f:
            f.write(b"htop\tsee the processes\nvim\tcaf\xe9\n")
        notes = pkgsrc.read_notes()
        notes["git"] = "versions"
        pkgsrc.write_notes(notes)
        with open(self.path, encoding="utf-8") as f:             # valid UTF-8 now, every line kept
            self.assertEqual(f.read(), "git\tversions\nhtop\tsee the processes\nvim\tcaf�\n")
        self.assertEqual(pkgsrc.read_notes(), notes)

    def test_failed_write_keeps_the_old_file(self):
        pkgsrc.write_notes({"a": "1"})
        real = open

        def full_disk(path, mode="r", *a, **k):
            f = real(path, mode, *a, **k)
            if "w" in mode:
                def write(_):
                    raise OSError(28, "No space left on device")
                f.write = write
            return f
        with mock.patch("builtins.open", full_disk), self.assertRaises(OSError):
            pkgsrc.write_notes({"a": "2", "b": "3"})
        self.assertEqual(pkgsrc.read_notes(), {"a": "1"})
        self.assertEqual(os.listdir(os.path.dirname(self.path)), ["notes.tsv"])   # no temporary file left

    def test_missing(self):
        self.assertEqual(pkgsrc.read_notes(), {})


class AptUpdates(unittest.TestCase):
    def rows(self, held=()):
        apt = pkgsrc.Apt()
        with mock.patch.object(pkgsrc, "run_text", lambda *a, **k: APT_UPGRADABLE), \
                mock.patch.object(pkgsrc.Apt, "arch", classmethod(lambda cls: "amd64")), \
                mock.patch.object(pkgsrc.Apt, "held", lambda self: set(held)):
            return {r["name"]: r for r in apt._updates()}

    def test_lines(self):
        rows = self.rows()
        self.assertEqual(list(rows), ["bash", "libc6", "libc6:i386", "tzdata", "docker-ce", "linux-image-generic",
                                      "code"])
        self.assertEqual(rows["bash"], {"name": "bash", "old": "5.2.21-2ubuntu4", "new": "5.2.21-2ubuntu4.1",
                                        "origin": "noble-updates", "security": False, "held": False})
        self.assertTrue(rows["libc6"]["security"])
        self.assertTrue(rows["tzdata"]["security"])                     # arch "all": no suffix
        self.assertEqual(rows["docker-ce"]["new"], "5:28.0.1-1~ubuntu.24.04~noble")     # an epoch
        self.assertEqual(rows["docker-ce"]["origin"], "noble")
        self.assertEqual(rows["code"]["origin"], "stable")

    def test_held(self):
        rows = self.rows(held={"linux-image-generic", "libc6:i386"})
        self.assertTrue(rows["linux-image-generic"]["held"])
        self.assertTrue(rows["libc6:i386"]["held"])
        self.assertFalse(rows["libc6"]["held"])

    def test_line_pattern(self):
        m = pkgsrc.Apt.LINE.match("libfoo1/jammy-updates,jammy-security 1.2-3ubuntu0.1 arm64 "
                                  "[upgradable from: 1.2-3]")
        self.assertEqual(m.groups(), ("libfoo1", "jammy-updates,jammy-security", "1.2-3ubuntu0.1", "arm64", "1.2-3"))
        self.assertIsNone(pkgsrc.Apt.LINE.match("Listing..."))
        self.assertIsNone(pkgsrc.Apt.LINE.match("bash/noble 5.2 amd64 [installed]"))


if __name__ == "__main__":
    unittest.main()
