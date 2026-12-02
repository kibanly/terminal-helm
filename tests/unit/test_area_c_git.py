# The git tab, more cases: the Diff tab shows a renamed file as a rename (as `git diff` and
# the Status tab do), not as a deleted file plus a new one, and file names with accents as they
# are · throwaway repos only.
import os
import shutil
import subprocess
import unittest
from unittest import mock

from helpers import plain, temp_dir
import git_repo

ENV = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_AUTHOR_NAME": "t",
       "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t", "LC_ALL": "C"}


def sh(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, env=ENV, check=True, capture_output=True, text=True,
                          stdin=subprocess.DEVNULL).stdout


@unittest.skipUnless(shutil.which("git"), "no git")
class DiffTab(unittest.TestCase):
    def test_rename_is_one(self):
        repo = temp_dir(self)
        sh(repo, "init", "-q")
        with open(os.path.join(repo, "old name.txt"), "w") as f:
            f.write("".join(f"line {i}\n" for i in range(20)))
        sh(repo, "add", ".")
        sh(repo, "commit", "-qm", "first")
        sh(repo, "mv", "old name.txt", "new name.txt")
        app = git_repo.Repo.__new__(git_repo.Repo)
        with mock.patch.object(git_repo, "DELTA", None):
            text = "\n".join(plain(line) for line in app.diff(repo, 100))
        self.assertIn("rename from old name.txt", text)
        self.assertIn("rename to new name.txt", text)
        self.assertIn("1 file changed", text)
        self.assertNotIn("deleted file", text)

    def test_accents_as_they_are(self):
        """git quotes non-ASCII paths ("caf\\303\\251.txt") unless core.quotePath=false."""
        repo = temp_dir(self)
        sh(repo, "init", "-q")
        path = os.path.join(repo, "café ñ.txt")
        with open(path, "w") as f:
            f.write("a\n")
        sh(repo, "add", ".")
        sh(repo, "commit", "-qm", "first")
        with open(path, "a") as f:
            f.write("b\n")
        app = git_repo.Repo.__new__(git_repo.Repo)
        with mock.patch.object(git_repo, "DELTA", None):
            text = "\n".join(plain(line) for line in app.diff(repo, 100))
        self.assertIn("café ñ.txt |", text)
        self.assertIn("+++ b/café ñ.txt", text)
        self.assertNotIn("\\303", text)


if __name__ == "__main__":
    unittest.main()
