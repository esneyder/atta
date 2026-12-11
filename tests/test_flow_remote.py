"""Flujo con GitHub: push con lease, awaiting-merge y recuperación de handoff.

Bases y ayudas en tests/flow_support.py."""

import json
import os
import unittest
from pathlib import Path
from unittest import mock

import support  # noqa: F401
from atta.spine import flow, machine, store
from atta.spine.events import read_events
from flow_support import (
    BASE_MAIN,
    BRANCH,
    HANDOFF_COMMENT,
    HUMAN_CLOSING,
    HandoffBase,
    JID,
    NEEDS_REVIEW,
    READY,
    git,
    issue,
    write,
)


class LeasedPushTests(HandoffBase):
    """F3.x S3/S6: when the Cortadora rebased, the spine pushes atta/<job> with an explicit lease."""

    def setUp(self):
        super().setUp()
        self.git_calls.clear()  # drop the publish push of the setup

    def events_named(self, name):
        return [e for e in read_events(self.store.job_dir(JID)) if e.get("event") == name]

    def rebase(self):
        """Rewrite the job's commit: origin's atta/<job> stops being an ancestor."""
        old = self.origin_sha(f"refs/heads/{BRANCH}")
        git(self.wt(), "commit", "-q", "--amend", "-m", "feature reescrita")
        new = git(self.wt(), "rev-parse", "HEAD")
        self.assertNotEqual(old, new)
        return old, new

    def move_origin_after_fetch(self):
        """Someone else pushes to origin's atta/<job> right after the spine fetched it."""
        real = flow.git
        moved = {}

        def racing(cwd, *args, **kw):
            result = real(cwd, *args, **kw)
            if args[:2] == ("rev-parse", "--verify") and args[2].startswith("refs/remotes/origin/") \
                    and not moved:
                tip = git(self.origin, "rev-parse", f"refs/heads/{BRANCH}")
                tree = git(self.origin, "rev-parse", f"{tip}^{{tree}}")
                moved["sha"] = git(self.origin, "commit-tree", tree, "-p", tip, "-m", "ajeno")
                git(self.origin, "update-ref", f"refs/heads/{BRANCH}", moved["sha"])
            return result

        patcher = mock.patch.object(flow, "git", side_effect=racing)
        patcher.start()
        self.addCleanup(patcher.stop)
        return moved

    def test_handoff_of_a_rebased_branch_pushes_once_with_the_fetched_lease(self):
        old, new = self.rebase()
        code, out, err = self.handoff()
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(self.job()["stage"], "awaiting-merge")
        new = self.job()["spine_commit"]  # J2: what is pushed is the spine's commit on top
        self.assertEqual(self.origin_sha(f"refs/heads/{BRANCH}"), new)
        self.assertEqual(self.git_calls.count(self.leased_call(BRANCH, old)), 1)
        self.assertEqual([c for c in self.pushes() if c != self.leased_call(BRANCH, old)], [])
        events = self.events_named("force_push")
        self.assertEqual([(e["branch"], e["old"], e["new"]) for e in events],
                         [(BRANCH, old, new)])
        self.assertEqual(self.events_named("push_lease_rejected"), [])
        self.assert_only_leased_force(BRANCH, old)

    def test_merge_of_a_rebased_branch_pushes_once_with_the_fetched_lease(self):
        old, new = self.rebase()
        code, out, err = self.merge()
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(self.job()["stage"], "merged")
        new = self.job()["spine_commit"]  # J2: the merge stays at the spine's final commit
        self.assertEqual([(e["branch"], e["old"], e["new"])
                          for e in self.events_named("force_push")], [(BRANCH, old, new)])
        self.assertEqual(self.gh_by("pr", "merge"),
                         [["pr", "merge", "101", "--merge", "--match-head-commit", new]])
        self.assert_only_leased_force(BRANCH, old)

    def test_gated_resume_push_of_a_rebased_branch_uses_the_lease(self):
        old, new = self.rebase()
        flow._push_gated(self.job(), self.wt(), new, self.cfg, self.store)
        self.assertEqual(self.origin_sha(f"refs/heads/{BRANCH}"), new)
        self.assertEqual([e["old"] for e in self.events_named("force_push")], [old])
        self.assert_only_leased_force(BRANCH, old)

    def test_remote_moved_after_the_fetch_rejects_the_lease_and_escalates(self):
        old, new = self.rebase()
        moved = self.move_origin_after_fetch()
        code, out, err = self.handoff()
        self.assertEqual(code, 1, out)
        self.assertEqual(self.origin_sha(f"refs/heads/{BRANCH}"), moved["sha"])
        self.assertEqual(self.job()["stage"], "needs-human")
        new = git(self.wt(), "rev-parse", "HEAD")  # J2: the local tip is the spine's commit
        reason = (f"No empujé {BRANCH}: alguien más empujó a esa rama después de que la espina "
                  f"la trajo (esperaba {old}, en origin hay {moved['sha']}; mi rama local está "
                  f"en {new}). No reintento ni piso su trabajo: revísalo.")
        self.assertIn(reason, err)
        self.assertIn(reason, self.handoff_md())
        self.assertEqual(self.git_calls.count(self.leased_call(BRANCH, old)), 1)
        self.assertEqual(len(self.pushes()), 1)
        rejected = self.events_named("push_lease_rejected")
        self.assertEqual([(e["branch"], e["expected"], e["actual"]) for e in rejected],
                         [(BRANCH, old, moved["sha"])])
        self.assertTrue(all("from" not in e and "to" not in e for e in rejected))
        self.assertEqual(self.events_named("force_push"), [])
        self.assert_only_leased_force(BRANCH, old)

    def foreign_commit(self):
        """A commit somebody else pushed to origin's atta/<job> (GitHub «Update branch», a
        committed suggestion, a person's fix) on top of its current tip."""
        tip = git(self.origin, "rev-parse", f"refs/heads/{BRANCH}")
        tree = git(self.origin, "rev-parse", f"{tip}^{{tree}}")
        sha = git(self.origin, "commit-tree", tree, "-p", tip, "-m", "arreglo de una persona")
        git(self.origin, "update-ref", f"refs/heads/{BRANCH}", sha)
        return sha

    def assert_foreign_kept(self, code, err, foreign, pushed, local):
        self.assertEqual(code, 1)
        self.assertEqual(self.origin_sha(f"refs/heads/{BRANCH}"), foreign)
        self.assertEqual(self.job()["stage"], "needs-human")
        self.assertEqual(self.pushes(), [])
        self.assertEqual(self.events_named("force_push"), [])
        self.assertEqual(self.gh_by("pr", "merge"), [])
        rejected = self.events_named("push_lease_rejected")
        self.assertEqual([(e["branch"], e["expected"], e["actual"], e["local"])
                          for e in rejected], [(BRANCH, pushed, foreign, local)])
        self.assertTrue(all("from" not in e and "to" not in e for e in rejected))
        self.assertIn(f"No empujé {BRANCH}: en origin hay commits que la espina no empujó", err)
        self.assertIn(foreign, err)
        self.assert_never_forced()

    def test_publish_records_the_pushed_sha(self):
        self.assertEqual(self.job()["pushed_sha"], self.origin_sha(f"refs/heads/{BRANCH}"))

    def test_handoff_never_rewinds_a_commit_pushed_before_the_fetch(self):
        pushed = self.origin_sha(f"refs/heads/{BRANCH}")
        foreign = self.foreign_commit()
        code, out, err = self.handoff()
        self.assert_foreign_kept(code, err, foreign, pushed, git(self.wt(), "rev-parse", "HEAD"))

    def test_merge_never_rewinds_a_commit_pushed_before_the_fetch(self):
        pushed = self.origin_sha(f"refs/heads/{BRANCH}")
        foreign = self.foreign_commit()
        code, out, err = self.merge()
        self.assert_foreign_kept(code, err, foreign, pushed, git(self.wt(), "rev-parse", "HEAD"))

    def test_rebased_branch_with_a_foreign_commit_on_origin_is_not_forced(self):
        pushed = self.origin_sha(f"refs/heads/{BRANCH}")
        foreign = self.foreign_commit()
        old, new = self.rebase_from(pushed)
        code, out, err = self.handoff()
        self.assert_foreign_kept(code, err, foreign, pushed, git(self.wt(), "rev-parse", "HEAD"))

    def rebase_from(self, pushed):
        git(self.wt(), "commit", "-q", "--amend", "-m", "feature reescrita")
        return pushed, git(self.wt(), "rev-parse", "HEAD")

    def test_job_without_a_recorded_pushed_sha_is_never_forced(self):
        job = self.job()
        job.pop("pushed_sha")
        self.store.save(job)
        old, new = self.rebase()
        code, out, err = self.handoff()
        self.assert_foreign_kept(code, err, old, None, git(self.wt(), "rev-parse", "HEAD"))
        self.assertNotIn("pushed_sha", self.job())

    @unittest.skipIf(os.name == "nt", "el hook pre-receive necesita un shell POSIX")
    def test_hook_rejection_of_the_leased_push_is_not_a_lease_rejection(self):
        old, new = self.rebase()
        hook = self.origin / "hooks" / "pre-receive"
        write(hook, "#!/bin/sh\necho 'rechazado por el hook' >&2\nexit 1\n")
        hook.chmod(0o755)
        code, out, err = self.handoff()
        self.assertEqual(code, 1, out)
        self.assertEqual(self.origin_sha(f"refs/heads/{BRANCH}"), old)
        self.assertEqual(self.job()["stage"], "needs-human")
        self.assertEqual(self.events_named("push_lease_rejected"), [])
        self.assertEqual(self.events_named("force_push"), [])
        self.assertIn("rechazado por el hook", err)
        self.assertEqual(self.job()["pushed_sha"], old)

    def test_rebase_over_the_spines_own_push_records_the_new_sha(self):
        old, new = self.rebase()
        self.assertEqual(self.job()["pushed_sha"], old)
        self.ok("handoff", JID)
        self.assertEqual(self.job()["pushed_sha"], self.job()["spine_commit"])  # J2
        self.assertNotEqual(self.job()["pushed_sha"], new)
        self.assert_only_leased_force(BRANCH, old)

    def test_fast_forward_push_stays_plain(self):
        self.commit_in_wt("src/otro_feature.py", "z = 3\n")
        code, out, err = self.handoff()
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(self.origin_sha(f"refs/heads/{BRANCH}"),
                         git(self.wt(), "rev-parse", "HEAD"))
        self.assertEqual(self.pushes(),
                         [["push", "origin", f"refs/heads/{BRANCH}:refs/heads/{BRANCH}"]])
        self.assertEqual(self.events_named("force_push"), [])
        self.assert_never_forced()

    def test_missing_remote_branch_is_a_plain_push(self):
        git(self.origin, "update-ref", "-d", f"refs/heads/{BRANCH}")
        flow._push(self.wt(), BRANCH, self.cfg, job=self.job(), jobs=self.store)
        self.assertEqual(self.pushes(),
                         [["push", "origin", f"refs/heads/{BRANCH}:refs/heads/{BRANCH}"]])
        self.assertEqual(self.events_named("force_push"), [])
        self.assert_never_forced()

    def test_integration_and_forbidden_branches_are_never_pushed_or_forced(self):
        for branch in ("develop", "main", "master"):
            with self.subTest(branch=branch):
                before = len(self.git_calls)
                with self.assertRaises(flow.branches.BranchRefused):
                    flow._push(self.wt(), branch, self.cfg, job=self.job(), jobs=self.store)
                self.assertEqual([c for c in self.git_calls[before:] if c[0] == "push"], [])
        self.assertEqual(self.events_named("force_push"), [])

    def test_another_atta_branch_keeps_the_plain_push_and_is_rejected_when_diverged(self):
        other = "atta/99-otra"
        git(self.wt(), "push", "-q", "origin", f"HEAD:refs/heads/{other}")
        remote = self.origin_sha(f"refs/heads/{other}")
        git(self.wt(), "commit", "-q", "--amend", "-m", "reescrita")
        git(self.wt(), "branch", "-f", other, "HEAD")
        with self.assertRaises(flow.FlowError):
            flow._push(self.wt(), other, self.cfg, job=self.job(), jobs=self.store)
        self.assertEqual(self.origin_sha(f"refs/heads/{other}"), remote)
        self.assertEqual(self.pushes(),
                         [["push", "origin", f"refs/heads/{other}:refs/heads/{other}"]])
        self.assertEqual(self.events_named("force_push"), [])
        self.assert_never_forced()

    def test_publish_never_uses_the_lease(self):
        self.rebase()
        self.set_job(stage="build")
        code, out, err = self.run_cmd("publish", JID)
        self.assertEqual(code, 2, out)
        self.assertEqual([c for c in self.pushes() if len(c) > 3], [])
        self.assertEqual(self.events_named("force_push"), [])


class HandoffRecoveryTests(HandoffBase):
    """L31 (c): `atta handoff` retakes a needs-human job that a handoff escalated, when the
    approval still holds and nothing changed since the Filtro."""

    def setUp(self):
        super().setUp()
        st = self.state()
        st["fail"] = {"pr ready": "boom"}
        self.write_state(st)
        code, out, err = self.handoff()
        self.assertEqual(code, 1, err)
        st = self.state()
        st.pop("fail")
        self.write_state(st)
        self.sha = self.gated_sha()
        self.dir = self.store.job_dir(JID)
        self.assertEqual(self.stages()[-1], ("approve", "needs-human"))
        self.assertTrue((self.dir / "decision-1.md").exists())

    def snapshot(self):
        return [(self.dir / name).read_bytes() for name in ("job.json", "events.jsonl")]

    def assert_recovered(self, code, out, err):
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(out, "La Reina retoma el handoff del PR #101: la aprobación sigue "
                              "vigente y nada cambió desde el Filtro.\n" + READY + "\n")
        self.assertEqual(self.job()["stage"], "awaiting-merge")
        self.assertEqual(self.stages()[-1], ("needs-human", "awaiting-merge"))
        self.assertFalse(self.state()["prs"][0]["isDraft"])
        self.assertEqual(self.pr_comments()[-1], HANDOFF_COMMENT)
        self.assertEqual(self.labels(), ["atta", "by:@autora", NEEDS_REVIEW])
        self.assertIn(["issue", "edit", "12", "--remove-label", "atta:needs-human"],
                      self.gh_calls())
        self.assertEqual(self.gh_by("pr", "merge"), [])
        self.assertEqual(self.handoff_md(), f"HANDOFF: READY\nCOMMIT: {self.sha}\nPR: #101\n\n"
                                            f"## Summary\n\n{READY}\n")
        self.assertEqual(self.origin_sha(f"refs/heads/{BRANCH}"), self.sha)
        self.assert_never_forced()
        # From here it is a normal awaiting-merge job.
        self.assertEqual(self.merge(), (0, "El PR #101 sigue esperando tu revisión.\n", ""))

    def test_retakes_a_handoff_escalation(self):
        self.assertEqual(self.handoff_md(), "HANDOFF: FAIL\n\n## Summary\n\n"
                                            "gh pr ready falló: boom\n")
        self.assert_recovered(*self.handoff())
        self.assertEqual(len(self.gh_by("pr", "ready")), 2)

    def test_retakes_the_exact_l31_state(self):
        # L31 ran before handoff.md existed: PR already ready, label failed, merge.md FAIL.
        (self.dir / "handoff.md").unlink()
        self.set_pr(isDraft=False)
        readies = len(self.gh_by("pr", "ready"))
        self.assert_recovered(*self.handoff())
        self.assertEqual(len(self.gh_by("pr", "ready")), readies)

    def test_failed_non_essential_steps_still_retake_with_warnings(self):
        st = self.state()
        st["fail"] = {"pr comment": "boom"}
        self.write_state(st)
        code, out, err = self.handoff()
        self.assertEqual((code, err), (0, "Aviso: No se pudo comentar en el PR #101: gh pr "
                                          "comment falló: boom\n"), out)
        self.assertEqual(self.job()["stage"], "awaiting-merge")

    def assert_refused(self, reason):
        before = self.snapshot()
        calls = len(self.gh_calls())
        git_calls = len(self.git_calls)
        code, out, err = self.handoff()
        self.assertEqual((code, out, err), (2, "", reason + "\n"))
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.job()["stage"], "needs-human")
        new = self.gh_calls()[calls:]
        self.assertTrue(all(c[:2] == ["pr", "view"] for c in new), new)
        self.assertFalse([c for c in self.git_calls[git_calls:] if c and c[0] == "push"])
        self.assertIn("atta:needs-human", self.labels())
        self.assertNotIn(NEEDS_REVIEW, self.labels())
        self.assertTrue(self.handoff_md().startswith("HANDOFF: FAIL\n"))

    def test_refused_when_head_moved(self):
        head = self.commit_in_wt("src/otro.py", "z = 3\n")
        self.assert_refused(f"El worktree de {JID} cambió desde el Filtro (HEAD {head}, Filtro "
                            f"{self.sha}); no se retoma el handoff.")

    def test_refused_when_pr_closed(self):
        self.set_pr(state="CLOSED")
        self.assert_refused("El PR #101 no está abierto (CLOSED); no se retoma el handoff.")

    def test_refused_when_pr_base_is_not_develop(self):
        self.set_pr(baseRefName="main")
        self.assert_refused(BASE_MAIN)

    def test_refused_when_last_decision_is_not_approve(self):
        write(self.dir / "decision-1.md", "ESCALATE\n\n## Summary\n\nNo.\n")
        self.assert_refused(f"La última decisión archivada de {JID} (decision-1.md) no es "
                            "APPROVE; hace falta una aprobación nueva.")

    def test_refused_when_last_decision_predates_approve(self):
        os.utime(self.dir / "decision-1.md", (0, 0))
        self.assert_refused(f"La última decisión archivada de {JID} (decision-1.md) es "
                            "anterior a la entrada en approve; hace falta una aprobación nueva.")

    def test_refused_when_the_latest_archived_decision_is_not_approve(self):
        # The highest k is the latest one.
        write(self.dir / "decision-2.md", "ESCALATE\n\n## Summary\n\nNo.\n")
        self.assert_refused(f"La última decisión archivada de {JID} (decision-2.md) no es "
                            "APPROVE; hace falta una aprobación nueva.")


class AwaitingMergeTests(HandoffBase):
    """S13: `atta merge` on awaiting-merge detects the human merge and closes the loop."""

    def setUp(self):
        super().setUp()
        code, out, err = self.handoff()
        self.assertEqual((code, err), (0, ""), out)
        self.sha = self.gated_sha()
        self.gh_n, self.git_n = len(self.gh_calls()), len(self.git_calls)
        self.develop = self.origin_sha("develop")
        self.main = self.origin_sha("main")

    def new_gh_calls(self):
        return self.gh_calls()[self.gh_n:]

    def test_open_pr_keeps_waiting_without_changes(self):
        job_json = (self.store.job_dir(JID) / "job.json").read_bytes()
        code, out, err = self.merge()
        self.assertEqual((code, out, err), (0, "El PR #101 sigue esperando tu revisión.\n", ""))
        self.assertEqual((self.store.job_dir(JID) / "job.json").read_bytes(), job_json)
        self.assertEqual([c[:2] for c in self.new_gh_calls()], [["pr", "view"]])
        self.assertEqual(self.git_calls[self.git_n:], [])
        self.assertFalse((self.store.job_dir(JID) / "merge.md").exists())

    def test_human_merge_into_develop_closes_the_loop_like_a_self_merge(self):
        self.set_pr(state="MERGED", headRefOid=self.sha)
        code, out, err = self.merge()
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(out, f"El PR #101 ya está mergeado en develop; la Reina cierra el ciclo "
                              f"de {JID}.\nEl PR #101 quedó integrado en develop.\n")
        self.assertEqual(self.merge_md(), f"MERGE: DONE\nCOMMIT: {self.sha}\n\n## Summary\n\n"
                                          "El PR #101 quedó integrado en develop.\n")
        self.assertEqual(self.job()["stage"], "merged")
        self.assertEqual(self.stages()[-1], ("awaiting-merge", "merged"))
        # Atta never merged; it closes the issue, drops both labels and the branches.
        self.assertEqual(self.gh_by("pr", "merge"), [])
        calls = self.new_gh_calls()
        comment = ["issue", "comment", "12", "--body-file", "-"]
        close = ["issue", "close", "12", "--reason", "completed"]
        self.assertLess(calls.index(comment), calls.index(close))
        self.assertIn({"on": "issue", "number": "12", "body": HUMAN_CLOSING},
                      self.state()["comments"])
        it = self.state()["issues"]["12"]
        self.assertEqual((it["state"], it["state_reason"]), ("CLOSED", "completed"))
        self.assertEqual(self.labels(), ["by:@autora"])  # the author label stays
        self.assertIn(["issue", "edit", "12", "--remove-label", "atta"], calls)
        self.assertIn(["issue", "edit", "12", "--remove-label", NEEDS_REVIEW], calls)
        self.assertIn(["push", "origin", "--delete", f"refs/heads/{BRANCH}"], self.git_calls)
        refs = git(self.origin, "for-each-ref", "--format=%(refname)", "refs/heads").split()
        self.assertEqual(sorted(refs), ["refs/heads/develop", "refs/heads/main"])
        self.assertFalse(self.wt().exists())
        self.assertEqual(git(self.root, "for-each-ref", "--format=%(refname)",
                             f"refs/heads/{BRANCH}"), "")
        self.assertEqual(self.origin_sha("main"), self.main)
        self.assert_never_forced()
        # Running it again is a no-op.
        self.assertEqual(self.merge(), (0, f"El job {JID} ya está mergeado: nada que hacer.\n",
                                        ""))

    def test_human_merge_writes_no_lessons_in_the_main_checkout(self):
        # J2: the lessons travel in the PR the person merged; nothing is harvested untracked here.
        self.set_pr(state="MERGED", headRefOid=self.sha)
        code, out, err = self.merge()
        self.assertEqual((code, err), (0, ""), out)
        self.assertFalse((self.root / "atta" / "memory").exists())

    def test_human_merge_with_extra_commits_records_the_merged_sha(self):
        # The human may push fixes: Atta does not require the Filtro's sha, it records GitHub's.
        other = "a" * 40
        self.set_pr(state="MERGED", headRefOid=other)
        code, out, err = self.merge()
        warning = f"La rama local {BRANCH} ya no apunta al commit mergeado ({other}); la dejé."
        self.assertEqual((code, err), (0, f"Aviso: {warning}\n"), out)
        self.assertEqual(self.job()["stage"], "merged")
        self.assertTrue(self.merge_md().startswith(f"MERGE: DONE\nCOMMIT: {other}\n"))
        self.assertEqual(self.state()["issues"]["12"]["state"], "CLOSED")

    def assert_escalated(self, code, out, err, expected_code, reason):
        self.assertEqual((code, out, err), (expected_code, "", reason + "\n"))
        self.assertEqual(self.job()["stage"], "needs-human")
        self.assertEqual(self.stages()[-1], ("awaiting-merge", "needs-human"))
        self.assertTrue(self.merge_md().startswith("MERGE: FAIL\n"))
        self.assertIn(reason, self.merge_md())
        comments = self.pr_comments()
        self.assertEqual(len(comments), 2)
        self.assertIn(f"La Reina lo deja en tus manos: {reason}", comments[1])
        self.assertIn("atta:needs-human", self.labels())
        self.assertNotIn(NEEDS_REVIEW, self.labels())
        self.assertEqual(self.state()["issues"]["12"]["state"], "OPEN")
        self.assertEqual(self.gh_by("pr", "merge"), [])
        self.assertTrue(self.wt().is_dir())
        self.assertNotIn(["push", "origin", "--delete", f"refs/heads/{BRANCH}"], self.git_calls)
        self.assertEqual((self.origin_sha("develop"), self.origin_sha("main")),
                         (self.develop, self.main))
        self.assert_never_forced()

    # ---- F3.x (S2): GitHub reports the PR in conflict with the integration branch

    def test_conflicting_pr_names_the_conflicting_files_without_touching_the_worktree(self):
        # The awaiting-merge path names the files behind GitHub's CONFLICTING with a trial
        # merge that leaves the worktree, the branch and origin as they were.
        self.push_to_develop("src/feature.py", "x = 'develop'\n")
        head = git(self.wt(), "rev-parse", "HEAD")
        pushes_before = len(self.pushes())
        self.set_pr(mergeable="CONFLICTING")
        code, out, err = self.merge()
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(out, "El PR #101 está en conflicto con develop en GitHub, en "
                              "src/feature.py; la Cortadora lo resuelve.\n")
        job = self.job()
        self.assertEqual((job["stage"], job["sync_attempts"], job["total_rounds"]),
                         ("build", 1, 0))
        job_dir = self.store.job_dir(JID)
        self.assertEqual((job_dir / "feedback-1.md").read_text(encoding="utf-8"), (
            "# Conflicto al sincronizar con origin/develop\n\n"
            f"Atta no pudo integrar origin/develop en {BRANCH}: hay conflicto en\n\n"
            "- src/feature.py\n\n"
            "Qué hacer: en el worktree de la rama, corre `git fetch origin` y "
            "`git merge origin/develop` (merge, no rebase: la rama se empuja sin forzar), "
            "resuelve cada conflicto conservando los dos cambios (el de este job y el que ya "
            "está en develop), corre los tests, haz commit del merge y escribe build.md como "
            "siempre.\n"))
        events = [e for e in read_events(job_dir) if e.get("event") == "sync_conflict"]
        self.assertEqual([(e["files"], e["via"]) for e in events],
                         [(["src/feature.py"], "awaiting-merge")])
        self.assertEqual(git(self.wt(), "rev-parse", "HEAD"), head)
        self.assertEqual(git(self.wt(), "status", "--porcelain"), "")
        self.assertFalse((Path(git(self.wt(), "rev-parse", "--absolute-git-dir"))
                          / "MERGE_HEAD").exists())
        self.assertEqual(len(self.pushes()), pushes_before)
        self.assertEqual(self.gh_by("pr", "merge"), [])
        self.assert_never_forced()

    def test_conflicting_pr_goes_back_to_build_with_automatic_feedback(self):
        # No local conflict to name (origin/develop did not move): GitHub's report is the lead.
        head = git(self.wt(), "rev-parse", "HEAD")
        self.set_pr(mergeable="CONFLICTING")
        code, out, err = self.merge()
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(out, "El PR #101 está en conflicto con develop en GitHub; la Cortadora "
                              "lo resuelve.\n")
        job = self.job()
        self.assertEqual((job["stage"], job["sync_attempts"], job["total_rounds"]),
                         ("build", 1, 0))
        self.assertEqual(self.stages()[-1], ("awaiting-merge", "build"))
        job_dir = self.store.job_dir(JID)
        self.assertEqual((job_dir / "feedback-1.md").read_text(encoding="utf-8"), (
            "# Conflicto al sincronizar con origin/develop\n\n"
            "GitHub marca el PR #101 como CONFLICTING con origin/develop.\n\n"
            "Qué hacer: en el worktree de la rama, corre `git fetch origin` y "
            "`git merge origin/develop` (merge, no rebase: la rama se empuja sin forzar), "
            "resuelve cada conflicto conservando los dos cambios (el de este job y el que ya "
            "está en develop), corre los tests, haz commit del merge y escribe build.md como "
            "siempre.\n"))
        self.assertFalse((job_dir / "decision.md").exists())
        events = [e for e in read_events(job_dir) if e.get("event") == "sync_conflict"]
        self.assertEqual([(e["files"], e["via"]) for e in events], [([], "awaiting-merge")])
        self.assertNotIn(NEEDS_REVIEW, self.labels())
        self.assertNotIn("atta:needs-human", self.labels())
        self.assertEqual(git(self.wt(), "rev-parse", "HEAD"), head)
        self.assertEqual(git(self.wt(), "status", "--porcelain"), "")
        self.assertEqual([c[0] for c in self.git_calls[self.git_n:]], ["fetch", "merge-tree"])
        self.assertEqual(self.gh_by("pr", "merge"), [])
        self.assert_never_forced()

    def test_unknown_mergeability_keeps_waiting(self):
        job_json = (self.store.job_dir(JID) / "job.json").read_bytes()
        for value in ("UNKNOWN", "MERGEABLE", None):
            with self.subTest(mergeable=value):
                self.set_pr(mergeable=value)
                code, out, err = self.merge()
                self.assertEqual((code, out, err),
                                 (0, "El PR #101 sigue esperando tu revisión.\n", ""))
                self.assertEqual((self.store.job_dir(JID) / "job.json").read_bytes(), job_json)

    def test_conflicting_pr_with_sync_attempts_exhausted_goes_to_needs_human(self):
        self.set_job(sync_attempts=2)
        self.set_pr(mergeable="CONFLICTING")
        reason = ("El PR #101 está en conflicto con origin/develop en GitHub y ya no quedan "
                  "sincronizaciones: sync_attempts llegó a 3 de 3.")
        self.assert_escalated(*self.merge(), 1, reason)
        self.assertFalse(list(self.store.job_dir(JID).glob("feedback-*.md")))

    def test_conflicting_merged_pr_is_still_a_merge(self):
        self.set_pr(state="MERGED", headRefOid=self.sha, mergeable="CONFLICTING")
        code, out, err = self.merge()
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(self.job()["stage"], "merged")

    def test_closed_unmerged_pr_goes_to_needs_human(self):
        self.set_pr(state="CLOSED")
        reason = "El PR #101 está cerrado en GitHub sin merge; la Reina no lo reabre."
        self.assert_escalated(*self.merge(), 1, reason)

    def test_merge_into_main_goes_to_needs_human_with_the_branch_policy(self):
        self.set_pr(state="MERGED", baseRefName="main", headRefOid=self.sha)
        self.assert_escalated(*self.merge(), 2, BASE_MAIN)
        self.assertNotIn("main", [a for c in self.git_calls[self.git_n:] for a in c])



if __name__ == "__main__":
    unittest.main()


class NeedsHumanMergedTests(HandoffBase):
    """S5: a needs-human job whose PR a person already merged finishes as merged."""

    def setUp(self):
        super().setUp()
        code, out, err = self.handoff()
        self.assertEqual((code, err), (0, ""), out)
        self.sha = self.gated_sha()
        machine.advance(self.store, JID, "needs-human")
        self.gh_n = len(self.gh_calls())

    def events(self):
        return read_events(self.store.job_dir(JID))

    def test_merged_pr_finishes_the_job_like_a_human_merge(self):
        self.set_pr(state="MERGED", headRefOid=self.sha)
        code, out, err = self.merge()
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(out, f"El PR #101 ya está mergeado en develop; la Reina cierra el ciclo "
                              f"de {JID}.\nEl PR #101 quedó integrado en develop.\n")
        self.assertEqual(self.job()["stage"], "merged")
        self.assertEqual(self.stages()[-2:], [("awaiting-merge", "needs-human"),
                                              ("needs-human", "merged")])
        self.assertEqual(self.merge_md(), f"MERGE: DONE\nCOMMIT: {self.sha}\n\n## Summary\n\n"
                                          "El PR #101 quedó integrado en develop.\n")
        self.assertEqual(self.gh_by("pr", "merge"), [])
        self.assertEqual(self.state()["issues"]["12"]["state"], "CLOSED")
        self.assertEqual([c[:2] for c in self.gh_calls()[self.gh_n:]][0], ["pr", "view"])

    def test_open_pr_stays_in_needs_human_untouched(self):
        job_json = (self.store.job_dir(JID) / "job.json").read_bytes()
        events = self.events()
        code, out, err = self.merge()
        self.assertEqual(self.job()["stage"], "needs-human")
        self.assertEqual((self.store.job_dir(JID) / "job.json").read_bytes(), job_json)
        self.assertEqual(self.events(), events)
        self.assertFalse((self.store.job_dir(JID) / "merge.md").exists())
        self.assertEqual(self.gh_by("pr", "merge"), [])
        self.assertEqual([c[:2] for c in self.gh_calls()[self.gh_n:]], [["pr", "view"]])

    def test_closed_unmerged_pr_stays_in_needs_human(self):
        self.set_pr(state="CLOSED")
        events = self.events()
        self.merge()
        self.assertEqual(self.job()["stage"], "needs-human")
        self.assertEqual(self.events(), events)

    def test_open_pr_is_refused_cleanly_not_through_the_approve_check(self):
        """B1: `atta merge` on needs-human without a valid merged PR says so and touches nothing."""
        job_json = (self.store.job_dir(JID) / "job.json").read_bytes()
        code, out, err = self.merge()
        self.assertEqual(code, 2, (out, err))
        self.assertIn("needs-human", err)
        self.assertIn("no está fusionado", err)
        self.assertNotIn("APPROVE", err)
        self.assertNotIn("Transición ilegal", err)
        self.assertEqual((self.store.job_dir(JID) / "job.json").read_bytes(), job_json)

    def test_pr_merged_into_another_base_is_refused_cleanly(self):
        self.set_pr(state="MERGED", baseRefName="main", headRefOid=self.sha)
        job_json = (self.store.job_dir(JID) / "job.json").read_bytes()
        code, out, err = self.merge()
        self.assertEqual(code, 2, (out, err))
        self.assertIn("no está fusionado", err)
        self.assertEqual((self.store.job_dir(JID) / "job.json").read_bytes(), job_json)
        self.assertEqual(self.job()["stage"], "needs-human")

    def test_merged_pr_with_an_unreadable_head_sha_is_not_an_illegal_transition(self):
        self.set_pr(state="MERGED", headRefOid="nope")
        code, out, err = self.merge()
        self.assertEqual(code, 2, (out, err))
        self.assertNotIn("Transición ilegal", err)
        self.assertEqual(self.job()["stage"], "needs-human")
