"""S6: the baseline reads checks.json from origin/<integration_branch> too."""

import unittest

import support  # noqa: F401
from test_baseline import BaselineBase, SHELL, PY, git
from test_flow import write

import json


class BaselineChecksFromOriginTests(BaselineBase):
    def test_a_main_checkout_off_develop_uses_the_checks_of_origin(self):
        git(self.root, "checkout", "-q", "develop")
        self.set_checks([{"name": "desde-origin", "run": f'{PY} -c "pass"', "shell": SHELL}])
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "checks")
        git(self.root, "push", "-q", "origin", "develop")
        self.sha = git(self.root, "rev-parse", "HEAD")
        git(self.root, "checkout", "-q", "-b", "ci/x")
        self.set_checks([{"name": "desde-el-arbol", "run": f'{PY} -c "import sys; sys.exit(1)"',
                          "shell": SHELL}])
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "ci")
        result = self.check()
        self.assertEqual((result["result"], result["checks"]), ("pass", {"desde-origin": "pass"}))


if __name__ == "__main__":
    unittest.main()
