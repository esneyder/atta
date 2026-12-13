"""El hormiguero: read-only HTTP board over the job store (T6, S11, S12, S1)."""

import http.client
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import unittest
from datetime import datetime, timezone
from unittest import mock
from urllib.parse import quote

import support  # noqa: F401
from support import REPO_ROOT, TempDirMixin

from atta.spine import board, flow, github, work
from atta.spine.lock import job_lock

FIXTURES = REPO_ROOT / "tests" / "fixtures" / "jobs"
BOARD_DIR = REPO_ROOT / "atta" / "board"
NOW = datetime(2025, 6, 6, 12, 0, 0, tzinfo=timezone.utc)

MERGED = "31-exportar-pedidos-a-csv"
REJECTED = "34-mostrar-correos-de-clientes"
GATE_FAILED = "35-validar-fechas-en-reservas"
ESCALATED = "36-cifrar-tokens-de-sesion"
IN_REVIEW = "37-filtrar-facturas-por-cliente"

# Strings that must never appear in an error body: config.json, job.json, events.jsonl.
LEAK_MARKERS = ("integration_branch", '"stage"', "duration_s", "protected_paths", "DECISION:")


class ServerMixin:
    jobs_dir = FIXTURES

    @classmethod
    def start(cls, jobs_dir):
        cls.server = board.make_server(jobs_dir, host="127.0.0.1", port=0,
                                       now=lambda: NOW, quiet=True)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def stop(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(5)

    def request(self, path, method="GET", headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request(method, path, headers=headers or {})
            resp = conn.getresponse()
            return resp.status, {k.lower(): v for k, v in resp.getheaders()}, resp.read()
        finally:
            conn.close()

    def get_json(self, path):
        status, headers, body = self.request(path)
        self.assertEqual(status, 200, body)
        self.assertTrue(headers["content-type"].startswith("application/json"))
        self.assertEqual(headers["cache-control"], "no-store")
        return json.loads(body.decode("utf-8"))

    def assert_refused(self, path, statuses=(400, 404)):
        status, headers, body = self.request(path)
        self.assertIn(status, statuses, f"{path} -> {status}")
        self.assertEqual(headers.get("cache-control"), "no-store", path)
        text = body.decode("utf-8", "replace")
        for marker in LEAK_MARKERS:
            self.assertNotIn(marker, text, f"{path} leaked {marker!r}")
        return status


class BoardApiTests(ServerMixin, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.start(FIXTURES)

    @classmethod
    def tearDownClass(cls):
        cls.stop()

    def jobs(self):
        data = self.get_json("/api/jobs")
        return data, {j["id"]: j for j in data["jobs"]}

    # --- /api/jobs ---

    def test_lists_every_fixture_job_without_warnings(self):
        data, by_id = self.jobs()
        self.assertEqual([j["id"] for j in data["jobs"]],
                         [MERGED, REJECTED, GATE_FAILED, ESCALATED, IN_REVIEW])
        self.assertEqual(data["warnings"], [])
        self.assertEqual(data["integration_branch"], "develop")
        self.assertEqual(data["max_rounds"], 3)
        self.assertEqual(data["generated"], "2025-06-06T12:00:00Z")

    def test_merged_job(self):
        j = self.jobs()[1][MERGED]
        self.assertEqual((j["stage"], j["column"], j["state"]), ("merged", "closed", "ok"))
        self.assertEqual((j["issue"], j["pr"], j["risk"]), (31, 40, "low"))
        self.assertEqual(j["intake_decision"], "ACCEPT")
        self.assertEqual(j["decision"], "APPROVE")
        self.assertEqual(j["rounds"], [{
            "n": 1, "build": "DONE", "gate": {"verdict": "PASS", "commit": "3f9a2c1"},
            "reviews": [{"lens": "code", "verdict": "PASS"}]}])
        self.assertEqual(j["latest"], j["rounds"][0])
        self.assertEqual(j["durations"], {"intake": 41, "spec": 180, "build": 540, "gate": 112,
                                          "review": 240, "approve": 6, "merging": 12})
        self.assertEqual(j["elapsed_s"], 1131)
        self.assertEqual(j["cost_usd"], 0.284)
        self.assertEqual(j["tier"], "T1")
        self.assertIsNone(j["human_reason"])

    def test_rejected_job(self):
        j = self.jobs()[1][REJECTED]
        self.assertEqual((j["stage"], j["column"], j["state"]), ("rejected", "closed", "off"))
        self.assertEqual(j["intake_decision"], "REJECT")
        self.assertEqual(j["risk"], "high")
        self.assertEqual(j["rounds"], [])
        self.assertIsNone(j["latest"])
        self.assertEqual(j["durations"], {"intake": 38})
        self.assertEqual(j["elapsed_s"], 38)

    def test_gate_failed_job_returns_to_the_cortadora(self):
        j = self.jobs()[1][GATE_FAILED]
        self.assertEqual((j["stage"], j["column"], j["state"]), ("build", "build", "retry"))
        self.assertEqual(j["latest"], {"n": 1, "build": "DONE",
                                       "gate": {"verdict": "FAIL", "commit": "c07e5a9"},
                                       "reviews": []})
        self.assertEqual(j["counters"]["gate_rounds"], 1)
        self.assertEqual(j["durations"], {"intake": 52, "spec": 300, "spec-review": 90,
                                          "build": 720, "gate": 105})
        # Open job: elapsed runs until the injected now.
        self.assertEqual(j["elapsed_s"], int((NOW - datetime(2025, 6, 4, 10, tzinfo=timezone.utc))
                                             .total_seconds()))

    def test_escalated_job_needs_a_human(self):
        j = self.jobs()[1][ESCALATED]
        self.assertEqual((j["stage"], j["column"], j["state"]), ("needs-human", "human", "human"))
        self.assertEqual(j["decision"], "ESCALATE")
        self.assertEqual(j["human_reason"], "Riesgo alto: cambia cómo se cifran las sesiones y "
                                            "la Reina no lo aprueba sola. Te lo dejamos a ti.")
        self.assertEqual(j["human"]["title"], "La Reina necesita una decisión")
        self.assertEqual(j["human"]["question"], "Riesgo alto: cambia cómo se cifran las sesiones y "
                                                 "la Reina no lo aprueba sola. Te lo dejamos a ti.")
        self.assertEqual((j["human"]["cause"], j["human"]["artifact"]),
                         ("reina_escalates", "decision.md"))
        self.assertEqual([r["gate"]["verdict"] for r in j["rounds"]], ["PASS", "FAIL", "PASS"])
        self.assertEqual(j["rounds"][0]["reviews"], [
            {"lens": "code", "verdict": "PASS"}, {"lens": "resilience", "verdict": "PASS"},
            {"lens": "security", "verdict": "CHANGES"}])
        self.assertEqual(j["rounds"][1]["reviews"], [])
        self.assertEqual(j["latest"]["n"], 3)
        self.assertEqual(j["durations"]["build"], 2220)
        self.assertEqual(j["durations"]["gate"], 360)
        self.assertEqual(j["durations"]["review"], 960)
        self.assertEqual(j["counters"], {"review_rounds": 1, "gate_rounds": 1, "sync_attempts": 0,
                                         "total_rounds": 2, "max_total_rounds": 6,
                                         "human_rounds": 0})
        self.assertEqual(j["tier"], "T3")

    def test_job_in_review_round_two(self):
        j = self.jobs()[1][IN_REVIEW]
        self.assertEqual((j["stage"], j["column"], j["state"]), ("review", "review", "run"))
        self.assertEqual(j["round"], 2)
        self.assertEqual(j["rounds"][0]["reviews"], [{"lens": "code", "verdict": "CHANGES"}])
        self.assertEqual(j["latest"], {"n": 2, "build": "DONE",
                                       "gate": {"verdict": "PASS", "commit": "8b41d0e"},
                                       "reviews": []})
        self.assertEqual(j["durations"], {"intake": 40, "spec": 180, "build": 780, "gate": 180,
                                          "review": 240})
        self.assertEqual(j["models"][-1], {"stage": "build", "model": "anthropic/claude-sonnet-4.5",
                                           "tier": "T2"})

    def test_from_stage_is_the_stage_a_job_came_from(self):  # T4: the view files it in that lane
        by_id = self.jobs()[1]
        self.assertEqual(by_id[ESCALATED]["from_stage"], "approve")  # approve -> needs-human
        self.assertEqual(by_id[IN_REVIEW]["from_stage"], "gate")     # gate -> review
        self.assertEqual(by_id[MERGED]["from_stage"], "merging")     # merging -> merged

    def test_global_stats(self):
        stats = self.jobs()[0]["stats"]
        self.assertEqual(stats["active"], 2)
        self.assertEqual(stats["needs_human"], 1)
        self.assertEqual((stats["merged"], stats["closed"], stats["merge_rate"]), (1, 2, 50))
        self.assertEqual(stats["cost_usd"], round(0.284 + 0.002 + 0.465 + 3.956 + 0.474, 6))
        self.assertEqual(stats["p50"]["intake"], 41)
        self.assertEqual(stats["p50"]["approve"], 18)
        self.assertNotIn("needs-human", stats["p50"])

    # --- files ---

    def test_lists_markdown_artifacts_with_first_line_and_summary(self):
        data = self.get_json(f"/api/jobs/{MERGED}/files")
        self.assertEqual(data["job"], MERGED)
        self.assertEqual([f["path"] for f in data["files"]], [
            "issue.md", "intake.md", "spec.md", "round-1/build.md", "round-1/checks.md",
            "round-1/review-code.md", "decision.md"])
        checks = data["files"][4]
        self.assertEqual(checks["first_line"], "GATE: PASS")
        self.assertEqual(checks["summary"], "El Filtro pasó: 3 checks en 18 s.")
        self.assertIsNone(data["files"][0]["summary"])

    def test_reads_a_markdown_artifact(self):
        status, headers, body = self.request(
            f"/api/jobs/{ESCALATED}/file?path=round-1/review-security.md")
        self.assertEqual(status, 200)
        self.assertEqual(headers["content-type"], "text/plain; charset=utf-8")
        self.assertEqual(headers["cache-control"], "no-store")
        self.assertEqual(headers["x-content-type-options"], "nosniff")
        expected = (FIXTURES / ESCALATED / "round-1" / "review-security.md").read_bytes()
        self.assertEqual(body, expected)

    def test_refuses_non_markdown_reads(self):
        for name in ("job.json", "events.jsonl", "round-1/checks.log", "intake.md.json"):
            with self.subTest(name=name):
                self.assertEqual(self.assert_refused(f"/api/jobs/{MERGED}/file?path={name}"), 400)
        self.assertEqual(self.assert_refused(f"/api/jobs/{MERGED}/file"), 400)

    def test_unknown_or_invalid_job_is_404(self):
        for path in ("/api/jobs/99-no-existe/files", "/api/jobs/99-no-existe/file?path=issue.md",
                     "/api/jobs/ABC/files", "/api/jobs/-x/files", "/api/jobs/x/y/files",
                     "/api/nada", "/no-existe.html"):
            with self.subTest(path=path):
                self.assertEqual(self.assert_refused(path), 404)

    def test_traversal_is_refused_without_leaking(self):
        other = FIXTURES / REJECTED / "intake.md"
        paths = [
            "/../config.json", "/..%2fconfig.json", "/%2e%2e/config.json",
            "/%2e%2e%2fatta%2fconfig.json", "/%2E%2E/%2E%2E/atta/config.json",
            "/..\\config.json", "/..%5cconfig.json", "//etc/passwd", "/atta/config.json",
            "/board/../../config.json", "/board.js/../../config.json", "/./index.html",
            "/api/jobs/../x/file", f"/api/jobs/../{MERGED}/files",
            "/api/jobs/..%2f..%2fconfig.json/files", "/api/jobs/%2e%2e/files",
            f"/api/jobs/{MERGED}/file?path=../../job.json",
            f"/api/jobs/{MERGED}/file?path=../{REJECTED}/intake.md",
            f"/api/jobs/{MERGED}/file?path=..%2f{REJECTED}%2fintake.md",
            f"/api/jobs/{MERGED}/file?path=%2e%2e/{REJECTED}/intake.md",
            f"/api/jobs/{MERGED}/file?path=round-1/../../{REJECTED}/intake.md",
            f"/api/jobs/{MERGED}/file?path=..%5c{REJECTED}%5cintake.md",
            f"/api/jobs/{MERGED}/file?path=round-1\\..\\intake.md",
            f"/api/jobs/{MERGED}/file?path=./intake.md",
            f"/api/jobs/{MERGED}/file?path=/etc/passwd.md",
            f"/api/jobs/{MERGED}/file?path=C:/Windows/win.md",
            f"/api/jobs/{MERGED}/file?path=C:%5CWindows%5Cwin.md",
            f"/api/jobs/{MERGED}/file?path={quote(other.as_posix())}",
            f"/api/jobs/{MERGED}/file?path=intake.md%00.md",
        ]
        for path in paths:
            with self.subTest(path=path):
                self.assert_refused(path)

    def test_write_methods_are_refused(self):
        for method in ("POST", "PUT", "DELETE", "PATCH"):
            with self.subTest(method=method):
                status, headers, _ = self.request("/api/jobs", method=method)
                self.assertEqual(status, 405)
                self.assertEqual(headers["cache-control"], "no-store")
                self.assertEqual(headers["allow"], "GET, HEAD")

    def test_foreign_host_header_is_refused(self):
        status, _, body = self.request("/api/jobs", headers={"Host": "atacante.example"})
        self.assertEqual(status, 400)
        self.assertNotIn(MERGED, body.decode("utf-8"))
        status, _, _ = self.request("/api/jobs", headers={"Host": f"localhost:{self.port}"})
        self.assertEqual(status, 200)

    def test_lookalike_hosts_are_refused(self):
        for host in ("[::1]evil.com", "127.0.0.1:80@evil.com", "localhost:evil.com",
                     "localhost\t", "localhost.evil.com", "127.0.0.1.evil.com",
                     "user@localhost", "localhost:", "localhost:80:80", "[::1", "::1",
                     "127.0.0.1 :80", "localhost:8x", "evil.com#localhost", ""):
            with self.subTest(host=host):
                status, _, body = self.request("/api/jobs", headers={"Host": host})
                self.assertEqual(status, 400)
                self.assertNotIn(MERGED, body.decode("utf-8"))

    def test_duplicate_host_headers_are_refused(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.putrequest("GET", "/api/jobs", skip_host=True)
            conn.putheader("Host", "localhost")
            conn.putheader("Host", "evil.com")
            conn.endheaders()
            resp = conn.getresponse()
            self.assertEqual(resp.status, 400)
            self.assertNotIn(MERGED, resp.read().decode("utf-8"))
        finally:
            conn.close()

    def test_loopback_hosts_are_accepted(self):
        for host in ("localhost", "LocalHost", f"LOCALHOST:{self.port}", "127.0.0.1",
                     f"127.0.0.1:{self.port}", "[::1]", "[::1]:80"):
            with self.subTest(host=host):
                status, _, _ = self.request("/api/jobs", headers={"Host": host})
                self.assertEqual(status, 200)

    def test_request_timeout_default(self):
        self.assertEqual(board.REQUEST_TIMEOUT_S, 10)
        self.assertEqual(self.server.RequestHandlerClass.timeout, 10)

    # --- static files ---

    def test_index_is_served_with_no_store(self):
        for path in ("/", "/index.html"):
            with self.subTest(path=path):
                status, headers, body = self.request(path)
                self.assertEqual(status, 200)
                self.assertEqual(headers["content-type"], "text/html; charset=utf-8")
                self.assertEqual(headers["cache-control"], "no-store")
                self.assertIn("default-src 'self'", headers["content-security-policy"])
                html = body.decode("utf-8")
                self.assertIn('id="board"', html)
                self.assertIn('src="board.js"', html)
                self.assertIn('href="tokens.css"', html)

    def test_static_assets(self):
        expected = {"/board.css": "text/css; charset=utf-8",
                    "/board.js": "text/javascript; charset=utf-8",
                    "/tokens.css": "text/css; charset=utf-8",
                    "/atta-marca.svg": "image/svg+xml"}
        for path, ctype in expected.items():
            with self.subTest(path=path):
                status, headers, _ = self.request(path)
                self.assertEqual(status, 200)
                self.assertEqual(headers["content-type"], ctype)
                self.assertEqual(headers["cache-control"], "no-store")

    def test_head_has_headers_and_no_body(self):
        status, headers, body = self.request("/api/jobs", method="HEAD")
        self.assertEqual(status, 200)
        self.assertEqual(headers["cache-control"], "no-store")
        self.assertEqual(body, b"")


class UnreadableJobsTests(ServerMixin, TempDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        root = self.tmp / "jobs"
        shutil.copytree(FIXTURES / MERGED, root / MERGED)
        (root / "40-roto").mkdir()
        (root / "40-roto" / "job.json").write_text("{no es json", encoding="utf-8")
        (root / "41-lista").mkdir()
        (root / "41-lista" / "job.json").write_text("[1, 2]", encoding="utf-8")
        (root / "Nombre Malo").mkdir()
        (root / "Nombre Malo" / "job.json").write_text("{}", encoding="utf-8")
        (root / "42-sin-job").mkdir()
        (root / "suelto.txt").write_text("x", encoding="utf-8")
        events = root / MERGED / "events.jsonl"
        events.write_text(events.read_text(encoding="utf-8") + "{roto\n", encoding="utf-8")
        self.start(root)

    def tearDown(self):
        self.stop()
        super().tearDown()

    def test_unreadable_dirs_are_skipped_with_warnings(self):
        data = self.get_json("/api/jobs")
        self.assertEqual([j["id"] for j in data["jobs"]], [MERGED])
        self.assertEqual(len(data["warnings"]), 3)
        joined = " ".join(data["warnings"])
        self.assertIn("40-roto", joined)
        self.assertIn("41-lista", joined)
        self.assertNotIn("42-sin-job", joined)
        job = data["jobs"][0]
        self.assertEqual(job["durations"]["merging"], 12)
        self.assertEqual(len(job["warnings"]), 1)

    def test_missing_jobs_dir_is_an_empty_board(self):
        self.stop()
        self.start(self.tmp / "no-existe")
        data = self.get_json("/api/jobs")
        self.assertEqual((data["jobs"], data["warnings"]), ([], []))
        self.assertEqual(data["stats"]["active"], 0)
        self.assertIsNone(data["stats"]["merge_rate"])


def _make_dir_link(link, target, kind):
    """A directory link: an NTFS junction (no privilege needed) or a symlink."""
    if kind == "junction":
        if sys.platform != "win32":
            raise unittest.SkipTest("Las junctions son de Windows.")
        out = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)],
                             capture_output=True, timeout=30)
        if out.returncode != 0:
            raise unittest.SkipTest("No pude crear la junction.")
    else:
        try:
            os.symlink(target, link, target_is_directory=True)
        except (OSError, NotImplementedError):
            raise unittest.SkipTest("Sin privilegio para crear symlinks.")


class LinkConfinementTests(ServerMixin, TempDirMixin, unittest.TestCase):
    """B1/m1: no junction, symlink or hardlink lets the board list or read outside a job."""

    SECRET = "SECRETO-FUERA-DEL-JOB"

    def setUp(self):
        super().setUp()
        self.links = []
        self.serving = False
        self.root = self.tmp / "jobs"
        shutil.copytree(FIXTURES / MERGED, self.root / MERGED)
        self.outside = self.tmp / "fuera"
        shutil.copytree(FIXTURES / MERGED, self.outside)
        (self.outside / "intake.md").write_text(f"ACCEPT\n{self.SECRET}\n", encoding="utf-8")
        (self.outside / "round-1" / "review-secreto.md").write_text(
            f"VERDICT: PASS\n## Summary\n{self.SECRET}\n", encoding="utf-8")
        (self.outside / "secreto.md").write_text(f"{self.SECRET}\n", encoding="utf-8")

    def tearDown(self):
        if self.serving:
            self.stop()
        # Remove the links themselves before the temp tree, never through them.
        for link in reversed(self.links):
            try:
                if sys.platform == "win32" and link.is_dir():
                    os.rmdir(link)
                else:
                    os.unlink(link)
            except OSError:
                pass
        super().tearDown()

    def dir_link(self, link, target, kind):
        _make_dir_link(link, target, kind)
        self.links.append(link)

    def serve(self):
        self.start(self.root)
        self.serving = True

    def assert_no_secret(self, path):
        status, _, body = self.request(path)
        self.assertNotIn(self.SECRET, body.decode("utf-8", "replace"), path)
        return status, body

    def check_job_dir_link(self, kind):
        self.dir_link(self.root / "50-enlace", self.outside, kind)
        self.dir_link(self.root / "51-gemelo", self.root / MERGED, kind)
        self.serve()
        data = self.get_json("/api/jobs")
        self.assertEqual([j["id"] for j in data["jobs"]], [MERGED])
        joined = " ".join(data["warnings"])
        self.assertIn("50-enlace", joined)
        self.assertIn("51-gemelo", joined)
        self.assertNotIn(self.SECRET, json.dumps(data))
        for jid in ("50-enlace", "51-gemelo"):
            for path in (f"/api/jobs/{jid}/files", f"/api/jobs/{jid}/file?path=intake.md",
                         f"/api/jobs/{jid}/file?path=secreto.md"):
                with self.subTest(path=path):
                    self.assertEqual(self.assert_no_secret(path)[0], 404)

    def test_job_dir_junction_is_not_a_job(self):
        self.check_job_dir_link("junction")

    def test_job_dir_symlink_is_not_a_job(self):
        self.check_job_dir_link("symlink")

    def check_round_dir_link(self, kind):
        self.dir_link(self.root / MERGED / "round-2", self.outside / "round-1", kind)
        self.serve()
        data = self.get_json("/api/jobs")
        job = data["jobs"][0]
        self.assertEqual([r["n"] for r in job["rounds"]], [1])
        self.assertIn("round-2", " ".join(job["warnings"]))
        self.assertNotIn(self.SECRET, json.dumps(data))
        files = self.get_json(f"/api/jobs/{MERGED}/files")
        self.assertFalse([f for f in files["files"] if f["path"].startswith("round-2/")])
        self.assertIn("round-2", " ".join(files["warnings"]))
        self.assertNotIn(self.SECRET, json.dumps(files))
        status, _ = self.assert_no_secret(
            f"/api/jobs/{MERGED}/file?path=round-2/review-secreto.md")
        self.assertEqual(status, 404)

    def test_round_dir_junction_is_ignored(self):
        self.check_round_dir_link("junction")

    def test_round_dir_symlink_is_ignored(self):
        self.check_round_dir_link("symlink")

    def check_file_ignored(self, name):
        self.serve()
        data = self.get_json("/api/jobs")
        self.assertIn(name, " ".join(data["jobs"][0]["warnings"]))
        self.assertNotIn(self.SECRET, json.dumps(data))
        files = self.get_json(f"/api/jobs/{MERGED}/files")
        self.assertNotIn(name, [f["path"] for f in files["files"]])
        self.assertNotIn(self.SECRET, json.dumps(files))
        status, _ = self.assert_no_secret(f"/api/jobs/{MERGED}/file?path={name}")
        self.assertEqual(status, 404)

    def test_file_symlink_is_ignored(self):
        link = self.root / MERGED / "notas.md"
        try:
            os.symlink(self.outside / "secreto.md", link)
        except (OSError, NotImplementedError):
            self.skipTest("Sin privilegio para crear symlinks.")
        self.links.append(link)
        self.check_file_ignored("notas.md")

    def test_hardlink_is_ignored(self):
        try:
            os.link(self.outside / "secreto.md", self.root / MERGED / "copia.md")
        except (OSError, NotImplementedError):
            self.skipTest("El sistema de archivos no admite enlaces duros.")
        self.check_file_ignored("copia.md")

    def test_hardlinked_job_json_is_not_a_job(self):
        target = self.root / "52-duro"
        target.mkdir()
        try:
            os.link(self.outside / "job.json", target / "job.json")
        except (OSError, NotImplementedError):
            self.skipTest("El sistema de archivos no admite enlaces duros.")
        self.serve()
        data = self.get_json("/api/jobs")
        self.assertEqual([j["id"] for j in data["jobs"]], [MERGED])
        self.assertIn("52-duro", " ".join(data["warnings"]))
        self.assertEqual(self.request("/api/jobs/52-duro/files")[0], 404)


class PrototypeKeyTests(ServerMixin, TempDirMixin, unittest.TestCase):
    """m2: stage names from job data are data, never object-prototype lookups."""

    def setUp(self):
        super().setUp()
        root = self.tmp / "jobs"
        shutil.copytree(FIXTURES / MERGED, root / MERGED)
        events = root / MERGED / "events.jsonl"
        extra = [{"from": "constructor", "to": "__proto__", "duration_s": 5,
                  "model": "x/y", "tier": "T1"},
                 {"from": "__proto__", "to": "toString", "duration_s": 7}]
        events.write_text(events.read_text(encoding="utf-8")
                          + "".join(json.dumps(e) + "\n" for e in extra), encoding="utf-8")
        self.start(root)

    def tearDown(self):
        self.stop()
        super().tearDown()

    def test_prototype_stage_names_are_returned_as_data(self):
        job = self.get_json("/api/jobs")["jobs"][0]
        self.assertEqual(job["durations"]["constructor"], 5)
        self.assertEqual(job["durations"]["__proto__"], 7)
        self.assertIn({"stage": "constructor", "model": "x/y", "tier": "T1"}, job["models"])

    def test_board_js_lookups_are_own_property_only(self):
        js = (BOARD_DIR / "board.js").read_text(encoding="utf-8")
        self.assertIn("Object.hasOwn", js)
        self.assertIn("Object.create(null)", js)
        for table in ("STAGE_ROLE", "RISK", "ICON"):
            with self.subTest(table=table):
                self.assertIsNone(re.search(rf"\b{table}\[", js), f"{table}[...] directo")


class SocketTimeoutTests(unittest.TestCase):
    """m5: a connection that never sends headers does not hold a thread forever."""

    def test_headerless_connection_is_closed(self):
        timeout = 1
        server = board.make_server(FIXTURES, host="127.0.0.1", port=0, now=lambda: NOW,
                                   quiet=True, request_timeout=timeout)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with socket.create_connection(server.server_address[:2], timeout=10) as raw:
                raw.settimeout(timeout + 5)
                start = time.monotonic()
                try:
                    data = raw.recv(1024)
                except ConnectionResetError:
                    data = b""
                except socket.timeout:
                    self.fail("El servidor no cerró la conexión sin headers.")
                self.assertEqual(data, b"")
                self.assertLess(time.monotonic() - start, timeout + 5)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(5)


class LoopbackTests(unittest.TestCase):
    """m6: all of 127.0.0.0/8 and ::1 are this machine."""

    def test_is_loopback(self):
        for host in ("127.0.0.1", "127.0.0.2", "127.255.255.254", "::1", "[::1]",
                     "localhost", "LOCALHOST"):
            with self.subTest(host=host):
                self.assertTrue(board.is_loopback(host))
        for host in ("0.0.0.0", "::", "192.168.1.2", "128.0.0.1", "10.0.0.1",
                     "localhost.evil.com", "", "127.0.0.1.evil.com"):
            with self.subTest(host=host):
                self.assertFalse(board.is_loopback(host))

    def test_other_loopback_address_checks_host_and_accepts_itself(self):
        try:
            server = board.make_server(FIXTURES, host="127.0.0.2", port=0, now=lambda: NOW,
                                       quiet=True)
        except OSError:
            self.skipTest("Este sistema no escucha en 127.0.0.2.")
        self.assertTrue(server.RequestHandlerClass.check_host)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        try:
            for host, expected in ((f"127.0.0.2:{port}", 200), ("localhost", 200),
                                   ("evil.com", 400)):
                with self.subTest(host=host):
                    conn = http.client.HTTPConnection("127.0.0.2", port, timeout=10)
                    try:
                        conn.request("GET", "/api/jobs", headers={"Host": host})
                        resp = conn.getresponse()
                        resp.read()
                        self.assertEqual(resp.status, expected)
                    finally:
                        conn.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(5)


class EnvReportBoardTests(TempDirMixin, unittest.TestCase):
    """Unhobbling S3: an agent's env-*.md report shows among the job's warnings."""

    def build(self, files):
        job_dir = self.tmp / "40-x"
        job_dir.mkdir(exist_ok=True)
        for name, text in files.items():
            (job_dir / name).write_text(text, encoding="utf-8")
        raw = {"id": "40-x", "issue": 40, "title": "X", "stage": "build",
               "started": "2025-06-06T10:00:00Z", "stage_since": "2025-06-06T11:00:00Z"}
        return board.build_job("40-x", job_dir, raw, NOW)

    def test_each_report_is_a_warning_with_its_file_and_first_line(self):
        j = self.build({"env-cortadora-build-2.md": "\nFalta pytest en el worktree.\nDetalle.\n",
                        "env-guia-spec.md": "El guard negó leer docs/api.md.\n"})
        self.assertEqual(j["warnings"], [
            "Reporte del entorno (env-cortadora-build-2.md): Falta pytest en el worktree.",
            "Reporte del entorno (env-guia-spec.md): El guard negó leer docs/api.md."])

    def test_an_empty_report_still_shows_its_file(self):
        j = self.build({"env-reina-approve-1.md": "  \n"})
        self.assertEqual(j["warnings"], ["Reporte del entorno (env-reina-approve-1.md): (vacío)"])

    def test_prefix_is_matched_in_any_case(self):
        j = self.build({"ENV-Cortadora-build-1.md": "Falta pytest.\n"})
        self.assertEqual(j["warnings"],
                         ["Reporte del entorno (ENV-Cortadora-build-1.md): Falta pytest."])

    def test_a_root_env_file_is_never_a_review(self):
        j = self.build({"env-review-code.md": "VERDICT: CHANGES\nBLOCKER: x\n"})
        self.assertEqual(j["rounds"], [])
        self.assertEqual(j["warnings"],
                         ["Reporte del entorno (env-review-code.md): VERDICT: CHANGES"])

    def test_a_long_first_line_is_cut_to_199_chars_and_an_ellipsis(self):
        j = self.build({"env-a.md": "x" * 500 + "\n"})
        self.assertEqual(j["warnings"], ["Reporte del entorno (env-a.md): " + "x" * 199 + "…"])

    def test_other_files_add_no_warning(self):
        self.assertEqual(self.build({"spec.md": "STATUS: READY\n", "notes.md": "x\n"})["warnings"], [])


class AwaitingMergeBoardTests(TempDirMixin, unittest.TestCase):
    """S13: a PR waiting for your merge is shown like needs-human: «te toca mergear»."""

    def build(self, **raw):
        job_dir = self.tmp / "40-x"
        job_dir.mkdir(exist_ok=True)
        base = {"id": "40-x", "issue": 40, "title": "X", "stage": "awaiting-merge", "pr": 41,
                "started": "2025-06-06T10:00:00Z", "stage_since": "2025-06-06T11:00:00Z"}
        return board.build_job("40-x", job_dir, {**base, **raw}, NOW)

    def test_awaiting_merge_is_a_human_card_with_the_pr_link(self):
        j = self.build(pr_url="https://github.com/o/r/pull/41")
        self.assertEqual((j["stage"], j["column"], j["state"]),
                         ("awaiting-merge", "human", "human"))
        self.assertEqual(j["pr_url"], "https://github.com/o/r/pull/41")

    def test_only_https_pr_urls_reach_the_board(self):
        for bad in ("javascript:alert(1)", "http://github.com/o/r/pull/41", 41, None):
            with self.subTest(url=bad):
                self.assertIsNone(self.build(pr_url=bad)["pr_url"])

    def test_stats_count_awaiting_merge_as_needing_you(self):
        waiting = self.build()
        running = dict(waiting, stage="review", id="41-y")
        stats = board.stats([waiting, running])
        self.assertEqual((stats["needs_human"], stats["active"]), (1, 1))

    def test_board_js_tells_how_to_approve_without_changes(self):
        js = (BOARD_DIR / "board.js").read_text(encoding="utf-8")
        # S1 (monitoreo 2): the text comes from the payload (feedback.APPROVE_HINT), no JS copy.
        self.assertIn("data.approve_hint", js)
        self.assertNotIn("responde solo `APPROVE`", js)

    def test_board_js_labels_awaiting_merge(self):
        js = (BOARD_DIR / "board.js").read_text(encoding="utf-8")
        self.assertIn('case "awaiting-merge": return "te toca mergear";', js)
        self.assertIn('"awaiting-merge"', js)


class StalledBoardTests(ServerMixin, TempDirMixin, unittest.TestCase):
    """A1 (S7): `/api/jobs` exposes the stall of a running job (elapsed/limit and the message)."""

    MESSAGE = ("sin avance hace 36 min 20 s (límite 20 min 0 s): "
               "retómalo con /atta run o atta work")

    def setUp(self):
        super().setUp()
        self.root = self.tmp / "jobs"
        self.root.mkdir()
        for jid in (MERGED, ESCALATED, IN_REVIEW):
            shutil.copytree(FIXTURES / jid, self.root / jid)
        self.config = self.tmp / "config.json"
        self.config.write_text("{}", encoding="utf-8")

    def payload(self):
        return board.jobs_payload(self.root, NOW, self.config)

    def by_id(self):
        return {j["id"]: j for j in self.payload()["jobs"]}

    def edit(self, jid, **fields):
        path = self.root / jid / "job.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data.update(fields)
        path.write_text(json.dumps(data), encoding="utf-8")

    def test_stalled_job_carries_elapsed_limit_and_message_through_the_server(self):
        self.start(self.root)
        self.addCleanup(self.stop)
        # served with the repo config (defaults): the review fixture sits 2180 s in `review`
        got = {j["id"]: j for j in self.get_json("/api/jobs")["jobs"]}
        self.assertEqual(got[IN_REVIEW]["stall"],
                         {"elapsed_s": 2180, "limit_s": 1200, "message": self.MESSAGE})
        self.assertNotIn("stall", got[MERGED])
        self.assertNotIn("stall", got[ESCALATED])

    def test_exactly_at_the_limit_is_not_stalled(self):
        self.config.write_text(json.dumps({"stage_timeouts_s": {"review": 2180}}))
        self.assertNotIn("stall", self.by_id()[IN_REVIEW])
        self.config.write_text(json.dumps({"stage_timeouts_s": {"review": 2179}}))
        self.assertEqual(self.by_id()[IN_REVIEW]["stall"]["limit_s"], 2179)

    def test_pending_agent_starts_the_clock(self):
        self.edit(IN_REVIEW, pending_agent={"stage": "review", "agent": "atta-jardineras",
                                            "model": "sonnet", "at": "2025-06-06T11:55:00Z"})
        self.assertNotIn("stall", self.by_id()[IN_REVIEW])
        self.edit(IN_REVIEW, pending_agent={"stage": "review", "agent": "atta-jardineras",
                                            "model": "sonnet", "at": "2025-06-06T11:39:59Z"})
        self.assertEqual(self.by_id()[IN_REVIEW]["stall"]["elapsed_s"], 1201)

    def test_human_and_terminal_jobs_are_never_stalled(self):
        self.config.write_text(json.dumps({"stage_timeouts_s": {"review": 1}}))
        by_id = self.by_id()
        self.assertEqual((by_id[MERGED]["stage"], by_id[ESCALATED]["stage"]),
                         ("merged", "needs-human"))
        self.assertNotIn("stall", by_id[MERGED])
        self.assertNotIn("stall", by_id[ESCALATED])

    def test_payload_of_a_job_that_is_not_stalled_is_unchanged(self):
        self.config.write_text(json.dumps({"stage_timeouts_s": {"review": 99999}}))
        j = self.by_id()[IN_REVIEW]
        self.assertNotIn("stall", j)
        self.assertEqual(list(j), [
            "id", "issue", "title", "pr", "pr_url", "issue_url", "author", "branch", "stage", "stage_since",
            "from_stage", "started", "ended", "column", "state", "risk", "surfaces", "intake_decision", "decision",
            "human_reason", "human", "gate_failure", "counters", "escalated_from", "approvable", "human_round", "round", "rounds", "latest", "durations", "blocked",
            "elapsed_s", "cost_usd", "tier", "models", "warnings"])

    def test_board_is_read_only_when_stalled(self):
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        self.payload()
        self.assertEqual({p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}, before)

    def test_board_js_and_css_show_the_marker(self):
        js = (BOARD_DIR / "board.js").read_text(encoding="utf-8")
        # One chip for rows and cards («⚠ sin avance», the message as its title) and the full
        # message in the detail box (the Mesa/Camino redesign replaced the card and drawer copies).
        self.assertEqual(js.count("j.stall.message"), 2)
        self.assertIn('title: j.stall.message }, "⚠ sin avance")', js)
        self.assertEqual(js.count('"⚠ " + j.stall.message'), 1)
        css = (BOARD_DIR / "board.css").read_text(encoding="utf-8")
        self.assertIn(".stall {", css)


class BoardAssetsTests(unittest.TestCase):
    def test_tokens_are_a_copy_of_the_brand(self):
        self.assertEqual((BOARD_DIR / "tokens.css").read_bytes(),
                         (REPO_ROOT / "brand" / "tokens.css").read_bytes())

    def test_no_external_urls_and_no_inner_html(self):
        for path in BOARD_DIR.iterdir():
            # The SVG namespace is an identifier, never fetched.
            text = path.read_text(encoding="utf-8").replace("http://www.w3.org/2000/svg", "")
            with self.subTest(path=path.name):
                for bad in ("http://", "https://", "//cdn", "@import", "url("):
                    self.assertNotIn(bad, text)
                self.assertNotIn("innerHTML", text)
                self.assertNotIn("insertAdjacentHTML", text)
                self.assertNotIn("document.write", text)

    def test_cli_help(self):
        out = subprocess.run([sys.executable, str(REPO_ROOT / "atta" / "bin" / "board.py"), "--help"],
                             capture_output=True, text=True, encoding="utf-8",
                             errors="replace", timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        for flag in ("--jobs-dir", "--port", "--host"):
            self.assertIn(flag, out.stdout)


class StageTimeoutEventBoardTests(unittest.TestCase):
    def test_stage_timeout_events_add_no_stage_time(self):
        # F4 T5: `stage_timeout` has no from/duration_s, so it never counts as a stage duration.
        events = [{"event": "stage_timeout", "stage": "intake", "agent": "atta-exploradora",
                   "model": "haiku", "limit_s": 600, "elapsed_s": 700, "outcome": "retry"},
                  {"from": "intake", "to": "spec", "duration_s": 5}]
        self.assertEqual(board.durations(events), {"intake": 5})


class BlockedTimeBoardTests(TempDirMixin, unittest.TestCase):
    """F4.x T3 (S3): BLOCKED-BY time is its own figure; the stage p50 uses the clean duration."""

    def make(self, jid, evs):
        job_dir = self.tmp / jid
        job_dir.mkdir()
        (job_dir / "events.jsonl").write_text(
            "".join(json.dumps(e) + "\n" for e in evs), encoding="utf-8")
        raw = {"id": jid, "issue": int(jid.split("-")[0]), "title": jid, "stage": "spec",
               "started": "2025-06-06T10:00:00Z", "stage_since": "2025-06-06T11:00:00Z"}
        return board.build_job(jid, job_dir, raw, NOW)

    def test_blocked_is_separate_and_p50_is_clean(self):
        a = self.make("20-a", [{"from": "intake", "to": "spec", "duration_s": 10,
                                "blocked_s": 2559}])
        b = self.make("21-b", [{"from": "intake", "to": "spec", "duration_s": 30}])
        self.assertEqual((a["durations"], a["blocked"]), ({"intake": 10}, {"intake": 2559}))
        self.assertEqual((b["durations"], b["blocked"]), ({"intake": 30}, {}))
        stats = board.stats([a, b])
        self.assertEqual(stats["p50"]["intake"], 20)
        self.assertEqual(stats["blocked"], {"intake": 2559})

    def test_blocked_sums_per_stage_and_ignores_bad_values(self):
        evs = [{"from": "intake", "to": "spec", "duration_s": 1, "blocked_s": 5},
               {"from": "spec", "to": "build", "duration_s": 1, "blocked_s": "x"},
               {"from": "intake", "to": "spec", "duration_s": 1, "blocked_s": 2.5},
               {"from": "build", "to": "gate", "duration_s": 1, "blocked_s": True}]
        self.assertEqual(board.blocked(evs), {"intake": 7.5})

    def test_no_blocked_job_has_empty_blocked_stats(self):
        b = self.make("21-b", [{"from": "intake", "to": "spec", "duration_s": 30}])
        self.assertEqual(board.stats([b])["blocked"], {})

    def test_board_js_shows_blocked(self):
        js = (BOARD_DIR / "board.js").read_text(encoding="utf-8")
        self.assertIn("st.blocked", js)
        self.assertIn("j.blocked", js)
        self.assertIn("bloqueado", js)


if __name__ == "__main__":
    unittest.main()


class ConductorBoardTests(ServerMixin, TempDirMixin, unittest.TestCase):
    """S7: /api/jobs exposes the conductor like `atta work --status` decides it (lock liveness)."""

    def setUp(self):
        super().setUp()
        shutil.copytree(FIXTURES, self.tmp / "jobs")
        self.jobs = self.tmp / "jobs"
        self.work = self.jobs / ".work"
        self.start(self.jobs)
        self.addCleanup(self.stop)

    def conductor(self):
        return self.get_json("/api/jobs")["conductor"]

    def write_status(self, **status):
        self.work.mkdir(exist_ok=True)
        (self.work / "status.json").write_text(json.dumps(status), encoding="utf-8")

    def test_missing_status_file_is_stopped(self):
        self.assertEqual(self.conductor(), {"state": "stopped", "last_pass_at": None})

    def test_status_says_running_but_nobody_holds_the_lock_is_stopped(self):
        self.write_status(running=True, pid=4242, last_pass_at="2025-06-06T11:59:00Z")
        self.assertEqual(self.conductor(),
                         {"state": "stopped", "last_pass_at": "2025-06-06T11:59:00Z"})

    def test_running_when_the_lock_is_held(self):
        self.write_status(running=True, pid=4242, last_pass_at="2025-06-06T11:59:00Z")
        with job_lock(self.work):
            self.assertEqual(self.conductor(), {"state": "running", "pid": 4242,
                                                "last_pass_at": "2025-06-06T11:59:00Z"})

    def test_paused_when_the_marker_exists_and_the_lock_is_held(self):
        self.write_status(running=True, pid=4242, last_pass_at=None)
        (self.work / work.PAUSE_FILE).write_text("", encoding="utf-8")
        with job_lock(self.work):
            self.assertEqual(self.conductor(),
                             {"state": "paused", "pid": 4242, "last_pass_at": None})

    def test_pause_marker_without_a_live_conductor_is_stopped(self):
        self.write_status(running=False, last_pass_at="2025-06-06T11:00:00Z")
        (self.work / work.PAUSE_FILE).write_text("", encoding="utf-8")
        self.assertEqual(self.conductor()["state"], "stopped")

    def test_unreadable_status_file_is_stopped(self):
        self.work.mkdir()
        (self.work / "status.json").write_text("{nope", encoding="utf-8")
        self.assertEqual(self.conductor(), {"state": "stopped", "last_pass_at": None})

    def test_reading_never_creates_the_lock_or_status_files(self):
        self.conductor()
        self.assertFalse(self.work.exists())

    def test_work_dir_is_not_listed_as_a_job(self):
        self.write_status(running=False)
        ids = [j["id"] for j in self.get_json("/api/jobs")["jobs"]]
        self.assertNotIn(".work", ids)
        self.assertEqual(len(ids), 5)


class WaitingOnTests(TempDirMixin, unittest.TestCase):
    """C3 (S6, M2): /api/jobs says that a job in build waits for an overlapping job, and on whom."""

    def setUp(self):
        super().setUp()
        self.root = self.tmp / "atta" / "jobs"
        self.cfg = self.tmp / "config.json"

    def job(self, issue, stage, files, **extra):
        jid = f"{issue}-tarea"
        folder = self.root / jid
        folder.mkdir(parents=True)
        data = {"id": jid, "issue": issue, "title": f"Tarea {issue}", "stage": stage,
                "stage_since": "2025-06-06T11:00:00Z", "started": "2025-06-06T10:00:00Z",
                "total_rounds": 0, **extra}
        (folder / "job.json").write_text(json.dumps(data), encoding="utf-8")
        (folder / "spec.md").write_text(f"# Spec\n\nFILES: {files}\n", encoding="utf-8")
        return jid

    def jobs(self, cfg=None):
        if cfg is not None:
            self.cfg.write_text(json.dumps(cfg), encoding="utf-8")
        payload = board.jobs_payload(self.root, NOW, self.cfg)
        return {j["id"]: j for j in payload["jobs"]}

    def test_held_job_shows_who_it_waits_for(self):
        self.job(60, "gate", "calc.py, tests/test_calc.py", total_rounds=1)
        held = self.job(61, "build", "calc.py, tests/test_calc.py")
        jobs = self.jobs()
        self.assertEqual(jobs[held]["waiting"], {
            "reason": "espera a #60: comparte calc.py, tests/test_calc.py.", "blockers": [60]})
        self.assertNotIn("waiting", jobs["60-tarea"])

    def test_no_overlap_started_job_or_other_mode_has_no_key(self):
        self.job(60, "gate", "calc.py", total_rounds=1)
        free = self.job(62, "build", "other.py")
        started = self.job(61, "build", "calc.py", total_rounds=1)
        held = self.job(63, "build", "calc.py")
        jobs = self.jobs()
        self.assertTrue(all("waiting" not in jobs[j] for j in (free, started)))
        self.assertIn("waiting", jobs[held])
        for mode in ("warn", "off"):
            self.assertNotIn("waiting", self.jobs({"scope": {"overlap": mode}})[held], mode)

    def test_claimed_higher_job_holds_the_lower_one(self):
        self.job(61, "build", "calc.py", build_claimed_at="2025-06-06T11:00:00Z")
        held = self.job(60, "build", "calc.py")
        jobs = self.jobs()
        self.assertEqual(jobs[held]["waiting"],
                         {"reason": "espera a #61: comparte calc.py.", "blockers": [61]})
        self.assertNotIn("waiting", jobs["61-tarea"])

    def test_blocker_closed_without_a_merged_job_does_not_show_a_wait(self):  # m2'
        # #9 has no job at all (its issue may be closed): `atta next` asks GitHub, the board
        # cannot, so it shows only waits that are certain (a blocker with a non-terminal job).
        job = self.job(61, "build", "b.py", intake={"blocked_by": [9]})
        self.assertNotIn("waiting", self.jobs()[job])
        self.job(9, "gate", "a.py", total_rounds=1)
        self.assertEqual(self.jobs()[job]["waiting"],
                         {"reason": "espera a #9: todavía no está mergeado.", "blockers": [9]})

    def test_a_worktree_folder_does_not_hide_the_wait(self):  # m3' replaced by T4 (L10)
        project = self.tmp / "proyecto"
        (project / ".worktrees" / "61-tarea").mkdir(parents=True)
        self.root = self.tmp / "fuera" / "jobs"
        self.job(60, "gate", "calc.py", total_rounds=1)
        held = self.job(61, "build", "calc.py")
        payload = board.jobs_payload(self.root, NOW, self.cfg, project_root=project)
        jobs = {j["id"]: j for j in payload["jobs"]}
        self.assertEqual(jobs[held]["waiting"]["blockers"], [60])

    def test_blocked_by_wait_shows_too(self):
        self.job(60, "build", "a.py", total_rounds=1)
        job = self.job(61, "build", "b.py", intake={"blocked_by": [60]})
        self.assertEqual(self.jobs()[job]["waiting"],
                         {"reason": "espera a #60: todavía no está mergeado.", "blockers": [60]})

    def test_unreadable_jobs_or_specs_do_not_break_the_payload(self):
        self.job(60, "gate", "calc.py")
        (self.root / "70-roto").mkdir()
        (self.root / "70-roto" / "job.json").write_text("{no", encoding="utf-8")
        held = self.job(61, "build", "calc.py")
        (self.root / held / "spec.md").write_bytes(b"\xff\xfe")
        self.assertNotIn("waiting", self.jobs()[held])


class ConductorNoteTests(ServerMixin, TempDirMixin, unittest.TestCase):
    """U7 S2: /api/jobs exposes `conductor_note` per job only when status.json has it."""

    def setUp(self):
        super().setUp()
        shutil.copytree(FIXTURES, self.tmp / "jobs")
        self.jobs = self.tmp / "jobs"
        self.work = self.jobs / ".work"
        self.start(self.jobs)
        self.addCleanup(self.stop)

    def write_status(self, data):
        self.work.mkdir(exist_ok=True)
        (self.work / "status.json").write_text(
            data if isinstance(data, str) else json.dumps(data), encoding="utf-8")

    def notes(self):
        return {j["id"]: j.get("conductor_note") for j in self.get_json("/api/jobs")["jobs"]}

    def test_no_status_or_no_notes_means_no_key(self):
        for data in (None, {"summary": {GATE_FAILED: "stopped: x"}}, "{nope", {"guard": [1]},
                     {"stopped": {"x": 3}, "guard": {"x": [], "y": ["z"]}}):
            with self.subTest(data=data):
                if data is not None:
                    self.write_status(data)
                payload = self.get_json("/api/jobs")
                self.assertTrue(all("conductor_note" not in j for j in payload["jobs"]))

    def test_stopped_and_guard_kinds(self):
        self.write_status({
            "stopped": {ESCALATED: {"text": "atta next salió 2: x", "at": "2025-06-06T11:00:00Z"}},
            "guard": {IN_REVIEW: [{"at": "2025-06-06T10:00:00Z", "agent": "atta-cortadora",
                                   "text": "viejo"},
                                  {"at": "2025-06-06T11:30:00Z", "agent": "atta-cortadora",
                                   "text": "no dejo pasar python3 por un heredoc"}],
                      "99-no-existe": [{"at": "t", "agent": "a", "text": "fantasma"}]}})
        jobs = {j["id"]: j for j in self.get_json("/api/jobs")["jobs"]}
        self.assertEqual(jobs[ESCALATED]["conductor_note"],
                         {"kind": "stopped", "text": "atta next salió 2: x",
                          "at": "2025-06-06T11:00:00Z"})
        self.assertEqual(jobs[IN_REVIEW]["conductor_note"],
                         {"kind": "guard", "text": "no dejo pasar python3 por un heredoc",
                          "at": "2025-06-06T11:30:00Z", "agent": "atta-cortadora"})
        self.assertNotIn("conductor_note", jobs[MERGED])
        self.assertEqual(len(jobs), 5)

    def test_stopped_wins_over_guard_and_text_is_bounded(self):
        self.write_status({"stopped": {ESCALATED: {"text": "z" * 5000, "at": 7}},
                           "guard": {ESCALATED: [{"at": "t", "agent": "a", "text": "g"}]}})
        note = self.notes()[ESCALATED]
        self.assertEqual((note["kind"], len(note["text"]), note["at"]),
                         ("stopped", board.NOTE_MAX, None))

    def test_stopped_job_counts_as_needing_you_while_its_stage_holds(self):  # S3
        self.write_status({"stopped": {GATE_FAILED: {
            "text": "`atta gate x` salió con código 2: base_ref ya contiene HEAD",
            "at": "2025-06-06T11:00:00Z", "stage": "build"}}})
        payload = self.get_json("/api/jobs")
        jobs = {j["id"]: j for j in payload["jobs"]}
        self.assertEqual(jobs[GATE_FAILED]["conductor_note"]["kind"], "stopped")
        self.assertIn("salió con código 2", jobs[GATE_FAILED]["conductor_note"]["text"])
        # the fixture has one needs-human job; the stopped one makes two, and leaves «active»
        self.assertEqual((payload["stats"]["needs_human"], payload["stats"]["active"]), (2, 1))

    def test_stopped_note_vanishes_when_the_job_moved_to_another_stage(self):  # S3
        self.write_status({"stopped": {GATE_FAILED: {
            "text": "viejo", "at": "2025-06-06T11:00:00Z", "stage": "gate"}}})
        payload = self.get_json("/api/jobs")
        jobs = {j["id"]: j for j in payload["jobs"]}
        self.assertNotIn("conductor_note", jobs[GATE_FAILED])
        self.assertEqual((payload["stats"]["needs_human"], payload["stats"]["active"]), (1, 2))

    def test_stopped_closed_job_is_not_counted(self):  # S3
        self.write_status({"stopped": {MERGED: {"text": "x", "at": "t", "stage": "merged"}}})
        self.assertEqual(self.get_json("/api/jobs")["stats"]["needs_human"], 1)

    def test_view_counts_stopped_jobs_in_the_author_figures(self):  # S3
        js = (BOARD_DIR / "board.js").read_text(encoding="utf-8")
        self.assertIn('j.conductor_note.kind === "stopped")).length;', js)

    def test_reading_writes_nothing_and_adds_no_write_endpoint(self):
        self.write_status({"stopped": {ESCALATED: {"text": "x", "at": "t"}}})
        before = tree(self.jobs)
        self.notes()
        self.assertEqual(tree(self.jobs), before)
        for method in ("POST", "PUT", "DELETE", "PATCH"):
            status, headers, _ = self.request("/api/jobs", method=method)
            self.assertEqual((status, headers["allow"]), (405, "GET, HEAD"))

    def test_view_shows_the_notes_with_text_nodes_and_not_the_culona_token(self):
        js = (BOARD_DIR / "board.js").read_text(encoding="utf-8")
        css = (BOARD_DIR / "board.css").read_text(encoding="utf-8")
        self.assertIn("Detenido por el conductor: ", js)
        self.assertIn("Para retomarlo, reinicia atta work o mueve el job.", js)
        self.assertIn("El guard negó un comando: ", js)
        rules = re.findall(r"\.cnote[^{]*\{[^}]*\}", css)
        self.assertTrue(rules)
        self.assertNotIn("--culona", "".join(rules))


class WaitingViewTests(unittest.TestCase):
    """C3 (S6, M2): the view shows `waiting.reason` (card, row and detail) as plain text."""

    def setUp(self):
        self.js = (BOARD_DIR / "board.js").read_text(encoding="utf-8")
        self.css = (BOARD_DIR / "board.css").read_text(encoding="utf-8")

    def test_view_renders_waiting_in_row_card_and_detail(self):
        self.assertIn("function waitingNote(", self.js)
        self.assertIn("j.waiting", self.js)
        self.assertIn("cnote-wait", self.js)
        self.assertEqual(self.js.count("waitingNote(j"), 4)  # the definition, row, card and detail
        self.assertIn("Espera: ", self.js)

    def test_waiting_text_goes_through_text_nodes_and_css_has_its_rule(self):
        body = self.js[self.js.index("function waitingNote("):]
        body = body[:body.index("\n  }\n")]
        self.assertNotIn("innerHTML", body)
        rules = re.findall(r"\.cnote-wait[^{]*\{[^}]*\}", self.css)
        self.assertTrue(rules)
        self.assertNotIn("--culona", "".join(rules))


class IssueUrlAndReadOnlyTests(ServerMixin, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.start(FIXTURES)

    @classmethod
    def tearDownClass(cls):
        cls.stop()

    def test_issue_url_is_exposed(self):
        jobs = {j["id"]: j for j in self.get_json("/api/jobs")["jobs"]}
        self.assertEqual(jobs[MERGED]["issue_url"], "https://github.com/colonia/tienda/issues/31")

    def test_only_https_issue_urls_reach_the_board(self):
        for bad in ("javascript:alert(1)", "http://github.com/o/r/issues/1", 3, None):
            with self.subTest(url=bad):
                job = board.build_job("40-x", FIXTURES / "nope", {"issue_url": bad}, NOW)
                self.assertIsNone(job["issue_url"])

    def test_still_no_other_write_endpoints(self):
        for method in ("POST", "PUT", "DELETE", "PATCH"):
            for path in ("/api/jobs", f"/api/jobs/{MERGED}/file?path=spec.md",
                         f"/api/jobs/{MERGED}/files", f"/api/jobs/{ESCALATED}/reply/x",
                         f"/api/jobs/{ESCALATED}/feedback", "/", "/board.js"):
                with self.subTest(method=method, path=path):
                    status, headers, _ = self.request(path, method=method)
                    self.assertEqual(status, 405)
                    self.assertEqual(headers["allow"], "GET, HEAD")


class BoardViewContractTests(unittest.TestCase):
    def test_close_button_sits_above_the_sticky_header(self):
        # The sticky .d-head (position: relative) comes after the ✕ in the DOM: without its own
        # z-index the header took the button's clicks (checked in headless Chrome).
        css = self.read("board.css")
        rule = re.search(r"\.d-close \{([^}]*)\}", css).group(1)
        self.assertRegex(rule, r"position:\s*absolute")
        self.assertRegex(rule, r"z-index:\s*[1-9]")
        self.assertRegex(css, r"\.d-head \{[^}]*position:\s*relative")

    def test_reply_confirmation_is_shown_for_a_limited_time(self):
        js = self.read("board.js")
        self.assertIn("const REPLY_SHOWN_MS = 60000;", js)
        self.assertIn("st.doneAt = Date.now();", js)

    def test_inline_code_regex_is_linear_on_unclosed_backticks(self):  # S5, L6 B1
        node = shutil.which("node")
        if not node:
            self.skipTest("node no disponible")
        line = next(l.strip() for l in self.read("board.js").splitlines()
                    if l.strip().startswith("const INLINE = "))
        script = (line + "\nconst t='x '+'`'.repeat(999)+'a'.repeat(999);"
                  "const s=Date.now();for(let i=0;i<20;i++){const r=new RegExp(INLINE.source,'g');"
                  "while(r.exec(t));}console.log(Date.now()-s);"
                  "const m=new RegExp(INLINE.source,'g').exec('usa ``a`b`` y `c`');"
                  "console.log(m[1]+'|'+m[2]);")
        out = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr)
        elapsed, match = out.stdout.split()
        self.assertLess(int(elapsed), 500)
        self.assertEqual(match, "``|a`b")  # ordinary code spans still match

    """The JS/CSS are checked in a real browser by hand; these pin the strings and hooks the
    suite can see (S4-S7)."""

    def read(self, name):
        return (BOARD_DIR / name).read_text(encoding="utf-8")

    def test_conductor_banner_text(self):
        self.assertIn("El conductor está detenido: nadie va a detectar tus merges ni tomar "
                      "trabajo nuevo. Arráncalo con atta work.", self.read("board.js"))

    def test_view_has_exactly_the_reply_and_the_three_action_write_calls(self):
        js = self.read("board.js")
        self.assertEqual(js.count('method: "POST"'), 2)  # reply + the needs-human buttons (T7)
        self.assertIn('"/reply"', js)
        for action in ("reject", "retry-gate", "retry-handoff"):
            self.assertIn(f'"{action}": "{action}"', js)
        for bad in ("method: 'POST'", '"PUT"', '"DELETE"', '"PATCH"', "XMLHttpRequest",
                    "sendBeacon"):
            self.assertNotIn(bad, js)

    def test_page_carries_the_token_slot_and_no_longer_says_read_only(self):
        html = self.read("index.html")
        self.assertIn(board.TOKEN_META.decode(), html)
        self.assertNotIn("solo lectura", html)

    def test_page_hooks(self):
        html = self.read("index.html")
        # The resizable drawer (d-handle) became the fixed detail pane; the view switch, the
        # connection state and the two views are the new hooks.
        for hook in ('id="reader"', 'id="conductor-banner"', 'id="conductor-chip"',
                     'id="view-mesa"', 'id="view-camino"', 'id="detail"', 'id="v-mesa"',
                     'id="v-camino"', 'id="conn-strip"', 'id="retry"', 'id="projects"'):
            self.assertIn(hook, html)
        self.assertNotIn('id="d-handle"', html)
        self.assertIn('data-slot": "reply"', self.read("board.js"))

    def test_drawer_list_has_no_inner_scroll_box(self):
        self.assertNotIn("max-height: 320px", self.read("board.css"))


FAKEGH = REPO_ROOT / "tests" / "fakegh" / "fakegh.py"
ISSUE_URL = "https://github.com/colonia/tienda/issues/36"


def tree(path):
    """{relative path: bytes} of every file under `path` (the lock file is not state)."""
    return {str(p.relative_to(path)): p.read_bytes() for p in sorted(path.rglob("*"))
            if p.is_file() and p.name != ".lock"}


class ReplyTests(ServerMixin, TempDirMixin, unittest.TestCase):
    """S1, S3: the board's single write, POST /api/jobs/<id>/reply."""

    def setUp(self):
        super().setUp()
        self.jobs_dir = self.tmp / "jobs"
        shutil.copytree(FIXTURES, self.jobs_dir)
        self.gh_state = self.tmp / "gh.json"
        self.set_gh({"user": "ana", "issues": {"36": {
            "number": 36, "url": ISSUE_URL, "author": {"login": "ana"}, "comments": []}}})
        patcher = mock.patch.dict(os.environ, {"ATTA_GH": str(FAKEGH),
                                               "FAKEGH_STATE": str(self.gh_state)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.start(self.jobs_dir)
        self.addCleanup(self.stop)
        self.token = self.server.RequestHandlerClass.token
        self.origin = f"http://127.0.0.1:{self.port}"

    def set_gh(self, state):
        self.gh_state.write_text(json.dumps(state), encoding="utf-8")

    def gh(self):
        return json.loads(self.gh_state.read_text(encoding="utf-8"))

    def set_stage(self, jid, stage):
        path = self.jobs_dir / jid / "job.json"
        job = json.loads(path.read_text(encoding="utf-8"))
        job["stage"] = stage
        path.write_text(json.dumps(job, indent=2) + "\n", encoding="utf-8")

    def headers(self, **over):
        h = {"Origin": self.origin, "X-Atta-Token": self.token,
             "Content-Type": "application/json", "Sec-Fetch-Site": "same-origin"}
        h.update(over)
        return {k: v for k, v in h.items() if v is not None}

    def post(self, jid, body=None, headers=None, raw=None):
        payload = raw if raw is not None else json.dumps(
            {"text": "Sí, usa el campo nuevo."} if body is None else body).encode("utf-8")
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request("POST", f"/api/jobs/{jid}/reply", body=payload,
                         headers=self.headers() if headers is None else headers)
            resp = conn.getresponse()
            data = resp.read()
            return resp.status, {k.lower(): v for k, v in resp.getheaders()}, data
        finally:
            conn.close()

    def assert_refused_untouched(self, status, jid=ESCALATED, **kw):
        before = tree(self.jobs_dir / jid)
        gh_before = self.gh()
        got, headers, body = self.post(jid, **kw)
        self.assertEqual(got, status, body)
        self.assertEqual(headers["cache-control"], "no-store")
        self.assertFalse(any(k.startswith("access-control-") for k in headers), headers)
        error = json.loads(body.decode("utf-8"))
        self.assertEqual(list(error), ["error"])
        self.assertNotIn(self.token, body.decode("utf-8"))
        self.assertEqual(tree(self.jobs_dir / jid), before)
        self.assertEqual(self.gh(), gh_before)
        return error["error"]

    # --- success ---

    def test_needs_human_reply_becomes_feedback_and_the_job_returns_to_build(self):
        text = "Línea 1\n\n  con sangría y tilde: ñ ✓\nsin salto final"
        status, headers, body = self.post(ESCALATED, {"text": text})
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body), {"ok": True, "file": "feedback-1.md", "stage": "build"})
        self.assertEqual(headers["cache-control"], "no-store")
        self.assertFalse(any(k.startswith("access-control-") for k in headers))
        job_dir = self.jobs_dir / ESCALATED
        self.assertEqual((job_dir / "feedback-1.md").read_bytes(), text.encode("utf-8"))
        job = json.loads((job_dir / "job.json").read_text(encoding="utf-8"))
        self.assertEqual(job["stage"], "build")
        last = json.loads((job_dir / "events.jsonl").read_text(encoding="utf-8").splitlines()[-1])
        self.assertEqual((last["from"], last["to"]), ("needs-human", "build"))
        self.assertEqual(self.gh().get("calls", []), [])

    def test_second_reply_gets_the_next_number(self):
        (self.jobs_dir / ESCALATED / "feedback-3.md").write_text("viejo", encoding="utf-8")
        status, _, body = self.post(ESCALATED)
        self.assertEqual((status, json.loads(body)["file"]), (200, "feedback-4.md"))

    def test_reply_is_the_board_stage_view_afterwards(self):
        self.post(ESCALATED)
        job = {j["id"]: j for j in self.get_json("/api/jobs")["jobs"]}[ESCALATED]
        self.assertEqual(job["stage"], "build")

    def needs_info(self, author="ana", operator="ana"):
        self.set_stage(ESCALATED, "needs-info")
        self.set_gh({"user": operator, "issues": {"36": {
            "number": 36, "url": ISSUE_URL, "author": {"login": author}, "comments": []}}})

    def test_needs_info_posts_a_plain_comment_the_author_answer_logic_accepts(self):
        self.needs_info()
        text = "Es para el flujo de pagos.\n\nGracias."
        before = tree(self.jobs_dir / ESCALATED)
        status, _, body = self.post(ESCALATED, {"text": text})
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body), {"ok": True, "issue": 36, "stage": "needs-info"})
        state = self.gh()
        posts = [c for c in state["calls"] if c["argv"][:2] == ["issue", "comment"]]
        self.assertEqual(posts, [{"argv": ["issue", "comment", "36", "--body-file", "-"],
                                  "stdin": text}])
        self.assertEqual(state["comments"], [{"on": "issue", "number": "36", "body": text}])
        self.assertNotIn(github.MARKER, text)
        self.assertEqual(tree(self.jobs_dir / ESCALATED), before)
        # What `atta queue` would read next pass: the question, then this comment.
        question = {"author": {"login": "ana"}, "body": github.sign("exploradora", "¿Para qué?")}
        issue = {"author": {"login": "ana"}, "comments": [
            question, {"author": {"login": "ana"}, "body": state["comments"][0]["body"]}]}
        self.assertTrue(flow.author_answered(issue, "ana"))
        self.assertFalse(flow.author_answered({"author": {"login": "ana"},
                                               "comments": [question]}, "ana"))

    def test_needs_info_by_someone_who_is_not_the_author_is_posted_with_a_note(self):
        self.needs_info(author="bruno", operator="ana")
        status, _, body = self.post(ESCALATED)
        self.assertEqual(status, 200, body)
        data = json.loads(body)
        self.assertIs(data["ok"], True)
        self.assertIn("quien abrió el issue", data["note"])
        self.assertEqual(len(self.gh()["comments"]), 1)
        issue = {"author": {"login": "bruno"}, "comments": [
            {"author": {"login": "ana"}, "body": github.sign("exploradora", "¿Para qué?")},
            {"author": {"login": "ana"}, "body": self.gh()["comments"][0]["body"]}]}
        self.assertFalse(flow.author_answered(issue, "ana"))

    def test_needs_info_gh_failure_is_502_and_changes_nothing(self):
        self.needs_info()
        state = self.gh()
        state["fail"] = {"issue comment": "HTTP 500 boom"}
        self.set_gh(state)
        before = tree(self.jobs_dir / ESCALATED)
        status, _, body = self.post(ESCALATED)
        self.assertEqual(status, 502)
        self.assertIn("boom", json.loads(body)["error"])
        self.assertNotIn(self.token, body.decode("utf-8"))
        self.assertEqual(tree(self.jobs_dir / ESCALATED), before)
        self.assertNotIn("comments", self.gh())

    def test_needs_info_never_posts_to_a_different_issue_than_the_jobs(self):
        self.needs_info()
        state = self.gh()
        state["issues"]["36"]["url"] = "https://github.com/otro/repo/issues/36"
        self.set_gh(state)
        status, _, _ = self.post(ESCALATED)
        self.assertEqual(status, 502)
        self.assertNotIn("comments", self.gh())

    def test_needs_info_without_a_verifiable_issue_url_does_not_post(self):  # S3, L6 A1
        for bad in (None, "http://github.com/otro/repo/issues/36"):
            with self.subTest(issue_url=bad):
                self.needs_info()
                path = self.jobs_dir / ESCALATED / "job.json"
                job = json.loads(path.read_text(encoding="utf-8"))
                job["issue_url"] = bad
                path.write_text(json.dumps(job), encoding="utf-8")
                status, _, _ = self.post(ESCALATED)
                self.assertEqual(status, 409)
                self.assertNotIn("comments", self.gh())

    def test_text_with_the_atta_marker_is_refused(self):
        self.needs_info()
        error = self.assert_refused_untouched(
            400, body={"text": f"{github.MARKER}\nhola"})
        self.assertIn("marca", error)

    # --- refusals: nothing is written ---

    def test_token_missing_or_wrong_is_403(self):
        for headers in (self.headers(**{"X-Atta-Token": None}),
                        self.headers(**{"X-Atta-Token": "x" * 43}),
                        self.headers(**{"X-Atta-Token": ""}),
                        self.headers(**{"X-Atta-Token": self.token + "x"}),
                        self.headers(**{"X-Atta-Token": self.token[:-1]}),
                        self.headers(**{"X-Atta-Token": "ñ" * 43})):
            with self.subTest(token=headers.get("X-Atta-Token")):
                self.assert_refused_untouched(403, headers=headers)

    def test_token_in_the_body_or_the_url_is_not_accepted(self):
        self.assert_refused_untouched(403, body={"text": "hola", "token": self.token},
                                      headers=self.headers(**{"X-Atta-Token": None}))

    def test_origin_must_be_exactly_this_server(self):
        for origin in (None, "null", "http://evil.example", "https://127.0.0.1:%d" % self.port,
                       f"http://127.0.0.1:{self.port + 1}", f"http://localhost:{self.port}",
                       f"{self.origin}/", f"{self.origin}.evil.example", ""):
            with self.subTest(origin=origin):
                self.assert_refused_untouched(403, headers=self.headers(Origin=origin))

    def test_sec_fetch_site_when_present_must_be_same_origin(self):
        for site in ("cross-site", "same-site", "none", ""):
            with self.subTest(site=site):
                self.assert_refused_untouched(403, headers=self.headers(**{"Sec-Fetch-Site": site}))

    def test_without_sec_fetch_site_a_correct_request_works(self):
        status, _, body = self.post(ESCALATED, headers=self.headers(**{"Sec-Fetch-Site": None}))
        self.assertEqual(status, 200, body)

    def test_content_type_must_be_json(self):
        for ctype in (None, "text/plain", "application/x-www-form-urlencoded",
                      "multipart/form-data; boundary=x", "application/jsonx"):
            with self.subTest(ctype=ctype):
                self.assert_refused_untouched(
                    415, headers=self.headers(**{"Content-Type": ctype}))

    def test_json_content_type_with_charset_is_fine(self):
        status, _, _ = self.post(ESCALATED, headers=self.headers(
            **{"Content-Type": "application/json; charset=utf-8"}))
        self.assertEqual(status, 200)

    def test_oversized_body_is_413(self):
        big = json.dumps({"text": "a" * board.MAX_REPLY_BYTES}).encode("utf-8")
        self.assert_refused_untouched(413, raw=big)

    def test_body_at_the_cap_is_accepted(self):
        pad = board.MAX_REPLY_BYTES - len(json.dumps({"text": ""}))
        raw = json.dumps({"text": "a" * pad}).encode("utf-8")
        self.assertEqual(len(raw), board.MAX_REPLY_BYTES)
        status, _, body = self.post(ESCALATED, raw=raw)
        self.assertEqual(status, 200, body)

    def test_bad_bodies_are_400(self):
        for raw in (b"", b"not json", b"{", b'{"text": "a"', b"[]", b'"x"', b"null", b"{}",
                    b'{"text": 5}', b'{"text": null}', b'{"text": ""}', b'{"text": "  \\n "}',
                    b'{"text": ["a"]}', b"\xff\xfe{}", b'{"text": "\xff"}', b'{"text": "\\ud800"}',
                    b"[" * 50000):
            with self.subTest(raw=raw[:30]):
                self.assert_refused_untouched(400, raw=raw)

    def test_missing_content_length_and_chunked_are_refused(self):
        conn = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        try:
            conn.sendall((f"POST /api/jobs/{ESCALATED}/reply HTTP/1.1\r\nHost: 127.0.0.1:{self.port}"
                          f"\r\nOrigin: {self.origin}\r\nX-Atta-Token: {self.token}\r\n"
                          "Content-Type: application/json\r\nTransfer-Encoding: chunked\r\n\r\n"
                          '5\r\n{"a":1}\r\n0\r\n\r\n').encode())
            self.assertIn(b" 400 ", conn.recv(65536).split(b"\r\n")[0] + b" ")
        finally:
            conn.close()
        self.assertEqual(json.loads((self.jobs_dir / ESCALATED / "job.json").read_text(
            encoding="utf-8"))["stage"], "needs-human")

    def test_unknown_or_invalid_job_is_404(self):
        for jid in ("99-no-existe", "x" * 300, "0"):
            with self.subTest(jid=jid):
                got, _, body = self.post(jid)
                self.assertEqual(got, 404, body)
                self.assertEqual(json.loads(body), {"error": "No existe ese job."})

    def test_ids_that_are_not_ids_never_reach_a_job(self):
        before = tree(self.jobs_dir)
        for jid in ("..", "%2e%2e", "36-CIFRAR", ".work", "a/b", "%2fetc"):
            with self.subTest(jid=jid):
                self.assertEqual(self.post(jid)[0], 405)
        self.assertEqual(tree(self.jobs_dir), before)

    def test_unauthenticated_requests_cannot_tell_which_jobs_exist(self):
        for jid in (ESCALATED, "99-no-existe"):
            got, _, _ = self.post(jid, headers=self.headers(**{"X-Atta-Token": None}))
            self.assertEqual(got, 403)

    def test_other_stages_are_409(self):
        for jid in (MERGED, REJECTED, GATE_FAILED, IN_REVIEW):
            with self.subTest(jid=jid):
                error = self.assert_refused_untouched(409, jid=jid)
                self.assertIn("needs-human y needs-info", error)
        for stage in ("awaiting-merge", "build", "merging", "intake"):
            with self.subTest(stage=stage):
                self.set_stage(ESCALATED, stage)
                self.assert_refused_untouched(409)

    def test_a_second_reply_to_the_same_needs_human_is_refused(self):
        self.assertEqual(self.post(ESCALATED)[0], 200)
        before = tree(self.jobs_dir / ESCALATED)
        self.assertEqual(self.post(ESCALATED)[0], 409)
        self.assertEqual(tree(self.jobs_dir / ESCALATED), before)

    def test_foreign_host_is_refused_even_with_token_and_matching_origin(self):
        before = tree(self.jobs_dir / ESCALATED)
        for host in ("evil.example", f"evil.example:{self.port}", "127.0.0.1.evil.example"):
            with self.subTest(host=host):
                conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
                try:
                    headers = self.headers(Origin=f"http://{host}", Host=host)
                    conn.request("POST", f"/api/jobs/{ESCALATED}/reply",
                                 body=b'{"text": "hola"}', headers=headers)
                    resp = conn.getresponse()
                    resp.read()
                    self.assertEqual(resp.status, 400)
                finally:
                    conn.close()
        self.assertEqual(tree(self.jobs_dir / ESCALATED), before)

    def test_non_loopback_server_does_not_accept_replies(self):
        server = board.make_server(self.jobs_dir, host="0.0.0.0", port=0, quiet=True)
        self.assertFalse(server.RequestHandlerClass.check_host)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        try:
            origin = f"http://127.0.0.1:{port}"
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            conn.request("POST", f"/api/jobs/{ESCALATED}/reply", body=b'{"text": "hola"}',
                         headers={"Origin": origin, "Content-Type": "application/json",
                                  "X-Atta-Token": server.RequestHandlerClass.token})
            resp = conn.getresponse()
            resp.read()
            conn.close()
            self.assertEqual(resp.status, 403)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(5)
        self.assertEqual(json.loads((self.jobs_dir / ESCALATED / "job.json").read_text(
            encoding="utf-8"))["stage"], "needs-human")

    def test_preflight_is_never_answered_with_allow_headers(self):
        status, headers, _ = self.request(f"/api/jobs/{ESCALATED}/reply", method="OPTIONS", headers={
            "Origin": "http://evil.example", "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "x-atta-token,content-type"})
        self.assertGreaterEqual(status, 400)
        self.assertFalse(any(k.startswith("access-control-") for k in headers), headers)

    def test_get_on_the_reply_path_does_nothing(self):
        before = tree(self.jobs_dir / ESCALATED)
        status, _, _ = self.request(f"/api/jobs/{ESCALATED}/reply")
        self.assertEqual(status, 404)
        self.assertEqual(tree(self.jobs_dir / ESCALATED), before)

    # --- the token ---

    def test_token_is_only_in_index_html_and_never_in_any_other_response(self):
        status, _, page = self.request("/")
        self.assertEqual(status, 200)
        self.assertIn(f'<meta name="atta-token" content="{self.token}">', page.decode("utf-8"))
        self.assertGreaterEqual(len(self.token), 43)
        self.assertRegex(self.token, r"\A[A-Za-z0-9_-]+\Z")
        paths = ["/api/jobs", "/board.js", "/board.css", "/tokens.css", "/nope", "/api/nope",
                 *[f"/api/jobs/{j}/files" for j in (MERGED, ESCALATED, IN_REVIEW)],
                 f"/api/jobs/{ESCALATED}/file?path=spec.md", f"/api/jobs/{ESCALATED}/file"]
        for path in paths:
            with self.subTest(path=path):
                _, headers, body = self.request(path)
                self.assertNotIn(self.token.encode(), body)
                self.assertNotIn(self.token, "".join(headers.values()))
        status, _, page = self.request("/index.html")
        self.assertIn(self.token, page.decode("utf-8"))

    def test_token_is_not_logged(self):
        server = board.make_server(self.jobs_dir, port=0, quiet=False)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        token = server.RequestHandlerClass.token
        try:
            with mock.patch("sys.stderr") as err:
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                conn.request("POST", f"/api/jobs/{ESCALATED}/reply", body=b"{}", headers={
                    "X-Atta-Token": token, "Origin": f"http://127.0.0.1:{port}",
                    "Content-Type": "application/json"})
                conn.getresponse().read()
                conn.close()
                written = "".join(str(c.args[0]) for c in err.write.call_args_list)
            self.assertNotIn(token, written)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(5)

    def test_token_differs_per_server_start(self):
        other = board.make_server(self.jobs_dir, port=0, quiet=True)
        try:
            self.assertNotEqual(other.RequestHandlerClass.token, self.token)
        finally:
            other.server_close()

    def test_a_token_from_another_server_start_is_refused(self):
        other = board.make_server(self.jobs_dir, port=0, quiet=True)
        try:
            stale = other.RequestHandlerClass.token
        finally:
            other.server_close()
        self.assert_refused_untouched(403, headers=self.headers(**{"X-Atta-Token": stale}))

    def test_failed_advance_removes_the_feedback_file(self):
        from atta.spine import machine
        before = tree(self.jobs_dir / ESCALATED)
        with mock.patch.object(machine, "advance", side_effect=machine.Refused("no")):
            status, _, _ = self.post(ESCALATED)
        self.assertEqual(status, 409)
        self.assertEqual(tree(self.jobs_dir / ESCALATED), before)
