"""C3 T4: a job held by overlap stays inert, and the base is synced once before its first build.

Real flow (git with an origin, worktrees created at spec->spec-review). Spec:
odd/tasks/c3-solapamiento.md T4 (S2, S7)."""
import hashlib, threading, unittest
from unittest import mock
import support  # noqa
from flow_support import git, write
from test_overlap import RealFlowTest, LOW, HIGH
from atta.spine import machine, next as nxt, flow, config
from atta.spine.lock import git_lock


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


class FreshBaseTest(RealFlowTest):
    def jb(self, jid):
        return self.store.job_dir(jid) / "job.json"

    def test_held_job_writes_nothing_after_first_wait_and_does_not_fetch(self):
        self.assertEqual(self.next(HIGH)[1]["action"], "wait")
        h = sha(self.jb(HIGH)); head = git(self.wt_of(HIGH), "rev-parse", "HEAD")
        self.push_to_develop("otro.py", "x=1\n")
        self.git_calls.clear()
        for _ in range(3):
            self.assertEqual(self.next(HIGH)[1]["action"], "wait")
        self.assertEqual(sha(self.jb(HIGH)), h)
        self.assertEqual(git(self.wt_of(HIGH), "rev-parse", "HEAD"), head)
        self.assertNotIn(["fetch", "origin"], self.git_calls)

    def test_dirty_conflicting_worktree_keeps_the_work_and_escalates(self):
        write(self.wt_of(LOW) / "src" / "app.py", "LOCAL WORK\n")
        self.push_to_develop("src/app.py", "print('upstream')\n")
        head = git(self.wt_of(LOW), "rev-parse", "HEAD")
        code, action, err = self.next(LOW)
        self.assertEqual((self.wt_of(LOW) / "src" / "app.py").read_text(), "LOCAL WORK\n")
        self.assertEqual(git(self.wt_of(LOW), "rev-parse", "HEAD"), head)
        self.assertIn(["atta", "advance", LOW, "needs-human"], action.get("then", []))
        self.assertNotIn("base_synced_at", self.job(LOW))
        self.assertNotIn("pending_agent", self.job(LOW))

    def test_dirty_unrelated_file_and_untracked_survive_ff(self):
        write(self.wt_of(LOW) / "src" / "app.py", "LOCAL WORK\n")
        write(self.wt_of(LOW) / "nuevo.txt", "untracked\n")
        self.push_to_develop("otro.py", "x=1\n")
        code, action, err = self.next(LOW)
        self.assertEqual(action["action"], "spawn")
        self.assertEqual((self.wt_of(LOW) / "src" / "app.py").read_text(), "LOCAL WORK\n")
        self.assertEqual((self.wt_of(LOW) / "nuevo.txt").read_text(), "untracked\n")
        self.assertEqual(git(self.wt_of(LOW), "rev-parse", "HEAD"), self.origin_sha("develop"))

    def test_untracked_file_in_the_way(self):
        write(self.wt_of(LOW) / "otro.py", "mine\n")
        self.push_to_develop("otro.py", "x=1\n")
        code, action, err = self.next(LOW)
        self.assertEqual((self.wt_of(LOW) / "otro.py").read_text(), "mine\n")
        self.assertIn(["atta", "advance", LOW, "needs-human"], action.get("then", []))

    def test_busy_git_lock_waits_without_recording(self):
        ready, done = threading.Event(), threading.Event()

        def hold():
            with git_lock(self.store.root, timeout=5):
                ready.set(); done.wait(20)
        t = threading.Thread(target=hold); t.start(); ready.wait(5)
        try:
            with mock.patch.object(flow, "GIT_LOCK_WAIT_S", 0.3):
                code, action, err = self.next(LOW)
        finally:
            done.set(); t.join()
        self.assertEqual(action["action"], "wait")
        self.assertNotIn("base_synced_at", self.job(LOW))
        self.assertNotIn("pending_agent", self.job(LOW))
        self.assertEqual(self.next(LOW)[1]["action"], "spawn")  # retried
        self.assertTrue(self.job(LOW)["base_synced_at"])

    def test_not_on_later_rounds(self):
        for fields in ({"total_rounds": 1}, {"pending_agent": {"stage": "build", "agent": "atta-cortadora", "model": "sonnet", "at": "2020-01-01T00:00:00Z"}}):
            with self.subTest(fields):
                self.set_job(LOW, **fields)
                self.push_to_develop(f"f{len(fields)}{list(fields)[0]}.py", "x=1\n")
                head = git(self.wt_of(LOW), "rev-parse", "HEAD")
                self.git_calls.clear()
                self.next(LOW)
                self.assertEqual(git(self.wt_of(LOW), "rev-parse", "HEAD"), head)
                self.assertNotIn(["fetch", "origin"], self.git_calls)
                self.assertNotIn("base_synced_at", self.job(LOW))
                self.set_job(LOW, total_rounds=0)

    def test_fetch_failure_then_recovery_and_partner_still_held(self):
        url = git(self.root, "remote", "get-url", "origin")
        git(self.root, "remote", "set-url", "origin", str(self.tmp / "nope.git"))
        c, a, e = self.next(LOW)
        self.assertEqual(a["action"], "wait")
        self.assertEqual(self.next(HIGH)[1]["reason"], "espera a #12: comparte calc.py, tests/test_calc.py.")
        git(self.root, "remote", "set-url", "origin", url)
        self.assertEqual(self.next(LOW)[1]["action"], "spawn")


    def test_warn_and_off_modes_also_sync(self):
        for mode in ("warn", "off"):
            cfg = config.with_defaults({"scope": {"overlap": mode}})
            self.cfg = cfg
            jid = LOW if mode == "warn" else HIGH
            self.push_to_develop(f"{mode}.py", "x=1\n")
            c, a, e = self.next(jid)
            self.assertEqual(git(self.wt_of(jid), "rev-parse", "HEAD"), self.origin_sha("develop"), mode)

    def test_race_only_one_claims(self):
        for i in range(15):
            for jid in (LOW, HIGH):
                j = self.job(jid); j.pop("build_claimed_at", None); self.store.save(j)
            res, bar = {}, threading.Barrier(2)

            def go(jid):
                bar.wait()
                res[jid] = nxt._overlap(self.store, self.store.load(jid), self.root, self.cfg)
            ts = [threading.Thread(target=go, args=(j,)) for j in (HIGH, LOW)]
            [t.start() for t in ts]; [t.join() for t in ts]
            claims = [jid for jid in (LOW, HIGH) if self.job(jid).get("build_claimed_at")]
            self.assertEqual(claims, [LOW], (i, res))
            self.assertIsNone(res[LOW]); self.assertEqual(res[HIGH]["action"], "wait")

    def test_higher_arrives_first_then_lower_waits(self):
        # LOW still in spec-review (worktree exists), HIGH in build -> HIGH builds; LOW then waits.
        self.set_job(LOW, stage="spec-review")
        self.assertEqual(self.next(HIGH)[1]["action"], "spawn")
        self.set_job(LOW, stage="build")
        self.assertEqual(self.next(LOW)[1], {"action": "wait", "reason": "espera a #13: comparte calc.py, tests/test_calc.py."})

    def test_rejected_partner_releases_and_up_to_date_base_marks_synced(self):
        self.assertEqual(self.next(LOW)[1]["action"], "spawn")
        self.assertEqual(self.next(HIGH)[1]["action"], "wait")
        self.set_job(LOW, stage="rejected")
        head = git(self.wt_of(HIGH), "rev-parse", "HEAD")
        c, a, e = self.next(HIGH)
        self.assertEqual((a["action"], a["agent"]), ("spawn", "atta-cortadora"))
        self.assertEqual(git(self.wt_of(HIGH), "rev-parse", "HEAD"), head)
        j = self.job(HIGH)
        self.assertTrue(j["base_synced_at"] and j["build_claimed_at"])
        self.assertNotIn("blocked_since", j); self.assertIn("blocked_s", j)

    def test_started_partner_in_gate_review_blocks(self):
        for st in ("gate", "review", "approve", "awaiting-merge"):
            with self.subTest(st):
                self.set_job(LOW, stage=st, total_rounds=0)
                self.assertEqual(self.next(HIGH)[1]["action"], "wait")


    def stale_then_back_to_build(self):
        """Escalate LOW for a stale base, then the human returns it to build (a human round)."""
        self.commit_in_wt_of(LOW)
        self.push_to_develop("otro.py", "x = 1\n")
        self.assertIn(["atta", "advance", LOW, "needs-human"], self.next(LOW)[1]["then"])
        machine.advance(self.store, LOW, "needs-human")
        machine.advance(self.store, LOW, "build")
        self.assertGreaterEqual(self.job(LOW)["total_rounds"], 1)

    def test_return_to_build_with_the_branch_still_stale_escalates_again(self):
        self.stale_then_back_to_build()
        head = git(self.wt_of(LOW), "rev-parse", "HEAD")
        code, action, err = self.next(LOW)
        self.assertEqual(action["argv"][:2], ["atta", "label"])
        self.assertIn(["atta", "advance", LOW, "needs-human"], action["then"])
        self.assertIn("no se pudo poner al día", err)
        self.assertEqual(git(self.wt_of(LOW), "rev-parse", "HEAD"), head)
        self.assertNotIn("base_synced_at", self.job(LOW))
        self.assertNotIn("pending_agent", self.job(LOW))

    def test_return_to_build_after_the_human_fixed_the_branch_syncs_and_builds(self):
        self.stale_then_back_to_build()
        git(self.wt_of(LOW), "fetch", "-q", "origin")
        git(self.wt_of(LOW), "merge", "-q", "--no-edit", "origin/develop")
        code, action, err = self.next(LOW)
        self.assertEqual((action["action"], action["agent"]), ("spawn", "atta-cortadora"))
        self.assertTrue(self.job(LOW)["base_synced_at"])

    def test_return_to_build_with_a_new_upstream_commit_fast_forwards(self):
        self.stale_then_back_to_build()
        git(self.wt_of(LOW), "reset", "-q", "--hard", "HEAD~1")  # the human dropped the stray commit
        self.push_to_develop("tercero.py", "w = 4\n")
        code, action, err = self.next(LOW)
        self.assertEqual((action["action"], action["agent"]), ("spawn", "atta-cortadora"))
        self.assertEqual(git(self.wt_of(LOW), "rev-parse", "HEAD"), self.origin_sha("develop"))

    def test_a_later_round_without_a_stale_note_still_does_not_sync(self):
        self.set_job(LOW, total_rounds=1)
        self.push_to_develop("cuarto.py", "v = 5\n")
        head = git(self.wt_of(LOW), "rev-parse", "HEAD")
        self.next(LOW)
        self.assertEqual(git(self.wt_of(LOW), "rev-parse", "HEAD"), head)
        self.assertNotIn("base_synced_at", self.job(LOW))

    def test_stale_note_with_pending_build_agent_never_syncs(self):
        self.stale_then_back_to_build()
        self.set_job(LOW, pending_agent={"stage": "build", "agent": "atta-cortadora", "model": "sonnet", "at": "2020-01-01T00:00:00Z"})
        head = git(self.wt_of(LOW), "rev-parse", "HEAD")
        self.git_calls.clear()
        self.next(LOW)
        self.assertNotIn(["fetch", "origin"], self.git_calls)
        self.assertEqual(git(self.wt_of(LOW), "rev-parse", "HEAD"), head)

    def test_still_stale_is_idempotent_and_needs_human_is_inert_and_partner_held(self):
        self.stale_then_back_to_build()
        first = self.next(LOW)[1]
        note = self.store.job_dir(LOW) / "base-stale.md"
        h = sha(note)
        self.assertEqual(self.next(LOW)[1], first)
        self.assertEqual(sha(note), h)
        self.assertEqual(self.next(HIGH)[1]["action"], "wait")
        machine.advance(self.store, LOW, "needs-human")
        self.git_calls.clear()
        self.assertEqual(self.next(LOW)[1]["action"], "wait")
        self.assertNotIn(["fetch", "origin"], self.git_calls)
        self.assertEqual(self.next(HIGH)[1]["action"], "wait")
        j = self.job(LOW)
        self.assertEqual(j["total_rounds"], j["human_rounds"])

del RealFlowTest
if __name__ == "__main__":
    unittest.main()
