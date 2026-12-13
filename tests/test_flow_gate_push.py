"""S2 (bucle-revision): after a gate that passes, a job with an OPEN PR pushes its own branch."""

import argparse
import contextlib
import io
import unittest
from unittest import mock

import support  # noqa: F401
from atta.spine import cli, config, flow, github
from atta.spine.lock import LockTimeout
from flow_support import BRANCH, FAIL_CHECK, JID, FlowBase, git, write
import json


class GatePushTests(FlowBase):
    def setUp(self):
        super().setUp()
        self.ok("start", "12")
        self.ok("worktree", JID)
        self.commit_in_wt()
        self.ok("publish", JID)
        self.git_calls.clear()

    def gate(self, cfg=None, kind="checks"):
        args = argparse.Namespace(root=self.root, worktree=str(self.wt()), base="origin/develop",
                                  kind=kind, job=JID)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.cmd_gate(args, cfg or self.cfg, self.store)
        return code, out.getvalue(), err.getvalue()

    def events(self):
        from atta.spine.events import read_events
        return [e for e in read_events(self.store.job_dir(JID))]

    def test_passing_gate_with_open_pr_pushes_current_commit(self):
        sha = self.commit_in_wt("src/more.py", "y = 2\n")
        self.assertNotEqual(self.origin_sha(f"refs/heads/{BRANCH}"), sha)
        code, out, _ = self.gate()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.origin_sha(f"refs/heads/{BRANCH}"), sha)
        self.assertEqual(self.pushes(), [["push", "origin", f"refs/heads/{BRANCH}:refs/heads/{BRANCH}"]])
        self.assert_never_forced()
        self.assertEqual(self.job()["pushed_sha"], sha)
        self.assertEqual([e["sha"] for e in self.events() if e["event"] == "gate_push"], [sha])
        self.assertNotIn("Aviso", out)

    def test_no_pr_means_no_push(self):
        self.set_job(pr=None)
        self.commit_in_wt("src/more.py", "y = 2\n")
        before = self.origin_sha(f"refs/heads/{BRANCH}")
        code, _, _ = self.gate()
        self.assertEqual(code, 0)
        self.assertEqual(self.pushes(), [])
        self.assertEqual(self.origin_sha(f"refs/heads/{BRANCH}"), before)

    def test_merged_or_closed_pr_means_no_push(self):
        for state in ("MERGED", "CLOSED"):
            with self.subTest(state):
                self.set_pr(state=state)
                self.commit_in_wt("src/" + state + ".py", "y = 2\n")
                before = self.origin_sha(f"refs/heads/{BRANCH}")
                self.gate()
                self.assertEqual(self.pushes(), [])
                self.assertEqual(self.origin_sha(f"refs/heads/{BRANCH}"), before)

    def test_failing_gate_means_no_push(self):
        write(self.root / "atta" / "checks.json", json.dumps({"checks": [FAIL_CHECK]}))
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "rojo")
        git(self.root, "push", "-q", "origin", "develop")
        git(self.wt(), "fetch", "-q", "origin")
        self.commit_in_wt("src/more.py", "y = 2\n")
        code, _, _ = self.gate()
        self.assertEqual(code, 1)
        self.assertEqual(self.pushes(), [])

    def test_remote_moved_warns_and_does_not_stop(self):
        sha = self.commit_in_wt("src/more.py", "y = 2\n")
        other = self.tmp / "other"
        git(self.tmp, "clone", "-q", "-b", BRANCH, str(self.origin), str(other))
        write(other / "x.txt", "ajeno\n")
        git(other, "add", "-A")
        git(other, "commit", "-q", "-m", "ajeno")
        git(other, "push", "-q", "origin", BRANCH)
        moved = self.origin_sha(f"refs/heads/{BRANCH}")
        code, out, _ = self.gate()
        self.assertEqual(code, 0, out)
        self.assertIn("Aviso: no pude subir la rama", out)
        self.assertEqual(self.origin_sha(f"refs/heads/{BRANCH}"), moved)
        self.assert_never_forced()
        self.assertIn("Aviso: no pude subir la rama", (self.round_report()).read_text(encoding="utf-8"))
        events = [e for e in self.events() if e["event"] == "gate_push_failed"]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["sha"], sha)

    def test_foreign_branch_is_never_pushed(self):
        self.set_job(branch="atta/99-otro")
        self.commit_in_wt("src/more.py", "y = 2\n")
        self.gate()
        self.assertEqual(self.pushes(), [])

    def test_merge_checks_kind_never_pushes(self):
        self.commit_in_wt("src/more.py", "y = 2\n")
        before = self.origin_sha(f"refs/heads/{BRANCH}")
        self.gate(kind="merge-checks")
        self.assertEqual(self.pushes(), [])
        self.assertEqual(self.origin_sha(f"refs/heads/{BRANCH}"), before)

    def test_tampered_branch_names_never_push(self):
        self.commit_in_wt("src/more.py", "y = 2\n")
        for name in ("develop", "main", "atta/99-otro", f"{BRANCH}:refs/heads/main",
                     f"+{BRANCH}", "--mirror", f"{BRANCH}\nmain"):
            with self.subTest(name=name):
                self.set_job(branch=name)
                code, out, _ = self.gate()
                self.assertEqual(code, 0, out)
                self.assertEqual(self.pushes(), [])

    def test_tip_other_than_gated_commit_warns_without_push(self):
        gated = self.commit_in_wt("src/more.py", "y = 2\n")
        other = self.commit_in_wt("src/other.py", "z = 3\n")
        before = self.origin_sha(f"refs/heads/{BRANCH}")
        warning = flow.push_after_gate(self.cfg, self.store, self.job(), self.wt(), gated)
        self.assertNotEqual(gated, other)
        self.assertIn("Aviso: no pude subir la rama", warning)
        self.assertIn("no apunta al commit que pasó el Filtro", warning)
        self.assertEqual(self.pushes(), [])
        self.assertEqual(self.origin_sha(f"refs/heads/{BRANCH}"), before)

    def test_gh_unavailable_does_not_break_the_gate(self):
        self.commit_in_wt("src/more.py", "y = 2\n")
        before = self.origin_sha(f"refs/heads/{BRANCH}")
        with mock.patch.object(github, "merge_state", side_effect=github.GhError("sin red")):
            code, out, _ = self.gate()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.pushes(), [])
        self.assertEqual(self.origin_sha(f"refs/heads/{BRANCH}"), before)
        # A4: not silent
        self.assertIn("no pude comprobar el PR #", out)
        self.assertIn("la rama no se subió", out)
        self.assertIn("no pude comprobar el PR", self.round_report().read_text(encoding="utf-8"))

    def test_push_warning_reason_prefers_the_git_error_over_hints(self):
        class Proc:
            returncode = 1
            stdout = ""

            def __init__(self, stderr):
                self.stderr = stderr
        cases = {
            "! [rejected]": "To o\n ! [rejected]  atta/x -> atta/x (fetch first)\n"
                            "error: failed to push some refs to 'o'\nhint: Updates were rejected\n"
                            "hint: See the note",
            "error: failed to push": "error: failed to push some refs to 'o'\nhint: Updates were",
            "fatal: no remote": "fatal: no remote\nhint: configure it",
        }
        gated = self.commit_in_wt("src/more.py", "y = 2\n")
        real = flow.git
        for expected, stderr in cases.items():
            with self.subTest(expected=expected):
                def fake(cwd, *args, **kw):
                    return Proc(stderr) if args and args[0] == "push" else real(cwd, *args, **kw)
                with mock.patch.object(flow, "git", side_effect=fake):
                    warning = flow.push_after_gate(self.cfg, self.store, self.job(), self.wt(),
                                                   gated)
                self.assertIn(expected, warning)
                self.assertNotIn("hint:", warning)

    def test_recording_failure_after_a_push_is_a_warning_not_a_failure(self):
        for exc in (LockTimeout("ocupado"), OSError("disco")):
            with self.subTest(exc=type(exc).__name__):
                sha = self.commit_in_wt(f"src/{type(exc).__name__}.py", "y = 2\n")
                with mock.patch.object(flow, "_record_pushed", side_effect=exc):
                    code, out, _ = self.gate()
                self.assertEqual(code, 0, out)
                self.assertEqual(self.origin_sha(f"refs/heads/{BRANCH}"), sha)
                self.assertIn("se subió al PR #", out)
                self.assertIn("no pude registrarlo", out)

    def set_pr(self, **fields):
        st = self.state()
        st["prs"][0].update(fields)
        self.write_state(st)

    def round_report(self):
        return self.store.job_dir(JID) / "round-1" / "checks.md"


if __name__ == "__main__":
    unittest.main()
