"""Memoria cultivada (F3 T4, S6, K1 + G9): `PREVENTION:` → lecciones en atta/memory/lessons.md."""

import argparse
import contextlib
import io
import unittest
from datetime import datetime, timezone
from pathlib import Path

from support import TempDirMixin, snapshot

from atta.spine import memory
from atta.spine.store import JobStore

NOW = datetime(2025, 3, 4, 10, 0, tzinfo=timezone.utc)
LATER = datetime(2025, 3, 9, 10, 0, tzinfo=timezone.utc)


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def review(verdict: str, findings=(), preventions=()) -> str:
    lines = [f"VERDICT: {verdict}", "", "## Summary", "", "Resumen.", ""]
    if findings:
        lines += ["## Findings", ""] + [f"- [{sev}] {where} — problema — arreglo"
                                        for sev, where in findings] + [""]
    lines += [f"PREVENTION: {p}" for p in preventions]
    return "\n".join(lines) + "\n"


def lesson_input(rule, job="1-a", paths=("src/a.py",), reviewer="code"):
    return {"rule": rule, "job": job, "paths": list(paths), "reviewer": reviewer}


class Base(TempDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.root = self.tmp / "proj"
        self.root.mkdir()
        self.jobs_dir = self.root / "atta" / "jobs"
        self.lessons = memory.Lessons(self.root)
        self.path = self.root / "atta" / "memory" / "lessons.md"

    def files_snapshot(self) -> dict:
        return {p.name: p.read_bytes()
                for p in (self.root / "atta" / "memory" / "lessons").glob("*.md")}

    def job(self, jid: str) -> Path:
        d = self.jobs_dir / jid
        write(d / "job.json", '{"id": "%s"}\n' % jid)
        return d


class ParseSerializeTest(Base):
    def test_round_trip_is_stable(self):
        text = memory.serialize([
            memory.Lesson(slug="validar-entrada", rule="Validar la entrada en el servidor",
                          variants=["validar input del lado del servidor"],
                          cases=[("3-b", ["src/api/users.py", "src/api/orders.py"]),
                                 ("1-a", [])],
                          times=2, updated="2025-03-04", mechanizable="ast-grep"),
            memory.Lesson(slug="otra", rule="Probar con un ítem malo", cases=[("2-c", ["x.py"])],
                          times=1, updated="2025-03-01"),
        ])
        lessons = memory.parse(text)
        self.assertEqual(memory.serialize(lessons), text)
        self.assertEqual(lessons[0].cases, [("3-b", ["src/api/users.py", "src/api/orders.py"]),
                                            ("1-a", [])])
        self.assertIsNone(lessons[1].mechanizable)
        self.assertIn("## validar-entrada\nRegla: Validar la entrada en el servidor\n", text)
        self.assertIn("Veces: 2\nActualizada: 2025-03-04\nMecanizable: ast-grep\n", text)

    def test_corrupt_file_is_a_spanish_error(self):
        bad = ["## x\nRegla: r\nVeces: dos\nActualizada: 2025-01-01\n",
               "## x\nVeces: 1\nActualizada: 2025-01-01\n",
               "## x\nRegla: r\nVeces: 1\nActualizada: ayer\n",
               "## x\nRegla: r\nVeces: 1\nActualizada: 2025-01-01\nMecanizable: quizás\n",
               "## x\nRegla: r\nVeces: 1\nActualizada: 2025-01-01\nbasura\n",
               "## x\nRegla: r\nVeces: 1\nActualizada: 2025-01-01\n"
               "## x\nRegla: s\nVeces: 1\nActualizada: 2025-01-01\n"]
        for text in bad:
            with self.subTest(text=text):
                with self.assertRaises(memory.LessonsError) as ctx:
                    memory.parse(text)
                self.assertIn("lessons.md está dañado", str(ctx.exception))


class UpsertTest(Base):
    def test_similar_rules_merge_despite_accents_case_and_stopwords(self):
        a = self.lessons.upsert(lesson_input("Validar la entrada del usuario en el servidor",
                                             job="1-a", paths=["src/api/users.py"]), now=NOW)
        b = self.lessons.upsert(lesson_input("VALIDÁR entrada de usuario en servidor",
                                             job="2-b", paths=["src/api/orders.py"]), now=LATER)
        self.assertEqual(a, "created")
        self.assertEqual(b, "updated")
        [lesson] = self.lessons.load()
        self.assertEqual(lesson.rule, "Validar la entrada del usuario en el servidor")
        self.assertEqual(lesson.variants, [])  # ≥ 0.9 similar: no new phrasing
        self.assertEqual(lesson.times, 2)
        self.assertEqual(lesson.updated, "2025-03-09")
        self.assertEqual(lesson.cases, [("2-b", ["src/api/orders.py"]),
                                        ("1-a", ["src/api/users.py"])])

    def test_boundary_jaccard_0_6_merges_and_keeps_new_phrasing(self):
        self.lessons.upsert(lesson_input("alpha beta gamma delta", job="1-a"), now=NOW)
        self.lessons.upsert(lesson_input("alpha beta gamma epsilon", job="2-b"), now=NOW)
        [lesson] = self.lessons.load()
        self.assertEqual(lesson.rule, "alpha beta gamma delta")
        self.assertEqual(lesson.variants, ["alpha beta gamma epsilon"])
        self.assertEqual(lesson.times, 2)

    def test_below_threshold_creates_a_distinct_lesson(self):
        self.lessons.upsert(lesson_input("alpha beta gamma delta", job="1-a"), now=NOW)
        out = self.lessons.upsert(lesson_input("alpha beta gamma epsilon zeta", job="2-b"),
                                  now=NOW)  # 3/6 = 0.5
        self.assertEqual(out, "created")
        self.lessons.upsert(lesson_input("Leer la clave del entorno y fallar si falta"), now=NOW)
        self.assertEqual(len(self.lessons.load()), 3)

    def test_distinct_rules_get_distinct_slugs(self):
        self.lessons.upsert(lesson_input("Probar el filtro con facturas anuladas"), now=NOW)
        self.lessons.upsert(lesson_input("Probar el filtro con facturas anuladas y vencidas "
                                         "de clientes de otros paises sin moneda"), now=NOW)
        slugs = [l.slug for l in self.lessons.load()]
        self.assertEqual(len(set(slugs)), 2)
        self.assertIn("probar-filtro-facturas-anuladas", slugs)

    def test_cases_capped_at_five_newest_first(self):
        for i in range(1, 8):
            self.lessons.upsert(lesson_input("validar entrada servidor", job=f"{i}-j",
                                             paths=[f"src/m{i}.py"]), now=NOW)
        [lesson] = self.lessons.load()
        self.assertEqual([c[0] for c in lesson.cases], ["7-j", "6-j", "5-j", "4-j", "3-j"])
        self.assertEqual(lesson.times, 7)

    def test_same_job_twice_merges_paths_and_counts_once(self):
        self.lessons.upsert(lesson_input("validar entrada servidor", job="1-a",
                                         paths=["a.py"]), now=NOW)
        self.lessons.upsert(lesson_input("validar entrada servidor", job="1-a",
                                         paths=["b.py", "a.py"]), now=NOW)
        [lesson] = self.lessons.load()
        self.assertEqual(lesson.times, 1)
        self.assertEqual(lesson.cases, [("1-a", ["b.py", "a.py"])])

    def test_ast_grep_rule_is_marked_mechanizable(self):
        self.lessons.upsert(lesson_input("regla ast-grep: prohibir eval en src"), now=NOW)
        self.assertEqual(self.lessons.load()[0].mechanizable, "ast-grep")

    def test_corrupt_lessons_md_is_left_untouched(self):
        write(self.path, "## x\nRegla: r\nVeces: muchas\n")
        before = snapshot(self.path)
        with self.assertRaises(memory.LessonsError) as ctx:
            self.lessons.upsert(lesson_input("validar entrada"), now=NOW)
        self.assertIn("lessons.md está dañado", str(ctx.exception))
        self.assertEqual(snapshot(self.path), before)


class FeedbackHarvestTest(Base):
    """J5 (S6): `PREVENTION:` lines of a person's `feedback-<k>.md` become lessons."""

    def feedback_job(self, texts, spec="# Spec\n\nFILES: src/a.py, src/b/\n"):
        d = self.job("5-persona")
        if spec is not None:
            write(d / "spec.md", spec)
        for k, text in enumerate(texts, 1):
            write(d / f"feedback-{k}.md", text)
        return d

    def test_feedback_prevention_is_harvested_with_spec_files(self):
        d = self.feedback_job(["Usa otro enfoque.\nPREVENTION: validar el monto antes de cobrar\n"])
        self.assertEqual(memory.collect(d), [
            {"rule": "validar el monto antes de cobrar", "job": "5-persona",
             "reviewer": "persona", "paths": ["src/a.py", "src/b/"]}])
        result = self.lessons.harvest("5-persona", jobs_dir=self.jobs_dir, now=NOW)
        self.assertEqual(result, {"created": 1, "updated": 0, "already": False})
        [lesson] = self.lessons.load()
        self.assertEqual(lesson.cases, [("5-persona", ["src/a.py", "src/b/"])])

    def test_feedback_without_spec_files_has_no_paths(self):
        d = self.feedback_job(["PREVENTION: nunca cobrar dos veces\n"], spec=None)
        self.assertEqual(memory.collect(d)[0]["paths"], [])

    def test_feedback_free_text_is_never_a_lesson(self):
        d = self.feedback_job(["Hazlo distinto, por favor.\nCreo que prevention: no cuenta.\n"
                               "- PREVENTION: con viñeta tampoco\n"])
        self.assertEqual(memory.collect(d), [])
        self.lessons.harvest("5-persona", jobs_dir=self.jobs_dir, now=NOW)
        self.assertEqual(self.lessons.load(), [])

    def test_reviews_are_collected_as_before_next_to_feedback(self):
        d = self.feedback_job(["PREVENTION: regla de la persona\n"])
        write(d / "round-1" / "review-code.md", review(
            "CHANGES", [("major", "src/a.py:1")], ["regla del revisor"]))
        self.assertEqual(memory.collect(d), [
            {"rule": "regla del revisor", "job": "5-persona", "reviewer": "code",
             "paths": ["src/a.py"]},
            {"rule": "regla de la persona", "job": "5-persona", "reviewer": "persona",
             "paths": ["src/a.py", "src/b/"]}])


class CollectHarvestTest(Base):
    def make_job(self):
        d = self.job("7-cifrar-tokens")
        # Round 1: code CHANGES with an upheld finding; security CHANGES fully refuted;
        # resilience PASS with a stray PREVENTION (ignored).
        write(d / "round-1" / "review-code.md", review(
            "CHANGES", [("major", "src/auth/tokens.py:42")],
            ['checklist item "leer secretos del entorno y fallar si faltan"']))
        write(d / "round-1" / "review-security.md", review(
            "CHANGES", [("blocker", "src/auth/keys.py:7")],
            ["no guardar la clave en texto plano"]))
        write(d / "round-1" / "review-resilience.md", review(
            "PASS", [], ["algo que no cuenta"]))
        write(d / "round-1" / "refute.md",
              "REFUTE: PARTIAL\n\n"
              "- UPHELD code src/auth/tokens.py:42 — real.\n"
              "- REFUTED security src/auth/keys.py:7 — ya estaba.\n\n## Summary\n\nx\n")
        # Round 2: a second upheld finding with two paths, no refute file.
        write(d / "round-2" / "review-code.md", review(
            "CHANGES", [("major", "`src/auth/session.py:3`"), ("minor", "src/auth/util.py:9")],
            ["probar el vencimiento de la sesión con reloj falso"]))
        return d

    def test_pass_with_minor_findings_is_harvested(self):
        # Sandbox #11: a PASS with minors carried a useful PREVENTION that was lost.
        d = self.job("11-historial")
        write(d / "round-1" / "review-code.md", review(
            "PASS", [("minor", "history.py:41")],
            ["cada temporal tiene un test por tipo de fallo"]))
        self.assertEqual(memory.collect(d), [
            {"rule": "cada temporal tiene un test por tipo de fallo", "job": "11-historial",
             "reviewer": "code", "paths": ["history.py"]}])

    def test_absolute_worktree_and_root_paths_are_stored_relative(self):
        # S2 (F3.x L12 c): the reviewer wrote the absolute worktree path of the finding.
        d = self.job("7-x")
        write(d / "round-1" / "review-code.md", review(
            "CHANGES", [("major", f"{self.root.as_posix()}/.worktrees/7-x/calc.py:12"),
                         ("minor", f"`{self.root.as_posix()}/src/util.py:3`"),
                         ("minor", "/otro/lugar/x.py:1")],
            ["dividir por cero lanza ZeroDivisionError"]))
        self.assertEqual(memory.collect(d)[0]["paths"], ["calc.py", "src/util.py",
                                                         "/otro/lugar/x.py"])
        self.lessons.harvest("7-x", jobs_dir=self.jobs_dir, now=NOW)
        [lesson] = self.lessons.load()
        self.assertEqual(lesson.cases, [("7-x", ["calc.py", "src/util.py",
                                                  "/otro/lugar/x.py"])])

    def test_collect_takes_an_explicit_root(self):
        d = write(self.tmp / "suelto" / "9-y" / "round-1" / "review-code.md", review(
            "CHANGES", [("major", "/srv/proj/.worktrees/9-y/calc.py:1")], ["regla"])).parents[1]
        self.assertEqual(memory.collect(d, root="/srv/proj")[0]["paths"], ["calc.py"])
        self.assertEqual(memory.collect(d)[0]["paths"], ["/srv/proj/.worktrees/9-y/calc.py"])

    def test_collect_skips_refuted_and_pass(self):
        d = self.make_job()
        got = memory.collect(d)
        self.assertEqual(got, [
            {"rule": "leer secretos del entorno y fallar si faltan", "job": "7-cifrar-tokens",
             "reviewer": "code", "paths": ["src/auth/tokens.py"]},
            {"rule": "probar el vencimiento de la sesión con reloj falso",
             "job": "7-cifrar-tokens", "reviewer": "code",
             "paths": ["src/auth/session.py", "src/auth/util.py"]},
        ])

    def test_harvest_is_idempotent(self):
        self.make_job()
        result = self.lessons.harvest("7-cifrar-tokens", jobs_dir=self.jobs_dir, now=NOW)
        self.assertEqual(result, {"created": 2, "updated": 0, "already": False})
        first = self.files_snapshot()
        self.assertEqual(len(first), 2)  # J2: one file per lesson
        text = b"".join(first.values()).decode("utf-8")
        self.assertNotIn("texto plano", text)
        self.assertNotIn("algo que no cuenta", text)
        # J2: no `.harvested` list (it would conflict between parallel jobs): the lesson files are
        # the record, so folding the same job again changes nothing.
        self.assertFalse((self.root / "atta" / "memory" / ".harvested").exists())
        again = self.lessons.harvest("7-cifrar-tokens", jobs_dir=self.jobs_dir, now=LATER)
        self.assertEqual(again, {"created": 0, "updated": 0, "already": True})
        self.assertEqual(self.files_snapshot(), first)

    def test_harvest_unknown_job_is_an_error(self):
        with self.assertRaises(memory.LessonsError) as ctx:
            self.lessons.harvest("99-nada", jobs_dir=self.jobs_dir, now=NOW)
        self.assertIn("No existe el job 99-nada", str(ctx.exception))

    def test_harvest_with_corrupt_store_touches_nothing(self):
        self.make_job()
        write(self.path, "## x\nVeces: 1\n")
        before = snapshot(self.path)
        with self.assertRaises(memory.LessonsError):
            self.lessons.harvest("7-cifrar-tokens", jobs_dir=self.jobs_dir, now=NOW)
        self.assertEqual(snapshot(self.path), before)
        self.assertIsNone(snapshot(self.root / "atta" / "memory" / ".harvested"))


class RelevantTest(Base):
    def seed(self):
        u = self.lessons.upsert
        u(lesson_input("alfa uno", job="1-a", paths=["src/orders/export.py"]), now=NOW)
        for j in ("1-a", "2-b", "3-c"):
            u(lesson_input("beta dos", job=j, paths=["docs/x.md"]), now=NOW)
        for j in ("1-a", "2-b"):
            u(lesson_input("gamma tres", job=j, paths=["lib/y.py"]), now=NOW)
        u(lesson_input("delta cuatro", job="4-d", paths=["src/orders/import.py"]), now=NOW)
        u(lesson_input("delta cuatro", job="5-e", paths=["z.py"]), now=NOW)

    def test_matching_directory_by_veces_and_no_filler(self):
        # J4 (S9 «Sin relleno»): `beta dos` (3 Veces, docs/) used to fill the third slot.
        self.seed()
        got = [l.rule for l in self.lessons.relevant(["src/orders/new.py"], limit=3)]
        self.assertEqual(got, ["delta cuatro", "alfa uno"])

    def test_glob_paths_match(self):
        self.seed()
        got = [l.rule for l in self.lessons.relevant(["lib/**"], limit=1)]
        self.assertEqual(got, ["gamma tres"])

    def test_budget_caps_total_size(self):
        for i in range(10):
            self.lessons.upsert(lesson_input(f"regla{i} " + " ".join(f"w{i}x{k}"
                                                                    for k in range(60)),
                                             job=f"{i + 1}-j"), now=NOW)
        lessons = self.lessons.relevant(["src/a.py"], limit=10)
        text = memory.render(lessons)
        self.assertLessEqual(len(text), memory.BUDGET_CHARS)
        self.assertGreaterEqual(len(lessons), 1)
        self.assertLess(len(lessons), 10)

    def test_no_store_means_no_lessons(self):
        self.assertEqual(self.lessons.relevant(["a.py"]), [])
        self.assertEqual(memory.render([]), "")


class CliTest(Base):
    def run_cli(self, *argv):
        parser = argparse.ArgumentParser(prog="atta")
        memory.register(parser.add_subparsers(dest="command"))
        args = parser.parse_args(list(argv))
        args.root = self.root
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = args.func(args, None, JobStore(self.jobs_dir))
        return code, out.getvalue(), err.getvalue()

    def test_list_empty(self):
        code, out, err = self.run_cli("memory")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Todavía no hay lecciones", out)

    def test_cli_harvest_is_a_dry_run_then_list_after_a_real_harvest(self):
        # J2: the CLI never writes tracked lesson files in the main checkout.
        CollectHarvestTest.make_job(self)
        note = ("no se escribió nada: las lecciones viajan en el commit de la espina del PR del "
                "job (atta merge o atta handoff), no se escriben en el checkout principal.")
        for _ in range(2):  # a dry run changes nothing, so it reports the same both times
            code, out, err = self.run_cli("memory", "harvest", "7-cifrar-tokens")
            self.assertEqual((code, err), (0, ""))
            self.assertEqual(out, f"7-cifrar-tokens: simulación: 2 lecciones nuevas y 0 "
                                  f"actualizadas; {note}\n")
        self.assertFalse((self.root / "atta" / "memory").exists())
        self.lessons.harvest("7-cifrar-tokens", jobs_dir=self.jobs_dir)  # what the spine does
        code, out, _ = self.run_cli("memory", "harvest", "7-cifrar-tokens")
        self.assertEqual((code, out), (0, f"7-cifrar-tokens: nada que agregar (ya estaba al "
                                          f"día); {note}\n"))
        code, out, err = self.run_cli("memory")
        self.assertEqual((code, err), (0, ""))
        lines = out.splitlines()
        self.assertEqual(lines[0].split(), ["LECCIÓN", "VECES", "MECANIZABLE", "REGLA"])
        self.assertTrue(lines[1].startswith("leer-secretos-entorno-fallar-faltan "))
        self.assertIn(" 1 ", lines[1])
        self.assertEqual(len(lines), 3)

    def test_corrupt_store_exits_2_and_is_untouched(self):
        write(self.path, "## x\nRegla: r\n")
        before = snapshot(self.path)
        code, out, err = self.run_cli("memory")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("lessons.md está dañado", err)
        self.job("1-a")
        code, out, err = self.run_cli("memory", "harvest", "1-a")
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(snapshot(self.path), before)

    def test_invalid_job_id_exits_2(self):
        code, out, err = self.run_cli("memory", "harvest", "../x")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("Id de job inválido", err)


class ConsolidateTest(Base):
    """S4/G9: a prevention that restates an existing lesson bumps it; it never adds a `-N` copy."""

    def harvest(self, jid, rule, path="src/a.py"):
        d = self.job(jid)
        write(d / "round-1" / "review-code.md", review("CHANGES", [("major", f"{path}:1")], [rule]))
        return self.lessons.harvest(jid, jobs_dir=self.jobs_dir, now=NOW)

    def test_same_stem_different_tail_bumps_veces_instead_of_a_dash_2_slug(self):
        a = ("toda descarga define tamaño máximo y plazo total, no solo timeout por lectura")
        b = ("toda descarga define tamaño máximo y plazo total, y el plazo se aplica también "
             "al tiempo restante de cada lectura")
        self.assertLess(memory.similarity(a, b), memory.MERGE_SIMILARITY)  # only the stem matches
        self.assertEqual(self.harvest("1-a", a, "src/one.py"),
                         {"created": 1, "updated": 0, "already": False})
        self.assertEqual(self.harvest("2-b", b, "src/two.py"),
                         {"created": 0, "updated": 1, "already": False})
        self.assertEqual(self.files_snapshot(), {"toda-descarga-define-tamano-maximo-plazo.md":
            ("\n".join([
                "## toda-descarga-define-tamano-maximo-plazo",
                f"Regla: {a}",
                "Variantes:",
                f"- {b}",
                "Casos:",
                "- 2-b: src/two.py",
                "- 1-a: src/one.py",
                "Veces: 2",
                "Actualizada: 2025-03-04",
                ""])).encode("utf-8")})

    def test_exact_duplicate_of_a_dash_n_copy_bumps_that_copy_not_the_first(self):  # B1
        head = "toda descarga define tamaño máximo y plazo total; "
        one = head + "los enlaces duros tienen respaldo o mensaje para sistemas sin soporte"
        two = head + "tras publicar ningún paso posterior convierte el éxito en error"
        self.lessons.path.parent.mkdir(parents=True)
        self.path.write_text(memory.serialize([
            memory.Lesson("toda-descarga-define-tamano-maximo-plazo", one, [("1-a", [])], 1, "2025-03-01"),
            memory.Lesson("toda-descarga-define-tamano-maximo-plazo-2", two, [("2-b", [])], 1, "2025-03-01"),
        ]), encoding="utf-8")
        self.harvest("3-c", two)
        self.assertEqual([(l.slug, l.times, l.variants) for l in self.lessons.load()], [
            ("toda-descarga-define-tamano-maximo-plazo", 1, []),
            ("toda-descarga-define-tamano-maximo-plazo-2", 2, [])])

    def test_shared_template_head_with_a_different_rule_is_a_new_lesson(self):  # B2
        a = ("checklist de CLI con texto de usuario: todo mensaje que incluya texto de una librería "
             "se traduce o se reemplaza por el mensaje del proyecto")
        b = ("checklist de CLI con texto de usuario: todo mensaje de ayuda se mide a 40 y 80 "
             "columnas con un test que falle si una línea supera el ancho")
        self.assertEqual(memory.stem(a), memory.stem(b))
        self.harvest("1-a", a)
        self.assertEqual(self.harvest("2-b", b)["created"], 1)
        self.assertEqual([(l.times, l.variants) for l in self.lessons.load()], [(1, []), (1, [])])

    def test_distinct_tails_on_one_stem_never_lose_their_text(self):  # B2, variant eviction
        # Tails that share < STEM_SIMILARITY with each other are different rules: each keeps its
        # own lesson, so none depends on the variants cap (3) to survive.
        head = "toda descarga define tamaño máximo y plazo total; "
        tails = ["los enlaces duros tienen respaldo o mensaje para sistemas sin soporte",
                 "tras publicar ningún paso posterior convierte el éxito en error",
                 "cada lectura parcial respeta el tiempo restante del plazo global",
                 "se registra el hash del archivo descargado antes de moverlo al destino",
                 "los reintentos usan espera exponencial con tope y variación aleatoria"]
        for i, tail in enumerate(tails, 1):
            self.harvest(f"{i}-j", head + tail, f"f{i}.py")
        text = b"\n".join(self.files_snapshot().values()).decode("utf-8")
        for tail in tails:
            self.assertIn(tail, text)
        self.assertEqual([(l.times, l.variants) for l in self.lessons.load()], [(1, [])] * 5)

    def test_existing_dash_n_copies_do_not_attract_a_third_copy(self):
        rule = "toda descarga define tamaño máximo y plazo total, version {}"
        self.lessons.path.parent.mkdir(parents=True)
        self.path.write_text(memory.serialize([
            memory.Lesson("toda-descarga-define-tamano-maximo-plazo", rule.format("uno"),
                          [("1-a", [])], 1, "2025-03-01"),
            memory.Lesson("toda-descarga-define-tamano-maximo-plazo-2", rule.format("dos"),
                          [("2-b", [])], 1, "2025-03-01")]), encoding="utf-8")
        self.harvest("3-c", rule.format("tres"))
        lessons = self.lessons.load()
        self.assertEqual([(l.slug, l.times) for l in lessons], [
            ("toda-descarga-define-tamano-maximo-plazo", 2),
            ("toda-descarga-define-tamano-maximo-plazo-2", 1)])

    def test_exact_duplicate_in_another_job_keeps_its_slug_and_has_no_variant(self):
        self.harvest("1-a", "validar entrada servidor", "src/one.py")
        self.assertEqual(self.harvest("2-b", "validar entrada servidor", "src/two.py")["updated"], 1)
        self.assertEqual(self.harvest("2-b", "validar entrada servidor", "src/two.py")["already"], True)
        [lesson] = self.lessons.load()
        self.assertEqual((lesson.slug, lesson.times, lesson.variants),
                         ("validar-entrada-servidor", 2, []))

    def test_dissimilar_rule_with_other_stem_is_a_new_lesson(self):
        self.harvest("1-a", "toda descarga define tamaño máximo y plazo total")
        out = self.harvest("2-b", "la ayuda se prueba a 40 y 80 columnas en español")
        self.assertEqual(out["created"], 1)
        self.assertEqual([l.times for l in self.lessons.load()], [1, 1])

    def test_threshold_just_below_creates_and_at_threshold_merges(self):
        self.harvest("1-a", "alpha beta gamma delta")
        self.assertEqual(self.harvest("2-b", "alpha beta gamma epsilon zeta")["created"], 1)  # 0.5
        self.assertEqual(self.harvest("3-c", "alpha beta gamma kappa")["updated"], 1)  # 0.6 with the first
        self.assertEqual([(l.slug, l.times) for l in self.lessons.load()],
                         [("alpha-beta-gamma-delta", 2), ("alpha-beta-gamma-epsilon-zeta", 1)])

    def test_cases_cap_still_holds_when_merging_by_stem(self):
        for i in range(1, 8):
            self.harvest(f"{i}-j", f"alfa beta gamma delta epsilon zeta cola{i} x{i}", f"m{i}.py")
        [lesson] = self.lessons.load()
        self.assertEqual(lesson.times, 7)
        self.assertEqual(len(lesson.cases), memory.MAX_CASES)

    def test_near_duplicate_groups_are_independent_of_storage(self):
        L = memory.Lesson
        lessons = [L("a", "uno dos tres cuatro cinco seis siete", [], 1, "2025-01-01"),
                   L("b", "uno dos tres cuatro cinco seis ocho", [], 1, "2025-01-01"),
                   L("c", "otra cosa distinta por completo aqui", [], 1, "2025-01-01"),
                   L("d", "alpha beta gamma delta", [], 1, "2025-01-01"),
                   L("e", "alpha beta gamma epsilon", [], 1, "2025-01-01")]
        groups = memory.near_duplicate_groups(lessons)
        self.assertEqual([[l.slug for l in g] for g in groups], [["a", "b"], ["d", "e"]])
        self.assertEqual(memory.near_duplicate_groups(lessons[2:3]), [])


if __name__ == "__main__":
    unittest.main()


class RatchetTest(Base):
    """K1 (F3.x T3, S5): an issue `atta:ratchet` per mechanizable lesson seen in 2+ jobs, once."""

    def seed(self, *specs):
        lessons = [memory.Lesson(slug=slug, rule=f"Regla {slug}", cases=[("1-a", ["a.py"])],
                                 times=times, updated="2025-03-01", mechanizable=mech,
                                 issue=issue)
                   for slug, times, mech, issue in specs]
        write(self.path, memory.serialize(lessons))

    def issues(self):
        return {l.slug: l.issue for l in self.lessons.load(issues=True)}

    def test_opens_one_issue_per_mechanizable_lesson_seen_twice_and_keeps_its_number(self):
        self.seed(("a", 2, "ast-grep", None), ("b", 3, "test", None), ("c", 1, "ast-grep", None),
                  ("d", 5, "no", None), ("e", 2, None, None), ("f", 2, "ast-grep", 9))
        seen = []
        opened = self.lessons.ratchet(lambda lesson: seen.append(lesson.slug) or 40 + len(seen))
        self.assertEqual(seen, ["a", "b"])
        self.assertEqual(opened, [("a", 41), ("b", 42)])
        self.assertEqual(self.issues(), {"a": 41, "b": 42, "c": None, "d": None, "e": None,
                                         "f": 9})
        # the number goes to the untracked sidecar, never into the (tracked) lesson file
        self.assertFalse((self.root / "atta" / "memory" / "lessons" / "a.md").exists())
        self.assertTrue((self.root / "atta" / "jobs" / ".ratchet.json").is_file())

    def test_second_run_never_opens_a_duplicate(self):
        self.seed(("a", 2, "ast-grep", None))
        self.lessons.ratchet(lambda lesson: 41)
        before = snapshot(self.path)
        seen = []
        self.assertEqual(self.lessons.ratchet(lambda lesson: seen.append(lesson.slug) or 50), [])
        self.assertEqual(seen, [])
        self.assertEqual(snapshot(self.path), before)

    def test_a_failure_keeps_the_numbers_already_opened(self):
        self.seed(("a", 2, "ast-grep", None), ("b", 2, "test", None))

        def open_issue(lesson):
            if lesson.slug == "b":
                raise RuntimeError("gh caído")
            return 41

        with self.assertRaises(RuntimeError):
            self.lessons.ratchet(open_issue)
        self.assertEqual(self.issues(), {"a": 41, "b": None})

    def test_without_lessons_md_nothing_is_written(self):
        self.assertEqual(self.lessons.ratchet(lambda lesson: 1), [])
        self.assertFalse(self.path.exists())

    def test_issue_field_round_trips_and_rejects_bad_numbers(self):
        text = "## x\nRegla: r\nCasos:\n- 1-a: a.py\nVeces: 2\nActualizada: 2025-01-01\n" \
               "Mecanizable: test\nIssue: #12\n"
        [lesson] = memory.parse(text)
        self.assertEqual(lesson.issue, 12)
        self.assertEqual(memory.serialize([lesson]), memory.HEADER + "\n" + text)
        for bad in ("Issue: 12", "Issue: #0", "Issue: #x", "Issue:"):
            with self.subTest(bad=bad):
                with self.assertRaises(memory.LessonsError) as ctx:
                    memory.parse("## x\nRegla: r\nVeces: 1\nActualizada: 2025-01-01\n"
                                 + bad + "\n")
                self.assertIn("lessons.md está dañado", str(ctx.exception))
