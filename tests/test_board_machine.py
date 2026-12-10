"""El hormiguero de la máquina: `atta-board --machine` (U2, S7-S8)."""

import contextlib
import http.client
import io
import json
import os
import shutil
import sys
import threading
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock
from urllib.parse import quote

import support  # noqa: F401
from support import REPO_ROOT, TempDirMixin

from atta.spine import board, github, journal, registry

FIXTURES = REPO_ROOT / "tests" / "fixtures" / "jobs"
NOW = datetime(2025, 6, 6, 12, 0, 0, tzinfo=timezone.utc)
ESCALATED = "36-cifrar-tokens-de-sesion"   # needs-human in the shared fixture
ONLY_ALFA = "99-solo-alfa"

# A gh stand-in that records the directory it ran in and answers what the needs-info reply asks.
FAKE_GH = r'''
import json, os, sys
argv = sys.argv[1:]
log = os.environ["GH_LOG"]
body = sys.stdin.read() if "-" in argv else None
with open(log, "a", encoding="utf-8") as fh:
    fh.write(json.dumps({"cwd": os.getcwd(), "argv": argv, "stdin": body}) + "\n")
key = " ".join(argv[:2])
if key == "api user":
    print("ana")
elif key == "issue view":
    print(json.dumps({"number": 36, "author": {"login": "ana"}, "comments": [],
                      "url": os.environ.get("GH_URL", "https://github.com/colonia/tienda/issues/36")}))
elif key == "issue comment":
    print("ok")
else:
    sys.exit(1)
'''


def tree(path):
    return {p.relative_to(path).as_posix(): p.read_bytes() for p in sorted(Path(path).rglob("*"))
            if p.is_file() and p.name != ".lock"}


class MachineMixin(TempDirMixin):
    """Two registered projects, each with a copy of the fixture jobs, and a running board."""

    def setUp(self):
        super().setUp()
        self.home = self.tmp / "home"
        self.home.mkdir()
        patcher = mock.patch.dict(os.environ, {"ATTA_HOME": str(self.home)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.roots = {}
        for name in ("alfa", "beta"):
            root = self.tmp / name
            shutil.copytree(FIXTURES, root / "atta" / "jobs")
            self.roots[name] = root
        shutil.copytree(FIXTURES / ESCALATED, self.jobs("alfa") / ONLY_ALFA)
        self.register("alfa", "beta")
        self.server = board.make_server(self.tmp / "unused", host="127.0.0.1", port=0,
                                        now=lambda: NOW, quiet=True, machine=True)
        self.port = self.server.server_address[1]
        # Non-daemon handler threads: `server_close()` joins them, so no request is still running
        # (and holding a `.journal.lock`, which Windows cannot delete) when the temp dir goes.
        self.server.daemon_threads = False
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop_server)
        self.token = self.server.RequestHandlerClass.token
        self.origin = f"http://127.0.0.1:{self.port}"

    def stop_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(5)

    def jobs(self, name):
        return self.roots[name] / "atta" / "jobs"

    def register(self, *names, extra=()):
        projects = [{"path": str(self.roots[n]), "name": n} for n in names] + list(extra)
        (self.home / "watch.json").write_text(json.dumps({"projects": projects}), encoding="utf-8")

    def request(self, path, method="GET", headers=None, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            resp = conn.getresponse()
            return resp.status, {k.lower(): v for k, v in resp.getheaders()}, resp.read()
        finally:
            conn.close()

    def get_json(self, path, status=200):
        got, _, body = self.request(path)
        self.assertEqual(got, status, body)
        return json.loads(body.decode("utf-8"))

    def headers(self, **over):
        h = {"Origin": self.origin, "X-Atta-Token": self.token,
             "Content-Type": "application/json", "Sec-Fetch-Site": "same-origin"}
        h.update(over)
        return {k: v for k, v in h.items() if v is not None}

    def post(self, jid, tail, project="alfa", body=None, headers=None):
        query = "" if project is None else f"?project={quote(project)}"
        payload = json.dumps({"text": "Sí, usa el campo nuevo."} if body is None else body)
        return self.request(f"/api/jobs/{jid}/{tail}{query}", "POST",
                            self.headers() if headers is None else headers,
                            payload.encode("utf-8"))

    def set_stage(self, name, jid, stage):
        path = self.jobs(name) / jid / "job.json"
        job = json.loads(path.read_text(encoding="utf-8"))
        job["stage"] = stage
        job["issue_url"] = "https://github.com/colonia/tienda/issues/36"
        path.write_text(json.dumps(job, indent=2) + "\n", encoding="utf-8")


class PayloadTests(MachineMixin, unittest.TestCase):
    """S7: every job with its project, the conductor of each project."""

    def test_jobs_carry_their_project_and_projects_lists_each_one(self):
        data = self.get_json("/api/jobs")
        per = {}
        for job in data["jobs"]:
            per.setdefault(job["project"], []).append(job["id"])
        self.assertEqual(sorted(per), ["alfa", "beta"])
        self.assertIn(ONLY_ALFA, per["alfa"])
        self.assertNotIn(ONLY_ALFA, per["beta"])
        self.assertEqual(len(per["alfa"]), len(per["beta"]) + 1)
        self.assertEqual([p["name"] for p in data["projects"]], ["alfa", "beta"])
        for item in data["projects"]:
            self.assertEqual(item["path"], str(self.roots[item["name"]]))
            self.assertIs(item["ok"], True)
            self.assertIsNone(item["error"])
            self.assertEqual(item["conductor"]["state"], "stopped")
        self.assertNotIn("conductor", data)
        self.assertEqual(data["stats"]["merged"], 2)   # one merged job per project
        self.assertEqual(len(data["jobs"]), len(per["alfa"]) + len(per["beta"]))

    def test_a_broken_project_is_listed_with_an_error_and_the_others_still_load(self):
        self.register("alfa", "beta", extra=[{"path": str(self.tmp / "no-existe"), "name": "roto"}])
        data = self.get_json("/api/jobs")
        by_name = {p["name"]: p for p in data["projects"]}
        self.assertIs(by_name["roto"]["ok"], False)
        self.assertEqual(by_name["roto"]["error"], "La carpeta del proyecto no existe.")
        self.assertIsNone(by_name["roto"]["conductor"])
        self.assertTrue(by_name["alfa"]["ok"] and by_name["beta"]["ok"])
        self.assertEqual({j["project"] for j in data["jobs"]}, {"alfa", "beta"})

    def test_an_invalid_registry_is_an_empty_board_with_a_warning(self):
        (self.home / "watch.json").write_text("{no es json", encoding="utf-8")
        data = self.get_json("/api/jobs")
        self.assertEqual((data["jobs"], data["projects"]), ([], []))
        self.assertTrue(any("watch.json" in w for w in data["warnings"]), data["warnings"])

    def test_a_project_added_or_removed_shows_up_without_restarting(self):
        self.register("alfa")
        self.assertEqual([p["name"] for p in self.get_json("/api/jobs")["projects"]], ["alfa"])
        self.register("alfa", "beta")
        data = self.get_json("/api/jobs")
        self.assertEqual([p["name"] for p in data["projects"]], ["alfa", "beta"])
        self.assertIn("beta", {j["project"] for j in data["jobs"]})
        self.register("beta")
        data = self.get_json("/api/jobs")
        self.assertEqual({j["project"] for j in data["jobs"]}, {"beta"})

    def test_conductor_notes_belong_to_the_project_that_wrote_them(self):
        work = self.jobs("beta") / ".work"
        work.mkdir()
        (work / "status.json").write_text(json.dumps({"stopped": {ESCALATED: {
            "text": "Se detuvo por falta de cuota", "at": "2025-06-06T11:00:00Z"}}}),
            encoding="utf-8")
        notes = {(j["project"], j["id"]): j.get("conductor_note") for j in
                 self.get_json("/api/jobs")["jobs"] if j["id"] == ESCALATED}
        self.assertIsNone(notes[("alfa", ESCALATED)])
        self.assertEqual(notes[("beta", ESCALATED)]["text"], "Se detuvo por falta de cuota")


    def test_each_project_carries_its_own_branch_rounds_and_stats(self):
        (self.roots["beta"] / "atta" / "config.json").write_text(
            json.dumps({"integration_branch": "trunk", "max_rounds": 5}), encoding="utf-8")
        data = self.get_json("/api/jobs")
        by = {p["name"]: p for p in data["projects"]}
        self.assertEqual((by["alfa"]["integration_branch"], by["alfa"]["max_rounds"]), ("develop", 3))
        self.assertEqual((by["beta"]["integration_branch"], by["beta"]["max_rounds"]), ("trunk", 5))
        self.assertEqual(by["alfa"]["stats"]["merged"], 1)
        self.assertEqual(by["alfa"]["stats"], board.stats(
            [j for j in data["jobs"] if j["project"] == "alfa"]))
        self.assertEqual(by["beta"]["stats"]["merged"], 1)
        self.assertNotIn("integration_branch", data)   # no single answer for the whole machine

    def test_a_folder_that_is_not_an_atta_project_is_not_healthy(self):
        plain = self.tmp / "plano"
        plain.mkdir()
        self.register("alfa", extra=[{"path": str(plain), "name": "plano"}])
        by = {p["name"]: p for p in self.get_json("/api/jobs")["projects"]}
        self.assertIs(by["plano"]["ok"], False)
        self.assertEqual(by["plano"]["error"], "La carpeta no es un proyecto de Atta: falta atta/.")
        self.assertTrue(by["alfa"]["ok"])

    def test_an_invalid_config_json_is_not_healthy(self):
        (self.roots["beta"] / "atta" / "config.json").write_text("{roto", encoding="utf-8")
        by = {p["name"]: p for p in self.get_json("/api/jobs")["projects"]}
        self.assertIs(by["beta"]["ok"], False)
        self.assertEqual(by["beta"]["error"], "atta/config.json no es JSON válido.")
        self.assertTrue(by["alfa"]["ok"])

    def test_machine_jobs_are_the_single_project_jobs_plus_project(self):
        single = board.jobs_payload(self.jobs("alfa"), NOW, self.roots["alfa"] / "atta" / "config.json")
        machine = [j for j in self.get_json("/api/jobs")["jobs"] if j["project"] == "alfa"]
        self.assertEqual([{k: v for k, v in j.items() if k != "project"} for j in machine],
                         json.loads(json.dumps(single["jobs"])))


class RoutesTests(MachineMixin, unittest.TestCase):
    """Job routes need the right project (S7)."""

    def test_files_and_file_come_from_the_named_project(self):
        got = self.get_json(f"/api/jobs/{ONLY_ALFA}/files?project=alfa")
        self.assertEqual(got["job"], ONLY_ALFA)
        self.assertTrue(got["files"])
        path = got["files"][0]["path"]
        status, headers, body = self.request(
            f"/api/jobs/{ONLY_ALFA}/file?project=alfa&path={quote(path)}")
        self.assertEqual(status, 200)
        self.assertEqual(body, (self.jobs("alfa") / ONLY_ALFA / path).read_bytes())
        # Same id, content that differs per project: the answer is the named project's.
        (self.jobs("beta") / ESCALATED / "issue.md").write_bytes(b"de beta\n")
        (self.jobs("alfa") / ESCALATED / "issue.md").write_bytes(b"de alfa\n")
        for name in ("alfa", "beta"):
            _, _, body = self.request(f"/api/jobs/{ESCALATED}/file?project={name}&path=issue.md")
            self.assertEqual(body.decode(), f"de {name}\n")

    def test_a_job_of_another_project_is_not_found(self):
        for tail in ("/files?project=beta", "/file?project=beta&path=issue.md"):
            status, _, body = self.request(f"/api/jobs/{ONLY_ALFA}{tail}")
            self.assertEqual(status, 404, tail)
            self.assertEqual(json.loads(body), {"error": "No existe ese job."})

    def test_missing_unknown_or_repeated_project_is_404_json(self):
        for query in ("", "?project=", "?project=nadie", "?project=alfa&project=beta",
                      "?project=..%2F..%2Fetc"):
            for tail in ("/files", "/file?path=issue.md"):
                url = f"/api/jobs/{ESCALATED}{tail}"
                url += query if "?" not in tail else query.replace("?", "&", 1)
                status, headers, body = self.request(url)
                self.assertEqual(status, 404, url)
                self.assertEqual(headers["cache-control"], "no-store")
                self.assertEqual(json.loads(body), {"error": "No existe ese proyecto."})

    def test_jobs_list_ignores_any_project_parameter(self):
        self.assertEqual(self.get_json("/api/jobs?project=alfa"), self.get_json("/api/jobs"))


class WriteTests(MachineMixin, unittest.TestCase):
    """POST reply/reject reach the job of the named project only (S7)."""

    def snapshot(self):
        return {n: tree(self.jobs(n)) for n in ("alfa", "beta")}

    def test_reply_to_needs_human_writes_only_in_the_named_project(self):
        before = self.snapshot()
        status, _, body = self.post(ESCALATED, "reply", project="beta",
                                    body={"text": "Hazlo con la clave nueva."})
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body), {"ok": True, "file": "feedback-1.md", "stage": "build"})
        after = self.snapshot()
        self.assertEqual(after["alfa"], before["alfa"])
        self.assertEqual((self.jobs("beta") / ESCALATED / "feedback-1.md").read_text(encoding="utf-8"),
                         "Hazlo con la clave nueva.")
        job = json.loads((self.jobs("beta") / ESCALATED / "job.json").read_text(encoding="utf-8"))
        self.assertEqual(job["stage"], "build")
        self.assertEqual({k for k in after["beta"] if after["beta"][k] != before["beta"].get(k)},
                         {f"{ESCALATED}/feedback-1.md", f"{ESCALATED}/job.json",
                          f"{ESCALATED}/events.jsonl"})

    def test_reject_moves_only_the_named_projects_job(self):
        before = self.snapshot()
        status, _, body = self.post(ESCALATED, "reject", project="alfa", body={"confirm": True})
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body)["stage"], "rejected")
        self.assertEqual(tree(self.jobs("beta")), before["beta"])
        stages = {j["project"]: j["stage"] for j in self.get_json("/api/jobs")["jobs"]
                  if j["id"] == ESCALATED}
        self.assertEqual(stages, {"alfa": "rejected", "beta": "needs-human"})

    def test_missing_or_unknown_project_is_404_and_nothing_changes(self):
        for project in (None, "", "nadie"):
            for tail, body in (("reply", None), ("reject", {"confirm": True}),
                               ("retry-gate", {"confirm": True}),
                               ("retry-handoff", {"confirm": True})):
                before = self.snapshot()
                status, headers, raw = self.post(ESCALATED, tail, project=project, body=body)
                self.assertEqual(status, 404, (project, tail, raw))
                self.assertEqual(headers["cache-control"], "no-store")
                self.assertEqual(json.loads(raw), {"error": "No existe ese proyecto."})
                self.assertEqual(self.snapshot(), before)

    def test_a_job_of_another_project_is_404_and_nothing_changes(self):
        before = self.snapshot()
        status, _, raw = self.post(ONLY_ALFA, "reject", project="beta", body={"confirm": True})
        self.assertEqual((status, json.loads(raw)), (404, {"error": "No existe ese job."}))
        self.assertEqual(self.snapshot(), before)

    def test_the_post_guards_still_refuse_in_machine_mode(self):
        cases = [
            ("sin Origin", self.headers(Origin=None), 403),
            ("Origin ajeno", self.headers(Origin="http://evil.example"), 403),
            ("Sec-Fetch-Site cross-site", self.headers(**{"Sec-Fetch-Site": "cross-site"}), 403),
            ("sin token", self.headers(**{"X-Atta-Token": None}), 403),
            ("token ajeno", self.headers(**{"X-Atta-Token": "x" * 43}), 403),
            ("no es JSON", self.headers(**{"Content-Type": "text/plain"}), 415),
        ]
        for label, headers, expected in cases:
            before = self.snapshot()
            status, _, raw = self.post(ESCALATED, "reply", headers=headers)
            self.assertEqual(status, expected, label)
            self.assertNotIn(self.token, raw.decode())
            self.assertEqual(self.snapshot(), before, label)

    def test_a_refused_guard_wins_over_an_unknown_project(self):
        # Same order as single mode: the guards run before the job (and project) is resolved.
        status, _, _ = self.post(ESCALATED, "reply", project="nadie",
                                 headers=self.headers(**{"X-Atta-Token": None}))
        self.assertEqual(status, 403)

    def test_project_parameter_variants_are_404_and_change_nothing(self):
        variants = ("?project=alfa&project=alfa", "?project=Alfa", "?project=alfa%20",
                    "?PROJECT=alfa", "?project[]=alfa", "?project=alfa%2F", "?project=%2e%2e",
                    "?project=alfa%00")
        for query in variants:
            before = self.snapshot()
            status, _, raw = self.post(ESCALATED, "reject" + query, project=None,
                                       body={"confirm": True})
            self.assertEqual(status, 404, query)
            self.assertIn("error", json.loads(raw))
            self.assertEqual(self.snapshot(), before, query)
            status, _, _ = self.request(f"/api/jobs/{ESCALATED}/files{query}")
            self.assertEqual(status, 404, query)

    def test_retry_handoff_runs_in_the_named_project(self):
        import time
        calls = []
        self.server.RequestHandlerClass.handoff_runner = staticmethod(
            lambda root, jobs_dir, jid: calls.append((Path(root), Path(jobs_dir), jid)) or (True, "ok"))
        (self.jobs("beta") / ESCALATED / "handoff.md").write_text(
            "HANDOFF: FAIL\n\n## Summary\n\nNo pude empujar.\n", encoding="utf-8")
        with mock.patch.object(board, "_handoff_recovery", return_value=("abc123", None)):
            status, _, raw = self.post(ESCALATED, "retry-handoff", project="beta",
                                       body={"confirm": True})
            self.assertEqual(status, 202, raw)
            end = time.time() + 10
            while not calls and time.time() < end:
                time.sleep(0.05)
        self.assertEqual(calls, [(self.roots["beta"], self.jobs("beta"), ESCALATED)])

    def test_stopping_the_server_waits_for_the_requests_in_flight(self):
        started, finished = threading.Event(), threading.Event()

        def slow_publish(*args, **kwargs):
            started.set()
            time.sleep(0.5)
            finished.set()

        with mock.patch.object(journal, "publish", slow_publish):
            client = threading.Thread(target=lambda: self.post(ESCALATED, "reject", project="beta",
                                                               body={"confirm": True}))
            client.start()
            self.assertTrue(started.wait(10))
            self.stop_server()
            self.assertTrue(finished.is_set())
            client.join(10)

    def test_a_renamed_project_answers_only_to_its_new_name(self):
        (self.home / "watch.json").write_text(json.dumps({"projects": [
            {"path": str(self.roots["alfa"]), "name": "alfa"},
            {"path": str(self.roots["beta"]), "name": "gamma"}]}), encoding="utf-8")
        before = self.snapshot()
        status, _, _ = self.post(ESCALATED, "reject", project="beta", body={"confirm": True})
        self.assertEqual(status, 404)
        self.assertEqual(self.snapshot(), before)
        status, _, raw = self.post(ESCALATED, "reject", project="gamma", body={"confirm": True})
        self.assertEqual(status, 200, raw)
        stage = json.loads((self.jobs("beta") / ESCALATED / "job.json").read_text())["stage"]
        self.assertEqual(stage, "rejected")
        self.assertEqual(tree(self.jobs("alfa")), before["alfa"])

    def test_needs_info_with_another_repositorys_issue_posts_nothing(self):
        gh = self.tmp / "gh.py"
        gh.write_text(FAKE_GH, encoding="utf-8")
        log = self.tmp / "gh.log"
        self.set_stage("beta", ESCALATED, "needs-info")
        before = self.snapshot()
        env = {"ATTA_GH": str(gh), "GH_LOG": str(log), "GH_URL": "https://github.com/otro/repo/issues/36"}
        with mock.patch.dict(os.environ, env):
            status, _, raw = self.post(ESCALATED, "reply", project="beta")
        self.assertEqual(status, 502, raw)
        self.assertIn("no es el del job", json.loads(raw)["error"])
        calls = [json.loads(line)["argv"][:2] for line in log.read_text().splitlines()]
        self.assertNotIn(["issue", "comment"], calls)
        self.assertEqual(self.snapshot(), before)


    def test_needs_info_runs_gh_in_the_named_projects_checkout(self):
        gh = self.tmp / "gh.py"
        gh.write_text(FAKE_GH, encoding="utf-8")
        log = self.tmp / "gh.log"
        self.set_stage("beta", ESCALATED, "needs-info")
        with mock.patch.dict(os.environ, {"ATTA_GH": str(gh), "GH_LOG": str(log)}):
            status, _, raw = self.post(ESCALATED, "reply", project="beta",
                                       body={"text": "Es para pagos."})
        self.assertEqual(status, 200, raw)
        calls = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([c["argv"][:2] for c in calls],
                         [["api", "user"], ["issue", "view"], ["issue", "comment"]])
        for call in calls:
            self.assertEqual(os.path.realpath(call["cwd"]), os.path.realpath(self.roots["beta"]))
        self.assertEqual(calls[-1]["stdin"], "Es para pagos.")

    def test_a_project_whose_jobs_folder_vanished_is_404_and_the_other_still_works(self):
        gh = self.tmp / "gh.py"
        gh.write_text(FAKE_GH, encoding="utf-8")
        self.set_stage("beta", ESCALATED, "needs-info")
        shutil.rmtree(self.jobs("alfa"))   # alfa is gone; beta still answers
        with mock.patch.dict(os.environ, {"ATTA_GH": str(gh), "GH_LOG": str(self.tmp / "l")}):
            status, _, _ = self.post(ESCALATED, "reply", project="alfa")
            self.assertEqual(status, 404)
            status, _, raw = self.post(ESCALATED, "reply", project="beta")
        self.assertEqual(status, 200, raw)


class GithubCwdTests(unittest.TestCase):
    def test_cwd_reaches_subprocess_and_defaults_to_none(self):
        done = mock.Mock(returncode=0, stdout="{}", stderr="")
        with mock.patch("subprocess.run", return_value=done) as run:
            github.run(["api", "user"])
            self.assertIsNone(run.call_args.kwargs["cwd"])
            github.run(["api", "user"], cwd=REPO_ROOT)
            self.assertEqual(run.call_args.kwargs["cwd"], str(REPO_ROOT))
            github.view_issue(3, cwd=REPO_ROOT)
            self.assertEqual(run.call_args.kwargs["cwd"], str(REPO_ROOT))
            github.comment("issue", 3, "hola", cwd=REPO_ROOT)
            self.assertEqual(run.call_args.kwargs["cwd"], str(REPO_ROOT))
            github.operator(cwd=REPO_ROOT)
            self.assertEqual(run.call_args.kwargs["cwd"], str(REPO_ROOT))

    def test_a_missing_cwd_is_a_gh_error(self):
        with self.assertRaises(github.GhError) as cm:
            github.run(["api", "user"], cwd=REPO_ROOT / "no-existe")
        self.assertIn("La carpeta del proyecto no existe", str(cm.exception))


class SingleModeTests(TempDirMixin, unittest.TestCase):
    """S8: the one-project board keeps working, and refuses `project`."""

    def setUp(self):
        super().setUp()
        self.jobs = self.tmp / "jobs"
        shutil.copytree(FIXTURES, self.jobs)
        self.server = board.make_server(self.jobs, host="127.0.0.1", port=0, now=lambda: NOW,
                                        quiet=True)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.thread.join, 5)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.token = self.server.RequestHandlerClass.token

    def request(self, path, method="GET", headers=None, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            resp = conn.getresponse()
            return resp.status, resp.read()
        finally:
            conn.close()

    def test_payload_has_no_project_fields(self):
        status, body = self.request("/api/jobs")
        data = json.loads(body)
        self.assertEqual(status, 200)
        self.assertIn("conductor", data)
        self.assertNotIn("projects", data)
        self.assertTrue(all("project" not in j for j in data["jobs"]))

    def test_the_project_parameter_is_refused_and_acts_on_nothing(self):
        before = tree(self.jobs)
        for tail in ("/files?project=alfa", "/file?project=alfa&path=issue.md"):
            status, body = self.request(f"/api/jobs/{ESCALATED}{tail}")
            self.assertEqual(status, 404, tail)
            self.assertIn("error", json.loads(body))
        headers = {"Origin": f"http://127.0.0.1:{self.port}", "X-Atta-Token": self.token,
                   "Content-Type": "application/json", "Sec-Fetch-Site": "same-origin"}
        status, body = self.request(f"/api/jobs/{ESCALATED}/reject?project=alfa", "POST", headers,
                                    b'{"confirm": true}')
        self.assertEqual(status, 404, body)
        self.assertEqual(tree(self.jobs), before)
        status, _ = self.request(f"/api/jobs/{ESCALATED}/reject", "POST", headers,
                                 b'{"confirm": true}')
        self.assertEqual(status, 200)   # without the parameter it still works


class CliTests(TempDirMixin, unittest.TestCase):
    def run_main(self, argv):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = board.main(argv)
        return code, err.getvalue()

    def test_machine_is_exclusive_with_project_and_jobs_dir(self):
        for extra in (["--project", str(self.tmp)], ["--jobs-dir", str(self.tmp)]):
            code, err = self.run_main(["--machine", *extra])
            self.assertEqual(code, 2)
            self.assertIn("--machine no se combina con --project ni --jobs-dir", err)

    def test_machine_uses_the_registry_board_port_unless_port_is_given(self):
        (self.tmp / "watch.json").write_text(json.dumps({"board_port": 8123, "projects": []}),
                                             encoding="utf-8")
        seen = {}

        def fake_make(jobs_dir, host, port, **kw):
            seen.update(port=port, **kw)
            raise OSError("stop")

        with mock.patch.dict(os.environ, {"ATTA_HOME": str(self.tmp)}), \
                mock.patch.object(board, "make_server", fake_make):
            self.assertEqual(self.run_main(["--machine", "--quiet"])[0], 1)
            self.assertEqual((seen["port"], seen["machine"]), (8123, True))
            self.run_main(["--machine", "--port", "9001"])
            self.assertEqual(seen["port"], 9001)

    def test_help_describes_machine(self):
        self.assertIn("--machine", board.build_parser().format_help())

    def test_python_dash_m_entry_point_exists(self):
        self.assertIn('__name__ == "__main__"',
                      (REPO_ROOT / "atta" / "spine" / "board.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
