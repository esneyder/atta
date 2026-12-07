"""U11 S1-S7: notices when a job waits for a person (atta/spine/notify.py, `atta watch notify`).

No real notification and no real HTTP: the system channel runs through a fake runner, the webhook
through a local http.server on 127.0.0.1.
"""

import contextlib
import io
import json
import os
import stat
import subprocess
import sys
import threading
import unittest
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

import support  # noqa: F401  (ATTA_HOME in a temp dir, sys.path)
from support import T0, TempDirMixin, at, snapshot

from atta.spine import config, notify, registry, store, watch

HOUR = 3600


@contextlib.contextmanager
def found_notify_tool():
    """The system channel finds its tool (notify-send is absent on CI runners). Channels binds
    `shutil.which` as a default argument, so patching `shutil.which` does not reach it."""
    real = notify.send_system
    with mock.patch.object(notify, "send_system",
                           lambda *a, **kw: real(*a, **{**kw, "which": lambda n: n})):
        yield


def run_watch(*argv, **world):
    """`atta watch notify ...` through cmd_notify; returns (exit code, stdout, stderr)."""
    from atta.spine import cli
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        if world:
            parser = __import__("argparse").ArgumentParser()
            sub = parser.add_subparsers(dest="cmd")
            watch.register(sub)
            args = parser.parse_args(["watch", *argv])
            code = watch.cmd_notify(args, {}, None, **world)
        else:
            code = cli.main(["watch", *argv])
    return code, out.getvalue(), err.getvalue()


class Base(TempDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.home = self.tmp / "home"
        patcher = mock.patch.dict(os.environ, {"ATTA_HOME": str(self.home)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.jobs_dir = self.tmp / "jobs"
        self.store = store.JobStore(self.jobs_dir)
        self.cfg = config.with_defaults({})
        self.sent = []   # (argv, env) of the fake runner
        self.logs = []
        self.hooks = []  # (url, body) of the fake opener

    # ---- jobs
    def job(self, issue=21, title="Exportar", stage="needs-human", since=None, **extra):
        job = self.store.create(issue, title, f"https://github.com/o/r/issues/{issue}", self.cfg)
        job.update(stage=stage, stage_since=since or "2025-01-01T12:00:00Z", **extra)
        self.store.save(job)
        return job["id"]

    def write(self, jid, name, text):
        path = self.store.job_dir(jid) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def move(self, jid, stage, since):
        job = self.store.load(jid)
        job.update(stage=stage, stage_since=since)
        self.store.save(job)

    # ---- channels
    def runner(self, argv, **kw):
        self.sent.append((argv, kw.get("env")))
        return subprocess.CompletedProcess(argv, self.runner_code)

    runner_code = 0

    def opener(self, req, timeout=None):
        self.hooks.append((req.full_url, json.loads(req.data.decode("utf-8")), timeout))
        return mock.MagicMock(__enter__=lambda s: s, __exit__=lambda *a: False, status=200)

    def channels(self, **settings):
        cfg = {"system": True, "webhook": None, "remind_hours": 4, **settings}
        return cfg, notify.Channels(cfg, runner=self.runner, opener=self.opener,
                                    which=lambda name: "/bin/" + name, platform="linux")

    def go(self, now, **settings):
        cfg, channels = self.channels(**settings)
        return notify.notify_project(self.jobs_dir, "atta-video", settings=cfg, board_port=8765,
                                     now=now, channels=channels, log=self.logs.append)


class WaitingTests(Base):
    def test_the_three_waiting_stages_are_detected_and_others_are_not(self):  # S3
        for n, stage in enumerate(("needs-human", "needs-info", "awaiting-merge", "intake",
                                   "build", "gate", "review", "merged", "rejected"), 1):
            self.job(n, f"t{n}", stage)
        found = notify.waiting(self.jobs_dir, "p", at(0))
        self.assertEqual([w["stage"] for w in found],
                         ["needs-human", "needs-info", "awaiting-merge"])
        self.assertEqual([w["issue"] for w in found], [1, 2, 3])
        self.assertEqual(found[0]["project"], "p")
        self.assertEqual(found[0]["since"], "2025-01-01T12:00:00Z")

    def test_needs_human_cause_is_the_board_line_with_the_issue_link(self):  # S6
        jid = self.job(stage="needs-human")
        self.write(jid, "decision.md", "ESCALATE\n\n## Summary\nElige entre A y B.\n")
        events = [{"ts": "2025-01-01T11:00:00Z", "from": "intake", "to": "approve"},
                  {"ts": "2025-01-01T12:00:00Z", "from": "approve", "to": "needs-human"}]
        self.write(jid, "events.jsonl", "\n".join(json.dumps(e) for e in events) + "\n")
        wait, = notify.waiting(self.jobs_dir, "atta-video", at(0))
        self.assertEqual(wait["cause"], "te necesita: Elige entre A y B.")
        self.assertEqual(wait["url"], "https://github.com/o/r/issues/21")
        self.assertEqual(notify.message(wait, "http://127.0.0.1:8765/"),
                         "atta-video #21: te necesita: Elige entre A y B. — "
                         "https://github.com/o/r/issues/21 — Hormiguero: http://127.0.0.1:8765/")

    def test_needs_info_cause_is_the_explorers_question(self):
        jid = self.job(stage="needs-info")
        self.write(jid, "intake.md", "DECISION: NEEDS-INFO\nRISK: low\nSURFACES: none\n\n"
                                     "¿Qué formato quieres, CSV o JSON?\n")
        wait, = notify.waiting(self.jobs_dir, "atta-video", at(0))
        self.assertEqual(wait["cause"], "la Exploradora pregunta: ¿Qué formato quieres, CSV o JSON?")

    def test_awaiting_merge_uses_the_pr_url(self):
        self.job(stage="awaiting-merge", pr=7, pr_url="https://github.com/o/r/pull/7")
        wait, = notify.waiting(self.jobs_dir, "atta-video", at(0))
        self.assertEqual(wait["cause"], "PR listo para tu merge")
        self.assertEqual(wait["url"], "https://github.com/o/r/pull/7")

    def test_a_long_multiline_cause_is_one_short_line(self):
        jid = self.job(stage="needs-info")
        self.write(jid, "intake.md", "DECISION: NEEDS-INFO\n\n" + ("palabra\n" * 100))
        wait, = notify.waiting(self.jobs_dir, "p", at(0))
        self.assertNotIn("\n", wait["cause"])
        self.assertLessEqual(len(wait["cause"]), 240)


class EpisodeTests(Base):
    def test_new_wait_one_notice_then_none_before_the_reminder(self):  # S4
        self.job()
        self.assertEqual(len(self.go(at(0))), 1)
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.go(at(60)), [])
        self.assertEqual(self.go(at(4 * HOUR - 1)), [])
        self.assertEqual(len(self.sent), 1)

    def test_reminder_after_remind_hours(self):
        self.job()
        self.go(at(0))
        self.assertEqual(len(self.go(at(4 * HOUR))), 1)
        self.assertEqual(self.go(at(5 * HOUR)), [])
        self.assertEqual(len(self.go(at(8 * HOUR))), 1)
        self.assertEqual(len(self.sent), 3)

    def test_remind_hours_zero_never_repeats(self):
        self.job()
        self.go(at(0), remind_hours=0)
        self.assertEqual(self.go(at(100 * HOUR), remind_hours=0), [])
        self.assertEqual(len(self.sent), 1)

    def test_leaving_and_reentering_the_wait_is_a_new_wait(self):
        jid = self.job()
        self.go(at(0))
        self.move(jid, "build", "2025-01-01T12:10:00Z")
        self.assertEqual(self.go(at(600)), [])
        self.move(jid, "needs-human", "2025-01-01T12:20:00Z")
        self.assertEqual(len(self.go(at(1200))), 1)
        self.assertEqual(len(self.sent), 2)

    def test_a_change_of_waiting_stage_is_a_new_wait(self):
        jid = self.job(stage="needs-info")
        self.go(at(0))
        self.move(jid, "needs-human", "2025-01-01T12:05:00Z")
        self.assertEqual(len(self.go(at(300))), 1)

    def test_first_run_notifies_jobs_already_waiting_once(self):  # S1
        self.job(21, "a", "needs-human", since="2024-12-31T00:00:00Z")
        self.job(22, "b", "awaiting-merge", since="2024-12-30T00:00:00Z")
        self.assertEqual(len(self.go(at(0))), 2)
        self.assertEqual(self.go(at(30)), [])

    def test_nothing_is_recorded_while_every_channel_is_off(self):
        self.job()
        self.assertEqual(self.go(at(0), system=False), [])
        self.assertFalse((self.jobs_dir / ".notify").exists())
        self.assertEqual(len(self.go(at(10))), 1)   # enabling later still notifies

    def test_state_drops_jobs_that_no_longer_wait(self):
        jid = self.job()
        self.go(at(0))
        self.move(jid, "merged", "2025-01-01T13:00:00Z")
        self.go(at(60))
        state = json.loads((self.jobs_dir / ".notify" / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["jobs"], {})

    def test_failed_send_is_not_marked_sent_and_retries_every_ten_minutes(self):
        self.job()
        self.runner_code = 1
        self.assertEqual(self.go(at(0)), [])
        self.assertEqual(self.go(at(60)), [])
        self.assertEqual(self.go(at(599)), [])
        self.assertEqual(len(self.sent), 1)              # not every pass
        self.runner_code = 0
        self.assertEqual(len(self.go(at(600))), 1)       # retried after 10 min, then sent
        self.assertEqual(len(self.sent), 2)
        self.assertEqual(self.go(at(660)), [])
        self.assertTrue(any("falló" in line for line in self.logs))

    def test_two_concurrent_callers_send_exactly_once(self):
        self.job()
        lock = threading.Lock()
        sent = []

        def slow_runner(argv, **kw):
            with lock:
                sent.append(argv)
            threading.Event().wait(0.3)
            return subprocess.CompletedProcess(argv, 0)

        cfg = {"system": True, "webhook": None, "remind_hours": 4}
        results = []

        def caller():
            channels = notify.Channels(cfg, runner=slow_runner, which=lambda n: n,
                                       platform="linux")
            results.append(notify.notify_project(self.jobs_dir, "p", settings=cfg, board_port=1,
                                                 now=at(0), channels=channels))

        threads = [threading.Thread(target=caller) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(sent), 1)
        self.assertEqual(sorted(len(r) for r in results), [0, 0, 0, 1])

    def test_two_processes_send_exactly_once(self):
        self.job()
        marker = self.tmp / "sends.txt"
        script = (
            "import sys, subprocess, time\n"
            f"sys.path.insert(0, {str(support.REPO_ROOT)!r})\n"
            "from datetime import datetime, timezone\n"
            "from atta.spine import notify\n"
            "def runner(argv, **kw):\n"
            f"    open({str(marker)!r}, 'a').write('x'); time.sleep(0.4)\n"
            "    return subprocess.CompletedProcess(argv, 0)\n"
            "cfg = {'system': True, 'webhook': None, 'remind_hours': 4}\n"
            "ch = notify.Channels(cfg, runner=runner, which=lambda n: n, platform='linux')\n"
            f"notify.notify_project({str(self.jobs_dir)!r}, 'p', settings=cfg, board_port=1,\n"
            "    now=datetime(2025, 1, 1, 12, tzinfo=timezone.utc), channels=ch)\n")
        procs = [subprocess.Popen([sys.executable, "-c", script]) for _ in range(3)]
        self.assertEqual([p.wait(timeout=60) for p in procs], [0, 0, 0])
        self.assertEqual(marker.read_text(), "x")


class ChannelTests(Base):
    TEXT = "he dicho \"hola\" y 'adiós'\nlínea 2 $HOME `id` $(whoami) \\n %s"

    def command(self, platform):
        return notify.system_command("Atta", self.TEXT, platform)

    def test_macos_passes_text_as_argv_not_in_the_script(self):
        argv, env = self.command("darwin")
        self.assertEqual(argv[:2], ["osascript", "-e"])
        self.assertEqual(argv[-2:], [self.TEXT, "Atta"])
        script = [a for a in argv[:-2] if a != "-e"]
        self.assertEqual(script, ["osascript", "on run argv",
                                  "display notification (item 1 of argv) with title (item 2 of argv)",
                                  "end run"])
        self.assertEqual(env, {})

    def test_linux_passes_text_as_argv(self):
        argv, env = self.command("linux")
        self.assertEqual(argv, ["notify-send", "--app-name=Atta", "--", "Atta", self.TEXT])

    def test_windows_passes_text_in_environment_variables(self):
        argv, env = self.command("win32")
        self.assertEqual(argv[0], "powershell")
        self.assertNotIn("hola", " ".join(argv))
        self.assertNotIn("$HOME", " ".join(argv))
        self.assertEqual(env, {"ATTA_NOTIFY_TITLE": "Atta", "ATTA_NOTIFY_BODY": self.TEXT})

    def test_send_system_runs_the_command_with_the_environment(self):
        ok, _ = notify.send_system("Atta", self.TEXT, runner=self.runner,
                                   which=lambda n: n, platform="win32")
        self.assertTrue(ok)
        argv, env = self.sent[0]
        self.assertEqual(env["ATTA_NOTIFY_BODY"], self.TEXT)

    def test_missing_tool_is_a_warning_not_a_crash(self):
        self.job()
        cfg = {"system": True, "webhook": None, "remind_hours": 4}
        channels = notify.Channels(cfg, runner=self.runner, which=lambda n: None,
                                   platform="linux")
        sent = notify.notify_project(self.jobs_dir, "p", settings=cfg, board_port=1, now=at(0),
                                     channels=channels, log=self.logs.append)
        self.assertEqual(sent, [])
        self.assertEqual(self.sent, [])
        self.assertTrue(any("notify-send" in line for line in self.logs))

    def test_runner_exception_is_not_a_crash(self):
        def boom(argv, **kw):
            raise OSError("nope")
        ok, detail = notify.send_system("A", "b", runner=boom, which=lambda n: n,
                                        platform="linux")
        self.assertFalse(ok)

    def test_webhook_payload_is_exact(self):
        self.job(21, "Exportar", "awaiting-merge", pr=7, pr_url="https://github.com/o/r/pull/7")
        self.go(at(0), system=False, webhook="https://hooks.slack.com/services/T0/B0/SECRET")
        (url, body, timeout), = self.hooks
        self.assertEqual(timeout, 10)
        self.assertEqual(body, {
            "text": "atta-video #21: PR listo para tu merge — https://github.com/o/r/pull/7 — "
                    "Hormiguero: http://127.0.0.1:8765/",
            "atta": {"project": "atta-video", "job": body["atta"]["job"], "issue": 21,
                     "author": None, "stage": "awaiting-merge", "cause": "PR listo para tu merge",
                     "url": "https://github.com/o/r/pull/7",
                     "board_url": "http://127.0.0.1:8765/"}})

    def test_webhook_posts_json_to_a_real_local_server(self):
        received = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers["Content-Length"])
                received.append((self.headers["Content-Type"], self.rfile.read(length)))
                self.send_response(200)
                self.end_headers()

            def log_message(self, *a):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}/hook/SECRET"
        ok, detail = notify.send_webhook(url, {"text": "hola ñ"})
        self.assertEqual((ok, detail), (True, ""))
        self.assertEqual(received[0][0], "application/json; charset=utf-8")
        self.assertEqual(json.loads(received[0][1].decode("utf-8")), {"text": "hola ñ"})

    def test_webhook_failure_never_leaks_the_url(self):
        url = "https://hooks.example.com/services/SECRET-TOKEN"

        def boom(req, timeout=None):
            raise OSError(f"cannot reach {url}")

        ok, detail = notify.send_webhook(url, {"text": "x"}, opener=boom)
        self.assertFalse(ok)
        self.assertNotIn("SECRET", detail)
        self.job()
        self.go(at(0), system=False, webhook=url)
        cfg = {"system": False, "webhook": url, "remind_hours": 4}
        channels = notify.Channels(cfg, opener=boom)
        self.assertEqual(notify.notify_project(self.jobs_dir, "p", settings=cfg, board_port=1,
                                               now=at(9999), channels=channels,
                                               log=self.logs.append), [])
        self.assertFalse(any("SECRET" in line for line in self.logs))

    def test_logs_of_a_sent_notice_name_channel_project_and_job_but_no_url(self):
        jid = self.job()
        self.go(at(0), webhook="https://hooks.slack.com/services/T0/B0/SECRET")
        text = "\n".join(self.logs)
        self.assertIn("canal sistema", text)
        self.assertIn("canal webhook", text)
        self.assertIn("atta-video", text)
        self.assertIn(jid, text)
        self.assertNotIn("SECRET", text)
        self.assertNotIn("hooks.slack.com", text)


class ConfigTests(Base):
    def conf(self, **notify_block):
        self.home.mkdir(parents=True, exist_ok=True)
        (self.home / "watch.json").write_text(json.dumps({"notify": notify_block}),
                                              encoding="utf-8")

    def test_defaults_when_absent(self):
        self.assertEqual(registry.load()["notify"],
                         {"system": True, "webhook": None, "remind_hours": 4})
        self.conf(remind_hours=0)
        self.assertEqual(registry.load()["notify"],
                         {"system": True, "webhook": None, "remind_hours": 0})

    def test_invalid_blocks_are_refused_with_a_clear_message(self):
        for bad, needle in (({"remind_hours": -1}, "remind_hours"),
                            ({"remind_hours": "4"}, "remind_hours"),
                            ({"remind_hours": True}, "remind_hours"),
                            ({"remind_hours": float("nan")}, "remind_hours"),
                            ({"system": "yes"}, "system"),
                            ({"webhook": "ftp://x"}, "webhook"),
                            ({"webhook": "http://example.com/x"}, "webhook"),
                            ({"webhook": 5}, "webhook"),
                            ({"nope": 1}, "nope")):
            with self.subTest(bad=bad):
                self.conf(**bad)
                with self.assertRaises(registry.RegistryError) as ctx:
                    registry.load()
                self.assertIn(needle, str(ctx.exception))
        (self.home / "watch.json").write_text(json.dumps({"notify": []}), encoding="utf-8")
        with self.assertRaises(registry.RegistryError):
            registry.load()

    def test_https_and_local_http_webhooks_are_valid(self):
        for url in ("https://hooks.slack.com/services/a/b/c", "http://127.0.0.1:9/x",
                    "http://localhost:9/x"):
            self.conf(webhook=url)
            self.assertEqual(registry.load()["notify"]["webhook"], url)

    def test_registry_writes_keep_the_notify_block(self):
        self.conf(system=False, webhook="https://hooks.slack.com/services/a/b/c", remind_hours=2)
        project = self.tmp / "proj"
        project.mkdir()
        registry.add(project)
        stored = json.loads((self.home / "watch.json").read_text(encoding="utf-8"))
        self.assertEqual(stored["notify"], {"system": False, "remind_hours": 2,
                                            "webhook": "https://hooks.slack.com/services/a/b/c"})
        self.assertEqual(len(stored["projects"]), 1)

    @unittest.skipIf(os.name == "nt", "POSIX permissions")
    def test_watch_json_is_user_only_after_a_write(self):
        self.conf(webhook="https://hooks.slack.com/services/a/b/c")
        os.chmod(self.home / "watch.json", 0o644)
        run_watch("notify", "--remind-hours", "1")
        mode = stat.S_IMODE(os.stat(self.home / "watch.json").st_mode)
        self.assertEqual(mode, 0o600)
        project = self.tmp / "proj"
        project.mkdir()
        registry.add(project)
        self.assertEqual(stat.S_IMODE(os.stat(self.home / "watch.json").st_mode), 0o600)


class WatchNotifyCommandTests(Base):
    URL = "https://hooks.slack.com/services/T0/B0/SECRETTOKEN"

    def stored(self):
        return json.loads((self.home / "watch.json").read_text(encoding="utf-8"))

    def test_show_defaults(self):
        code, out, err = run_watch("notify")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Notificación del sistema: activada", out)
        self.assertIn("Webhook: apagado", out)
        self.assertIn("cada 4 h", out)
        self.assertIn("http://127.0.0.1:8765/", out)
        self.assertTrue(out.rstrip().endswith("— Atta"))
        self.assertFalse((self.home / "watch.json").exists())   # showing writes nothing

    def test_changes_are_saved_and_the_url_is_masked(self):
        code, out, err = run_watch("notify", "--system", "off", "--webhook", self.URL,
                                   "--remind-hours", "0.5")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.stored()["notify"],
                         {"system": False, "webhook": self.URL, "remind_hours": 0.5})
        self.assertNotIn("SECRETTOKEN", out)
        self.assertIn("https://hooks.slack.com…", out)
        code, out, err = run_watch("notify")
        self.assertNotIn("SECRETTOKEN", out + err)
        self.assertIn("https://hooks.slack.com…", out)
        code, out, err = run_watch("notify", "--no-webhook", "--system", "on")
        self.assertEqual(code, 0)
        self.assertEqual(self.stored()["notify"],
                         {"system": True, "webhook": None, "remind_hours": 0.5})

    def test_refusals_exit_two_and_leave_watch_json_byte_identical(self):
        run_watch("notify", "--webhook", self.URL)
        before = snapshot(self.home / "watch.json")
        for argv in (["--webhook", "http://example.com/x"], ["--webhook", "nonsense"],
                     ["--remind-hours", "-1"], ["--remind-hours", "abc"],
                     ["--remind-hours", "nan"], ["--webhook", self.URL, "--no-webhook"],
                     ["--name", "x"], ["--test", "--system", "off"],
                     ["--test", "--name", "no-existe"]):
            with self.subTest(argv=argv):
                code, out, err = run_watch("notify", *argv)
                self.assertEqual(code, 2, (out, err))
                self.assertNotIn("SECRETTOKEN", out + err)
                self.assertEqual(snapshot(self.home / "watch.json"), before)

    def test_test_reports_each_channel(self):
        run_watch("notify", "--webhook", "http://127.0.0.1:9/hook/SECRETTOKEN")
        runner = lambda argv, **kw: subprocess.CompletedProcess(argv, 0)  # noqa: E731
        calls = []

        def opener(req, timeout=None):
            calls.append(json.loads(req.data))
            return mock.MagicMock(__enter__=lambda s: s, __exit__=lambda *a: False, status=200)

        with found_notify_tool():
            code, out, err = run_watch("notify", "--test", runner=runner, opener=opener)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("sistema: ok", out)
        self.assertIn("webhook: ok", out)
        self.assertNotIn("SECRETTOKEN", out)
        self.assertEqual(calls[0]["atta"]["project"], "Atta")

    def test_test_exits_one_when_a_channel_fails_and_names_the_project(self):
        run_watch("notify", "--webhook", "http://127.0.0.1:9/hook/SECRETTOKEN")
        project = self.tmp / "mi-proyecto"
        project.mkdir()
        registry.add(project)
        seen = []

        def opener(req, timeout=None):
            seen.append(json.loads(req.data))
            raise OSError("down")

        with found_notify_tool():
            code, out, err = run_watch(
                "notify", "--test", "--name", "mi-proyecto",
                runner=lambda argv, **kw: subprocess.CompletedProcess(argv, 0), opener=opener)
        self.assertEqual(code, 1)
        self.assertIn("sistema: ok", out)
        self.assertIn("webhook: falló", out)
        self.assertNotIn("SECRETTOKEN", out + err)
        self.assertEqual(seen[0]["atta"]["project"], "mi-proyecto")

    def test_test_without_channels_exits_one(self):
        run_watch("notify", "--system", "off")
        code, out, err = run_watch("notify", "--test", runner=lambda *a, **k: None)
        self.assertEqual(code, 1)
        self.assertIn("No hay canales activos", out)

    def test_help_documents_the_command(self):
        out = io.StringIO()
        from atta.spine import cli
        with contextlib.redirect_stdout(out):
            try:
                code = cli.main(["watch", "notify", "--help"])
            except SystemExit as exc:
                code = exc.code
        self.assertEqual(code, 0)
        text = out.getvalue()
        for needle in ("--system", "--webhook", "--no-webhook", "--remind-hours", "--test",
                       "Slack", "secreto"):
            self.assertIn(needle, text)


class MentionTests(Base):
    """T4 (multiusuario, S6): the author in the waiting item, the text line and the payload;
    `notify.mentions` swaps `@login` for Slack's `<@ID>` in the webhook text."""
    URL = "https://hooks.slack.com/services/T0/B0/X"

    def test_waiting_item_carries_the_author(self):
        self.job(author="Ana")
        wait, = notify.waiting(self.jobs_dir, "atta-video", at(0))
        self.assertEqual(wait["author"], "Ana")

    def test_waiting_item_has_no_author_for_old_jobs_and_bots(self):
        self.job(21)
        self.job(22, author="app/dependabot", author_is_bot=True)
        waits = {w["issue"]: w for w in notify.waiting(self.jobs_dir, "p", at(0))}
        self.assertIsNone(waits[21]["author"])
        self.assertIsNone(waits[22]["author"])

    def test_text_line_with_and_without_author(self):
        base = {"project": "p", "job": "j", "issue": 21, "cause": "te necesita", "url": None}
        self.assertEqual(notify.message(base, "B"), "p #21: te necesita — Hormiguero: B")
        self.assertEqual(notify.message({**base, "author": "ana"}, "B"),
                         "p #21 @ana: te necesita — Hormiguero: B")

    def test_mapped_author_uses_the_slack_id_case_insensitively(self):
        wait = {"project": "p", "job": "j", "issue": 21, "cause": "c", "url": None, "author": "Ana"}
        self.assertEqual(notify.message(wait, "B", {"ana": "U0123"}), "p #21 <@U0123>: c — Hormiguero: B")
        self.assertEqual(notify.message(wait, "B", {"bea": "U9"}), "p #21 @Ana: c — Hormiguero: B")

    def test_webhook_payload_has_author_and_mapped_text(self):
        self.job(author="ana")
        self.go(at(0), system=False, webhook=self.URL, mentions={"ana": "U0123"})
        _, body, _ = self.hooks[0]
        self.assertEqual(body["atta"]["author"], "ana")
        self.assertTrue(body["text"].startswith("atta-video #21 <@U0123>: "), body["text"])

    def test_webhook_payload_without_mapping_and_without_author(self):
        self.job(21, author="ana")
        self.go(at(0), system=False, webhook=self.URL)
        self.assertTrue(self.hooks[0][1]["text"].startswith("atta-video #21 @ana: "))
        self.job(22)
        self.go(at(1), system=False, webhook=self.URL)
        body = self.hooks[-1][1]
        self.assertIsNone(body["atta"]["author"])
        self.assertTrue(body["text"].startswith("atta-video #22: "))

    def test_system_notification_names_the_login_never_the_slack_id(self):
        self.job(author="ana")
        self.go(at(0), mentions={"ana": "U0123"})
        argv, env = self.sent[0]
        text = " ".join(argv) + " " + " ".join((env or {}).values()) if env else " ".join(argv)
        self.assertIn("@ana", text)
        self.assertNotIn("U0123", text)

    def test_registry_validates_mentions(self):
        home = self.home
        home.mkdir(parents=True, exist_ok=True)

        def conf(value):
            (home / "watch.json").write_text(json.dumps({"notify": {"mentions": value}}),
                                             encoding="utf-8")
        conf({"ana": "U0123"})
        self.assertEqual(registry.load()["notify"]["mentions"], {"ana": "U0123"})
        for bad in ([], "ana", {"ana": 5}, {"ana": ""}, {"": "U1"}, {"ana": "U 1"}, {"ana": None}):
            with self.subTest(bad=bad):
                conf(bad)
                with self.assertRaises(registry.RegistryError) as ctx:
                    registry.load()
                self.assertIn("notify.mentions", str(ctx.exception))

    def test_unknown_notify_keys_are_still_refused(self):
        self.home.mkdir(parents=True, exist_ok=True)
        (self.home / "watch.json").write_text(json.dumps({"notify": {"mention": {}}}),
                                              encoding="utf-8")
        with self.assertRaises(registry.RegistryError) as ctx:
            registry.load()
        self.assertIn("mention", str(ctx.exception))

    def test_watch_notify_sets_and_clears_a_mapping(self):
        code, out, err = run_watch("notify", "--mention", "@Ana=U0123", "--mention", "bea=U9")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("@Ana → U0123", out)
        stored = json.loads((self.home / "watch.json").read_text(encoding="utf-8"))
        self.assertEqual(stored["notify"]["mentions"], {"Ana": "U0123", "bea": "U9"})
        code, out, err = run_watch("notify", "--no-mention", "ana")
        self.assertEqual((code, err), (0, ""))
        stored = json.loads((self.home / "watch.json").read_text(encoding="utf-8"))
        self.assertEqual(stored["notify"]["mentions"], {"bea": "U9"})
        run_watch("notify", "--no-mention", "bea")
        stored = json.loads((self.home / "watch.json").read_text(encoding="utf-8"))
        self.assertNotIn("mentions", stored["notify"])

    def test_watch_notify_refuses_a_bad_mention_and_changes_nothing(self):
        run_watch("notify", "--mention", "ana=U1")
        before = (self.home / "watch.json").read_text(encoding="utf-8")
        for bad in ("ana", "ana=", "=U1"):
            code, out, err = run_watch("notify", "--mention", bad)
            self.assertEqual(code, 2, bad)
            self.assertEqual((self.home / "watch.json").read_text(encoding="utf-8"), before)


class CliRegression(Base):
    """Through cli.main (the real parser, with the global --project <carpeta>)."""

    def cli(self, *argv):
        from atta.spine import cli
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_test_with_a_project_name_works_through_the_real_cli(self):  # B1
        project = self.tmp / "r1"
        (project / "atta").mkdir(parents=True)
        registry.add(project)
        self.cli("watch", "notify", "--system", "off", "--webhook", "http://127.0.0.1:1/hook")
        code, out, err = self.cli("watch", "notify", "--test", "--name", "r1")
        self.assertEqual(code, 1, (out, err))          # the dead webhook fails: not a refusal
        self.assertIn("webhook: falló", out)
        self.assertNotIn("La carpeta del proyecto", err)
        code, out, err = self.cli("--project", str(project), "watch", "notify", "--test",
                                  "--name", "r1")
        self.assertEqual(code, 1, (out, err))
        code, out, err = self.cli("watch", "notify", "--test", "--name", "nope")
        self.assertEqual(code, 2)
        self.assertIn("«nope» no está registrado", err)

    def test_help_names_the_option_name_not_project(self):
        from atta.spine import cli
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            try:
                cli.main(["watch", "notify", "--help"])
            except SystemExit:
                pass
        self.assertIn("--name", out.getvalue())
        self.assertNotIn("--project", out.getvalue())

    def test_malformed_bracket_webhook_is_refused_not_a_traceback(self):  # B2
        self.cli("watch", "notify", "--remind-hours", "2")
        before = snapshot(self.home / "watch.json")
        code, out, err = self.cli("watch", "notify", "--webhook", "https://[::1/x")
        self.assertEqual(code, 2, (out, err))
        self.assertIn("webhook", err)
        self.assertEqual(snapshot(self.home / "watch.json"), before)

    def test_hand_edited_bracket_webhook_is_a_registry_error(self):
        self.home.mkdir(parents=True, exist_ok=True)
        (self.home / "watch.json").write_text(
            json.dumps({"notify": {"webhook": "https://[::1/x"}}), encoding="utf-8")
        with self.assertRaises(registry.RegistryError):
            registry.load()
        for argv in (("watch", "list"), ("watch", "notify")):
            code, out, err = self.cli(*argv)
            self.assertEqual(code, 2, argv)
            self.assertIn("webhook", err)

    def test_watch_json_bytes_match_write_text(self):  # N6
        project = self.tmp / "proj"
        project.mkdir()
        registry.add(project)
        text = json.dumps(registry.load(), ensure_ascii=False, indent=2) + "\n"
        reference = self.tmp / "reference.json"
        reference.write_text(text, encoding="utf-8")
        self.assertEqual((self.home / "watch.json").read_bytes(), reference.read_bytes())


class PerChannelTests(Base):
    HOOK = "https://hooks.slack.com/services/T0/B0/SECRET"

    def flaky_opener(self):
        self.hook_ok = False

        def opener(req, timeout=None):
            self.hooks.append(req.full_url)
            if not self.hook_ok:
                raise OSError("down")
            return mock.MagicMock(__enter__=lambda s: s, __exit__=lambda *a: False, status=200)
        self.opener = opener

    def go2(self, now, **settings):
        cfg = {"system": True, "webhook": self.HOOK, "remind_hours": 0, **settings}
        channels = notify.Channels(cfg, runner=self.runner, opener=self.opener,
                                   which=lambda n: n, platform="linux")
        return notify.notify_project(self.jobs_dir, "p", settings=cfg, board_port=1, now=now,
                                     channels=channels, log=self.logs.append)

    def test_failing_webhook_retries_every_ten_minutes_system_is_not_repeated(self):  # N1
        self.job()
        self.flaky_opener()
        self.assertEqual(len(self.go2(at(0))), 1)               # system delivered
        self.assertEqual((len(self.sent), len(self.hooks)), (1, 1))
        self.go2(at(60))
        self.go2(at(599))
        self.assertEqual((len(self.sent), len(self.hooks)), (1, 1))
        self.go2(at(600))
        self.assertEqual((len(self.sent), len(self.hooks)), (1, 2))   # webhook only
        self.hook_ok = True
        self.go2(at(1200))
        self.assertEqual((len(self.sent), len(self.hooks)), (1, 3))
        self.go2(at(99 * HOUR))                                 # remind_hours 0: never again
        self.assertEqual((len(self.sent), len(self.hooks)), (1, 3))

    def test_reminders_go_to_every_channel(self):
        self.job()
        self.flaky_opener()
        self.hook_ok = True
        self.go2(at(0), remind_hours=4)
        self.go2(at(4 * HOUR), remind_hours=4)
        self.assertEqual((len(self.sent), len(self.hooks)), (2, 2))

    def test_a_channel_enabled_later_gets_the_current_wait_once(self):
        self.job()
        self.flaky_opener()
        self.hook_ok = True
        self.go2(at(0), webhook=None)
        self.assertEqual((len(self.sent), len(self.hooks)), (1, 0))
        self.go2(at(60))
        self.go2(at(120))
        self.assertEqual((len(self.sent), len(self.hooks)), (1, 1))

    def test_a_new_episode_resets_every_channel(self):
        jid = self.job()
        self.flaky_opener()
        self.hook_ok = True
        self.go2(at(0))
        self.move(jid, "needs-human", "2025-01-01T13:00:00Z")
        self.go2(at(60))
        self.assertEqual((len(self.sent), len(self.hooks)), (2, 2))

    def test_state_lock_is_free_while_a_channel_sends(self):  # N2
        from atta.spine.lock import job_lock
        self.job()
        seen = []

        def runner(argv, **kw):
            try:
                with job_lock(self.jobs_dir / ".notify", timeout=0.2):
                    seen.append("free")
            except Exception as exc:
                seen.append(type(exc).__name__)
            state = json.loads((self.jobs_dir / ".notify" / "state.json").read_text("utf-8"))
            seen.append(any(c.get("inflight") for e in state["jobs"].values()
                            for c in e["channels"].values()))
            return subprocess.CompletedProcess(argv, 0)

        self.runner = runner
        self.go2(at(0), webhook=None)
        self.assertEqual(seen, ["free", True])
        state = json.loads((self.jobs_dir / ".notify" / "state.json").read_text("utf-8"))
        channel, = [c for e in state["jobs"].values() for c in e["channels"].values()]
        self.assertFalse(channel.get("inflight"))
        self.assertEqual(channel["count"], 1)

    def test_a_crashed_in_flight_claim_is_retried_after_two_minutes(self):
        jid = self.job()
        wait, = notify.waiting(self.jobs_dir, "p", at(0))
        state_dir = self.jobs_dir / ".notify"
        state_dir.mkdir()
        (state_dir / "state.json").write_text(json.dumps({"jobs": {jid: {
            "episode": f"{wait['stage']}@{wait['since']}",
            "channels": {"sistema": {"sent_at": None, "attempt_at": at(0).timestamp(),
                                     "count": 0, "inflight": True}}}}}), encoding="utf-8")
        self.go2(at(60), webhook=None)
        self.assertEqual(len(self.sent), 0)               # another caller is sending
        self.go2(at(121), webhook=None)
        self.assertEqual(len(self.sent), 1)

    def test_a_raising_channel_never_blocks_the_other_jobs(self):  # N3
        self.job(21, "a")
        self.job(22, "b")
        calls = []

        def runner(argv, **kw):
            calls.append(argv)
            if len(calls) == 1:
                raise ValueError("embedded null byte")
            return subprocess.CompletedProcess(argv, 0)

        self.runner = runner
        self.go2(at(0), webhook=None)
        self.assertEqual(len(calls), 2)

    def test_control_characters_are_stripped_from_the_text(self):  # N3
        jid = self.job(stage="needs-info")
        self.write(jid, "intake.md", "DECISION: NEEDS-INFO\n\n¿Qué\x00 formato\x07 quieres?\n")
        wait, = notify.waiting(self.jobs_dir, "p", at(0))
        self.assertEqual(wait["cause"], "la Exploradora pregunta: ¿Qué formato quieres?")
        ok, detail = notify.send_system("A\x00", "b\x00c", runner=self.runner,
                                        which=lambda n: n, platform="linux")
        self.assertTrue(ok)
        self.assertNotIn("\x00", "".join(self.sent[-1][0]))

    def test_send_system_survives_a_value_error(self):  # N3
        def boom(argv, **kw):
            raise ValueError("embedded null byte")
        self.assertEqual(notify.send_system("A", "b", runner=boom, which=lambda n: n,
                                            platform="linux"), (False, "ValueError"))

    def test_notify_send_body_escapes_markup(self):  # N5
        argv, _ = notify.system_command("A & B", "x <b>y</b> & z", "linux")
        self.assertEqual(argv[-2:], ["A &amp; B", "x &lt;b&gt;y&lt;/b&gt; &amp; z"])
        argv, _ = notify.system_command("A & B", "x <b>", "darwin")
        self.assertEqual(argv[-2:], ["x <b>", "A & B"])

    def test_a_slow_pass_does_not_let_another_caller_resend_delivered_notices(self):  # S4/B3
        for i in range(1, 11):
            self.job(issue=i)
        cfg = {"system": True, "webhook": None, "remind_hours": 4}
        sent, clock = [], [0]

        def b_runner(argv, **kw):
            sent.append(argv[-1])
            return subprocess.CompletedProcess(argv, 0)

        def a_runner(argv, **kw):
            clock[0] += 14
            if clock[0] == 126:
                chb = notify.Channels(cfg, runner=b_runner, which=lambda n: n, platform="linux")
                notify.notify_project(self.jobs_dir, "p", settings=cfg, board_port=1,
                                      now=at(126), channels=chb)
            sent.append(argv[-1])
            return subprocess.CompletedProcess(argv, 0)

        cha = notify.Channels(cfg, runner=a_runner, which=lambda n: n, platform="linux")
        notify.notify_project(self.jobs_dir, "p", settings=cfg, board_port=1, now=at(0),
                              channels=cha, clock=lambda: at(clock[0]))
        self.assertEqual(len(sent), 10)
        self.assertEqual(len(sent), len(set(sent)))

    def test_a_caller_killed_midway_resends_only_what_it_did_not_deliver(self):  # S4/B3
        for i in range(1, 6):
            self.job(issue=i)
        cfg = {"system": True, "webhook": None, "remind_hours": 4}
        first, second, calls = [], [], []

        def dying(argv, **kw):
            calls.append(argv[-1])
            if len(calls) == 3:
                raise KeyboardInterrupt            # killed during the third send
            first.append(argv[-1])
            return subprocess.CompletedProcess(argv, 0)

        def runner(argv, **kw):
            second.append(argv[-1])
            return subprocess.CompletedProcess(argv, 0)

        with self.assertRaises(KeyboardInterrupt):
            notify.notify_project(
                self.jobs_dir, "p", settings=cfg, board_port=1, now=at(0), log=self.logs.append,
                channels=notify.Channels(cfg, runner=dying, which=lambda n: n, platform="linux"))
        self.assertEqual(len(first), 2)
        for later in (60, 200):
            notify.notify_project(
                self.jobs_dir, "p", settings=cfg, board_port=1, now=at(later),
                channels=notify.Channels(cfg, runner=runner, which=lambda n: n, platform="linux"))
        self.assertEqual(len(second), 3)             # the killed one and the two not reached
        self.assertEqual(set(first) & set(second), set())

    def test_a_state_write_error_does_not_escape(self):
        self.job()
        cfg = {"system": True, "webhook": None, "remind_hours": 4}
        channels = notify.Channels(cfg, runner=self.runner, which=lambda n: n, platform="linux")
        with mock.patch.object(notify, "_save_state", side_effect=OSError("disk full")):
            sent = notify.notify_project(self.jobs_dir, "p", settings=cfg, board_port=1,
                                         now=at(0), channels=channels, log=self.logs.append)
        self.assertEqual(sent, [])
        self.assertEqual(self.sent, [])            # no state, no send: never a duplicate risk
        self.assertTrue(any("estado de avisos" in line for line in self.logs))

    def test_remind_hours_below_ten_minutes_acts_as_ten_minutes(self):
        self.job()
        cfg = {"system": True, "webhook": None, "remind_hours": 0.01}
        channels = notify.Channels(cfg, runner=self.runner, which=lambda n: n, platform="linux")

        def go(t):
            return notify.notify_project(self.jobs_dir, "p", settings=cfg, board_port=1,
                                         now=at(t), channels=channels)

        self.assertEqual(len(go(0)), 1)
        self.assertEqual(go(100), [])
        self.assertEqual(go(599), [])
        self.assertEqual(len(go(600)), 1)


if __name__ == "__main__":
    unittest.main()
