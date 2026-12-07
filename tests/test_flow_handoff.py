"""Flujo con GitHub: reanudar merge, handoff y su sincronización.

Bases y ayudas en tests/flow_support.py."""

import json
from unittest import mock

import support  # noqa: F401
from atta.spine import config, flow, machine, store
from atta.spine.events import read_events
from flow_support import (
    BASE_MAIN,
    BRANCH,
    FAIL_CHECK,
    HANDOFF_COMMENT,
    HandoffBase,
    JID,
    MergeBase,
    NEEDS_REVIEW,
    NOT_FROM_HANDOFF,
    READY,
    REVIEW_STYLE,
    git,
    issue,
    write,
)


class ResumeMergeTests(MergeBase):
    """L22: `atta merge` on a job left in `merging` asks GitHub and finishes or resumes."""

    def interrupt(self, after_github_merge):
        """The process dies around `gh pr merge` (L22): before it or right after GitHub merged."""
        real = flow.github.merge_pr

        def killed(*a, **kw):
            if after_github_merge:
                real(*a, **kw)
            raise KeyboardInterrupt

        with mock.patch.object(flow.github, "merge_pr", side_effect=killed), \
                self.assertRaises(KeyboardInterrupt):
            self.merge()
        self.assertEqual(self.job()["stage"], "merging")
        self.assertFalse((self.store.job_dir(JID) / "merge.md").exists())
        self.assertEqual(self.state()["prs"][0]["state"],
                         "MERGED" if after_github_merge else "OPEN")
        self.gh_n, self.git_n = len(self.gh_calls()), len(self.git_calls)
        return self.gated_sha()

    def new_git_calls(self):
        return self.git_calls[self.git_n:]

    def test_l22_state_is_finished_with_every_post_merge_step(self):
        sha = self.interrupt(after_github_merge=True)
        self.assertEqual(self.state()["prs"][0]["headRefOid"], sha)
        report = self.store.job_dir(JID) / "round-1" / "merge-checks.md"
        mtime = report.stat().st_mtime_ns
        with mock.patch.object(flow.gate, "run_gate", side_effect=AssertionError("Filtro")):
            code, out, err = self.merge()
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(out, "El PR #101 ya está mergeado en GitHub con el commit que pasó "
                              f"el Filtro; la Reina termina el merge de {JID}.\n"
                              "La Reina integró el PR #101 en develop.\n")
        self.assertEqual(self.merge_md(), f"MERGE: DONE\nCOMMIT: {sha}\n\n## Summary\n\n"
                                          "La Reina integró el PR #101 en develop.\n")
        self.assertEqual(self.job()["stage"], "merged")
        self.assertEqual(self.stages()[-2:], [("approve", "merging"), ("merging", "merged")])
        # No second merge, no sync, no Filtro.
        self.assertEqual(len(self.gh_by("pr", "merge")), 1)
        self.assertNotIn(["fetch", "origin"], self.new_git_calls())
        self.assertEqual(report.stat().st_mtime_ns, mtime)
        self.assert_post_merge_done(sha)
        self.assert_never_forced()

    def test_resync_after_a_conflict_goes_back_to_build(self):
        # The job is in merging with no merge-checks.md for this stage: the resume re-syncs.
        machine.advance(self.store, JID, "merging")
        self.push_to_develop("src/feature.py", "x = 'develop'\n")
        code, out, err = self.merge()
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual((self.job()["stage"], self.job()["sync_attempts"]), ("build", 1))
        self.assertEqual(self.stages()[-1], ("merging", "build"))
        self.assertTrue((self.store.job_dir(JID) / "feedback-1.md").exists())
        self.assert_never_forced()

    def test_second_run_after_resuming_is_a_no_op(self):
        self.interrupt(after_github_merge=True)
        self.assertEqual(self.merge()[0], 0)
        before = self.merge_md()
        gh_n, git_n = len(self.gh_calls()), len(self.git_calls)
        code, out, err = self.merge()
        self.assertEqual((code, out, err),
                         (0, f"El job {JID} ya está mergeado: nada que hacer.\n", ""))
        self.assertEqual((len(self.gh_calls()), len(self.git_calls)), (gh_n, git_n))
        self.assertEqual(self.merge_md(), before)

    def assert_single_failure(self, warning, *, gh_fail=None, git_fail=None):
        sha = self.interrupt(after_github_merge=True)
        if gh_fail:
            st = self.state()
            st["fail"] = gh_fail
            self.write_state(st)
        real = flow.git

        def failing(cwd, *args, **kw):
            if git_fail and args[:len(git_fail[0])] == git_fail[0]:
                self.git_calls.append(list(args))
                raise git_fail[1]
            return real(cwd, *args, **kw)

        with mock.patch.object(flow, "git", side_effect=failing):
            code, out, err = self.merge()
        self.assertEqual((code, err), (0, f"Aviso: {warning}\n"), out)
        self.assertEqual(self.job()["stage"], "merged")
        self.assertEqual(self.merge_md(), f"MERGE: DONE\nCOMMIT: {sha}\n\n## Summary\n\n"
                                          "La Reina integró el PR #101 en develop.\n\n"
                                          f"## Avisos\n\n- {warning}\n")
        return sha

    def test_failed_closing_comment_alone_is_a_warning(self):
        self.assert_single_failure("No se pudo comentar el cierre en el issue #12: gh issue "
                                   "comment falló: boom", gh_fail={"issue comment": "boom"})
        self.assertEqual(self.state()["issues"]["12"]["state"], "CLOSED")
        self.assertFalse(self.wt().exists())

    def test_failed_issue_close_alone_is_a_warning(self):
        self.assert_single_failure("No se pudo cerrar el issue #12: gh issue close falló: boom",
                                   gh_fail={"issue close": "boom"})
        self.assertEqual(self.state()["issues"]["12"]["state"], "OPEN")
        self.assertEqual(self.state()["issues"]["12"]["labels"],
                         [{"name": "by:@autora"}])  # the author label stays
        self.assertFalse(self.wt().exists())

    def test_failed_label_removal_alone_is_a_warning(self):
        self.assert_single_failure("No se pudo quitar la label atta del issue #12: gh issue "
                                   "edit falló: boom", gh_fail={"issue edit": "boom"})
        self.assertEqual(self.state()["issues"]["12"]["state"], "CLOSED")
        self.assertFalse(self.wt().exists())

    def test_failed_remote_branch_deletion_alone_is_a_warning(self):
        self.assert_single_failure(
            f"No se pudo borrar la rama remota {BRANCH}: git push falló: remoto caído",
            git_fail=(("push", "origin", "--delete"), flow.FlowError("git push falló: remoto "
                                                                     "caído")))
        self.assertFalse(self.wt().exists())
        self.assertEqual(self.state()["issues"]["12"]["state"], "CLOSED")

    def test_failed_worktree_removal_alone_is_a_warning(self):
        # Windows: a process with its cwd inside the worktree makes `git worktree remove` fail.
        self.assert_single_failure(
            f"No se pudo quitar el worktree {self.wt()}: git worktree falló: Permission denied",
            git_fail=(("worktree", "remove"), flow.FlowError("git worktree falló: Permission "
                                                              "denied")))
        self.assertTrue(self.wt().is_dir())
        refs = git(self.origin, "for-each-ref", "--format=%(refname)", "refs/heads").split()
        self.assertEqual(sorted(refs), ["refs/heads/develop", "refs/heads/main"])

    def test_failed_local_branch_deletion_alone_is_a_warning(self):
        self.assert_single_failure(
            f"No se pudo borrar la rama local {BRANCH}: git branch falló: en uso",
            git_fail=(("branch", "-D"), flow.FlowError("git branch falló: en uso")))
        self.assertFalse(self.wt().exists())

    def test_remote_branch_already_deleted_by_github_is_not_a_warning(self):
        self.interrupt(after_github_merge=True)
        git(self.origin, "update-ref", "-d", f"refs/heads/{BRANCH}")
        code, out, err = self.merge()
        self.assertEqual((code, err), (0, ""), out)
        self.assertNotIn("## Avisos", self.merge_md())
        self.assertEqual(self.job()["stage"], "merged")

    def test_missing_worktree_still_deletes_the_local_branch(self):
        sha = self.interrupt(after_github_merge=True)
        git(self.root, "worktree", "remove", str(self.wt()))
        code, out, err = self.merge()
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(git(self.root, "for-each-ref", "--format=%(refname)",
                             f"refs/heads/{BRANCH}"), "")
        self.assertTrue(self.merge_md().startswith(f"MERGE: DONE\nCOMMIT: {sha}\n"))

    def test_open_pr_resumes_from_the_merge_step_without_resyncing(self):
        sha = self.interrupt(after_github_merge=False)
        report = self.store.job_dir(JID) / "round-1" / "merge-checks.md"
        mtime = report.stat().st_mtime_ns
        with mock.patch.object(flow.gate, "run_gate", side_effect=AssertionError("Filtro")):
            code, out, err = self.merge()
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(out, f"El PR #101 sigue abierto; la Reina retoma el merge de {JID} con "
                              "el commit que pasó el Filtro.\n"
                              "La Reina integró el PR #101 en develop.\n")
        self.assertEqual(self.gh_by("pr", "merge"),
                         [["pr", "merge", "101", "--merge", "--match-head-commit", sha]])
        self.assertNotIn(["fetch", "origin"], self.new_git_calls())
        self.assertFalse(any(c[:1] == ["merge"] for c in self.new_git_calls()))
        self.assertEqual(report.stat().st_mtime_ns, mtime)
        self.assertEqual(self.job()["stage"], "merged")
        self.assertEqual(self.job()["sync_attempts"], 1)
        self.assertTrue(self.merge_md().startswith(f"MERGE: DONE\nCOMMIT: {sha}\n"))
        self.assert_post_merge_done(sha)
        self.assert_never_forced()

    def test_open_pr_with_a_moved_head_resyncs_and_reruns_the_filtro(self):
        old = self.interrupt(after_github_merge=False)
        new = self.commit_in_wt("src/otra.py", "z = 3\n")
        code, out, err = self.merge()
        self.assertEqual((code, err), (0, ""), out)
        self.assertTrue(out.startswith("El PR #101 sigue abierto, pero la rama cambió desde el "
                                       f"Filtro; la Reina vuelve a sincronizar {JID}.\n"), out)
        self.assertNotEqual(old, new)
        self.assertEqual(self.gated_sha(), new)
        self.assertIn(["fetch", "origin"], self.new_git_calls())
        self.assertEqual(self.gh_by("pr", "merge"),
                         [["pr", "merge", "101", "--merge", "--match-head-commit", new]])
        self.assertTrue(self.merge_md().startswith(f"MERGE: DONE\nCOMMIT: {new}\n"))
        self.assertEqual(self.job()["stage"], "merged")

    def test_closed_unmerged_pr_goes_to_needs_human(self):
        self.interrupt(after_github_merge=False)
        self.set_pr(state="CLOSED")
        code, out, err = self.merge()
        reason = "El PR #101 está cerrado en GitHub sin merge; la Reina no lo reabre."
        self.assertEqual((code, out, err), (1, "", reason + "\n"))
        self.assert_needs_human(reason)
        self.assertEqual(self.stages()[-1], ("merging", "needs-human"))
        self.assertTrue(self.wt().is_dir())

    def test_merged_with_another_sha_goes_to_needs_human(self):
        sha = self.interrupt(after_github_merge=False)
        other = "f" * 40
        self.set_pr(state="MERGED", headRefOid=other)
        code, out, err = self.merge()
        reason = (f"El PR #101 ya está mergeado en GitHub, pero con el commit {other}, no con el "
                  f"que pasó el Filtro ({sha}); revísalo.")
        self.assertEqual((code, out, err), (1, "", reason + "\n"))
        self.assert_needs_human(reason)
        self.assertEqual(self.state()["issues"]["12"]["state"], "OPEN")
        self.assertTrue(self.wt().is_dir())

    def test_merged_without_a_merge_checks_report_goes_to_needs_human(self):
        sha = self.interrupt(after_github_merge=True)
        (self.store.job_dir(JID) / "round-1" / "merge-checks.md").unlink()
        code, out, err = self.merge()
        reason = (f"El PR #101 ya está mergeado en GitHub con el commit {sha}, pero no hay un "
                  "merge-checks.md con PASS de este merge para comprobarlo; revísalo.")
        self.assertEqual((code, out, err), (1, "", reason + "\n"))
        self.assertEqual(self.job()["stage"], "needs-human")
        self.assertTrue(self.merge_md().startswith("MERGE: FAIL\n"))
        self.assertEqual(self.state()["issues"]["12"]["state"], "OPEN")


class HandoffTests(HandoffBase):
    """S13: above auto_merge_up_to the Reina leaves the PR ready and a person merges it."""

    def test_handoff_syncs_gates_pushes_readies_comments_labels_and_waits(self):
        self.push_to_develop("src/otro.py", "y = 2\n")
        code, out, err = self.handoff()
        self.assertEqual((code, err), (0, ""), out)
        sha = self.gated_sha()
        # The reviewer sees exactly what will land: develop synced in, Filtro passed, pushed.
        self.assertEqual(self.origin_sha(f"refs/heads/{BRANCH}"), sha)
        git(self.root, "merge-base", "--is-ancestor", self.origin_sha("develop"), sha)
        self.assertIn(["push", "origin", f"refs/heads/{BRANCH}:refs/heads/{BRANCH}"],
                      self.pushes())
        self.assertEqual(self.gh_by("pr", "merge"), [])
        self.assertEqual(self.gh_by("pr", "ready"), [["pr", "ready", "101"]])
        self.assertFalse(self.state()["prs"][0]["isDraft"])
        self.assertEqual(self.pr_comments(), [HANDOFF_COMMENT])
        self.assertEqual(self.labels(), ["atta", "by:@autora", NEEDS_REVIEW])
        self.assertIn(["issue", "edit", "12", "--add-label", NEEDS_REVIEW], self.gh_calls())
        self.assertEqual(self.job()["stage"], "awaiting-merge")
        self.assertEqual(self.stages()[-1], ("approve", "awaiting-merge"))
        self.assertEqual(out, "La Reina aprobó el PR #101 (APPROVE).\n"
                              "El PR #101 quedó listo para tu revisión (riesgo medio): revísalo "
                              "y mergéalo en develop. https://github.com/o/r/pull/101\n")
        self.assertEqual(self.state()["issues"]["12"]["state"], "OPEN")
        self.assertTrue(self.wt().is_dir())
        self.assertFalse((self.store.job_dir(JID) / "merge.md").exists())
        self.assertEqual(self.handoff_md(), f"HANDOFF: READY\nCOMMIT: {sha}\nPR: #101\n\n"
                                            f"## Summary\n\n{READY}\n")
        self.assert_never_forced()

    def test_handoff_uses_effective_risk_and_records_the_escalation(self):
        # S4: the Filtro raised the risk; the handoff says so and uses the effective risk.
        line = "El Filtro subió el riesgo a alto: migrations/0003.sql (datos)."
        self.set_job(risk_effective="high", risk_escalation=line)
        code, out, err = self.handoff()
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn(f"{line}\nEl PR #101 quedó listo para tu revisión (riesgo alto)", out)
        self.assertEqual(len(self.pr_comments()), 1)
        self.assertIn("(riesgo alto)", self.pr_comments()[0])
        self.assertIn(line, self.pr_comments()[0])
        self.assertIn("(riesgo alto)", self.handoff_md())

    def test_l31_missing_review_label_is_created_and_the_job_waits(self):
        # L31: the sandbox predates T13, so atta:needs-review did not exist and the handoff
        # escalated to needs-human. Now the label is created and the add retried once.
        self.repo_labels("atta", "atta:needs-info", "atta:needs-human")
        code, out, err = self.handoff()
        self.assertEqual((code, err), (0, ""), out)
        add = ["issue", "edit", "12", "--add-label", NEEDS_REVIEW]
        self.assertEqual(self.gh_by("label", "create"),
                         [["label", "create", NEEDS_REVIEW, *REVIEW_STYLE]])
        self.assertEqual(self.gh_by("issue", "edit")[1:], [add, add])  # [0]: start's author label
        self.assertEqual(self.labels(), ["atta", "by:@autora", NEEDS_REVIEW])
        self.assertEqual(self.job()["stage"], "awaiting-merge")
        self.assertEqual(self.stages()[-1], ("approve", "awaiting-merge"))
        self.assertTrue((self.store.job_dir(JID) / "decision.md").exists())
        self.assertFalse((self.store.job_dir(JID) / "merge.md").exists())
        self.assertEqual(self.handoff_md(), f"HANDOFF: READY\nCOMMIT: {self.gated_sha()}\n"
                                            f"PR: #101\n\n## Summary\n\n{READY}\n")

    def test_label_that_cannot_be_created_is_only_a_warning(self):
        self.repo_labels("atta", "atta:needs-human",
                         fail={"label create": "HTTP 403: Resource not accessible by integration"})
        code, out, err = self.handoff()
        warning = ("No se pudo poner la label atta:needs-review en el issue #12: La label "
                   "atta:needs-review no existe en el repositorio y no se pudo crear: gh label "
                   "create falló: HTTP 403: Resource not accessible by integration")
        self.assertEqual((code, err), (0, f"Aviso: {warning}\n"), out)
        self.assertTrue(out.endswith(READY + "\n"), out)
        self.assertEqual(self.job()["stage"], "awaiting-merge")
        self.assertEqual(self.labels(), ["atta", "by:@autora"])
        self.assertEqual(self.pr_comments(), [HANDOFF_COMMENT])
        self.assertFalse((self.store.job_dir(JID) / "merge.md").exists())
        self.assertEqual(self.handoff_md(), f"HANDOFF: READY\nCOMMIT: {self.gated_sha()}\n"
                                            f"PR: #101\n\n## Summary\n\n{READY}\n\n"
                                            f"## Avisos\n\n- {warning}\n")

    def test_failed_comment_is_only_a_warning(self):
        st = self.state()
        st["fail"] = {"pr comment": "boom"}
        self.write_state(st)
        code, out, err = self.handoff()
        warning = "No se pudo comentar en el PR #101: gh pr comment falló: boom"
        self.assertEqual((code, err), (0, f"Aviso: {warning}\n"), out)
        self.assertEqual(self.job()["stage"], "awaiting-merge")
        self.assertEqual(self.pr_comments(), [])
        self.assertEqual(self.labels(), ["atta", "by:@autora", NEEDS_REVIEW])
        self.assertIn(f"## Avisos\n\n- {warning}\n", self.handoff_md())

    def test_escalation_creates_a_missing_needs_human_label(self):
        self.repo_labels("atta", fail={"pr ready": "boom"})
        code, out, err = self.handoff()
        self.assertEqual((code, err), (1, "gh pr ready falló: boom\n"))
        self.assert_needs_human("gh pr ready falló: boom")
        self.assertEqual(self.gh_by("label", "create"), [
            ["label", "create", "atta:needs-human", "--color", "d93f0b", "--description",
             "Atta: necesita una decisión humana", "--force"]])

    def test_merge_escalation_is_not_retaken_by_handoff(self):
        # L31 (c): only a needs-human that a handoff caused can be retaken by handoff.
        st = self.state()
        st["fail"] = {"pr ready": "boom"}
        self.write_state(st)
        self.assertEqual(self.merge()[0], 1)
        self.assertEqual(self.stages()[-1], ("merging", "needs-human"))
        st = self.state()
        st.pop("fail")
        self.write_state(st)
        calls = len(self.gh_calls())
        code, out, err = self.handoff()
        self.assertEqual((code, out, err), (2, "", NOT_FROM_HANDOFF + "\n"))
        self.assertEqual(self.job()["stage"], "needs-human")
        self.assertEqual(len(self.gh_calls()), calls)

    def test_handoff_label_from_config(self):
        cfg = config.with_defaults({"labels": {"needs_review": "revisar"}})
        code, out, err = self.handoff(cfg)
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(self.labels(), ["atta", "by:@autora", "revisar"])

    def test_failed_filtro_goes_to_needs_human_without_readying_the_pr(self):
        write(self.root / "atta" / "checks.json", json.dumps({"checks": [FAIL_CHECK]}))
        pushes_before = len(self.pushes())
        code, out, err = self.handoff()
        reason = "El Filtro no pasó: falló `tests` (exit 3)."
        self.assertEqual((code, err), (1, reason + "\n"))
        self.assert_needs_human(reason)
        self.assertEqual(self.stages()[-1], ("approve", "needs-human"))
        self.assertEqual(len(self.pushes()), pushes_before)
        self.assertEqual(self.gh_by("pr", "ready"), [])
        self.assertNotIn(NEEDS_REVIEW, self.labels())

    def test_failed_gh_step_goes_to_needs_human(self):
        st = self.state()
        st["fail"] = {"pr ready": "boom"}
        self.write_state(st)
        code, out, err = self.handoff()
        reason = "gh pr ready falló: boom"
        self.assertEqual((code, err), (1, reason + "\n"))
        self.assert_needs_human(reason)
        self.assertNotIn(NEEDS_REVIEW, self.labels())
        self.assertEqual(self.handoff_md(), f"HANDOFF: FAIL\n\n## Summary\n\n{reason}\n")

    def test_pr_base_main_is_refused_and_goes_to_needs_human(self):
        self.set_pr(baseRefName="main")
        code, out, err = self.handoff()
        self.assertEqual((code, err), (2, BASE_MAIN + "\n"))
        self.assert_needs_human(BASE_MAIN)

    def test_handoff_is_refused_outside_approve_without_side_effects(self):
        machine.advance(self.store, JID, "needs-human")
        before = (self.store.job_dir(JID) / "job.json").read_bytes()
        calls = len(self.gh_calls())
        code, out, err = self.handoff()
        self.assertEqual((code, out, err), (2, "", NOT_FROM_HANDOFF + "\n"))
        self.assertEqual((self.store.job_dir(JID) / "job.json").read_bytes(), before)
        self.assertEqual(len(self.gh_calls()), calls)

    def test_handoff_needs_a_fresh_approve(self):
        write(self.store.job_dir(JID) / "decision.md", "ESCALATE\n\n## Summary\n\nNo.\n")
        code, out, err = self.handoff()
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, f"La Reina no aprobó {JID}: decision.md debe empezar con APPROVE.\n")
        self.assertEqual(self.job()["stage"], "approve")
        self.assertEqual(self.gh_by("pr", "ready"), [])

    def test_second_handoff_is_a_no_op(self):
        self.assertEqual(self.handoff()[0], 0)
        calls = len(self.gh_calls())
        code, out, err = self.handoff()
        self.assertEqual((code, out, err),
                         (0, f"El job {JID} ya espera tu merge en el PR #101.\n", ""))
        self.assertEqual(len(self.gh_calls()), calls)

    def test_merge_on_approve_still_merges_by_itself(self):
        # PRESERVE: `atta merge` from approve is today's self-merge, untouched by S13.
        code, out, err = self.merge()
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(self.job()["stage"], "merged")
        self.assertEqual(len(self.gh_by("pr", "merge")), 1)
        self.assertNotIn(["issue", "edit", "12", "--remove-label", NEEDS_REVIEW],
                         self.gh_calls())


class HandoffSyncTests(HandoffBase):
    """F3.x: the sync of a handoff compares the job diff and sends conflicts to the Cortadora."""

    def events_named(self, name):
        return [e for e in read_events(self.store.job_dir(JID)) if e.get("event") == name]

    def feedback_files(self):
        return sorted(p.name for p in self.store.job_dir(JID).glob("feedback-*.md"))

    def test_changed_job_diff_goes_back_to_review_and_counts_an_attempt(self):
        self.commit_in_wt("src/app.py", "print('hola')\nprint('job')\n")
        self.push_to_develop("src/app.py", "print('dev')\nprint('hola')\n")
        code, out, err = self.handoff()
        self.assertEqual((code, err), (0, ""), out)
        job = self.job()
        self.assertEqual((job["stage"], job["sync_attempts"]), ("review", 1))
        self.assertEqual(self.stages(), [("intake", "spec"), ("spec", "build"),
                                         ("build", "gate"), ("gate", "review"),
                                         ("review", "approve"), ("approve", "review")])
        self.assertFalse((self.store.job_dir(JID) / "decision.md").exists())
        self.assertEqual([e["via"] for e in self.events_named("sync_diff")], ["handoff"])
        self.assertEqual(self.origin_sha(f"refs/heads/{BRANCH}"),
                         git(self.wt(), "rev-parse", "HEAD"))
        self.assertEqual(self.gh_by("pr", "ready"), [])
        self.assertFalse((self.store.job_dir(JID) / "handoff.md").exists())
        self.assert_never_forced()

    def test_conflict_goes_back_to_build_with_feedback(self):
        self.push_to_develop("src/feature.py", "x = 'develop'\n")
        code, out, err = self.handoff()
        self.assertEqual((code, err), (0, ""), out)
        job = self.job()
        self.assertEqual((job["stage"], job["sync_attempts"]), ("build", 1))
        self.assertEqual(self.stages()[-1], ("approve", "build"))
        self.assertEqual(self.feedback_files(), ["feedback-1.md"])
        self.assertIn("- src/feature.py\n", (self.store.job_dir(JID) / "feedback-1.md")
                      .read_text(encoding="utf-8"))
        self.assertEqual([e["via"] for e in self.events_named("sync_conflict")], ["handoff"])
        self.assertEqual(self.gh_by("pr", "ready"), [])
        self.assertEqual(git(self.wt(), "status", "--porcelain"), "")
        self.assert_never_forced()

    def test_conflict_with_sync_attempts_exhausted_goes_to_needs_human(self):
        self.set_job(sync_attempts=2)
        self.push_to_develop("src/feature.py", "x = 'develop'\n")
        code, out, err = self.handoff()
        reason = "Conflicto al sincronizar con origin/develop en src/feature.py."
        self.assertEqual((code, err), (1, reason + "\n"))
        self.assertEqual(self.job()["stage"], "needs-human")
        self.assertTrue(self.handoff_md().startswith("HANDOFF: FAIL\n"))
        self.assertIn(reason, self.handoff_md())
        self.assertEqual(self.feedback_files(), [])
        self.assert_never_forced()

    def test_clean_sync_with_unchanged_diff_hands_off_as_before(self):
        self.push_to_develop("src/otro.py", "y = 2\n")
        code, out, err = self.handoff()
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(self.job()["stage"], "awaiting-merge")
        self.assertEqual(self.job()["sync_attempts"], 0)
        self.assertEqual(self.events_named("sync_diff"), [])



if __name__ == "__main__":
    unittest.main()
