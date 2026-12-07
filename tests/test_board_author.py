"""El hormiguero por persona (multiusuario T3, S2, D3): `author` en /api/jobs y el filtro «Persona».

The client behaviour (filter, rail, stats, «@login responde en el issue») is exercised in the real
browser by tests/browser/checks.mjs (test_board_browser.py); the wiring checks here are the
fallback when Chrome is missing.
"""

import json
import re
import shutil
import threading
import unittest

import support  # noqa: F401
from support import REPO_ROOT, TempDirMixin

from atta.spine import board
from test_board import FIXTURES, NOW, ESCALATED, IN_REVIEW, MERGED, ServerMixin
from test_board_machine import MachineMixin

BOARD_DIR = REPO_ROOT / "atta" / "board"


def set_job(jobs_dir, jid, **fields):
    path = jobs_dir / jid / "job.json"
    job = json.loads(path.read_text(encoding="utf-8"))
    job.update(fields)
    path.write_text(json.dumps(job, indent=2) + "\n", encoding="utf-8")


class BuildJobAuthorTests(TempDirMixin, unittest.TestCase):
    def build(self, **raw):
        folder = self.tmp / "40-x"
        folder.mkdir(exist_ok=True)
        base = {"id": "40-x", "issue": 40, "title": "X", "stage": "build",
                "started": "2025-06-06T10:00:00Z", "stage_since": "2025-06-06T11:00:00Z"}
        return board.build_job("40-x", folder, {**base, **raw}, NOW)

    def test_author_is_the_login_and_a_human_has_no_bot_key(self):
        job = self.build(author="Ana")
        self.assertEqual(job["author"], "Ana")
        self.assertNotIn("author_is_bot", job)

    def test_job_without_author_has_null(self):
        job = self.build()
        self.assertIn("author", job)
        self.assertIsNone(job["author"])
        self.assertNotIn("author_is_bot", job)

    def test_a_bot_author_is_marked(self):
        job = self.build(author="app/dependabot", author_is_bot=True)
        self.assertEqual((job["author"], job["author_is_bot"]), ("app/dependabot", True))

    def test_junk_values_are_ignored(self):
        for bad in (7, ["ana"], {"login": "ana"}, "", True):
            with self.subTest(author=bad):
                self.assertIsNone(self.build(author=bad)["author"])
        self.assertNotIn("author_is_bot", self.build(author="a", author_is_bot="yes"))


class SingleModeAuthorTests(ServerMixin, TempDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.jobs_dir = self.tmp / "jobs"
        shutil.copytree(FIXTURES, self.jobs_dir)
        set_job(self.jobs_dir, ESCALATED, author="ana")
        set_job(self.jobs_dir, IN_REVIEW, author="app/dependabot", author_is_bot=True)
        self.start(self.jobs_dir)
        self.addCleanup(self.stop)

    def test_every_job_has_author_and_only_bots_have_the_flag(self):
        jobs = {j["id"]: j for j in self.get_json("/api/jobs")["jobs"]}
        self.assertEqual(jobs[ESCALATED]["author"], "ana")
        self.assertNotIn("author_is_bot", jobs[ESCALATED])
        self.assertEqual((jobs[IN_REVIEW]["author"], jobs[IN_REVIEW]["author_is_bot"]),
                         ("app/dependabot", True))
        self.assertIsNone(jobs[MERGED]["author"])
        self.assertTrue(all("author" in j for j in jobs.values()))


class MachineModeAuthorTests(MachineMixin, unittest.TestCase):
    def test_machine_jobs_carry_their_author_next_to_the_project(self):
        set_job(self.jobs("alfa"), ESCALATED, author="ana")
        set_job(self.jobs("beta"), ESCALATED, author="Beto")
        set_job(self.jobs("beta"), IN_REVIEW, author="app/x", author_is_bot=True)
        by = {(j["project"], j["id"]): j for j in self.get_json("/api/jobs")["jobs"]}
        self.assertEqual(by[("alfa", ESCALATED)]["author"], "ana")
        self.assertEqual(by[("beta", ESCALATED)]["author"], "Beto")
        self.assertTrue(by[("beta", IN_REVIEW)]["author_is_bot"])
        self.assertNotIn("author_is_bot", by[("alfa", IN_REVIEW)])
        self.assertIsNone(by[("alfa", IN_REVIEW)]["author"])


class ClientWiringTests(unittest.TestCase):
    """Fallback for a machine without Chrome: the filter is wired and escapes like the rest."""

    @classmethod
    def setUpClass(cls):
        cls.js = (BOARD_DIR / "board.js").read_text(encoding="utf-8")
        cls.html = (BOARD_DIR / "index.html").read_text(encoding="utf-8")

    def test_filter_is_remembered_under_its_key(self):
        self.assertIn('"atta-author-v1"', self.js)
        self.assertIn('id="authors"', self.html)
        self.assertIn("Persona", self.js)
        self.assertIn("Todas", self.js)

    def test_cards_and_detail_show_the_login(self):
        self.assertIn('"@" + j.author', self.js)

    def test_reply_box_points_to_the_issue_for_the_author(self):
        self.assertIn(" responde en el issue", self.js)

    def test_reply_endpoint_is_still_operator_only(self):
        src = (REPO_ROOT / "atta" / "spine" / "board.py").read_text(encoding="utf-8")
        self.assertIn("github.operator(", src)
        self.assertNotIn("job.get(\"author\")", src)


if __name__ == "__main__":
    unittest.main()
