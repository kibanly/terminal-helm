# Every monitor module imports: a name moved from one file to another (common.py) and still
# imported from the old one ends that pane at start, before any other test would notice.
import glob
import importlib
import os
import unittest

import helpers

TMUX = os.path.dirname(helpers.__file__) + "/../../tmux"


class Imports(unittest.TestCase):
    def test_every_module(self):
        names = sorted(os.path.basename(p)[:-3] for p in glob.glob(os.path.join(TMUX, "*.py")))
        self.assertGreater(len(names), 20)
        for name in names:
            with self.subTest(module=name):
                importlib.import_module(name)


if __name__ == "__main__":
    unittest.main()
