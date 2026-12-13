"""S2: `.atta-tmp/` inside the job worktree is an ordinary worktree path for the guard, and the
denials that send an agent elsewhere name it with a literal example."""

import unittest
from pathlib import Path

import support  # noqa: F401
from test_guard import JID, GuardBase

from atta.spine import guard

ENV = {"ATTA_JOB_ID": JID}


class ScratchFolderTests(GuardBase):
    LITERAL = "`.atta-tmp/x.py`"
    RUN = "`python3 .atta-tmp/x.py`"

    def agent_decide(self, command):
        hook = self.shell_hook(command, cwd=self.wt)
        hook["agent_type"] = "atta-cortadora"
        return guard.decide(hook, root=self.root, environ=ENV)

    def test_cortadora_writes_and_runs_in_scratch(self):
        for cmd in ("cat > .atta-tmp/x.py", "python3 .atta-tmp/x.py",
                    f"cp x.py {Path(self.wt).as_posix()}/.atta-tmp/y.py"):
            with self.subTest(cmd=cmd):
                self.assertIsNone(self.agent_decide(cmd))
        hook = self.hook("Write", file_path=str(self.wt / ".atta-tmp" / "x.py"))
        self.assertIsNone(guard.decide(hook, root=self.root, environ=ENV))

    def test_scratch_gives_no_new_permission_outside_the_worktree(self):  # PRESERVE
        for cmd in ("cat > ../../.atta-tmp/x.py", "cat > /etc/x.py"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.agent_decide(cmd)[0], "deny")

    def test_denials_name_the_scratch_folder(self):
        cases = (
            "python3 - <<'EOF'\nprint(1)\nEOF",
            'cat > "$TMPDIR/x.py"',
            "cat > /etc/x.py",
            f"cat > {Path(self.root).as_posix()}/x.py",
            "cat > {a,b}.py",
        )
        for cmd in cases:
            with self.subTest(cmd=cmd):
                got = self.agent_decide(cmd)
                self.assertIsNotNone(got)
                self.assertEqual(got[0], "deny")
                self.assertIn(self.LITERAL, got[1])
                self.assertIn(self.RUN, got[1])

    def test_write_tool_outside_denial_names_the_scratch_folder(self):
        got = guard.decide(self.hook("Write", file_path="/etc/x.py"), root=self.root)
        self.assertEqual(got[0], "deny")
        self.assertIn(self.LITERAL, got[1])

    def test_unrelated_denials_unchanged(self):  # PRESERVE
        for cmd in ("git push origin main", "bash <<EOF\nls\nEOF"):
            with self.subTest(cmd=cmd):
                got = self.agent_decide(cmd)
                self.assertEqual(got[0], "deny")
                self.assertNotIn(".atta-tmp", got[1])


if __name__ == "__main__":
    unittest.main()
