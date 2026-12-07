"""T1 de odd/tasks/multiusuario.md (S1, S5): quién pidió cada ticket.

`atta start` guarda el autor del issue en el job y pone la label `by:@<login>`; `atta queue` y
`atta refresh` completan el autor de los jobs viejos; `atta status`/`atta summary` muestran la
columna AUTOR y filtran con `--author`.
"""

import argparse
import contextlib
import io
import json

import support  # noqa: F401
from flow_support import JID, FlowBase, issue

from atta.spine import cli, config


class StartAuthorTests(FlowBase):
    def test_start_stores_the_author_and_labels_the_issue(self):
        self.assertEqual(self.ok("start", "12"), f"{JID}\n")
        self.assertEqual(self.job()["author"], "autora")
        self.assertNotIn("author_is_bot", self.job())
        self.assertEqual(self.gh_by("issue", "edit"),
                         [["issue", "edit", "12", "--add-label", "by:@autora"]])
        labels = [lb["name"] for lb in self.state()["issues"]["12"]["labels"]]
        self.assertEqual(labels, ["atta", "by:@autora"])

    def test_missing_author_label_is_created(self):
        st = self.state()
        st["repo_labels"] = ["atta"]
        self.write_state(st)
        self.ok("start", "12")
        self.assertIn("by:@autora", self.state()["repo_labels"])
        self.assertEqual(self.gh_by("label", "create")[0][:3], ["label", "create", "by:@autora"])

    def test_label_failure_only_warns(self):
        st = self.state()
        st["fail"] = {"issue edit": "HTTP 403: sin permiso"}
        self.write_state(st)
        code, out, err = self.run_cmd("start", "12")
        self.assertEqual((code, out), (0, f"{JID}\n"))
        self.assertEqual(err, "Aviso: no pude poner la label by:@autora en el issue #12: "
                              "gh issue edit falló: HTTP 403: sin permiso\n")
        self.assertEqual(self.job()["author"], "autora")

    def test_empty_prefix_turns_the_label_off(self):
        cfg = config.with_defaults({"labels": {**config.DEFAULTS["labels"],
                                               "author_prefix": ""}})
        self.ok("start", "12", cfg=cfg)
        self.assertEqual(self.job()["author"], "autora")
        self.assertEqual(self.gh_by("issue", "edit"), [])

    def test_custom_prefix(self):
        cfg = config.with_defaults({"labels": {**config.DEFAULTS["labels"],
                                               "author_prefix": "de:"}})
        self.ok("start", "12", cfg=cfg)
        self.assertEqual(self.gh_by("issue", "edit"),
                         [["issue", "edit", "12", "--add-label", "de:autora"]])

    def test_bot_author_gets_no_label(self):
        st = self.state()
        st["issues"]["12"]["author"] = {"login": "app/dependabot", "is_bot": True}
        self.write_state(st)
        self.ok("start", "12")
        self.assertEqual((self.job()["author"], self.job()["author_is_bot"]),
                         ("app/dependabot", True))
        self.assertEqual(self.gh_by("issue", "edit"), [])

    def test_issue_without_author_starts_without_label(self):
        st = self.state()
        del st["issues"]["12"]["author"]
        self.write_state(st)
        self.ok("start", "12")
        self.assertIsNone(self.job().get("author"))
        self.assertEqual(self.gh_by("issue", "edit"), [])


class BackfillAuthorTests(FlowBase):
    def _old_job(self):
        self.ok("start", "12")
        job = self.job()
        job.pop("author")
        self.store.save(job)

    def test_queue_fills_the_author_of_an_old_job(self):
        self._old_job()
        self.ok("queue")
        self.assertEqual(self.job()["author"], "autora")

    def test_queue_plan_writes_nothing(self):
        self._old_job()
        before = (self.store.job_dir(JID) / "job.json").read_bytes()
        self.ok("queue", "--plan")
        self.assertEqual((self.store.job_dir(JID) / "job.json").read_bytes(), before)

    def test_queue_asks_gh_for_the_author_in_the_same_call(self):
        self.ok("queue")
        (call,) = self.gh_by("issue", "list")
        self.assertIn("author", call[call.index("--json") + 1].split(","))

    def test_refresh_fills_the_author(self):
        self._old_job()
        self.ok("refresh", JID)
        self.assertEqual(self.job()["author"], "autora")


class StatusAuthorTests(FlowBase):
    def _cli(self, *argv):
        parser = cli.build_parser()
        args = parser.parse_args(list(argv))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = args.func(args, self.cfg, self.store)
        return code, out.getvalue()

    def setUp(self):
        super().setUp()
        st = self.state()
        st["issues"]["13"] = issue(13, "Otra cosa", author="beto")
        self.write_state(st)
        self.ok("start", "12")
        self.ok("start", "13")

    def test_status_has_the_author_column(self):
        code, out = self._cli("status")
        self.assertEqual(code, 0)
        header, *rows = out.splitlines()[:3]
        self.assertEqual(header.split()[:4], ["JOB", "ISSUE", "AUTOR", "ETAPA"])
        self.assertEqual([r.split()[2] for r in rows], ["@autora", "@beto"])

    def test_status_filters_by_author(self):
        code, out = self._cli("status", "--author", "Beto")
        self.assertEqual(code, 0)
        self.assertEqual(len(out.splitlines()), 2)
        self.assertIn("#13", out)
        self.assertNotIn("#12", out)

    def test_status_with_an_unknown_author(self):
        code, out = self._cli("status", "--author", "nadie")
        self.assertEqual((code, out), (0, "No hay jobs de @nadie.\n"))

    def test_summary_totals_per_author(self):
        job = self.store.load(JID)
        job["cost_usd"] = 1.5
        self.store.save(job)
        code, out = self._cli("summary")
        self.assertEqual(code, 0)
        self.assertIn("Por persona: @autora 1 job · US$ 1.50 · @beto 1 job · -", out)

    def test_summary_with_one_author_has_no_per_person_line(self):
        code, out = self._cli("summary", "--author", "autora")
        self.assertEqual(code, 0)
        self.assertNotIn("Por persona", out)
        self.assertIn("Total: 1 job", out)

    def test_job_without_author_shows_a_dash(self):
        job = self.store.load(JID)
        job.pop("author")
        self.store.save(job)
        code, out = self._cli("status", JID)
        self.assertEqual(out.splitlines()[1].split()[2], "-")


class ConfigAuthorPrefixTests(FlowBase):
    def test_prefix_must_be_text(self):
        with self.assertRaises(config.ConfigError):
            config.validate(config.with_defaults(
                {"labels": {**config.DEFAULTS["labels"], "author_prefix": 3}}))

    def test_prefix_too_long_is_refused(self):
        with self.assertRaises(config.ConfigError):
            config.validate(config.with_defaults(
                {"labels": {**config.DEFAULTS["labels"], "author_prefix": "x" * 12}}))


if __name__ == "__main__":
    import unittest
    unittest.main()
