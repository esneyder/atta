"""Flujo con GitHub: publish, comment, label, borrado de rama remota, conductor y descripción del CLI.

Bases y ayudas en tests/flow_support.py."""

import contextlib
import io
import json
import os
import unittest
from unittest import mock

import support  # noqa: F401
from atta.spine import cli, config, flow, store
from atta.spine.lock import job_lock
from flow_support import (
    MARK,
    BASE_MAIN,
    BRANCH,
    FORK,
    FlowBase,
    JID,
    git,
    issue,
    write,
)


class PublishTests(FlowBase):
    def setUp(self):
        super().setUp()
        self.ok("start", "12")
        self.ok("worktree", JID)

    def test_publish_refuses_non_atta_branch_without_pushing(self):
        self.set_job(branch="main")
        code, out, err = self.run_cmd("publish", JID)
        self.assertEqual((code, out, err), (2, "", "Atta no empuja a main: es una rama prohibida.\n"))
        self.assertEqual(self.pushes(), [])
        self.assertEqual(self.gh_by("pr", "create"), [])

    def test_publish_refuses_a_branch_of_another_job(self):
        self.set_job(branch="atta/99-otro")
        code, _, err = self.run_cmd("publish", JID)
        self.assertEqual(code, 2)
        self.assertEqual(err, f"La rama del job {JID} debe ser {BRANCH}; job.json dice «atta/99-otro».\n")
        self.assertEqual(self.pushes(), [])

    def test_publish_pushes_and_creates_draft_pr_against_develop_once(self):
        sha = self.commit_in_wt()
        out = self.ok("publish", JID)
        self.assertEqual(out, f"PR #101 abierto en borrador contra develop: https://github.com/o/r/pull/101\n")
        self.assertEqual(self.origin_sha(f"refs/heads/{BRANCH}"), sha)
        creates = self.gh_by("pr", "create")
        self.assertEqual(len(creates), 1)
        argv = creates[0]
        for flag, value in (("--base", "develop"), ("--head", BRANCH),
                            ("--title", "Agregar exportación a CSV")):
            self.assertEqual(argv[argv.index(flag) + 1], value)
        self.assertIn("--draft", argv)
        body = self.state()["prs"][0]["body"]
        self.assertIn(MARK, body)
        self.assertIn("Closes #12", body)
        job = self.job()
        self.assertEqual((job["pr"], job["pr_url"]), (101, "https://github.com/o/r/pull/101"))
        # Second publish: push again, reuse the PR.
        self.assertEqual(self.ok("publish", JID),
                         "PR #101 ya existe contra develop: https://github.com/o/r/pull/101\n")
        self.assertEqual(len(self.gh_by("pr", "create")), 1)
        self.assertEqual(self.pushes()[0],
                         ["push", "origin", f"refs/heads/{BRANCH}:refs/heads/{BRANCH}"])
        self.assert_never_forced()

    def issue_comments(self):
        return [c for c in self.state().get("comments", []) if c["on"] == "issue"]

    # ---- K16: the PR body from atta/templates/pr-body.md and the round's build.md

    def build_md(self, changes="- src/feature.py — nueva constante x.", **drop):
        sections = {"Summary": "La Cortadora agregó la constante x.",
                    "Changes": changes,
                    "Tests": "- `python -m pytest` → `1 passed in 0.01s`",
                    "Acceptance": "- ✓ «Existe x.» — tests/test_x.py::test_x",
                    "Risks": "- ninguno"}
        text = "STATUS: DONE\n\n" + "".join(f"## {k}\n\n{v}\n\n" for k, v in sections.items()
                                           if k not in drop)
        write(self.store.job_dir(JID) / "round-1" / "build.md", text)

    def body(self, changes):
        return (MARK + "\n## Resumen\n\nLa Cortadora agregó la constante x.\n\n"
                f"## Cambios\n\n{changes}\n\n"
                "## Pruebas\n\n- `python -m pytest` → `1 passed in 0.01s`\n\n"
                "## Criterios de aceptación\n\n- ✓ «Existe x.» — tests/test_x.py::test_x\n\n"
                "Closes #12\n\n— La Cortadora · Atta\n")

    def test_pr_body_fills_the_template_from_build_md(self):
        self.commit_in_wt()
        self.build_md()
        self.ok("publish", JID)
        self.assertEqual(self.state()["prs"][0]["body"],
                         self.body("- src/feature.py — nueva constante x."))
        self.assertIn(["diff", "--name-only", "origin/develop...HEAD"], self.git_calls)

    def test_pr_body_lists_files_missing_from_either_side(self):
        self.commit_in_wt()
        self.commit_in_wt("src/extra.py", "y = 2\n")
        self.build_md("- src/feature.py — x.\n- `src/fantasma.py` — nunca existió.")
        self.ok("publish", JID)
        self.assertEqual(self.state()["prs"][0]["body"], self.body(
            "- src/feature.py — x.\n- `src/fantasma.py` — nunca existió.\n\n"
            "⚠️ La lista de cambios de build.md no coincide con "
            "`git diff --stat origin/develop...HEAD`:\n"
            "- En el diff pero no en build.md: `src/extra.py`\n"
            "- En build.md pero no en el diff: `src/fantasma.py`"))

    def test_pr_body_falls_back_without_the_build_md_sections(self):
        fallback = (MARK + "\nLa Cortadora abre este PR para el issue #12. Se integra "
                    "solo en develop, cuando la Reina lo apruebe.\n\nCloses #12\n\n"
                    "— La Cortadora · Atta\n")
        self.commit_in_wt()
        self.build_md(Tests=True)
        self.ok("publish", JID)
        self.assertEqual(self.state()["prs"][0]["body"], fallback)

    def test_pr_body_falls_back_without_build_md(self):
        self.commit_in_wt()
        self.ok("publish", JID)
        self.assertTrue(self.state()["prs"][0]["body"].startswith(
            MARK + "\nLa Cortadora abre este PR para el issue #12."))

    def test_existing_pr_keeps_its_body(self):
        self.commit_in_wt()
        self.ok("publish", JID)
        before = self.state()["prs"][0]["body"]
        self.build_md()
        self.assertEqual(self.ok("publish", JID),
                         "PR #101 ya existe contra develop: https://github.com/o/r/pull/101\n")
        self.assertEqual(self.state()["prs"][0]["body"], before)
        self.assertEqual([c for c in self.gh_calls() if c[:2] == ["pr", "edit"]], [])
        self.assertEqual(len(self.gh_by("pr", "create")), 1)

    def test_new_pr_is_announced_on_the_issue_once(self):
        # T11: the Cortadora signs a comment on the issue when she opens the PR.
        self.commit_in_wt()
        self.ok("publish", JID)
        self.assertEqual(self.issue_comments(), [{
            "on": "issue", "number": "12",
            "body": MARK + "\nLa Cortadora abrió el PR #101 contra develop.\n\n"
                    "— La Cortadora · Atta\n"}])
        self.assertEqual(self.gh_by("issue", "comment"),
                         [["issue", "comment", "12", "--body-file", "-"]])
        self.ok("publish", JID)
        self.assertEqual(len(self.issue_comments()), 1)

    def test_failed_issue_comment_after_opening_the_pr_is_a_warning(self):
        st = self.state()
        st["fail"] = {"issue comment": "boom"}
        self.write_state(st)
        self.commit_in_wt()
        code, out, err = self.run_cmd("publish", JID)
        self.assertEqual(code, 0)
        self.assertEqual(out, "PR #101 abierto en borrador contra develop: "
                              "https://github.com/o/r/pull/101\n")
        self.assertEqual(err, "Aviso: no se pudo comentar en el issue #12: gh issue comment "
                              "falló: boom\n")
        self.assertEqual(self.job()["pr"], 101)

    def test_existing_pr_against_main_is_refused(self):
        st = self.state()
        st["prs"] = [{"number": 7, "url": "https://github.com/o/r/pull/7", "state": "OPEN",
                      "baseRefName": "main", "headRefName": BRANCH, "isDraft": False}]
        self.write_state(st)
        self.commit_in_wt()
        code, _, err = self.run_cmd("publish", JID)
        self.assertEqual((code, err), (2, BASE_MAIN + "\n"))
        self.assertIsNone(self.job()["pr"])

    def test_existing_cross_repository_pr_is_refused(self):
        st = self.state()
        st["prs"] = [{"number": 7, "url": "https://github.com/o/r/pull/7", "state": "OPEN",
                      "baseRefName": "develop", "headRefName": BRANCH, "isDraft": True,
                      "isCrossRepository": True}]
        self.write_state(st)
        self.commit_in_wt()
        code, out, err = self.run_cmd("publish", JID)
        self.assertEqual((code, out, err), (2, "", FORK.format(n=7) + "\n"))
        self.assertEqual(self.pushes(), [])
        self.assertIsNone(self.job()["pr"])


class ScratchFolderTests(FlowBase):
    """S2: each job worktree gets Atta's scratch folder, excluded from git once."""

    def exclude_lines(self):
        path = self.root / ".git" / "info" / "exclude"
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        return [ln for ln in text.splitlines() if ln == "/.atta-tmp/"]

    def test_worktree_creates_scratch_excluded_from_git_once(self):
        self.ok("start", "12")
        self.ok("worktree", JID)
        scratch = self.wt() / ".atta-tmp"
        self.assertTrue(scratch.is_dir())
        write(scratch / "x.py", "print(1)\n")
        self.assertEqual(git(self.wt(), "status", "--porcelain"), "")
        self.assertEqual(self.exclude_lines(), ["/.atta-tmp/"])
        self.ok("worktree", JID)  # already there: idempotent
        self.assertEqual(self.exclude_lines(), ["/.atta-tmp/"])
        self.assertNotIn(".atta-tmp", git(self.wt(), "ls-files"))

    def test_a_tracked_file_named_like_the_folder_is_skipped_and_said(self):  # A4
        self.ok("start", "12")
        self.ok("worktree", JID)
        (self.wt() / ".atta-tmp").rmdir()
        write(self.wt() / ".atta-tmp", "x\n")
        git(self.wt(), "add", "-f", ".atta-tmp")
        out = self.ok("worktree", JID)
        self.assertIn(f"El worktree ya existe: {self.wt()}.", out)
        self.assertIn("Aviso: el proyecto tiene un archivo `.atta-tmp`; no creo la carpeta de "
                      "borrador.", out)
        self.assertTrue((self.wt() / ".atta-tmp").is_file())


class CommentLabelTests(FlowBase):
    def setUp(self):
        super().setUp()
        self.ok("start", "12")

    def test_comment_on_issue_signed_by_role(self):
        note = self.tmp / "nota.md"
        write(note, "Necesito saber el formato de fecha.")
        self.assertEqual(self.ok("comment", JID, "--role", "exploradora", "--file", str(note)),
                         "Comentario publicado en el issue #12.\n")
        call = self.state()["calls"][-1]
        self.assertEqual(call["argv"], ["issue", "comment", "12", "--body-file", "-"])
        self.assertEqual(call["stdin"], "@autora " + MARK + "\nNecesito saber el formato de fecha.\n\n"
                                        "— La Exploradora · Atta\n")

    def test_comment_goes_to_pr_when_there_is_one(self):
        self.set_job(pr=101)
        note = self.tmp / "nota.md"
        write(note, "Listo.")
        self.assertEqual(self.ok("comment", JID, "--role", "reina", "--file", str(note)),
                         "Comentario publicado en el PR #101.\n")
        self.assertEqual(self.gh_calls()[-1], ["pr", "comment", "101", "--body-file", "-"])

    def test_unknown_role_is_refused(self):
        note = self.tmp / "nota.md"
        write(note, "x")
        code, _, err = self.run_cmd("comment", JID, "--role", "pirata", "--file", str(note))
        self.assertEqual(code, 2)
        self.assertIn("pirata", err)

    def assert_refused_nothing_posted(self, data, expected_err):
        note = self.tmp / "nota.md"
        note.write_bytes(data)
        calls = len(self.gh_calls())
        code, out, err = self.run_cmd("comment", JID, "--role", "reina", "--file", str(note))
        self.assertEqual((code, out, err), (2, "", expected_err.format(path=note) + "\n"))
        self.assertEqual(len(self.gh_calls()), calls)
        self.assertNotIn("comments", self.state())

    def test_non_utf8_file_is_refused_without_posting(self):
        # L10 M3: latin-1 and UTF-16 (PowerShell 5 `>`) used to raise a traceback.
        msg = ("{path} no es texto UTF-8; guárdalo en UTF-8 (en PowerShell 5: "
               "Set-Content -Encoding utf8).")
        for data in ("café".encode("latin-1"), "café\r\n".encode("utf-16"),
                     "hola".encode("utf-16-le")):
            with self.subTest(data=data):
                self.assert_refused_nothing_posted(data, msg)

    def test_empty_or_blank_file_is_refused_without_posting(self):
        for data in (b"", b"  \r\n\t\n"):
            with self.subTest(data=data):
                self.assert_refused_nothing_posted(
                    data, "{path} está vacío: no se publica un comentario vacío.")

    def test_utf8_bom_is_accepted(self):
        note = self.tmp / "nota.md"
        note.write_bytes("\ufeffListo.".encode("utf-8"))
        self.ok("comment", JID, "--role", "reina", "--file", str(note))
        self.assertEqual(self.state()["calls"][-1]["stdin"],
                         "@autora " + MARK + "\nListo.\n\n— La Reina · Atta\n")

    def write_intake(self, text):
        write(self.store.job_dir(JID) / "intake.md", text)

    def test_intake_accepted_voice_comment_on_issue(self):
        # T11: the ACCEPT comment is built by the spine from intake.md (risk + ## Summary).
        self.set_job(pr=101)  # --on issue wins over the PR default
        self.write_intake("DECISION: ACCEPT\nRISK: medium\nSURFACES: none\n\n## Summary\n\n"
                          "Exportar pedidos\na CSV.\n\n## Plan\n\nNo va.\n")
        out = self.ok("comment", JID, "--role", "exploradora", "--on", "issue",
                      "--voice", "intake-accepted")
        self.assertEqual(out, "Comentario publicado en el issue #12.\n")
        call = self.state()["calls"][-1]
        self.assertEqual(call["argv"], ["issue", "comment", "12", "--body-file", "-"])
        self.assertEqual(call["stdin"],
                         MARK + "\nLa Exploradora aceptó el issue #12 (riesgo medio). "
                         "La Guía sigue con la spec.\n\nAlcance: Exportar pedidos a CSV.\n\n"
                         "— La Exploradora · Atta\n")

    def test_intake_accepted_voice_without_summary_has_no_scope_line(self):
        self.write_intake("DECISION: ACCEPT\nRISK: low\nSURFACES: none\n")
        self.ok("comment", JID, "--role", "exploradora", "--voice", "intake-accepted")
        self.assertEqual(self.state()["calls"][-1]["stdin"],
                         MARK + "\nLa Exploradora aceptó el issue #12 (riesgo bajo). "
                         "La Guía sigue con la spec.\n\n— La Exploradora · Atta\n")

    def test_intake_accepted_voice_refused_without_an_accepted_intake(self):
        cases = {
            "sin intake": (None, "intake.md"),
            "no ACCEPT": ("DECISION: REJECT\nRISK: low\nSURFACES: none\n",
                          f"intake.md de {JID} no es ACCEPT (REJECT): no publico la "
                          "aceptación.\n"),
        }
        for name, (text, needle) in cases.items():
            with self.subTest(name):
                path = self.store.job_dir(JID) / "intake.md"
                path.unlink(missing_ok=True)
                if text is not None:
                    self.write_intake(text)
                calls = len(self.gh_calls())
                code, out, err = self.run_cmd("comment", JID, "--role", "exploradora",
                                              "--voice", "intake-accepted")
                self.assertEqual((code, out), (2, ""))
                self.assertIn(needle, err)
                self.assertEqual(len(self.gh_calls()), calls)
                self.assertNotIn("comments", self.state())

    def test_file_and_voice_are_mutually_exclusive_and_one_is_required(self):
        note = self.tmp / "nota.md"
        write(note, "x")
        for argv in (["--file", str(note), "--voice", "intake-accepted"], []):
            with self.subTest(argv=argv), self.assertRaises(SystemExit), \
                    contextlib.redirect_stderr(io.StringIO()):
                self.run_cmd("comment", JID, "--role", "reina", *argv)
        self.assertEqual(self.gh_calls()[3:], [])  # view, api user, start's author label

    def test_label_add_and_remove_on_issue(self):
        self.assertEqual(self.ok("label", JID, "add", "atta:needs-info"),
                         "Label atta:needs-info agregada al issue #12.\n")
        self.assertEqual(self.ok("label", JID, "remove", "atta:needs-info"),
                         "Label atta:needs-info quitada del issue #12.\n")
        self.assertEqual(self.gh_by("issue", "edit"), [
            ["issue", "edit", "12", "--add-label", "by:@autora"],  # start's author label
            ["issue", "edit", "12", "--add-label", "atta:needs-info"],
            ["issue", "edit", "12", "--remove-label", "atta:needs-info"],
        ])

    def test_label_add_creates_a_missing_atta_label(self):
        # L31 (b): an Atta label the repository lacks is created with init's style.
        st = self.state()
        st["repo_labels"] = ["atta"]
        self.write_state(st)
        self.assertEqual(self.ok("label", JID, "add", "atta:needs-info"),
                         "Label atta:needs-info agregada al issue #12.\n")
        self.assertEqual(self.gh_by("label", "create"), [
            ["label", "create", "atta:needs-info", "--color", "fbca04", "--description",
             "Atta: falta información del autor del issue", "--force"]])
        self.assertIn("atta:needs-info",
                      [lb["name"] for lb in self.state()["issues"]["12"]["labels"]])

    def test_label_add_never_creates_a_label_that_is_not_atta(self):
        st = self.state()
        st["repo_labels"] = ["atta"]
        self.write_state(st)
        code, out, err = self.run_cmd("label", JID, "add", "otra")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("'otra' not found", err)
        self.assertEqual(self.gh_by("label", "create"), [])


class RemoteBranchDeletionTests(FlowBase):
    """T11: the dedicated deletion only accepts this job's atta/<id>."""

    def test_only_the_jobs_work_branch_can_be_deleted(self):
        cases = {
            "develop": "La rama develop no es la rama de trabajo de " + JID + "; no la borro.",
            "main": "La rama main no es la rama de trabajo de " + JID + "; no la borro.",
            "atta/99-otro": "La rama atta/99-otro no es la rama de trabajo de " + JID
                            + "; no la borro.",
            "refs/heads/" + BRANCH: "La rama refs/heads/" + BRANCH
                                    + " no es la rama de trabajo de " + JID + "; no la borro.",
        }
        for branch, message in cases.items():
            with self.subTest(branch=branch):
                with self.assertRaises(flow.FlowError) as ctx:
                    flow.delete_remote_branch(self.root, JID, branch, self.cfg)
                self.assertEqual(str(ctx.exception), message)
        self.assertEqual(self.git_calls, [])

    def test_forbidden_work_branch_prefix_is_refused(self):
        cfg = config.with_defaults({"branch_prefix": "atta/", "forbidden_branches":
                                    ["main", "master", f"atta/{JID}"]})
        with self.assertRaises(flow.branches.BranchRefused):
            flow.delete_remote_branch(self.root, JID, BRANCH, cfg)
        self.assertEqual(self.git_calls, [])


class ConductorExclusionTests(FlowBase):
    """A3 T3 (S5): `atta queue` and `atta start` (what `/atta run` runs first) refuse while an
    `atta work` conductor holds the checkout's lock; the conductor's own children pass; with no
    conductor nothing changes (S8)."""

    HOLDER = {"pid": 4242, "host": "mi-equipo", "since": "2025-01-01T12:00:00Z"}
    MESSAGE = ("Hay un conductor `atta work` en marcha en este checkout (pid 4242, desde "
               "2025-01-01T12:00:00Z): no corras /atta run a la vez. Páusalo con `atta work "
               "--pause` o detenlo.\n")

    def conductor(self, **status):
        work = self.jobs_dir / ".work"
        work.mkdir(parents=True, exist_ok=True)
        (work / "holder.json").write_text(json.dumps(self.HOLDER), encoding="utf-8")
        if status:
            (work / "status.json").write_text(json.dumps(status), encoding="utf-8")
        return job_lock(work, timeout=0)

    def test_queue_and_start_are_refused_while_a_conductor_runs(self):
        for argv in (("queue",), ("queue", "--json"), ("start", "12")):
            with self.subTest(argv=argv), self.conductor():
                before = os.listdir(self.jobs_dir)
                self.assertEqual(self.run_cmd(*argv), (2, "", self.MESSAGE))
                self.assertEqual(os.listdir(self.jobs_dir), before)
                self.assertEqual(self.store.list_ids(), [])

    def test_the_conductors_own_children_pass(self):
        with self.conductor(), mock.patch.dict(os.environ, {"ATTA_CONDUCTOR": "4242"}):
            self.assertTrue(self.ok("queue").startswith("ACCIÓN"))
            self.assertEqual(self.ok("start", "12"), f"{JID}\n")

    def test_another_conductors_variable_does_not_pass(self):
        with self.conductor(), mock.patch.dict(os.environ, {"ATTA_CONDUCTOR": "1"}):
            self.assertEqual(self.run_cmd("queue"), (2, "", self.MESSAGE))

    def test_a_paused_conductor_between_passes_lets_run_through(self):
        with self.conductor(running=True, pass_active=False):
            (self.jobs_dir / ".work" / "paused").write_text("", encoding="utf-8")
            self.assertTrue(self.ok("queue").startswith("ACCIÓN"))

    def test_a_paused_conductor_with_a_pass_in_flight_still_refuses(self):
        with self.conductor(running=True, pass_active=True):
            (self.jobs_dir / ".work" / "paused").write_text("", encoding="utf-8")
            # T2: pausing is not enough yet, and the message says so instead of «Páusalo»
            self.assertEqual(self.run_cmd("queue"), (2, "", (
                "El conductor `atta work` (pid 4242, desde 2025-01-01T12:00:00Z) está en pausa pero "
                "termina una vuelta en curso: espera a que termine (`atta work --status`) y repite "
                "el comando, o detenlo.\n")))

    def test_queue_without_a_conductor_is_unchanged(self):  # S8
        self.assertTrue(self.ok("queue").startswith("ACCIÓN"))
        self.assertFalse((self.jobs_dir / ".work").exists())
        # a leftover lock file from a conductor that ended is not a conductor
        work = self.jobs_dir / ".work"
        work.mkdir(parents=True)
        (work / "holder.json").write_text(json.dumps(self.HOLDER), encoding="utf-8")
        with job_lock(work, timeout=0):
            pass
        self.assertTrue(self.ok("queue").startswith("ACCIÓN"))

    def test_start_without_a_conductor_is_unchanged(self):  # S8
        self.assertEqual(self.ok("start", "12"), f"{JID}\n")
        self.assertFalse((self.jobs_dir / ".work").exists())
        self.assertEqual(self.run_cmd("start", "12")[2], f"El issue #12 ya tiene el job {JID}.\n")


class CliDescriptionTests(unittest.TestCase):
    def test_top_level_description_is_f2(self):
        text = cli.build_parser().description
        self.assertNotIn("F1, sin GitHub", text)
        for word in ("GitHub", "queue", "start", "merge", "develop"):
            self.assertIn(word, text)



if __name__ == "__main__":
    unittest.main()
