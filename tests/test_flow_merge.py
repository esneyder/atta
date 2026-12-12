"""Flujo con GitHub: merge seguro.

Bases y ayudas en tests/flow_support.py."""

import contextlib
import io
import json
import os
from pathlib import Path
from unittest import mock

import support  # noqa: F401
from atta.spine import config, flow, machine, store
from atta.spine.events import read_events
from atta.spine.timeutil import from_iso
from flow_support import (
    MARK,
    BASE_MAIN,
    BRANCH,
    FAIL_CHECK,
    FORK,
    JID,
    MergeBase,
    git,
    issue,
    write,
)


class MergeTests(MergeBase):

    def test_happy_path_syncs_gates_pushes_and_merges_exact_sha(self):
        self.push_to_develop("src/otro.py", "y = 2\n")
        code, out, err = self.merge()
        self.assertEqual((code, err), (0, ""), out)
        # T11: the worktree and atta/<id> are gone after the merge; the sha is the one gh merged
        # (tied to the Filtro by merge-checks.md below) and it reached origin.
        sha = self.gh_by("pr", "merge")[0][-1]
        git(self.origin, "cat-file", "-e", sha + "^{commit}")
        self.assertIn(["push", "origin", f"refs/heads/{BRANCH}:refs/heads/{BRANCH}"],
                      self.pushes())
        # The synced commit contains the new develop.
        git(self.root, "merge-base", "--is-ancestor", self.origin_sha("develop"), sha)
        self.assertEqual(self.gh_by("pr", "merge"),
                         [["pr", "merge", "101", "--merge", "--match-head-commit", sha]])
        calls = self.gh_calls()
        self.assertLess(calls.index(["pr", "ready", "101"]),
                        calls.index(["pr", "merge", "101", "--merge", "--match-head-commit", sha]))
        self.assertEqual(self.job()["stage"], "merged")
        self.assertEqual(self.stages()[-2:], [("approve", "merging"), ("merging", "merged")])
        self.assertIn("La Reina integró el PR #101 en develop.", out)
        report = (self.store.job_dir(JID) / "round-1" / "merge-checks.md").read_text(encoding="utf-8")
        self.assertTrue(report.startswith(f"GATE: PASS\nCOMMIT: {sha}\n"))
        self.assertTrue((self.store.job_dir(JID) / "merge.md").read_text(encoding="utf-8")
                        .startswith("MERGE: DONE\n"))
        self.assert_never_forced()

    def test_after_merge_closes_issue_drops_label_and_deletes_branches(self):
        # T11 (L20): GitHub does not close the issue on a non-default branch; Atta does.
        code, out, err = self.merge()
        self.assertEqual((code, err), (0, ""), out)
        sha = self.gh_by("pr", "merge")[0][-1]
        # T11 correction: the multi-line comment goes through stdin, then a plain close.
        self.assert_post_merge_done(sha)
        merge_md = (self.store.job_dir(JID) / "merge.md").read_text(encoding="utf-8")
        self.assertEqual(merge_md, f"MERGE: DONE\nCOMMIT: {sha}\n\n## Summary\n\n"
                                   "La Reina integró el PR #101 en develop.\n")
        self.assertEqual(out, "La Reina aprobó el PR #101 (APPROVE).\n"
                              "La Reina integró el PR #101 en develop.\n")
        self.assertEqual(self.job()["stage"], "merged")
        self.assert_never_forced()

    def test_unreadable_factory_id_after_the_merge_signs_without_it_and_warns(self):
        # D6 (m3): the merge already happened; a bad .factory must not turn it into an error.
        with mock.patch.object(flow.factory, "get_id", side_effect=PermissionError("denegado")):
            code, out, err = self.merge()
        self.assertEqual(code, 0, out)
        self.assertIn("Aviso: no pude leer el id de la fábrica (denegado): firmé sin él.\n", err)
        self.assertEqual(self.job()["stage"], "merged")
        closing = [c for c in self.state().get("comments", []) if c["on"] == "issue"][-1]
        self.assertTrue(closing["body"].startswith("<!-- atta -->\n"), closing["body"])

    # ---- T4b: the Cultivadora harvests the job once it is merged

    # M2 J2: lessons are one file each, committed by the spine in the job's PR; the main checkout
    # only sees them once GitHub merged and the checkout was fast-forwarded.
    def lessons_dir(self):
        return self.root / "atta" / "memory" / "lessons"

    def lessons_text(self):
        return "".join(p.read_text(encoding="utf-8")
                       for p in sorted(self.lessons_dir().glob("*.md")))

    def ratchet_numbers(self):
        """The untracked sidecar (J2): lesson slug → ratchet issue number."""
        path = self.jobs_dir / ".ratchet.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}

    def github_merges(self):
        """What GitHub does on `gh pr merge`: the integration branch becomes the merged sha (the
        fake gh only records the call), so the post-merge refresh brings the PR into the checkout."""
        real = flow.github.merge_pr

        def merged(number, sha, method):
            real(number, sha, method)
            git(self.origin, "update-ref", "refs/heads/develop", sha)

        patcher = mock.patch.object(flow.github, "merge_pr", side_effect=merged)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_merge_harvests_the_job_preventions(self):
        write(self.store.job_dir(JID) / "round-1" / "review-code.md",
              "VERDICT: CHANGES\n\n## Summary\n\nX.\n\n## Findings\n\n"
              "- [major] src/feature.py:1 — sin test — agrégalo.\n\n"
              "PREVENTION: Probar la constante nueva antes de exportarla\n")
        code, out, err = self.merge()
        self.assertEqual((code, err), (0, ""), out)
        sha = self.gated_sha()
        [lesson] = [f for f in git(self.origin, "diff-tree", "--no-commit-id", "--name-only", "-r",
                                   sha).splitlines() if f.startswith("atta/memory/lessons/")]
        text = git(self.origin, "show", f"{sha}:{lesson}") + "\n"
        self.assertIn("Regla: Probar la constante nueva antes de exportarla\n", text)
        self.assertIn(f"- {JID}: src/feature.py\n", text)
        self.assertFalse((self.root / "atta" / "memory").exists())  # nothing untracked in main
        self.assertTrue(self.merge_md().startswith("MERGE: DONE\n"))
        self.assertNotIn("## Avisos", self.merge_md())

    RATCHET_RULE = "Usar una regla ast-grep para prohibir eval en src"

    def seed_ratchet_lesson(self, issue=None):
        # The lesson is already on develop; this job is its second case (harvested in the PR).
        self.push_to_develop(
            "atta/memory/lessons/prohibir-eval.md",
            "## prohibir-eval\nRegla: " + self.RATCHET_RULE + "\nCasos:\n"
            "- 3-otro: src/x.py\nVeces: 1\nActualizada: 2025-01-01\nMecanizable: ast-grep\n"
            + (f"Issue: #{issue}\n" if issue else ""))
        self.github_merges()
        write(self.store.job_dir(JID) / "round-1" / "review-code.md",
              "VERDICT: CHANGES\n\n## Summary\n\nX.\n\n## Findings\n\n"
              "- [major] src/feature.py:1 — usa eval — quítalo.\n\n"
              f"PREVENTION: {self.RATCHET_RULE}\n")

    def test_a_mechanizable_lesson_seen_twice_opens_one_ratchet_issue(self):
        self.seed_ratchet_lesson()
        code, out, err = self.merge()
        self.assertEqual((code, err), (0, ""), out)
        [create] = self.gh_by("issue", "create")
        self.assertEqual(create, ["issue", "create", "--title", "Ratchet: prohibir-eval",
                                  "--label", "atta:ratchet", "--body-file", "-"])
        issue = next(i for i in self.state()["issues"].values()
                     if i.get("title") == "Ratchet: prohibir-eval")
        number = issue["number"]
        body = issue["body"]
        self.assertTrue(body.startswith(MARK + "\nLa Cultivadora vio esta lección en 2 "
                                        "jobs y se puede convertir en una regla ast-grep del "
                                        "Filtro."), body)
        self.assertIn(f"Regla: {self.RATCHET_RULE}\n", body)
        self.assertIn(f"- {JID}: src/feature.py\n- 3-otro: src/x.py\n", body)
        self.assertIn("si quieres que Atta lo haga, agrégale la label `atta`.", body)
        self.assertTrue(body.endswith("— La Cultivadora · Atta\n"), body)
        self.assertEqual(self.ratchet_numbers(), {"prohibir-eval": number})
        self.assertNotIn("Issue:", self.lessons_text())  # never a tracked file in main
        self.assertIn(f"La Cultivadora abrió el issue #{number} para convertir la lección "
                      "prohibir-eval en una regla.\n", out)
        events = [e for e in read_events(self.store.job_dir(JID))
                  if e.get("event") == "ratchet_issue"]
        self.assertEqual([(e["lesson"], e["issue"]) for e in events],
                         [("prohibir-eval", number)])
        self.assertEqual(self.job()["stage"], "merged")

    def test_a_lesson_with_its_issue_opens_none(self):
        self.seed_ratchet_lesson(issue=7)
        code, out, err = self.merge()
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(self.gh_by("issue", "create"), [])
        self.assertIn("Veces: 2\n", self.lessons_text())
        self.assertIn("Issue: #7\n", self.lessons_text())

    def test_an_issue_already_on_github_is_reused_never_duplicated(self):
        self.seed_ratchet_lesson()
        st = self.state()
        st["issues"]["30"] = {"number": 30, "title": "Ratchet: prohibir-eval",
                              "state": "CLOSED", "labels": [{"name": "atta:ratchet"}]}
        self.write_state(st)
        code, out, err = self.merge()
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(self.gh_by("issue", "create"), [])
        self.assertEqual(self.ratchet_numbers(), {"prohibir-eval": 30})

    def test_the_ratchet_label_is_configurable(self):
        self.seed_ratchet_lesson()
        cfg = json.loads(json.dumps(self.cfg))
        cfg["labels"]["ratchet"] = "regla"
        code, out, err = self.merge(cfg=cfg)
        self.assertEqual((code, err), (0, ""), out)
        [create] = self.gh_by("issue", "create")
        self.assertEqual(create[create.index("--label") + 1], "regla")

    def test_an_unexpected_ratchet_error_is_a_warning_never_a_traceback(self):
        self.seed_ratchet_lesson()
        with mock.patch.object(flow.github, "find_issue", side_effect=ValueError("boom")):
            code, out, err = self.merge()
        self.assertEqual((code, self.job()["stage"]), (0, "merged"))
        self.assertEqual(err, "Aviso: No se pudo abrir el issue atta:ratchet: ValueError: boom\n")
        self.assertIn("## Avisos", self.merge_md())

    def test_a_failure_mid_loop_keeps_the_first_number_and_a_rerun_opens_only_the_rest(self):
        def lesson(slug, rule, mech):
            return (f"## {slug}\nRegla: {rule}\nCasos:\n- 3-otro: src/x.py\n- 4-otro: src/y.py\n"
                    f"Veces: 2\nActualizada: 2025-01-01\nMecanizable: {mech}\n")
        write(self.lessons_dir() / "a-uno.md", lesson("a-uno", "Regla ast-grep uno sobre foo",
                                                      "ast-grep"))
        write(self.lessons_dir() / "b-dos.md", lesson("b-dos", "Regla test dos sobre bar", "test"))
        real, calls = flow.github.create_issue, []

        def flaky(*a, **k):
            calls.append(a[0])
            if len(calls) == 2:
                raise flow.GhError("HTTP 502")
            return real(*a, **k)

        with mock.patch.object(flow.github, "create_issue", side_effect=flaky):
            code, out, err = self.merge()
        self.assertEqual((code, self.job()["stage"]), (0, "merged"))
        self.assertEqual(err, "Aviso: No se pudo abrir el issue atta:ratchet de la lección "
                              "b-dos: HTTP 502\n")
        self.assertEqual(len(self.ratchet_numbers()), 1)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(flow._ratchet(self.root, self.cfg, self.store, JID), [])
        self.assertEqual([c[3] for c in self.gh_by("issue", "create")],
                         ["Ratchet: a-uno", "Ratchet: b-dos"])
        self.assertEqual(len(self.ratchet_numbers()), 2)

    def test_a_ratchet_failure_is_a_warning_that_never_blocks(self):
        self.seed_ratchet_lesson()
        st = self.state()
        st["fail"] = {"issue create": "HTTP 502"}
        self.write_state(st)
        code, out, err = self.merge()
        self.assertEqual(code, 0, err)
        self.assertEqual(self.job()["stage"], "merged")
        self.assertTrue(err.startswith("Aviso: No se pudo abrir el issue atta:ratchet de la "
                                       "lección prohibir-eval: "), err)
        self.assertIn("## Avisos", self.merge_md())
        self.assertNotIn("Issue:", self.lessons_text())
        self.assertIn("Veces: 2\n", self.lessons_text())

    def test_harvest_failure_is_a_warning_that_never_blocks(self):
        self.push_to_develop("atta/memory/lessons/mal-nombre.md", "## Mal Nombre\n")
        code, out, err = self.merge()
        self.assertEqual(code, 0, err)
        self.assertEqual(self.job()["stage"], "merged")
        warning = (f"No se pudieron cosechar las lecciones de {JID}: "
                   "atta/memory/lessons/mal-nombre.md "
                   "está dañado (línea 1): «Mal Nombre» no es un nombre de lección válido. "
                   "Corrígelo a mano o restáuralo desde git; Atta no lo tocó.")
        self.assertEqual(err, f"Aviso: {warning}\n")
        self.assertIn(f"## Avisos\n\n- {warning}\n", self.merge_md())
        sha = self.gh_by("pr", "merge")[0][-1]
        self.assert_post_merge_done(sha)

    def test_post_merge_failures_are_warnings_recorded_in_merge_md(self):
        st = self.state()
        st["fail"] = {"issue comment": "comentar falló", "issue close": "cerrar falló",
                      "issue edit": "label falló"}
        self.write_state(st)
        real = flow.git

        def no_remote_delete(cwd, *args, **kw):
            if args[:3] == ("push", "origin", "--delete"):
                self.git_calls.append(list(args))
                raise flow.FlowError("git push falló: remoto caído")
            return real(cwd, *args, **kw)

        with mock.patch.object(flow, "git", side_effect=no_remote_delete):
            code, out, err = self.merge()
        self.assertEqual(code, 0)
        warnings = [
            "No se pudo comentar el cierre en el issue #12: gh issue comment falló: "
            "comentar falló",
            "No se pudo cerrar el issue #12: gh issue close falló: cerrar falló",
            "No se pudo quitar la label atta del issue #12: gh issue edit falló: label falló",
            f"No se pudo borrar la rama remota {BRANCH}: git push falló: remoto caído",
        ]
        self.assertEqual(err, "".join(f"Aviso: {w}\n" for w in warnings))
        self.assertEqual(self.job()["stage"], "merged")
        merge_md = (self.store.job_dir(JID) / "merge.md").read_text(encoding="utf-8")
        self.assertTrue(merge_md.startswith("MERGE: DONE\nCOMMIT: "), merge_md)
        self.assertTrue(merge_md.endswith("## Avisos\n\n" + "".join(f"- {w}\n" for w in warnings)),
                        merge_md)
        # The local cleanup still ran.
        self.assertFalse(self.wt().exists())

    def test_dirty_worktree_is_kept_after_merge(self):
        real_merge = flow.github.merge_pr

        def merge_then_dirty(*a, **kw):
            real_merge(*a, **kw)
            write(self.wt() / "notas.txt", "sin commitear\n")

        with mock.patch.object(flow.github, "merge_pr", side_effect=merge_then_dirty):
            code, out, err = self.merge()
        self.assertEqual(code, 0)
        warning = (f"El worktree {self.wt()} tiene cambios sin commitear: lo dejé, junto con la "
                   f"rama local {BRANCH}.")
        self.assertEqual(err, f"Aviso: {warning}\n")
        self.assertTrue((self.wt() / "notas.txt").exists())
        self.assertEqual(git(self.root, "for-each-ref", "--format=%(refname)",
                             f"refs/heads/{BRANCH}"), f"refs/heads/{BRANCH}")
        self.assertFalse(any(c[:2] == ["worktree", "remove"] for c in self.git_calls))
        self.assertIn(f"- {warning}\n", (self.store.job_dir(JID) / "merge.md")
                      .read_text(encoding="utf-8"))
        # The remote branch is still deleted and the issue closed.
        self.assertIn(["push", "origin", "--delete", f"refs/heads/{BRANCH}"], self.git_calls)
        self.assertEqual(self.state()["issues"]["12"]["state"], "CLOSED")

    def test_unexpected_exception_in_a_post_merge_step_is_a_warning(self):
        # L22: an exception after `gh pr merge` never escapes as a traceback.
        real = flow.git

        def locked(cwd, *args, **kw):
            if args[:2] == ("worktree", "remove"):
                raise PermissionError("[WinError 32] archivo en uso")
            return real(cwd, *args, **kw)

        with mock.patch.object(flow, "git", side_effect=locked):
            code, out, err = self.merge()
        warning = (f"No se pudo limpiar el worktree {self.wt()} y la rama local {BRANCH}: "
                   "PermissionError: [WinError 32] archivo en uso")
        self.assertEqual((code, err), (0, f"Aviso: {warning}\n"), out)
        self.assertEqual(self.job()["stage"], "merged")
        self.assertTrue(self.merge_md().endswith(f"## Avisos\n\n- {warning}\n"))
        self.assertEqual(self.state()["issues"]["12"]["state"], "CLOSED")

    def test_merge_twice_on_a_merged_job_is_a_no_op(self):
        self.assertEqual(self.merge()[0], 0)
        before = self.merge_md()
        gh_n, git_n = len(self.gh_calls()), len(self.git_calls)
        code, out, err = self.merge()
        self.assertEqual((code, out, err),
                         (0, f"El job {JID} ya está mergeado: nada que hacer.\n", ""))
        self.assertEqual((len(self.gh_calls()), len(self.git_calls)), (gh_n, git_n))
        self.assertEqual(self.merge_md(), before)
        self.assertEqual(self.job()["stage"], "merged")

    def test_gh_error_after_github_merged_finishes_the_merge(self):
        # `gh pr merge` fails (timeout, network) after GitHub merged: GitHub's word wins.
        real = flow.github.merge_pr

        def merged_then_error(*a, **kw):
            real(*a, **kw)
            raise flow.GhError("gh pr merge no respondió en 120 s.")

        with mock.patch.object(flow.github, "merge_pr", side_effect=merged_then_error):
            code, out, err = self.merge()
        sha = self.gated_sha()
        warning = ("gh pr merge devolvió un error (gh pr merge no respondió en 120 s.), pero "
                   f"GitHub confirma el merge del PR #101 con {sha}.")
        self.assertEqual((code, err), (0, f"Aviso: {warning}\n"), out)
        self.assertEqual(self.job()["stage"], "merged")
        self.assertTrue(self.merge_md().startswith(f"MERGE: DONE\nCOMMIT: {sha}\n"))
        self.assert_post_merge_done(sha)

    def test_failed_merge_does_not_close_or_delete_anything(self):
        st = self.state()
        st["fail"] = {"pr merge": "Head branch was modified"}
        self.write_state(st)
        self.assertEqual(self.merge()[0], 1)
        self.assertEqual(self.gh_by("issue", "close"), [])
        self.assertNotIn(["issue", "edit", "12", "--remove-label", "atta"], self.gh_calls())
        self.assertFalse(any("--delete" in c or c[:2] == ["worktree", "remove"]
                             for c in self.git_calls))
        self.assertTrue(self.wt().is_dir())

    def test_merge_method_from_config(self):
        cfg = config.with_defaults({"merge_method": "squash"})
        code, out, err = self.merge(cfg)
        self.assertEqual((code, err), (0, ""), out)
        report = (self.store.job_dir(JID) / "round-1" / "merge-checks.md").read_text(encoding="utf-8")
        sha = report.splitlines()[1].removeprefix("COMMIT: ")
        self.assertEqual(self.gh_by("pr", "merge"),
                         [["pr", "merge", "101", "--squash", "--match-head-commit", sha]])

    def test_pr_base_main_is_refused_and_goes_to_needs_human(self):
        st = self.state()
        st["prs"][0]["baseRefName"] = "main"
        self.write_state(st)
        code, out, err = self.merge()
        self.assertEqual(code, 2)
        self.assertEqual(err, BASE_MAIN + "\n")
        self.assert_needs_human(BASE_MAIN)
        self.assertEqual(self.stages()[-2:], [("approve", "merging"), ("merging", "needs-human")])

    def events_named(self, name):
        return [e for e in read_events(self.store.job_dir(JID)) if e.get("event") == name]

    def feedback_files(self):
        return sorted(p.name for p in self.store.job_dir(JID).glob("feedback-*.md"))

    def test_conflict_with_develop_goes_back_to_build_with_automatic_feedback(self):
        # S4: a sync conflict goes to the Cortadora, not to a person.
        self.push_to_develop("src/feature.py", "x = 'develop'\n")
        pushes_before = len(self.pushes())
        code, out, err = self.merge()
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(out, "La Reina aprobó el PR #101 (APPROVE).\n"
                              "El PR #101 tiene conflicto con origin/develop en src/feature.py; "
                              "la Cortadora lo resuelve.\n")
        job = self.job()
        self.assertEqual((job["stage"], job["sync_attempts"], job["total_rounds"]),
                         ("build", 1, 0))
        self.assertEqual(self.stages()[-2:], [("approve", "merging"), ("merging", "build")])
        job_dir = self.store.job_dir(JID)
        self.assertEqual(self.feedback_files(), ["feedback-1.md"])
        self.assertEqual((job_dir / "feedback-1.md").read_text(encoding="utf-8"), (
            "# Conflicto al sincronizar con origin/develop\n\n"
            f"Atta no pudo integrar origin/develop en {BRANCH}: hay conflicto en\n\n"
            "- src/feature.py\n\n"
            "Qué hacer: en el worktree de la rama, corre `git fetch origin` y "
            "`git merge origin/develop` (merge, no rebase: la rama se empuja sin forzar), "
            "resuelve cada conflicto conservando los dos cambios (el de este job y el que ya "
            "está en develop), corre los tests, haz commit del merge y escribe build.md como "
            "siempre.\n"))
        self.assertFalse((job_dir / "decision.md").exists())
        self.assertTrue((job_dir / "decision-1.md").exists())
        conflicts = self.events_named("sync_conflict")
        self.assertEqual(len(conflicts), 1)
        self.assertEqual({k: v for k, v in conflicts[0].items() if k != "ts"},
                         {"job": JID, "event": "sync_conflict", "files": ["src/feature.py"],
                          "via": "merge"})
        self.assertEqual(git(self.wt(), "status", "--porcelain"), "")
        self.assertFalse((Path(git(self.wt(), "rev-parse", "--absolute-git-dir"))
                          / "MERGE_HEAD").exists())
        self.assertEqual(len(self.pushes()), pushes_before)
        self.assertEqual(self.gh_by("pr", "merge"), [])
        self.assertFalse((job_dir / "merge.md").exists())
        self.assert_never_forced()

    def test_second_conflict_numbers_the_next_feedback_file(self):
        self.push_to_develop("src/feature.py", "x = 'develop'\n")
        self.assertEqual(self.merge()[0], 0)
        for stage in ("gate", "review", "approve"):
            machine.advance(self.store, JID, stage)
        write(self.store.job_dir(JID) / "decision.md", "APPROVE\n\n## Summary\n\nOk.\n")
        self.assertEqual(self.merge()[0], 0)
        self.assertEqual(self.feedback_files(), ["feedback-1.md", "feedback-2.md"])
        self.assertEqual(self.job()["sync_attempts"], 2)

    def test_conflict_with_sync_attempts_exhausted_goes_to_needs_human(self):
        self.set_job(sync_attempts=2)  # max_rounds 3: this attempt is the last one
        self.push_to_develop("src/feature.py", "x = 'develop'\n")
        pushes_before = len(self.pushes())
        code, out, err = self.merge()
        self.assertEqual(code, 1)
        self.assertEqual(err, "Conflicto al sincronizar con origin/develop en src/feature.py.\n")
        self.assert_needs_human("Conflicto al sincronizar con origin/develop")
        self.assertEqual(self.feedback_files(), [])
        self.assertEqual(self.events_named("sync_conflict"), [])
        self.assertEqual(git(self.wt(), "status", "--porcelain"), "")
        self.assertEqual(len(self.pushes()), pushes_before)

    # ---- K7 (S1): compare the job's own diff before and after the sync

    def edit_app_in_wt(self):
        self.commit_in_wt("src/app.py", "print('hola')\nprint('job')\n")

    def test_clean_sync_with_unchanged_job_diff_has_no_extra_round(self):
        self.edit_app_in_wt()
        self.push_to_develop("src/otro.py", "y = 2\n")
        code, out, err = self.merge()
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(self.job()["stage"], "merged")
        self.assertEqual(self.job()["sync_attempts"], 1)
        self.assertEqual([(e["from"], e["to"]) for e in read_events(self.store.job_dir(JID))
                          if "from" in e][-2:], [("approve", "merging"), ("merging", "merged")])
        self.assertEqual(self.events_named("sync_diff"), [])
        self.assertEqual(self.feedback_files(), [])
        self.assertEqual(out, "La Reina aprobó el PR #101 (APPROVE).\n"
                              "La Reina integró el PR #101 en develop.\n")

    def test_merge_without_new_develop_commits_has_no_extra_round(self):
        self.edit_app_in_wt()
        code, out, err = self.merge()
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(self.job()["stage"], "merged")
        self.assertEqual(self.events_named("sync_diff"), [])

    def change_job_diff_through_develop(self):
        """A clean merge whose result changes the job's diff (develop edits next to its hunk)."""
        self.edit_app_in_wt()
        self.push_to_develop("src/app.py", "print('dev')\nprint('hola')\n")

    def test_clean_sync_that_changes_the_job_diff_goes_back_to_review(self):
        self.change_job_diff_through_develop()
        code, out, err = self.merge()
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(out, "La Reina aprobó el PR #101 (APPROVE).\n"
                              "La sincronización con origin/develop cambió el diff del PR #101 "
                              "(src/app.py); los revisores lo miran de nuevo.\n")
        job = self.job()
        self.assertEqual((job["stage"], job["sync_attempts"], job["total_rounds"]),
                         ("review", 1, 0))
        self.assertEqual(self.stages()[-2:], [("approve", "merging"), ("merging", "review")])
        job_dir = self.store.job_dir(JID)
        self.assertFalse((job_dir / "decision.md").exists())
        self.assertTrue((job_dir / "decision-1.md").read_text(encoding="utf-8")
                        .startswith("APPROVE\n"))
        events = self.events_named("sync_diff")
        self.assertEqual(len(events), 1)
        event = events[0]
        self.assertEqual(sorted(event), ["after", "before", "event", "job", "paths", "ts", "via"])
        self.assertEqual((event["job"], event["via"], event["paths"]), (JID, "merge",
                                                                       ["src/app.py"]))
        self.assertRegex(event["before"], r"^[0-9a-f]{12}$")
        self.assertRegex(event["after"], r"^[0-9a-f]{12}$")
        self.assertNotEqual(event["before"], event["after"])
        # The sync commit is pushed so the reviewers see the new diff; nothing is merged or gated.
        head = git(self.wt(), "rev-parse", "HEAD")
        self.assertEqual(self.origin_sha(f"refs/heads/{BRANCH}"), head)
        git(self.root, "merge-base", "--is-ancestor", self.origin_sha("develop"), head)
        self.assertEqual(self.gh_by("pr", "merge"), [])
        self.assertFalse((job_dir / "round-1" / "merge-checks.md").exists())
        self.assertFalse((job_dir / "merge.md").exists())
        self.assertEqual(self.feedback_files(), [])
        self.assert_never_forced()

    def test_changed_job_diff_with_sync_attempts_exhausted_goes_to_needs_human(self):
        self.set_job(sync_attempts=2)
        self.change_job_diff_through_develop()
        code, out, err = self.merge()
        reason = ("El diff del PR cambió al sincronizar con origin/develop (src/app.py) y ya no "
                  "quedan sincronizaciones: sync_attempts llegó a 3 de 3.")
        self.assertEqual((code, err), (1, reason + "\n"))
        self.assert_needs_human(reason)
        self.assertEqual(self.events_named("sync_diff"), [])

    def test_gate_failure_after_sync_goes_to_needs_human(self):
        write(self.root / "atta" / "checks.json", json.dumps({"checks": [FAIL_CHECK]}))
        pushes_before = len(self.pushes())
        code, out, err = self.merge()
        self.assertEqual(code, 1)
        self.assertEqual(err, "El Filtro no pasó: falló `tests` (exit 3).\n")
        self.assert_needs_human("El Filtro no pasó: falló `tests` (exit 3).")
        self.assertEqual(len(self.pushes()), pushes_before)

    def test_gh_merge_failure_goes_to_needs_human(self):
        st = self.state()
        st["fail"] = {"pr merge": "Head branch was modified"}
        self.write_state(st)
        code, _, err = self.merge()
        self.assertEqual(code, 1)
        self.assertEqual(err, "gh pr merge falló: Head branch was modified\n")
        self.assertEqual(self.job()["stage"], "needs-human")

    def test_wrong_stage_is_refused_without_side_effects(self):
        machine.advance(self.store, JID, "needs-human")
        before = (self.store.job_dir(JID) / "job.json").read_bytes()
        calls = len(self.gh_calls())
        code, out, err = self.merge()
        self.assertEqual((code, out), (2, ""))
        # B1: `atta merge` in needs-human only closes a PR a person merged; it says so cleanly
        self.assertEqual(err, f"El job {JID} está en needs-human y su PR no está fusionado en "
                              "develop (o no se pudo comprobar en GitHub); `atta merge` solo cierra "
                              "un PR que una persona ya fusionó. Deja tu feedback con /atta.\n")
        self.assertEqual((self.store.job_dir(JID) / "job.json").read_bytes(), before)
        # S5: a needs-human job with a PR is asked about once (read-only); nothing else.
        self.assertEqual([c[:2] for c in self.gh_calls()[calls:]], [["pr", "view"]])

    def test_decision_must_be_approve(self):
        write(self.store.job_dir(JID) / "decision.md", "ESCALATE\n\n## Summary\n\nNo.\n")
        code, _, err = self.merge()
        self.assertEqual(code, 2)
        self.assertEqual(err, f"La Reina no aprobó {JID}: decision.md debe empezar con APPROVE.\n")
        self.assertEqual(self.job()["stage"], "approve")
        self.assertEqual(self.gh_by("pr", "merge"), [])

    def test_stale_decision_is_refused_without_side_effects(self):
        # L10 B1: a decision.md older than stage_since (a previous approve) does not count.
        decision = self.store.job_dir(JID) / "decision.md"
        old = from_iso(self.job()["stage_since"]).timestamp() - 60
        os.utime(decision, (old, old))
        before = (self.store.job_dir(JID) / "job.json").read_bytes()
        gh_before, git_before = len(self.gh_calls()), len(self.git_calls)
        code, out, err = self.merge()
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, f"La decisión de la Reina es vieja: decision.md de {JID} es "
                              "anterior a la etapa approve; hace falta una nueva.\n")
        self.assertEqual((self.store.job_dir(JID) / "job.json").read_bytes(), before)
        # S2: the only thing asked is one read-only `gh pr view` (was the PR merged by hand?).
        self.assertEqual([c[:2] for c in self.gh_calls()[gh_before:]], [["pr", "view"]])
        self.assertEqual(len(self.git_calls), git_before)
        self.assertFalse((self.store.job_dir(JID) / "merge.md").exists())

    def test_escalation_retires_decision_so_a_new_approval_needs_a_fresh_one(self):
        write(self.root / "atta" / "checks.json", json.dumps({"checks": [FAIL_CHECK]}))
        code, _, _ = self.merge()
        self.assertEqual(code, 1)
        job_dir = self.store.job_dir(JID)
        self.assertFalse((job_dir / "decision.md").exists())
        self.assertTrue((job_dir / "decision-1.md").read_text(encoding="utf-8")
                        .startswith("APPROVE\n"))
        for stage in ("build", "gate", "review", "approve"):
            machine.advance(self.store, JID, stage)
        code, out, err = self.merge()
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, f"La Reina no aprobó {JID}: decision.md debe empezar con APPROVE.\n")
        # A second escalation keeps the first retired decision.
        write(job_dir / "decision.md", "APPROVE\n\n## Summary\n\nOtra vez.\n")
        self.assertEqual(self.merge()[0], 1)
        self.assertIn("Otra vez.", (job_dir / "decision-2.md").read_text(encoding="utf-8"))
        self.assertTrue((job_dir / "decision-1.md").exists())

    def test_worktree_on_another_branch_goes_to_needs_human_before_sync(self):
        # L10 M2: merge checks the worktree branch (like publish) before syncing.
        git(self.wt(), "checkout", "-q", "-b", "otra")
        git_before = len(self.git_calls)
        pushes_before = len(self.pushes())
        code, out, err = self.merge()
        reason = f"El worktree de {JID} está en «otra», no en {BRANCH}."
        self.assertEqual((code, err), (1, reason + "\n"))
        self.assert_needs_human(reason)
        self.assertEqual(len(self.pushes()), pushes_before)
        after = self.git_calls[git_before:]
        self.assertNotIn(["fetch", "origin"], after)
        self.assertFalse(any(c[:1] == ["merge"] for c in after))

    def test_branch_moved_after_the_filtro_is_not_pushed(self):
        real = flow.gate.run_gate

        def moving(*a, **kw):
            result = real(*a, **kw)
            git(self.wt(), "checkout", "-q", "--detach")
            git(self.wt(), "update-ref", f"refs/heads/{BRANCH}", "HEAD~1")
            return result

        pushes_before = len(self.pushes())
        with mock.patch.object(flow.gate, "run_gate", side_effect=moving):
            code, out, err = self.merge()
        sha = git(self.wt(), "rev-parse", "HEAD")
        reason = f"La rama {BRANCH} no apunta al commit que pasó el Filtro ({sha}); no se empuja."
        self.assertEqual((code, err), (1, reason + "\n"))
        self.assert_needs_human(reason)
        self.assertEqual(len(self.pushes()), pushes_before)

    def test_cross_repository_pr_is_refused_and_goes_to_needs_human(self):
        st = self.state()
        st["prs"][0]["isCrossRepository"] = True
        self.write_state(st)
        code, out, err = self.merge()
        self.assertEqual((code, err), (2, FORK.format(n=101) + "\n"))
        self.assert_needs_human(FORK.format(n=101))



if __name__ == "__main__":
    unittest.main()
