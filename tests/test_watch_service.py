"""U1 S4: `atta watch install/uninstall/print-service` and the pure service definitions."""

import contextlib
import io
import json
import os
import plistlib
import unittest
from pathlib import Path
from unittest import mock
from xml.etree import ElementTree

from support import TempDirMixin

from atta.spine import cli, service


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


class FakeRunner:
    def __init__(self, fail_on=None):
        self.calls, self.fail_on = [], fail_on

    def __call__(self, argv):
        self.calls.append(list(argv))
        if self.fail_on and self.fail_on in argv:
            return 5, "", "boom: no pude"
        return 0, "", ""


class Base(TempDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.home = self.tmp / "attahome"
        self.fake_home = self.tmp / "userhome"
        patcher = mock.patch.dict(os.environ, {"ATTA_HOME": str(self.home)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.spec = service.Spec(
            python="/usr/bin/python3", pythonpath="/src/atta-checkout", path="/usr/bin:/bin",
            atta_home=str(self.home), log_dir=str(self.home / "logs"), home=str(self.home),
            user="PC\\ana", uid=501, config_home=str(self.fake_home / ".config"),
            user_home=str(self.fake_home))
        self.runner = FakeRunner()

    def use(self, family, runner=None):
        runner = runner or self.runner
        for target, value in (("current_spec", lambda: self.spec),
                              ("os_family", lambda platform=None: family),
                              ("default_runner", runner)):
            p = mock.patch.object(service, target, value)
            p.start()
            self.addCleanup(p.stop)

    def atta_project(self):
        p = self.tmp / "repos" / "proj"
        (p / "atta").mkdir(parents=True, exist_ok=True)
        return p.resolve()


class Render(Base):
    def test_launchd(self):
        data = plistlib.loads(service.render_launchd(self.spec).encode())
        self.assertEqual(data["Label"], "dev.atta.watch")
        self.assertEqual(data["ProgramArguments"],
                         ["/usr/bin/python3", "-m", "atta.spine.cli", "watch", "run"])
        self.assertIs(data["RunAtLoad"], True)
        self.assertEqual(data["KeepAlive"], {"SuccessfulExit": False})
        self.assertIs(data["AbandonProcessGroup"], True)  # launchd never kills the conductors
        self.assertEqual(data["EnvironmentVariables"],
                         {"PATH": "/usr/bin:/bin", "PYTHONPATH": "/src/atta-checkout",
                          "ATTA_HOME": str(self.home)})
        self.assertEqual(data["StandardOutPath"], str(self.home / "logs" / "service.out.log"))

    def test_launchd_without_atta_home(self):
        self.spec.atta_home = None
        data = plistlib.loads(service.render_launchd(self.spec).encode())
        self.assertNotIn("ATTA_HOME", data["EnvironmentVariables"])

    def test_systemd(self):
        text = service.render_systemd(self.spec)
        self.assertIn('ExecStart="/usr/bin/python3" "-m" "atta.spine.cli" "watch" "run"', text)
        self.assertIn("Restart=on-failure", text)
        self.assertIn("KillMode=process", text)  # systemd never kills the conductors
        self.assertIn('Environment="PATH=/usr/bin:/bin"', text)
        self.assertIn('Environment="PYTHONPATH=/src/atta-checkout"', text)
        home = str(self.home).replace("\\", "\\\\")  # systemd escapes backslashes
        self.assertIn(f'Environment="ATTA_HOME={home}"', text)
        self.assertIn("WantedBy=default.target", text)

    def test_windows(self):
        xml = service.render_windows_xml(self.spec, r"C:\a&b\atta-watch.cmd")
        root = ElementTree.fromstring(xml.replace('encoding="UTF-16"', ""))
        ns = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
        self.assertIsNotNone(root.find("t:Triggers/t:LogonTrigger", ns))
        self.assertEqual(root.find("t:Triggers/t:LogonTrigger/t:UserId", ns).text, "PC\\ana")
        self.assertEqual(root.find("t:Settings/t:ExecutionTimeLimit", ns).text, "PT0S")
        self.assertIsNotNone(root.find("t:Settings/t:RestartOnFailure", ns))
        self.assertEqual(root.find("t:Actions/t:Exec/t:Arguments", ns).text,
                         r'/c ""C:\a&b\atta-watch.cmd""')
        wrapper = service.render_windows_wrapper(self.spec, r"C:\Py\pythonw.exe")
        self.assertIn('set "PYTHONPATH=/src/atta-checkout"', wrapper)
        self.assertIn(f'set "ATTA_HOME={self.home}"', wrapper)
        self.assertIn(r'"C:\Py\pythonw.exe" -m atta.spine.cli watch run', wrapper)

    def test_windows_python_prefers_pythonw_next_to_the_interpreter(self):
        d = self.tmp / "py"
        d.mkdir()
        (d / "python.exe").write_text("")
        self.assertEqual(service.windows_python(str(d / "python.exe")), str(d / "python.exe"))
        (d / "pythonw.exe").write_text("")
        self.assertEqual(service.windows_python(str(d / "python.exe")), str(d / "pythonw.exe"))

    def test_launchd_keepalive_does_not_restart_after_a_clean_exit(self):
        data = plistlib.loads(service.render_launchd(self.spec).encode())
        self.assertEqual(data["KeepAlive"], {"SuccessfulExit": False})
        self.assertIs(data["AbandonProcessGroup"], True)

    def test_systemd_escapes_dollar_and_percent(self):
        self.spec.path = "/a$b:/c%d"
        text = service.render_systemd(self.spec)
        self.assertIn('Environment="PATH=/a$$b:/c%%d"', text)
        self.spec.python = "/py$x/python3"
        self.assertIn('ExecStart="/py$$x/python3"', service.render_systemd(self.spec))

    def test_windows_wrapper_is_utf8_safe_and_sets_path_and_doubles_percent(self):  # B3
        self.spec.path = r"C:\Users\a%b\bin;C:\x (86)"
        self.spec.pythonpath = r"C:\src\100%"
        wrapper = service.render_windows_wrapper(self.spec, r"C:\Py 100%\python.exe")
        lines = wrapper.split("\r\n")
        self.assertEqual(lines[0], "@echo off")
        self.assertEqual(lines[1], "chcp 65001 >nul")
        self.assertIn(r'set "PATH=C:\Users\a%%b\bin;C:\x (86)"', wrapper)
        self.assertIn(r'set "PYTHONPATH=C:\src\100%%"', wrapper)
        self.assertIn(r'"C:\Py 100%%\python.exe" -m atta.spine.cli watch run', wrapper)

    def test_windows_task_uses_the_safe_cmd_quoting(self):  # B3
        xml = service.render_windows_xml(self.spec, r"C:\a&b (x)\atta-watch.cmd")
        self.assertIn(r'<Arguments>/c ""C:\a&amp;b (x)\atta-watch.cmd""</Arguments>', xml)

    def test_windows_wrapper_file_keeps_non_ascii_paths_as_utf8(self):  # B3
        self.use("windows")
        self.spec.home = str(self.home)
        self.spec.pythonpath = "C:\\Usuarios\\José"
        run_cli("--project", str(self.atta_project()), "watch", "install")
        raw = (self.home / "atta-watch.cmd").read_bytes()
        self.assertIn("José".encode("utf-8"), raw)
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))

    def test_windows_no_start_does_not_register_the_task(self):
        plan = service.plan_install("windows", self.spec, start=False)
        self.assertEqual(plan.commands, [])
        self.assertTrue(any("schtasks /Create" in h and "/Run" in h for h in plan.hints))

    def test_os_family(self):
        self.assertEqual([service.os_family(p) for p in ("darwin", "linux", "win32", "freebsd13")],
                         ["macos", "linux", "windows", "linux"])

    def test_plans_per_os(self):
        mac = service.plan_install("macos", self.spec)
        plist = self.fake_home / "Library" / "LaunchAgents" / "dev.atta.watch.plist"
        self.assertEqual(mac.main_file, plist)
        self.assertEqual([c.argv for c in mac.commands],
                         [["launchctl", "bootout", "gui/501/dev.atta.watch"],
                          ["launchctl", "bootstrap", "gui/501", str(plist)]])
        self.assertTrue(mac.commands[0].ignore_failure)
        lin = service.plan_install("linux", self.spec)
        unit = self.fake_home / ".config" / "systemd" / "user" / "atta-watch.service"
        self.assertEqual(lin.main_file, unit)
        self.assertEqual([c.argv for c in lin.commands],
                         [["systemctl", "--user", "daemon-reload"],
                          ["systemctl", "--user", "enable", "--now", "atta-watch.service"]])
        self.assertTrue(any("loginctl enable-linger $USER" in h for h in lin.hints))
        win = service.plan_install("windows", self.spec)
        xml = self.home / "atta-watch-task.xml"
        self.assertEqual([c.argv for c in win.commands],
                         [["schtasks", "/Create", "/TN", "AttaWatch", "/XML", str(xml), "/F"],
                          ["schtasks", "/Run", "/TN", "AttaWatch"]])
        self.assertEqual(win.files[0][2], "utf-16")


class Install(Base):
    def test_macos_install_writes_plist_runs_commands_and_registers_project(self):
        self.use("macos")
        proj = self.atta_project()
        code, out, err = run_cli("--project", str(proj), "watch", "install")
        plist = self.fake_home / "Library" / "LaunchAgents" / "dev.atta.watch.plist"
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(plist.is_file())
        self.assertEqual(plistlib.loads(plist.read_bytes())["Label"], "dev.atta.watch")
        self.assertEqual(self.runner.calls[-1], ["launchctl", "bootstrap", "gui/501", str(plist)])
        self.assertTrue((self.home / "logs").is_dir())
        self.assertIn(f"Instalé el servicio de Atta en {plist}", out)
        self.assertIn("Servicio arrancado.", out)
        self.assertIn("Proyecto «proj» registrado", out)
        reg = json.loads((self.home / "watch.json").read_text(encoding="utf-8"))
        self.assertEqual(reg["projects"], [{"path": str(proj), "name": "proj"}])

    def test_install_is_idempotent(self):
        self.use("linux")
        proj = self.atta_project()
        self.assertEqual(run_cli("--project", str(proj), "watch", "install")[0], 0)
        code, out, _ = run_cli("--project", str(proj), "watch", "install")
        self.assertEqual(code, 0)
        self.assertIn("ya estaba registrado", out)
        reg = json.loads((self.home / "watch.json").read_text(encoding="utf-8"))
        self.assertEqual(len(reg["projects"]), 1)
        self.assertEqual(len(self.runner.calls), 4)

    def test_linux_install_commands_and_linger_hint(self):
        self.use("linux")
        code, out, _ = run_cli("--project", str(self.atta_project()), "watch", "install")
        unit = self.fake_home / ".config" / "systemd" / "user" / "atta-watch.service"
        self.assertEqual(code, 0)
        self.assertIn("Restart=on-failure", unit.read_text(encoding="utf-8"))
        self.assertEqual(self.runner.calls,
                         [["systemctl", "--user", "daemon-reload"],
                          ["systemctl", "--user", "enable", "--now", "atta-watch.service"]])
        self.assertIn("loginctl enable-linger $USER", out)

    def test_windows_install_writes_xml_and_wrapper_then_creates_and_runs_task(self):
        self.use("windows")
        code, out, _ = run_cli("--project", str(self.atta_project()), "watch", "install")
        xml = self.home / "atta-watch-task.xml"
        self.assertEqual(code, 0)
        self.assertTrue(xml.read_bytes().startswith((b"\xff\xfe", b"\xfe\xff")))  # UTF-16 BOM
        self.assertIn("PYTHONPATH", (self.home / "atta-watch.cmd").read_text(encoding="utf-8"))
        self.assertEqual(self.runner.calls,
                         [["schtasks", "/Create", "/TN", "AttaWatch", "/XML", str(xml), "/F"],
                          ["schtasks", "/Run", "/TN", "AttaWatch"]])

    def test_no_start_writes_definition_without_running_anything(self):
        self.use("macos")
        code, out, _ = run_cli("--project", str(self.atta_project()), "watch", "install", "--no-start")
        plist = self.fake_home / "Library" / "LaunchAgents" / "dev.atta.watch.plist"
        self.assertEqual(code, 0)
        self.assertTrue(plist.is_file())
        self.assertEqual(self.runner.calls, [])
        self.assertIn("No lo arranqué (--no-start).", out)
        self.assertIn(f"launchctl bootstrap gui/501 {plist}", out)

    def test_dry_run_writes_and_runs_nothing(self):
        for family in ("macos", "linux", "windows"):
            with self.subTest(family):
                self.use(family)
                code, out, err = run_cli("--project", str(self.atta_project()), "watch",
                                         "install", "--dry-run")
                self.assertEqual((code, err), (0, ""))
                self.assertIn("Simulación: no escribí ni ejecuté nada.", out)
                self.assertIn("Archivo: ", out)
                self.assertIn("Comandos:", out)
        self.assertEqual(self.runner.calls, [])
        self.assertFalse(self.fake_home.exists())
        self.assertFalse(self.home.exists())

    def test_windows_no_start_says_nothing_was_registered(self):
        self.use("windows")
        code, out, _ = run_cli("--project", str(self.atta_project()), "watch", "install",
                               "--no-start")
        self.assertEqual(code, 0)
        self.assertEqual(self.runner.calls, [])
        self.assertIn("No registré la tarea", out)

    def test_partial_failure_reports_what_was_left(self):
        runner = FakeRunner(fail_on="enable")
        self.use("linux", runner)
        _, _, err = run_cli("--project", str(self.atta_project()), "watch", "install")
        unit = self.fake_home / ".config" / "systemd" / "user" / "atta-watch.service"
        self.assertIn(f"Quedó escrito {unit}", err)
        self.assertIn("atta watch uninstall", err)

    def test_runner_failure_prints_command_and_stderr_and_exits_two(self):
        runner = FakeRunner(fail_on="enable")
        self.use("linux", runner)
        code, out, err = run_cli("--project", str(self.atta_project()), "watch", "install")
        self.assertEqual(code, 2)
        self.assertIn("Falló el comando: systemctl --user enable --now atta-watch.service", err)
        self.assertIn("boom: no pude", err)
        self.assertIn("código 5", err)
        self.assertEqual(out, "")

    def test_outside_an_atta_project_installs_but_does_not_register(self):
        self.use("linux")
        plain = self.tmp / "plain"
        plain.mkdir()
        code, out, _ = run_cli("--project", str(plain), "watch", "install")
        self.assertEqual(code, 0)
        self.assertIn("no es un proyecto Atta", out)
        self.assertFalse((self.home / "watch.json").exists())


class Uninstall(Base):
    def test_linux_uninstall_disables_deletes_and_reloads(self):
        self.use("linux")
        run_cli("--project", str(self.atta_project()), "watch", "install")
        self.runner.calls.clear()
        unit = self.fake_home / ".config" / "systemd" / "user" / "atta-watch.service"
        code, out, _ = run_cli("watch", "uninstall")
        self.assertEqual(code, 0)
        self.assertFalse(unit.exists())
        self.assertEqual(self.runner.calls,
                         [["systemctl", "--user", "disable", "--now", "atta-watch.service"],
                          ["systemctl", "--user", "daemon-reload"]])
        self.assertIn("Quité el servicio de Atta", out)
        self.assertTrue((self.home / "watch.json").exists(), "the registry is kept")

    def test_macos_uninstall_boots_out_and_deletes_the_plist(self):
        self.use("macos")
        run_cli("--project", str(self.atta_project()), "watch", "install")
        self.runner.calls.clear()
        plist = self.fake_home / "Library" / "LaunchAgents" / "dev.atta.watch.plist"
        self.assertEqual(run_cli("watch", "uninstall")[0], 0)
        self.assertFalse(plist.exists())
        self.assertEqual(self.runner.calls, [["launchctl", "bootout", "gui/501/dev.atta.watch"]])

    def test_windows_uninstall_asks_the_supervisor_to_stop_and_deletes_the_task(self):
        # Never `schtasks /End`: it would kill the supervisor at once; the stop file makes it
        # stop its conductors gracefully.
        self.use("windows")
        run_cli("--project", str(self.atta_project()), "watch", "install")
        self.runner.calls.clear()
        self.assertEqual(run_cli("watch", "uninstall")[0], 0)
        self.assertEqual(self.runner.calls,
                         [["schtasks", "/Delete", "/TN", "AttaWatch", "/F"]])
        self.assertTrue((self.home / "watch.stop").exists())
        self.assertFalse((self.home / "atta-watch-task.xml").exists())

    def test_uninstall_when_nothing_is_installed_is_ok(self):
        self.use("macos")
        self.assertEqual(run_cli("watch", "uninstall")[0], 0)

    def test_uninstall_dry_run_changes_nothing(self):
        self.use("linux")
        run_cli("--project", str(self.atta_project()), "watch", "install")
        self.runner.calls.clear()
        unit = self.fake_home / ".config" / "systemd" / "user" / "atta-watch.service"
        code, out, _ = run_cli("watch", "uninstall", "--dry-run")
        self.assertEqual(code, 0)
        self.assertTrue(unit.exists())
        self.assertEqual(self.runner.calls, [])
        self.assertIn("Simulación: no borré ni ejecuté nada.", out)

    def test_uninstall_tolerates_a_service_that_is_not_loaded(self):
        class AlwaysFails(FakeRunner):
            def __call__(self, argv):
                super().__call__(argv)
                return 1, "", "not loaded"
        self.use("windows", AlwaysFails())
        code, out, err = run_cli("watch", "uninstall")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Quité el servicio de Atta", out)


class PrintService(Base):
    def test_prints_definition_and_commands_without_touching_anything(self):
        for family, needle in (("macos", "<key>RunAtLoad</key>"), ("linux", "WantedBy=default.target"),
                               ("windows", "<LogonTrigger>")):
            with self.subTest(family):
                self.use(family)
                code, out, err = run_cli("watch", "print-service")
                self.assertEqual((code, err), (0, ""))
                self.assertIn(needle, out)
                self.assertIn("Comandos:", out)
                self.assertTrue(out.rstrip().endswith("— Atta"))
        self.assertEqual(self.runner.calls, [])
        self.assertFalse(self.fake_home.exists())
        self.assertFalse(self.home.exists())


if __name__ == "__main__":
    unittest.main()
