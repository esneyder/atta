"""Riesgo por reglas (G3, F3 T2: S4, S2, S10): the diff decides a floor for the job's risk."""

import copy
import json
import subprocess
import sys
import unittest

import support  # noqa: F401
from support import TempDirMixin

from atta.spine import config, events, gate, risk, store
from atta.spine import next as nxt

GIT_ID = ["-c", "user.name=Atta Test", "-c", "user.email=atta@example.invalid",
          "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false"]
PY = f'"{sys.executable}"'
OK = f'{PY} -c "import sys; sys.exit(0)"'
FAIL = f'{PY} -c "import sys; sys.exit(1)"'
MODELS = {"T0": "haiku", "T1": "haiku", "T2": "sonnet", "T3": "opus"}

APP = ("def export_csv(rows):\n    return rows\n\n\ndef _helper():\n    return 1\n")


def git(cwd, *args):
    out = subprocess.run(["git", "-C", str(cwd), *GIT_ID, *args], capture_output=True,
                         text=True, check=True)
    return out.stdout.strip()


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class RepoBase(TempDirMixin, unittest.TestCase):
    """A repo with a base commit; each test commits a change and classifies base...HEAD."""

    def setUp(self):
        super().setUp()
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        write(self.repo / "README.md", "# Proyecto\n")
        write(self.repo / "src" / "app.py", APP)
        write(self.repo / "src" / "cli.py", "parser.add_argument('--format')\n")
        write(self.repo / "tests" / "test_app.py", "def test_app():\n    assert True\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "base")
        self.base = git(self.repo, "rev-parse", "HEAD")

    def change(self, files: dict, deleted=()):
        for rel, text in files.items():
            write(self.repo / rel, text)
        for rel in deleted:
            (self.repo / rel).unlink()
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "cambio")

    def classify(self, rules=None):
        return risk.classify(self.repo, self.base, rules or risk.DEFAULT_RULES)

    def with_test(self, files: dict) -> dict:
        return {**files, "tests/test_app.py": "def test_app():\n    assert 1 == 1\n"}


class CategoryTest(RepoBase):
    def assertCategory(self, found, category, level, path):
        self.assertIn(category, found["categories"])
        self.assertEqual(found["risk"], level)
        label = risk.CATEGORY_ES[category]
        self.assertTrue(any(r.startswith(f"{path}: {label}") for r in found["reasons"]),
                        found["reasons"])

    def test_docs_only_diff_triggers_nothing(self):
        self.change({"README.md": "# Proyecto\n\nasyncio, password, DROP TABLE.\n",
                     "docs/guia.md": "Usa threading y migrations.\n"})
        self.assertEqual(self.classify(), {"risk": "low", "categories": [], "reasons": []})

    def test_data_migration_path(self):
        self.change({"migrations/0003.sql": "ALTER TABLE users ADD COLUMN age int;\n"})
        found = self.classify()
        self.assertEqual(found["categories"], ["data"])
        self.assertCategory(found, "data", "high", "migrations/0003.sql")

    def test_data_seed_that_deletes(self):
        self.change(self.with_test({"src/seed.py": "db.run('DELETE FROM users')\n"}))
        self.assertCategory(self.classify(), "data", "high", "src/seed.py")

    def test_security_path_and_content(self):
        self.change(self.with_test({"src/auth/login.py": "def login():\n    return 1\n"}))
        self.assertCategory(self.classify(), "security", "high", "src/auth/login.py")
        self.change(self.with_test({"src/app.py": APP + "import hashlib\n"}))
        self.assertCategory(self.classify(), "security", "high", "src/app.py")

    def test_security_pem_file(self):
        self.change({"certs/server.pem": "-----BEGIN-----\n"})
        self.assertCategory(self.classify(), "security", "high", "certs/server.pem")

    def test_contracts_removed_or_renamed_public_function(self):
        self.change(self.with_test({"src/app.py": APP.replace("export_csv", "export_rows")}))
        found = self.classify()
        self.assertEqual(found["categories"], ["contracts"])
        self.assertCategory(found, "contracts", "high", "src/app.py")
        self.assertIn("export_csv", " ".join(found["reasons"]))

    def test_contracts_not_for_a_changed_signature_or_private_function(self):
        text = APP.replace("export_csv(rows)", "export_csv(rows, sep)").replace("_helper",
                                                                                 "_aux")
        self.change(self.with_test({"src/app.py": text}))
        self.assertEqual(self.classify()["categories"], [])

    def test_contracts_removed_cli_flag(self):
        self.change(self.with_test({"src/cli.py": "parser.add_argument('--output')\n"}))
        found = self.classify()
        self.assertCategory(found, "contracts", "high", "src/cli.py")
        self.assertIn("--format", " ".join(found["reasons"]))

    def test_contracts_public_api_route_file(self):
        self.change(self.with_test({"src/api/users.py": "ROUTES = []\n"}))
        self.assertCategory(self.classify(), "contracts", "high", "src/api/users.py")

    def test_concurrency_content(self):
        self.change(self.with_test({"src/app.py": APP + "import threading\nlock = threading.Lock()\n"}))
        found = self.classify()
        self.assertEqual(found["categories"], ["concurrency"])
        self.assertCategory(found, "concurrency", "high", "src/app.py")

    def test_plain_await_is_not_concurrency(self):
        for line in ("  if (onlyNoSource && triageEnabled) return await this.run(a);",
                     "  const label = await this.#findLabel(signal, name);",
                     "async def load():\n    return 1"):
            with self.subTest(line=line):
                self.base_with({"src/a.ts": "const a = 1;\n"})
                self.change(self.with_test({"src/a.ts": f"const a = 1;\n{line}\n"}))
                self.assertNotIn("concurrency", self.classify()["categories"])

    def test_real_parallelism_is_concurrency(self):
        for line in ("  const [products, categories, combos] = await Promise.all([a(), b()]);",
                     "  await Promise.allSettled(jobs)", "  Promise.race([a, b])",
                     "  Promise.any(list)", "  const w = new Worker(file)",
                     "const { Worker } = require('worker_threads')", "  setInterval(tick, 1)",
                     "  queueMicrotask(f)", "    res = await asyncio.gather(a(), b())",
                     "    asyncio.create_task(run())", "  await prisma.$transaction([a])",
                     "SELECT * FROM t FOR UPDATE"):
            with self.subTest(line=line):
                self.base_with({"src/a.ts": "const a = 1;\n"})
                self.change(self.with_test({"src/a.ts": f"const a = 1;\n{line}\n"}))
                self.assertIn("concurrency", self.classify()["categories"])

    def test_imported_asyncio_parallelism_is_concurrency(self):
        # B2 (S4): the names imported from asyncio count too; a lone `gather(` / `create_task(`
        # does not (too common a name in other code), only `await gather(` and loop/task-group
        # `.create_task(`.
        for line in ("from asyncio import gather", "from asyncio import sleep, create_task",
                     "from asyncio import (TaskGroup)", "    res = await gather(a(), b())",
                     "    loop.create_task(run())", "    tg.create_task(run())",
                     "    asyncio.wait({t1, t2})", "    asyncio.run_in_executor(None, f)"):
            with self.subTest(line=line):
                self.base_with({"src/a.py": "a = 1\n"})
                self.change(self.with_test({"src/a.py": f"a = 1\n{line}\n"}))
                self.assertIn("concurrency", self.classify()["categories"])

    def test_lookalikes_are_not_concurrency(self):  # A3
        for line in ("    await asyncio.wait_for(fetch(), 3)", "from asyncio import sleep, run",
                     "    gather(stats)", "    x = create_task(title)", "    t.transaction(1)",
                     "    return self.transaction(a)", "    asyncio.waiter()"):
            with self.subTest(line=line):
                self.base_with({"src/a.py": "a = 1\n"})
                self.change(self.with_test({"src/a.py": f"a = 1\n{line}\n"}))
                self.assertNotIn("concurrency", self.classify()["categories"])

    def test_orm_transactions_are_concurrency(self):  # S4, verifier B4
        for line in ("  await this.dataSource.transaction(async (m) => {});",
                     "  await manager.transaction(fn)", "  await dataSource.transaction(fn)"):
            with self.subTest(line=line):
                self.base_with({"src/a.ts": "const a = 1;\n"})
                self.change(self.with_test({"src/a.ts": f"const a = 1;\n{line}\n"}))
                self.assertIn("concurrency", self.classify()["categories"])

    def test_multiline_asyncio_import_is_concurrency(self):  # S4, verifier B2 residual
        body = ("from asyncio import (\n    create_task,\n    wait,\n)\n\n"
                "async def f():\n    t = create_task(a())\n    await wait([t])\n")
        self.base_with({"src/a.py": "a = 1\n"})
        self.change(self.with_test({"src/a.py": body}))
        self.assertIn("concurrency", self.classify()["categories"])

    def test_database_transactions_are_concurrency(self):  # PRESERVE for the narrowed rule
        for line in ("  await db.transaction(async (tx) => {})", "  conn.transaction(fn)",
                     "  sequelize.transaction()", "  await prisma.$transaction([a])"):
            with self.subTest(line=line):
                self.base_with({"src/a.ts": "const a = 1;\n"})
                self.change(self.with_test({"src/a.ts": f"const a = 1;\n{line}\n"}))
                self.assertIn("concurrency", self.classify()["categories"])

    def test_project_rules_still_replace_the_factory_table(self):  # PRESERVE
        rules = {"source": ["**/*.ts"], "tests": ["tests/**"], "categories": {
            "concurrency": {"risk": "high", "added": [r"await\s"]}}}
        self.change(self.with_test({"src/a.ts": "const a = await b();\n"}))
        self.assertEqual(self.classify(rules)["categories"], ["concurrency"])

    def test_concurrency_scheduler_path(self):
        self.change(self.with_test({"src/scheduler.py": "JOBS = []\n"}))
        self.assertCategory(self.classify(), "concurrency", "high", "src/scheduler.py")

    def test_delivery_is_medium(self):
        for rel in ("Dockerfile", "requirements.txt", ".github/workflows/ci.yml",
                    "package-lock.json"):
            with self.subTest(rel=rel):
                self.change({rel: f"cambio {rel}\n"})
                found = self.classify()
                self.assertEqual(found["categories"], ["delivery"])
                self.assertCategory(found, "delivery", "medium", rel)

    def test_untested_source_without_tests(self):
        self.change({"src/app.py": APP + "X = 1\n"})
        found = self.classify()
        self.assertEqual(found["categories"], ["untested"])
        self.assertCategory(found, "untested", "medium", "src/app.py")

    def test_untested_not_when_a_test_changes(self):
        self.change(self.with_test({"src/app.py": APP + "X = 1\n"}))
        self.assertEqual(self.classify(), {"risk": "low", "categories": [], "reasons": []})

    # ---- T1 (S1): `untested` ignores blank lines, comments and Python docstrings

    QUIET = {"risk": "low", "categories": [], "reasons": []}

    def base_with(self, files: dict):
        """Move the base to a commit that also holds `files`."""
        for rel, text in files.items():
            write(self.repo / rel, text)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "base")
        self.base = git(self.repo, "rev-parse", "HEAD")

    def write_bytes(self, rel, data: bytes):
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def assertUntested(self, found, path):
        self.assertEqual(found["categories"], ["untested"])
        self.assertEqual(found["reasons"],
                         [f"{path}: sin test — cambia código y el diff no cambia ningún test"])

    def test_untested_not_for_a_docstring_only_python_change(self):
        self.base_with({"src/doc.py": '"""Viejo."""\n\n\nclass A:\n    """Clase."""\n\n'
                                       '    def m(self):\n        return 1\n'})
        text = APP.replace("def export_csv(rows):\n",
                           'def export_csv(rows):\n    """Exporta\n\n    filas."""\n')
        self.change({"src/app.py": '"""Módulo de la app."""\n' + text,
                     "src/doc.py": '"""Nuevo."""\n\n\nclass A:\n    """Otra clase.\n    """\n'
                                   '\n    def m(self):\n        """Método."""\n        return 1\n'})
        self.assertEqual(self.classify(), self.QUIET)

    def test_untested_not_for_a_comment_only_change(self):
        base = {
            "src/app.py": APP,
            "src/web.js": "const a = 1;\nfunction f() {\n  return a;\n}\n",
            "src/main.go": "package main\n\nfunc main() {}\n",
            "src/run.sh": "#!/bin/sh\necho hola\n",
            "src/lib.c": "#include <stdio.h>\nint x = 1;\n",
            "src/app.rb": "puts 1\n",
            "src/App.java": "class App {\n  int x = 1;\n}\n",
        }
        self.base_with(base)
        changed = {
            "src/app.py": "# Cabecera.\n" + APP.replace("    return rows\n",
                                                      "    # devuelve\n    return rows\n"),
            "src/web.js": "// cabecera\nconst a = 1;\n/*\n * bloque\n */\nfunction f() {\n"
                          "  /* corto */\n  return a;\n}\n",
            "src/main.go": "// Package main hace cosas.\npackage main\n\nfunc main() {}\n",
            "src/run.sh": "#!/bin/sh\n# saluda\necho hola\n",
            "src/lib.c": "/* licencia */\n#include <stdio.h>\n// x\nint x = 1;\n",
            "src/app.rb": "# imprime\nputs 1\n",
            "src/App.java": "/**\n * App.\n */\nclass App {\n  // x\n  int x = 1;\n}\n",
        }
        for rel, text in changed.items():
            with self.subTest(rel=rel):
                self.base_with(base)
                self.change({rel: text})
                self.assertEqual(self.classify(), self.QUIET)

    def test_untested_not_for_a_blank_line_only_change(self):
        self.base_with({"src/web.ts": "const a = 1;\nconst b = 2;\n"})
        self.change({"src/app.py": APP + "\n\n", "src/web.ts": "const a = 1;\n\n\nconst b = 2;\n"})
        self.assertEqual(self.classify(), self.QUIET)

    def test_untested_not_for_a_comment_only_change_with_crlf(self):
        self.write_bytes("src/win.ts", b"const a = 1;\r\nconst b = 2;\r\n")
        self.write_bytes("src/win.py", b"X = 1\r\n")
        self.base_with({})
        self.write_bytes("src/win.ts", b"const a = 1;\r\n// nota\r\n\r\nconst b = 2;\r\n")
        self.write_bytes("src/win.py", b'"""Doc."""\r\n# nota\r\nX = 1\r\n')
        self.change({})
        self.assertEqual(self.classify(), self.QUIET)

    def test_untested_still_for_a_real_code_change(self):
        self.base_with({"src/web.js": "const a = 1;\n"})
        cases = {
            "src/app.py": '"""Doc."""\n# nota\n' + APP + "X = 1\n",
            "src/web.js": "// nota\nconst a = 2;\n",
        }
        for rel, text in cases.items():
            with self.subTest(rel=rel):
                self.base_with({"src/app.py": APP, "src/web.js": "const a = 1;\n"})
                self.change({rel: text})
                self.assertUntested(self.classify(), rel)

    def test_untested_still_for_an_unparseable_python_file(self):
        self.base_with({"src/roto.py": "def f(:\n    return 1\n"})
        self.change({"src/roto.py": "# nota\ndef f(:\n    return 1\n"})
        self.assertUntested(self.classify(), "src/roto.py")

    def test_untested_still_for_meaningful_comments_and_unknown_languages(self):
        base = {"src/main.go": "package main\n", "src/run.sh": "#!/bin/sh\necho 1\n",
                "src/app.rb": "puts 'a'\n", "src/tool.py": "X = 1\n",
                "src/web.ts": "const a = 1;\n", "src/page.php": "<?php\nclass A {}\n",
                "src/a.zig": "const a = 1;\n", "src/b.sh": "echo 1\r\n"}
        cases = {
            "src/main.go": "//go:build linux\n\npackage main\n",
            "src/run.sh": "#!/bin/bash\necho 1\n",
            "src/app.rb": "# frozen_string_literal: true\nputs 'a'\n",
            "src/tool.py": "#!/usr/bin/env python3\nX = 1\n",
            "src/web.ts": "// @ts-nocheck\nconst a = 1;\n",
            "src/page.php": "<?php\n/** @ORM\\Entity */\nclass A {}\n",
            "src/a.zig": "// nota\nconst a = 1;\n",
            "src/b.sh": "echo 1\n",
        }
        rules = copy.deepcopy(risk.DEFAULT_RULES)
        rules["source"].append("**/*.zig")
        for rel, text in cases.items():
            with self.subTest(rel=rel):
                self.base_with(base)
                self.change({rel: text})
                self.assertUntested(self.classify(rules), rel)

    # Verification blockers B1-B3a: comment-looking lines that are code or string content.
    STRING_CASES = {
        "src/m.go": ('package m\n\n// #cgo LDFLAGS: -lm\nimport "C"\n',
                     'package m\n\n// #cgo LDFLAGS: -lcrypto\nimport "C"\n'),
        "src/m.rb": ('x = <<~E\n  #{a}\nE\n', 'x = <<~E\n  #{b}\nE\n'),
        "src/t.js": ('const t = `\n// v1\n`;\n', 'const t = `\n// v2\n`;\n'),
        "src/g.ts": ('const g = `\n/*\n`;\nexport const L = 10;\n',
                     'const g = `\n/*\n`;\nexport const L = 99;\n'),
        "src/h.sh": ('cat > f <<EOF\n# a\nEOF\n', 'cat > f <<EOF\n# b\nEOF\n'),
        "src/r.go": ('package m\nvar s = `\n// a\n`\n', 'package m\nvar s = `\n// b\n`\n'),
        "src/k.kt": ('val s = """\n// a\n"""\n', 'val s = """\n// b\n"""\n'),
        "src/p.php": ('<?php\n$s = <<<EOT\n// a\nEOT;\n', '<?php\n$s = <<<EOT\n// b\nEOT;\n'),
        "src/q.sh": ('echo "\n# a\n"\n', 'echo "\n# b\n"\n'),
        "src/s.rs": ('let s = "\n// a\n";\n', 'let s = "\n// b\n";\n'),
        "src/v.jsx": ('const v = <p>\n// a\n</p>;\n', 'const v = <p>\n// b\n</p>;\n'),
        "src/u.c": ('/* abierto\nint x = 1;\n', '/* abierto\nint x = 2;\n'),
        "src/w.js": ('const w = "a\\\n// v1";\n', 'const w = "a\\\n// v2";\n'),
        "src/o.php": ('<p>\n# a\n</p>\n', '<p>\n# b\n</p>\n'),
        # F2.y T3 (S7): multi-line shell expansions and Go //sys lines are code.
        "src/x1.sh": ('${x:-a\n# a\n}\n', '${x:-a\n# b\n}\n'),
        "src/x2.sh": ('$((1 +\n# a\n2))\n', '$((1 +\n# b\n2))\n'),
        "src/x3.sh": ('$(echo\n# a\n)\n', '$(echo\n# b\n)\n'),
        "src/x4.sh": ('<(ls\n# a\n)\n', '<(ls\n# b\n)\n'),
        "src/sys.go": ('package m\n\n//sys\tread(fd int) (n int, err error)\n',
                       'package m\n\n//sys\tread(fd int, p []byte) (n int, err error)\n'),
        "src/nb.go": ('package m\n\n//sysnb\tgetpid() (pid int)\n',
                      'package m\n\n//sysnb\tgetppid() (pid int)\n'),
    }

    def test_untested_still_for_comment_looking_code_or_strings(self):
        for rel, (old, new) in self.STRING_CASES.items():
            with self.subTest(rel=rel):
                self.base_with({rel: old})
                self.change({rel: new})
                self.assertUntested(self.classify(), rel)

    def test_untested_still_for_scala_xml_literal_text(self):
        self.assertFalse(risk.cosmetic("a.scala", b"val x = <a>\n// a\n</a>\n",
                                       b"val x = <a>\n// b\n</a>\n"))

    def test_cosmetic_is_false_for_comment_looking_code_or_strings(self):
        for rel, (old, new) in self.STRING_CASES.items():
            with self.subTest(rel=rel):
                self.assertFalse(risk.cosmetic(rel, old.encode(), new.encode()))

    def test_cosmetic_is_true_for_plain_comment_changes(self):
        cases = {
            "src/a.js": ("const a = 1;\n", "// nota\n/*\n * b\n */\nconst a = 1;\n"),
            "src/a.go": ("package m\n", "// Package m.\npackage m\n"),
            "src/a.sh": ("echo hola\n", "# saluda\necho hola\n"),
            "src/a.kt": ('val s = "x"\n', '// nota\nval s = "x"\n'),
            "src\\win\\a.ts": ("const a = 1;\r\n", "// nota\r\nconst a = 1;\r\n"),
            "src/b.sh": ("echo $(date) ${x:-a} $((1 + 2))\n",
                         "# nota\necho $(date) ${x:-a} $((1 + 2))\n"),
            "src/b.go": ("package m\n\n// system call notes\nfunc F() {}\n",
                         "package m\n\nfunc F() {}\n"),
        }
        for rel, (old, new) in cases.items():
            with self.subTest(rel=rel):
                self.assertTrue(risk.cosmetic(rel, old.encode(), new.encode()))

    def test_untested_still_for_a_mode_only_change(self):
        self.base_with({"src/run.sh": "echo 1\n"})
        git(self.repo, "update-index", "--chmod=+x", "src/run.sh")
        git(self.repo, "commit", "-q", "-m", "modo")
        self.assertUntested(self.classify(), "src/run.sh")

    def test_comment_only_change_keeps_other_categories_and_real_files(self):  # preserve
        self.change({"src/app.py": APP + "# usa hashlib\n", "src/other.py": "Y = 2\n"})
        found = self.classify()
        self.assertEqual(found["categories"], ["security", "untested"])
        self.assertEqual(found["risk"], "high")
        self.assertEqual(found["reasons"], [
            "src/app.py: seguridad — agrega «# usa hashlib»",
            "src/other.py: sin test — cambia código y el diff no cambia ningún test"])

    def test_categories_combine_and_take_the_highest(self):
        self.change({"migrations/0004.sql": "DROP TABLE x;\n", "Dockerfile": "FROM x\n",
                     "src/app.py": APP + "Y = 2\n"})
        found = self.classify()
        self.assertEqual(found["categories"], ["data", "delivery", "untested"])
        self.assertEqual(found["risk"], "high")

    def test_custom_rules_replace_the_defaults(self):
        rules = {"source": ["**/*.py"], "tests": ["tests/**"],
                 "categories": {"delivery": {"risk": "high", "paths": ["docs/**"]}}}
        self.change({"docs/guia.md": "x\n", "migrations/0003.sql": "DROP TABLE x;\n"})
        found = self.classify(rules)
        self.assertEqual(found["categories"], ["delivery"])
        self.assertEqual(found["risk"], "high")
        self.assertEqual(found["reasons"],
                         ["docs/guia.md: entrega — la ruta coincide con «docs/**»"])


class RulesConfigTest(TempDirMixin, unittest.TestCase):
    def load(self, data):
        path = self.tmp / "config.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        return config.load_config(path)

    def refused(self, rules, message):
        with self.assertRaises(config.ConfigError) as ctx:
            self.load({"risk_rules": rules})
        self.assertEqual(str(ctx.exception), f"config.json: {message}")

    def test_defaults_when_missing(self):
        self.assertEqual(self.load({})["risk_rules"], risk.DEFAULT_RULES)

    def test_custom_rules_replace_whole_table(self):
        rules = {"source": [], "tests": [], "categories": {"untested": {"risk": "low"}}}
        self.assertEqual(self.load({"risk_rules": rules})["risk_rules"], rules)

    def test_malformed_rules_are_spanish_config_errors(self):
        cases = [
            ([], "risk_rules debe ser un objeto con source, tests y categories."),
            ({"tests": [], "categories": {}},
             "risk_rules.source debe ser una lista de textos."),
            ({"source": [], "tests": [], "categories": []},
             "risk_rules.categories debe ser un objeto."),
            ({"source": [], "tests": [], "categories": {"magia": {"risk": "high"}}},
             "risk_rules.categories.magia: categoría desconocida; usa data, security, "
             "contracts, concurrency, delivery o untested."),
            ({"source": [], "tests": [], "categories": {"data": {"risk": "altísimo"}}},
             "risk_rules.categories.data.risk «altísimo» no es válido; usa low, medium o high."),
            ({"source": [], "tests": [], "categories": {"data": {"risk": "high", "paths": "x"}}},
             "risk_rules.categories.data.paths debe ser una lista de textos."),
            ({"source": [], "tests": [], "categories": {"data": {"risk": "high",
                                                                 "added": ["("]}}},
             "risk_rules.categories.data.added: la expresión «(» no es válida."),
            ({"source": [], "tests": [], "categories": {"data": {"risk": "high", "foo": []}}},
             "risk_rules.categories.data: clave desconocida «foo»; usa risk, paths, added o "
             "removed."),
        ]
        for rules, message in cases:
            with self.subTest(message=message):
                self.refused(rules, message)


class EffectiveTest(unittest.TestCase):
    def job(self, intake=None, routed=None, previous=None):
        job = {"id": "12-x", "stage": "gate",
               "intake": {"risk": intake, "surfaces": [], "decision": "ACCEPT"},
               "agents": {}}
        if routed:
            job["agents"] = {"risk": routed, "surfaces": [], "spec_review": False,
                             "reviewers": []}
        if previous:
            job["risk_effective"] = previous
        return job

    def found(self, level, categories=(), reasons=()):
        return {"risk": level, "categories": list(categories), "reasons": list(reasons)}

    def test_effective_is_the_max_and_never_lowers(self):
        cfg = config.with_defaults({})
        cases = [("low", "low", None, "low"), ("low", "high", None, "high"),
                 ("high", "low", None, "high"), ("medium", "low", None, "medium"),
                 ("low", "low", "high", "high"), ("low", "medium", "high", "high")]
        for intake, rules, previous, expected in cases:
            with self.subTest(intake=intake, rules=rules, previous=previous):
                job = self.job(intake, intake, previous)
                out = risk.evaluate(job, self.found(rules), [], cfg)
                self.assertEqual(out["effective"], expected)

    def test_reroute_adds_security_reviewer(self):
        cfg = config.with_defaults({})
        job = self.job("low", "low")
        hits = [("migrations/0003.sql", "data", "la ruta coincide con «**/migrations/**»")]
        out = risk.evaluate(job, self.found("high", ["data"]), hits, cfg)
        self.assertTrue(out["escalated"])
        names = [r["reviewer"] for r in out["agents"]["reviewers"]]
        self.assertEqual(names, ["code", "security", "resilience", "rastreador"])
        self.assertEqual(out["agents"]["risk"], "high")
        self.assertEqual(out["message"],
                         "El Filtro subió el riesgo a alto: migrations/0003.sql (datos).")

    def test_no_reroute_when_not_higher(self):
        cfg = config.with_defaults({})
        out = risk.evaluate(self.job("high", "high"), self.found("medium", ["delivery"]),
                            [("Dockerfile", "delivery", "x")], cfg)
        self.assertEqual((out["effective"], out["escalated"], out["agents"], out["message"]),
                         ("high", False, None, None))


class ReworkHistoryTest(unittest.TestCase):
    """Un archivo con rondas previas sube el riesgo a medio (S2)."""

    def hist(self, rounds, files=("src/subs.py",), jid="7-subs"):
        return [{"id": jid, "rounds": rounds, "files": list(files)}]

    def test_pure_rule_needs_two_rounds_and_a_matching_file(self):
        paths = ["src/subs.py", "src/other.py"]
        hits = risk.rework_history_hits(paths, self.hist(3))
        self.assertEqual(hits, [("src/subs.py", "7-subs", 3)])
        self.assertEqual(risk.rework_history_hits(paths, self.hist(2)),
                         [("src/subs.py", "7-subs", 2)])
        self.assertEqual(risk.rework_history_hits(paths, self.hist(1)), [])
        self.assertEqual(risk.rework_history_hits(paths, []), [])
        self.assertEqual(risk.rework_history_hits(paths, self.hist(5, ["src/zzz.py"])), [])
        # N2: only literal file paths count; folders and globs are as vague as `.`.
        for vague in (["src/"], ["**/*.py"], ["src/*.py"], ["src/s?bs.py"], ["*", "."]):
            with self.subTest(vague=vague):
                self.assertEqual(risk.rework_history_hits(paths, self.hist(5, vague)), [])

    def evaluate(self, intake, history, routed=None, paths=("src/subs.py",)):
        job = {"id": "12-x", "stage": "gate",
               "intake": {"risk": intake, "surfaces": [], "decision": "ACCEPT"},
               "agents": {"risk": routed or intake, "surfaces": [], "spec_review": False,
                          "reviewers": []}}
        cfg = config.with_defaults({})
        found = {"risk": "low", "categories": [], "reasons": []}
        return risk.evaluate(job, found, [], cfg, paths=list(paths), history=history)

    def test_two_rounds_raise_low_to_medium_with_reason(self):
        out = self.evaluate("low", self.hist(3))
        self.assertEqual((out["effective"], out["escalated"]), ("medium", True))
        self.assertEqual(out["message"],
                         "El Filtro subió el riesgo a medio: src/subs.py (ya tuvo 3 rondas "
                         "en el job 7-subs).")
        self.assertEqual([a["reviewer"] for a in out["agents"]["reviewers"]],
                         ["code"])
        self.assertEqual(out["agents"]["risk"], "medium")
        self.assertEqual(out["history"], ["src/subs.py: historial — ya tuvo 3 rondas en el "
                                          "job 7-subs"])

    def test_one_round_none_and_high_stay_unchanged(self):
        for intake, history, expected in [("low", self.hist(1), "low"), ("low", [], "low"),
                                          ("low", None, "low"), ("high", self.hist(4), "high"),
                                          ("medium", self.hist(4), "medium")]:
            with self.subTest(intake=intake, history=history):
                out = self.evaluate(intake, history)
                self.assertEqual(out["effective"], expected)
                self.assertFalse(out["escalated"])
                self.assertIsNone(out["message"])

    def test_hub_files_named_by_most_jobs_do_not_raise(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for i in range(9):
                files = f"src/cli.py, README.md, src/m{i}.py" if i < 6 else f"src/o{i}.py"
                d = root / f"{i}-job"
                d.mkdir()
                (d / "job.json").write_text(json.dumps(
                    {"id": d.name, "total_rounds": 3 if i == 3 else 0}), encoding="utf-8")
                (d / "spec.md").write_text(f"FILES: {files}\n", encoding="utf-8")
            job = {"id": "99-me", "intake": {"risk": "low", "surfaces": []},
                   "agents": {"risk": "low", "surfaces": [], "spec_review": False,
                              "reviewers": []}}
            cfg = config.with_defaults({})
            found = {"risk": "low", "categories": [], "reasons": []}
            hub = risk.evaluate(job, found, [], cfg, jobs_dir=root,
                                paths=["src/cli.py", "README.md"])
            self.assertEqual((hub["effective"], hub["history"]), ("low", []))
            own = risk.evaluate(job, found, [], cfg, jobs_dir=root, paths=["src/m3.py"])
            self.assertEqual(own["effective"], "medium")
            self.assertEqual(own["history"],
                             ["src/m3.py: historial — ya tuvo 3 rondas en el job 3-job"])

    def test_few_jobs_have_no_hub_files(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for i in range(3):
                d = root / f"{i}-job"
                d.mkdir()
                (d / "job.json").write_text(json.dumps(
                    {"id": d.name, "total_rounds": 2}), encoding="utf-8")
                (d / "spec.md").write_text("FILES: src/cli.py\n", encoding="utf-8")
            hits = risk.rework_history_hits(["src/cli.py"], risk.load_history(root, "9-me"))
            self.assertEqual([h[0] for h in hits], ["src/cli.py"])

    def test_hub_needs_more_than_a_third_of_the_jobs_with_files(self):
        # 5 of 15 is exactly a third: not a hub; 5 of 14 is.
        def history(total):
            named = [{"id": f"{i}-a", "rounds": 2 if i == 0 else 0, "files": ["src/cli.py"]}
                     for i in range(5)]
            return named + [{"id": f"{i}-b", "rounds": 0, "files": [f"src/o{i}.py"]}
                            for i in range(total - 5)]
        self.assertEqual([h[0] for h in risk.rework_history_hits(["src/cli.py"], history(15))],
                         ["src/cli.py"])
        self.assertEqual(risk.rework_history_hits(["src/cli.py"], history(14)), [])

    def test_load_history_reads_sibling_jobs_and_fails_open(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, rounds, spec in [("7-subs", 3, "FILES: src/subs.py, src/a.py\n"),
                                       ("8-one", 1, "FILES: src/one.py\n"),
                                       ("9-me", 4, "FILES: src/me.py\n"),
                                       ("10-nospec", 5, None), ("11-bad", "x", "FILES: x\n")]:
                (root / name).mkdir()
                (root / name / "job.json").write_text(
                    json.dumps({"id": name, "total_rounds": rounds}), encoding="utf-8")
                if spec:
                    (root / name / "spec.md").write_text(spec, encoding="utf-8")
            (root / "12-broken").mkdir()
            (root / "12-broken" / "job.json").write_text("{", encoding="utf-8")
            got = risk.load_history(root, "9-me")
            # every sibling with a FILES: is read (hub counts); `rounds` tells the rework ones
            self.assertEqual(got, [
                {"id": "11-bad", "rounds": 0, "files": ["x"]},
                {"id": "7-subs", "rounds": 3, "files": ["src/subs.py", "src/a.py"]},
                {"id": "8-one", "rounds": 1, "files": ["src/one.py"]}])
            (root / ".archive").mkdir()
            (root / ".archive" / "spec.md").write_text("FILES: src/z.py\n", encoding="utf-8")
            self.assertEqual(len(risk.load_history(root, "9-me")), 3)
            self.assertEqual(risk.load_history(root / "missing", "9-me"), [])
            self.assertEqual(risk.load_history(None, "9-me"), [])


class GateRiskTest(TempDirMixin, unittest.TestCase):
    """The Filtro computes the effective risk on PASS and stores it in job.json (S4)."""

    def setUp(self):
        super().setUp()
        self.main = (self.tmp / "main").resolve()
        self.main.mkdir()
        git(self.main, "init", "-q")
        write(self.main / "atta" / "checks.json", json.dumps(
            {"checks": [{"name": "ok", "run": OK,
                         "shell": {"windows": "cmd", "default": "bash"}}]}))
        write(self.main / "src" / "app.py", APP)
        git(self.main, "add", "-A")
        git(self.main, "commit", "-q", "-m", "base")
        self.base = git(self.main, "rev-parse", "HEAD")
        self.wt = self.tmp / "wt"
        git(self.main, "worktree", "add", "-q", "-b", "atta/12-x", str(self.wt), self.base)
        self.cfg = config.with_defaults({"delivery": {"auto_merge_up_to": "low"}})
        self.jobs = store.JobStore(self.tmp / "jobs")
        job = self.jobs.create(12, "x", None, self.cfg)
        self.jid = job["id"]
        job.update(stage="gate", worktree=str(self.wt), pr=7,
                   intake={"risk": "low", "surfaces": [], "decision": "ACCEPT"},
                   agents={"risk": "low", "surfaces": [], "spec_review": False,
                           "reviewers": [{"reviewer": "code", "lenses": ["reliability"],
                                          "tier": "T1"}]})
        self.jobs.save(job)
        self.dir = self.jobs.job_dir(self.jid)
        self.round = self.dir / "round-1"

    def tearDown(self):
        subprocess.run(["git", "-C", str(self.main), "worktree", "remove", "--force",
                        str(self.wt)], capture_output=True)
        super().tearDown()

    def commit_wt(self, files):
        for rel, text in files.items():
            write(self.wt / rel, text)
        git(self.wt, "add", "-A")
        git(self.wt, "commit", "-q", "-m", "cambio")

    def gate(self, kind="checks"):
        return gate.run_gate(self.main, self.wt, self.jobs.load(self.jid), self.round,
                             base_ref=self.base, config=self.cfg, kind=kind)

    def report(self, kind="checks"):
        return (self.round / f"{kind}.md").read_text(encoding="utf-8")

    def sibling(self, rounds, files="FILES: src/app.py\n", name="7-subs"):
        job = self.jobs.create(7, "subs", None, self.cfg)
        job["total_rounds"] = rounds
        self.jobs.save(job)
        write(self.jobs.job_dir(job["id"]) / "spec.md", files)
        return job["id"]

    def test_file_with_rework_history_raises_to_medium_and_records_why(self):
        sid = self.sibling(3)
        self.commit_wt({"src/app.py": APP + "\n\ndef more():\n    return 2\n",
                        "tests/test_app.py": "x = 1\n"})
        result = self.gate()
        line = f"El Filtro subió el riesgo a medio: src/app.py (ya tuvo 3 rondas en el job {sid})."
        self.assertTrue(result.passed)
        self.assertTrue(result.summary.endswith(" " + line), result.summary)
        self.assertIn(f"- src/app.py: historial — ya tuvo 3 rondas en el job {sid}",
                      self.report())
        job = self.jobs.load(self.jid)
        self.assertEqual((job["risk_effective"], job["agents"]["risk"]), ("medium", "medium"))
        self.assertEqual(job["risk_rules"]["risk"], "low")
        evs = [e for e in events.read_events(self.dir) if e.get("event") == "risk"]
        self.assertEqual((len(evs), evs[0]["risk_from"], evs[0]["risk_to"]),
                         (1, "low", "medium"))
        self.assertIn(f"src/app.py: historial — ya tuvo 3 rondas en el job {sid}",
                      evs[0]["reasons"])

    def test_one_round_of_history_leaves_the_risk_alone(self):
        self.sibling(1)
        self.commit_wt({"src/app.py": APP + "\n\ndef more():\n    return 2\n",
                        "tests/test_app.py": "x = 1\n"})
        self.assertTrue(self.gate().passed)
        self.assertEqual(self.jobs.load(self.jid)["risk_effective"], "low")
        self.assertEqual([e for e in events.read_events(self.dir) if e.get("event") == "risk"],
                         [])

    def test_migration_escalates_reroutes_and_hands_off(self):
        self.commit_wt({"migrations/0003.sql": "ALTER TABLE users ADD COLUMN age int;\n"})
        result = self.gate()
        line = "El Filtro subió el riesgo a alto: migrations/0003.sql (datos)."
        self.assertTrue(result.passed)
        self.assertTrue(result.summary.endswith(" " + line), result.summary)
        text = self.report()
        self.assertTrue(text.startswith("GATE: PASS\n"))
        section = text[text.index("## Riesgo"):]
        for needle in ("Riesgo de la Exploradora: bajo.", "Riesgo por reglas: alto (datos).",
                       "Riesgo efectivo: alto.", line,
                       "- migrations/0003.sql: datos — la ruta coincide con «**/migrations/**»"):
            self.assertIn(needle, section)
        job = self.jobs.load(self.jid)
        self.assertEqual(job["risk_effective"], "high")
        self.assertEqual(job["risk_rules"]["categories"], ["data"])
        self.assertEqual(job["risk_rules"]["risk"], "high")
        self.assertEqual(job["intake"]["risk"], "low")  # the Exploradora's call is kept
        self.assertEqual(job["agents"]["risk"], "high")
        self.assertIn("security", [r["reviewer"] for r in job["agents"]["reviewers"]])
        evs = [e for e in events.read_events(self.dir) if e.get("event") == "risk"]
        self.assertEqual(len(evs), 1)
        self.assertEqual((evs[0]["risk_from"], evs[0]["risk_to"], evs[0]["message"]),
                         ("low", "high", line))
        self.assertNotIn("from", evs[0])  # not a transition: durations stay untouched
        # `atta next` at review spawns the grown group (security joins).
        job.update(stage="review")
        self.jobs.save(job)
        action = nxt.decide(job, self.dir, self.main, self.cfg, MODELS)
        agents = [a["agent"] for a in action["agents"]]
        self.assertIn("atta-soldado", agents)
        # Delivery uses the effective risk: low intake + migration → handoff at low.
        job.update(stage="approve")
        self.jobs.save(job)
        (self.dir / "decision.md").write_text("APPROVE\n\n## Summary\n\nOK.\n",
                                              encoding="utf-8")
        action = nxt.decide(job, self.dir, self.main, self.cfg, MODELS)
        self.assertEqual(action, {"action": "run", "argv": ["atta", "handoff", self.jid]})

    def test_untested_raises_to_medium(self):
        self.commit_wt({"src/app.py": APP + "X = 1\n"})
        result = self.gate()
        self.assertTrue(result.summary.endswith(
            "El Filtro subió el riesgo a medio: src/app.py (sin test)."), result.summary)
        self.assertEqual(self.jobs.load(self.jid)["risk_effective"], "medium")

    def test_quiet_diff_keeps_the_plan(self):
        self.commit_wt({"docs/guia.md": "x\n"})
        before = self.jobs.load(self.jid)
        result = self.gate()
        self.assertRegex(result.summary, r"^El Filtro pasó: 1 check en [0-9.]+ s\.$")
        job = self.jobs.load(self.jid)
        self.assertEqual(job["agents"], before["agents"])
        self.assertEqual(job["risk_effective"], "low")
        self.assertIn("Riesgo efectivo: bajo.", self.report())
        self.assertNotIn("subió el riesgo", self.report())
        self.assertEqual([e for e in events.read_events(self.dir) if e.get("event")], [])

    def test_failing_gate_leaves_risk_untouched(self):
        write(self.main / "atta" / "checks.json", json.dumps(
            {"checks": [{"name": "rojo", "run": FAIL,
                         "shell": {"windows": "cmd", "default": "bash"}}]}))
        self.commit_wt({"migrations/0003.sql": "DROP TABLE x;\n"})
        before = self.jobs.load(self.jid)
        result = self.gate()
        self.assertFalse(result.passed)
        self.assertEqual(self.jobs.load(self.jid), before)
        self.assertNotIn("## Riesgo", self.report())

    def test_merge_checks_does_not_assess_risk(self):
        self.commit_wt({"migrations/0003.sql": "DROP TABLE x;\n"})
        before = self.jobs.load(self.jid)
        self.assertTrue(self.gate("merge-checks").passed)
        self.assertEqual(self.jobs.load(self.jid), before)
        self.assertNotIn("## Riesgo", self.report("merge-checks"))

    def test_malformed_rules_refuse_the_gate_without_report(self):
        self.commit_wt({"docs/guia.md": "x\n"})
        self.cfg = dict(self.cfg, risk_rules={"source": "x"})
        before = self.jobs.load(self.jid)
        with self.assertRaises(gate.GateError) as ctx:
            self.gate()
        self.assertEqual(str(ctx.exception),
                         "config.json: risk_rules.source debe ser una lista de textos.")
        self.assertFalse((self.round / "checks.md").exists())
        self.assertEqual(self.jobs.load(self.jid), before)

    def test_second_pass_never_lowers(self):
        self.commit_wt({"migrations/0003.sql": "DROP TABLE x;\n"})
        self.gate()
        git(self.wt, "rm", "-q", "migrations/0003.sql")
        self.commit_wt({"docs/guia.md": "x\n"})
        self.gate()
        job = self.jobs.load(self.jid)
        self.assertEqual(job["risk_effective"], "high")
        self.assertEqual(job["agents"]["risk"], "high")
        evs = [e for e in events.read_events(self.dir) if e.get("event") == "risk"]
        self.assertEqual(len(evs), 1)


if __name__ == "__main__":
    unittest.main()
