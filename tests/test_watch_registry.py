"""U1 S1-S3: the machine registry (watch.json), `atta watch add/remove/list` and `atta init`."""

import contextlib
import io
import json
import os
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from support import TempDirMixin, snapshot

from atta.spine import cli, registry


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


class Base(TempDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.home = self.tmp / "home"
        patcher = mock.patch.dict(os.environ, {"ATTA_HOME": str(self.home)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.repos = self.tmp / "repos"

    def project(self, name):
        p = self.repos / name
        p.mkdir(parents=True, exist_ok=True)
        return p.resolve()

    def stored(self):
        return json.loads((self.home / "watch.json").read_text(encoding="utf-8"))


class HomeTests(Base):
    def test_atta_home_wins(self):
        self.assertEqual(registry.home(), self.home)
        self.assertEqual(registry.watch_file(), self.home / "watch.json")

    def test_default_home_without_atta_home(self):
        env = {k: v for k, v in os.environ.items() if k not in ("ATTA_HOME", "XDG_CONFIG_HOME")}
        env["APPDATA"] = str(self.tmp / "appdata")
        with mock.patch.dict(os.environ, env, clear=True):
            expected = (self.tmp / "appdata" / "atta") if os.name == "nt" \
                else Path.home() / ".config" / "atta"
            self.assertEqual(registry.home(), expected)
        if os.name != "nt":
            with mock.patch.dict(os.environ, {**env, "XDG_CONFIG_HOME": str(self.tmp / "x")},
                                 clear=True):
                self.assertEqual(registry.home(), self.tmp / "x" / "atta")


class ParseTests(Base):
    def test_missing_file_is_an_empty_registry(self):
        self.assertEqual(registry.load(), {"interval_s": 60, "board_port": 8765, "projects": [],
                          "notify": {"system": True, "webhook": None, "remind_hours": 4}})

    def test_bare_path_takes_the_folder_name(self):
        p = self.project("kerni app")
        reg = registry.parse({"projects": [str(p)]})
        self.assertEqual(reg["projects"], [{"path": str(p), "name": "kerni-app"}])

    def test_invalid_files_are_refused_with_the_reason(self):
        self.home.mkdir(parents=True)
        cases = [
            ("{", "no es JSON válido"),
            ('{"projects": {}}', "«projects» debe ser una lista"),
            ('{"projects": ["relativo"]}', "no es absoluta"),
            ('{"interval_s": 5}', "«interval_s» debe ser un entero entre 10"),
            ('{"board_port": 0}', "«board_port» debe ser un entero entre 1"),
            ('{"projects": [{"path": "%s", "name": "a b"}]}' % self.project("a").as_posix(),
             "Nombre de proyecto inválido"),
            ('{"projects": [{"path": "%s", "name": "x"}, {"path": "%s", "name": "X"}]}'
             % (self.project("a").as_posix(), self.project("b").as_posix()), "está repetido"),
        ]
        for text, msg in cases:
            with self.subTest(text=text):
                (self.home / "watch.json").write_text(text, encoding="utf-8")
                with self.assertRaises(registry.RegistryError) as ctx:
                    registry.load()
                self.assertIn(msg, str(ctx.exception))


class WatchCommandTests(Base):
    def test_add_list_remove(self):
        a = self.project("app")
        code, out, err = run_cli("watch", "add", str(a))
        self.assertEqual((code, err), (0, ""))
        self.assertIn(f"Registré «app» ({a})", out)
        self.assertEqual(self.stored()["projects"], [{"path": str(a), "name": "app"}])

        code, out, err = run_cli("watch", "list")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("app", out)
        self.assertIn(str(a), out)

        code, out, err = run_cli("watch", "remove", "app")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Quité «app»", out)
        self.assertEqual(self.stored()["projects"], [])

    def test_add_defaults_to_the_current_project(self):
        a = self.project("api")
        code, out, _ = run_cli("--project", str(a), "watch", "add")
        self.assertEqual(code, 0)
        self.assertEqual(self.stored()["projects"][0]["path"], str(a))

    def test_same_folder_name_gets_a_suffix_and_alias_renames(self):
        one, two = self.project("x/app"), self.project("y/app")
        run_cli("watch", "add", str(one))
        code, out, _ = run_cli("watch", "add", str(two))
        self.assertEqual(code, 0)
        self.assertIn("«app-2»", out)
        code, out, _ = run_cli("watch", "add", str(two), "--name", "app-web")
        self.assertEqual(code, 0)
        self.assertIn("se llama «app-web»", out)
        self.assertEqual([p["name"] for p in self.stored()["projects"]], ["app", "app-web"])

    def test_adding_twice_changes_nothing(self):
        a = self.project("app")
        run_cli("watch", "add", str(a))
        before = snapshot(self.home / "watch.json")
        code, out, _ = run_cli("watch", "add", str(a))
        self.assertEqual(code, 0)
        self.assertIn("ya estaba registrado", out)
        self.assertEqual(snapshot(self.home / "watch.json"), before)

    def test_refusals_leave_watch_json_unchanged(self):
        a, b = self.project("a"), self.project("b")
        run_cli("watch", "add", str(a), "--name", "web")
        before = snapshot(self.home / "watch.json")
        cases = [
            (("watch", "add", str(b), "--name", "web"), f"El nombre «web» ya es de {a}."),
            (("watch", "add", str(b), "--name", "mal nombre"), "Nombre de proyecto inválido"),
            (("watch", "add", str(self.tmp / "nada")), f"No existe la carpeta {self.tmp / 'nada'}."),
            (("watch", "remove", "otro"), "«otro» no está registrado"),
        ]
        for argv, msg in cases:
            with self.subTest(argv=argv):
                code, out, err = run_cli(*argv)
                self.assertEqual((code, out), (2, ""))
                self.assertIn(msg, err)
                self.assertEqual(snapshot(self.home / "watch.json"), before)

    def test_list_marks_missing_folders_and_empty_registry(self):
        code, out, _ = run_cli("watch", "list")
        self.assertEqual(code, 0)
        self.assertIn("No hay proyectos registrados", out)
        a = self.project("gone")
        run_cli("watch", "add", str(a))
        a.rmdir()
        _, out, _ = run_cli("watch", "list")
        self.assertIn("(no existe)", out)

    def test_watch_works_beside_an_invalid_project_config(self):
        a = self.project("broken")
        (a / "atta").mkdir()
        (a / "atta" / "config.json").write_text("{", encoding="utf-8")
        code, _, err = run_cli("--project", str(a), "watch", "add")
        self.assertEqual((code, err), (0, ""))


class Encoding(Base):
    def write_bytes(self, data):
        self.home.mkdir(parents=True, exist_ok=True)
        (self.home / "watch.json").write_bytes(data)

    def test_utf16_watch_json_is_a_clear_error_not_a_crash(self):  # B2 (PowerShell default)
        self.write_bytes('{"projects": []}'.encode("utf-16"))
        with self.assertRaises(registry.RegistryError) as ctx:
            registry.load()
        self.assertIn("UTF-8", str(ctx.exception))

    def test_watch_list_exits_two_on_utf16(self):
        self.write_bytes('{"projects": []}'.encode("utf-16"))
        code, out, err = run_cli("watch", "list")
        self.assertEqual(code, 2)
        self.assertIn("UTF-8", err)
        self.assertEqual(out, "")

    def test_add_refuses_on_utf16_and_leaves_the_file(self):
        raw = '{"projects": []}'.encode("utf-16")
        self.write_bytes(raw)
        code, _, err = run_cli("watch", "add", str(self.project("a")))
        self.assertEqual(code, 2)
        self.assertIn("UTF-8", err)
        self.assertEqual((self.home / "watch.json").read_bytes(), raw)

    def test_utf8_with_bom_is_accepted(self):
        self.write_bytes(b"\xef\xbb\xbf" + b'{"interval_s": 30}')
        self.assertEqual(registry.load()["interval_s"], 30)


class InitRegistersTests(Base):
    def run_init(self, *extra):
        root = self.project("nuevo")
        subprocess.run(["git", "init", "-q", str(root)], check=True, capture_output=True,
                       stdin=subprocess.DEVNULL)
        code, out, err = run_cli("--project", str(root), "init", "--no-github", *extra)
        return root, code, out, err

    def test_init_registers_the_project(self):
        root, code, out, _ = self.run_init()
        self.assertEqual(code, 0)
        self.assertIn("máquina: registrado como «nuevo»", out)
        self.assertEqual(self.stored()["projects"], [{"path": str(root), "name": "nuevo"}])
        _, code, out, _ = self.run_init()
        self.assertIn("máquina: ya estaba registrado como «nuevo»", out)

    def test_no_watch_does_not_touch_the_machine(self):
        _, code, out, _ = self.run_init("--no-watch")
        self.assertEqual(code, 0)
        self.assertNotIn("máquina:", out)
        self.assertFalse((self.home / "watch.json").exists())

    def test_check_does_not_register(self):
        root = self.project("nuevo")
        code, _, _ = run_cli("--project", str(root), "init", "--check")
        self.assertEqual(code, 1)  # not a git repo: --check writes nothing, so it still runs
        self.assertFalse((self.home / "watch.json").exists())

    def test_broken_registry_is_a_warning_not_a_failure_of_init(self):
        self.home.mkdir(parents=True)
        (self.home / "watch.json").write_text("{", encoding="utf-8")
        root, code, out, err = self.run_init()
        self.assertEqual(code, 1)
        self.assertIn("no pude registrar el proyecto en la máquina", err)
        self.assertTrue((root / "atta" / "config.json").exists())


class InitOutsideGitTests(Base):
    MSG = ("atta init: {root} no es un repositorio git y Atta no escribió nada. Corre `git init` "
           "ahí o pasa --allow-no-git si de verdad quieres preparar esta carpeta.\n")

    def empty_dir(self):
        d = self.project("sin-git")
        self.assertEqual(os.listdir(d), [])
        return d

    def test_refuses_outside_git_and_writes_nothing(self):
        root = self.empty_dir()
        code, out, err = run_cli("--project", str(root), "init", "--no-github")
        self.assertEqual((code, out, err), (2, "", self.MSG.format(root=root)))
        self.assertEqual(os.listdir(root), [])
        self.assertFalse((self.home / "watch.json").exists())

    def test_allow_no_git_proceeds(self):
        root = self.empty_dir()
        code, out, err = run_cli("--project", str(root), "init", "--no-github", "--allow-no-git")
        self.assertEqual(code, 0, err)
        self.assertTrue((root / "atta" / "config.json").exists())
        self.assertTrue((root / "AGENTS.md").exists())

    def test_check_stays_allowed_outside_git(self):
        root = self.empty_dir()
        code, _, err = run_cli("--project", str(root), "init", "--check")
        self.assertNotEqual(code, 2, err)
        self.assertEqual(os.listdir(root), [])

    def test_help_names_the_option(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.suppress(SystemExit):
            cli.main(["init", "--help"])
        self.assertIn("--allow-no-git", out.getvalue())


FAKEGH = Path(__file__).resolve().parent / "fakegh" / "fakegh.py"
OTHER = "0123456789ab"


class InitOtherFactoryTests(Base):
    def setUp(self):
        super().setUp()
        self.root = self.project("clon")
        subprocess.run(["git", "init", "-q", str(self.root)], check=True, capture_output=True,
                       stdin=subprocess.DEVNULL)
        self.state = self.tmp / "fakegh.json"
        patcher = mock.patch.dict(os.environ, {"ATTA_GH": str(FAKEGH),
                                               "FAKEGH_STATE": str(self.state)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def set_gh(self, **state):
        self.state.write_text(json.dumps({"user": "operador", "repo": {"name": "clon"},
                                          "repo_labels": [], **state}), encoding="utf-8")

    def issues(self, *bodies):
        return {"issues": {str(i): {"number": i, "title": "t", "state": "OPEN",
                                    "labels": [{"name": "atta"}],
                                    "comments": [{"author": {"login": "operador"}, "body": b}]}
                           for i, b in enumerate(bodies, 3)}}

    def init(self):
        return run_cli("--project", str(self.root), "init")

    def test_foreign_mark_does_not_register_and_says_why(self):
        self.set_gh(**self.issues(f"<!-- atta factory={OTHER} -->\nhola"))
        code, out, err = self.init()  # exit 1 is fine: no develop on origin in this fixture
        self.assertFalse((self.home / "watch.json").exists())
        self.assertIn(f"máquina: NO registré el proyecto en watch: la cola ya tiene marcas de otra "
                      f"fábrica ({OTHER} en #3)", out)
        self.assertIn(f"`atta watch add {self.root}`", out)
        self.assertTrue((self.root / "atta" / "config.json").exists())  # init itself went on

    def test_no_marks_registers(self):
        self.set_gh(**self.issues("hola", "<!-- atta -->\nviejo"))
        code, out, err = self.init()  # exit 1 is fine: no develop on origin in this fixture
        self.assertIn("máquina: registrado como «clon»", out)
        self.assertEqual(self.stored()["projects"], [{"path": str(self.root), "name": "clon"}])

    def test_own_mark_registers(self):
        from atta.spine import factory, project
        jobs = project.jobs_dir(self.root)
        jobs.mkdir(parents=True)
        (jobs / ".factory").write_text(OTHER + "\n", encoding="utf-8")
        self.set_gh(**self.issues(f"<!-- atta factory={OTHER} -->\nmío"))
        code, out, err = self.init()  # exit 1 is fine: no develop on origin in this fixture
        self.assertIn("máquina: registrado como «clon»", out)

    def test_gh_failure_warns_and_registers_as_before(self):
        self.set_gh(fail={"issue list": "HTTP 502"})
        code, out, err = self.init()
        self.assertIn("no pude revisar si otra fábrica comenta en la cola (HTTP 502)", err)
        self.assertEqual(self.stored()["projects"], [{"path": str(self.root), "name": "clon"}])

    def test_no_github_skips_the_check_and_registers(self):
        self.set_gh(**self.issues(f"<!-- atta factory={OTHER} -->\nhola"))
        code, out, err = run_cli("--project", str(self.root), "init", "--no-github")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.stored()["projects"], [{"path": str(self.root), "name": "clon"}])
        self.assertEqual(json.loads(self.state.read_text(encoding="utf-8")).get("calls", []), [])


if __name__ == "__main__":
    unittest.main()
