"""U4 (S1, S2, S4, S5): la cola y `atta start` respetan «Depende de #n» del cuerpo del issue."""

import json
import unittest

import support  # noqa: F401
from test_flow import FlowBase, issue

from atta.spine import config


class DepsBase(FlowBase):
    def put(self, *specs):
        """specs: (number, depends line or None[, extra labels])."""
        st = self.state()
        st["issues"] = {}
        for number, dep, *rest in specs:
            it = issue(number, f"Tarea {number}", labels=("atta", *(rest[0] if rest else ())))
            it["body"] = "## Resumen\nx\n\n## Dependencias\n- " + (dep or "Ninguna")
            st["issues"][str(number)] = it
        self.write_state(st)

    def queue(self, cfg=None):
        return {r["issue"]: r for r in json.loads(self.ok("queue", "--json", cfg=cfg))}

    def make_job(self, number, stage, **fields):
        job = self.store.create(number, f"Tarea {number}", None, self.cfg)
        self.set_job(job["id"], stage=stage, **fields)
        return job["id"]


class QueueDepsTests(DepsBase):
    def test_dependent_waits_without_a_job_and_the_slot_goes_to_the_next(self):
        self.put((1, None), (2, "Depende de #1"), (3, None))
        cfg = config.with_defaults({"concurrency": 1})
        rows = self.queue(cfg)
        self.assertEqual([rows[n]["action"] for n in (1, 2, 3)], ["new", "wait", "wait"])
        self.assertEqual(rows[2]["reason"], "espera a #1: todavía no está mergeado.")
        self.assertEqual(rows[2]["job"], None)
        self.assertEqual(self.store.list_ids(), [])
        # #1 already has its job (running): #2 still waits on it and #3 has no slot.
        self.make_job(1, "build")
        rows = self.queue(config.with_defaults({"concurrency": 2}))
        self.assertEqual((rows[2]["action"], rows[2]["reason"]),
                         ("wait", "espera a #1: todavía no está mergeado."))
        self.assertEqual(rows[3]["action"], "new")

    def test_waiting_dependent_does_not_take_the_slot(self):
        self.put((1, "Depende de #9"), (2, None), (3, None))
        cfg = config.with_defaults({"concurrency": 1})
        rows = self.queue(cfg)
        self.assertEqual([rows[n]["action"] for n in (1, 2, 3)], ["wait", "new", "wait"])
        self.assertEqual(rows[1]["reason"], "espera a #9: todavía no está mergeado.")
        self.assertEqual(rows[3]["reason"], "sin cupo: 1 de 1 jobs corriendo.")

    def test_merged_or_closed_blocker_frees_the_dependent(self):
        self.put((2, "Depende de #1"))
        self.make_job(1, "merged")
        self.assertEqual(self.queue()[2]["action"], "new")

    def test_closed_blocker_issue_frees_the_dependent(self):
        self.put((2, "Depende de #1 y #5"), (1, None), (5, None))
        st = self.state()
        st["issues"]["1"]["state"] = "CLOSED"
        st["issues"]["5"]["state"] = "CLOSED"
        self.write_state(st)
        self.assertEqual(self.queue()[2]["action"], "new")

    def test_several_blockers_are_listed(self):
        self.put((1, None), (2, None), (3, "Depende de #1, #2"))
        self.assertEqual(self.queue()[3]["reason"], "espera a #1 y #2: todavía no están mergeados.")

    def test_cycle_among_issues_without_jobs_is_hold(self):
        self.put((4, "Depende de #5"), (5, "Depende de #4"), (6, None))
        rows = self.queue()
        self.assertEqual((rows[4]["action"], rows[5]["action"], rows[6]["action"]),
                         ("hold", "hold", "new"))
        self.assertIn("dependencia circular (#4 → #5 → #4): decide una persona.",
                      rows[4]["reason"])
        self.assertEqual(self.store.list_ids(), [])

    def test_rejected_blocker_is_hold(self):
        self.put((2, "Depende de #1"))
        self.make_job(1, "rejected")
        row = self.queue()[2]
        self.assertEqual(row["action"], "hold")
        self.assertIn("fue rechazado: decide una persona.", row["reason"])

    def test_order_stays_by_issue_number(self):
        self.put((3, None), (1, None), (2, None))
        self.assertEqual([r["issue"] for r in json.loads(self.ok("queue", "--json"))], [1, 2, 3])
        self.assertEqual(set(r["action"] for r in json.loads(self.ok("queue", "--json"))), {"new"})

    def test_existing_job_uses_the_union_of_intake_and_body(self):
        self.put((5, None), (7, None), (8, None))
        self.make_job(7, "build")
        self.make_job(8, "merged")
        intake = {"risk": "low", "surfaces": [], "decision": "ACCEPT", "blocked_by": [8],
                  "migration": False}
        self.make_job(5, "build", intake=intake, depends_on=[7])
        row = self.queue()[5]
        self.assertEqual((row["action"], row["reason"]),
                         ("wait", "espera a #7: todavía no está mergeado."))

    def test_intake_blocker_alone_still_works_for_jobs_without_depends_on(self):
        self.put((5, None), (7, None))
        intake = {"risk": "low", "surfaces": [], "decision": "ACCEPT", "blocked_by": [7],
                  "migration": False}
        self.make_job(7, "build")
        self.make_job(5, "build", intake=intake)
        self.assertEqual(self.queue()[5]["action"], "wait")

    def test_placeholder_cross_repo_and_own_number_are_ignored(self):
        self.put((1, "Depende de #n"), (2, "Depende de otro/repo#9"), (3, "Depende de #3"),
                 (4, "No depende de #1"))
        rows = self.queue(config.with_defaults({"concurrency": 9}))
        self.assertEqual([rows[n]["action"] for n in (1, 2, 3, 4)], ["new"] * 4)

    def test_one_list_call_and_no_issue_views(self):
        self.put((1, None), (2, "Depende de #1"), (3, "Depende de #2"))
        self.queue()
        self.assertEqual(len(self.gh_by("issue", "list")), 1)
        self.assertEqual(self.gh_by("issue", "view"), [])


class StartDepsTests(DepsBase):
    def test_start_is_refused_while_a_blocker_is_unresolved(self):
        self.put((2, "Depende de #1"), (1, None))
        code, out, err = self.run_cmd("start", "2")
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, "#2 depende de #1, que todavía no está mergeado: no lo arranco.\n")
        self.assertEqual(self.store.list_ids(), [])

    def test_several_blockers_are_listed(self):
        self.put((6, "Depende de #3, #5"), (3, None), (5, None))
        code, _, err = self.run_cmd("start", "6")
        self.assertEqual(code, 2)
        self.assertEqual(err, "#6 depende de #3 y #5, que todavía no están mergeados: "
                              "no lo arranco.\n")
        self.assertEqual(self.store.list_ids(), [])

    def test_rejected_blocker_uses_the_hold_reason(self):
        self.put((2, "Depende de #1"))
        self.make_job(1, "rejected")
        code, _, err = self.run_cmd("start", "2")
        self.assertEqual(code, 2)
        self.assertIn("rechazado: decide una persona.", err)
        self.assertEqual(self.store.list_ids(), ["1-tarea-1"])

    def test_cycle_among_issues_without_jobs_refuses_with_the_hold_reason(self):
        self.put((4, "Depende de #5"), (5, "Depende de #4"))
        code, out, err = self.run_cmd("start", "4")
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, "#4: dependencia circular (#4 → #5 → #4): decide una persona.\n")
        self.assertEqual(self.store.list_ids(), [])
        self.assertEqual([c for c in self.gh_calls() if c[:2] != ["issue", "view"]], [])

    def test_refused_start_writes_nothing_to_github(self):
        self.put((2, "Depende de #1"), (1, None))
        self.assertEqual(self.run_cmd("start", "2")[0], 2)
        self.assertEqual([c for c in self.gh_calls() if c[:2] != ["issue", "view"]], [])

    def test_start_goes_through_when_the_blocker_is_merged_and_stores_depends_on(self):
        self.put((2, "Depende de #1"))
        self.make_job(1, "merged")
        out = self.ok("start", "2")
        self.assertEqual(self.store.load(out.strip())["depends_on"], [1])

    def test_unblocked_start_is_unchanged(self):
        self.put((2, None))
        out = self.ok("start", "2")
        job = self.store.load(out.strip())
        self.assertEqual((job["issue"], job["stage"]), (2, "intake"))
        self.assertNotIn("depends_on", job)


class OverlapQueueTests(DepsBase):
    """C3: a job in build held for sharing FILES: shows the reason and frees its slot."""

    def spec(self, jid, files):
        path = self.store.job_dir(jid) / "spec.md"
        path.write_text(f"# Spec\n\nFILES: {files}\n", encoding="utf-8")

    def setUp(self):
        super().setUp()
        self.put((1, None), (2, None), (3, None))
        first = self.make_job(1, "gate", total_rounds=1)
        self.second = self.make_job(2, "build")
        self.spec(first, "calc.py, tests/test_calc.py")
        self.spec(self.second, "calc.py")

    def test_held_job_waits_with_the_reason_and_does_not_count_as_running(self):
        rows = self.queue(config.with_defaults({"concurrency": 2}))
        self.assertEqual((rows[1]["action"], rows[1]["stage"]), ("resume", "gate"))
        self.assertEqual((rows[2]["action"], rows[2]["reason"], rows[2]["stage"]),
                         ("wait", "espera a #1: comparte calc.py.", "build"))
        # Only job 1 holds a slot: issue 3 gets the free one.
        self.assertEqual(rows[3]["action"], "new")

    def test_without_the_check_the_held_job_counts(self):
        for mode in ("warn", "off"):
            rows = self.queue(config.with_defaults({"concurrency": 2,
                                                    "scope": {"overlap": mode}}))
            self.assertEqual(rows[2]["action"], "resume", mode)
            self.assertEqual(rows[3]["action"], "wait", mode)

    def test_a_job_that_started_building_is_not_held(self):
        self.set_job(self.second, total_rounds=1)
        rows = self.queue(config.with_defaults({"concurrency": 2}))
        self.assertEqual((rows[2]["action"], rows[2]["reason"]),
                         ("resume", "en curso en la etapa build."))

    def test_merged_partner_releases_the_job(self):
        self.set_job(self.store.list_ids()[0], stage="merged")
        rows = self.queue()
        self.assertEqual((rows[2]["action"], rows[2]["reason"]),
                         ("resume", "en curso en la etapa build."))

    def test_blocked_by_reason_wins_over_the_overlap(self):
        self.set_job(self.second, intake={"risk": "low", "surfaces": [], "decision": "ACCEPT",
                                          "blocked_by": [9], "migration": False})
        rows = self.queue()
        self.assertEqual(rows[2]["reason"], "espera a #9: todavía no está mergeado.")

    def test_plan_places_the_held_job_with_the_running_ones(self):
        out = json.loads(self.ok("queue", "--plan", "--json"))
        self.assertEqual([r["issue"] for r in out["running"]], [1, 2])
        self.assertEqual([w["issues"][0]["issue"] for w in out["waves"]], [3])
        self.assertEqual(self.ok("queue", "--plan"),
                         "En curso: #1 Tarea 1 (gate)\nEn curso: #2 Tarea 2 (build)\n"
                         "Tanda 1 (arranca ya): #3 @autora Tarea 3\n")

    def test_start_does_not_count_the_held_job(self):
        cfg = config.with_defaults({"concurrency": 2})
        code, out, err = self.run_cmd("start", "3", cfg=cfg)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.store.load(out.strip())["issue"], 3)

    def test_start_counts_the_job_when_the_check_is_off(self):
        code, out, err = self.run_cmd("start", "3", cfg=config.with_defaults(
            {"concurrency": 2, "scope": {"overlap": "off"}}))
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, "El issue #3 espera: sin cupo (2 de 2 jobs corriendo).\n")

    def test_table_shows_the_reason(self):
        out = self.ok("queue")
        self.assertRegex(out, r"(?m)^wait\s+#2\s+@autora\s+2-tarea-2\s+build\s+espera a #1: comparte "
                              r"calc\.py\.$")


class PlanTests(DepsBase):
    def plan(self, *extra, cfg=None):
        return self.ok("queue", "--plan", *extra, cfg=cfg)

    def test_waves_for_a_chain_with_cycle_and_waiting(self):
        self.put((1, None), (2, "Depende de #1"), (3, "Depende de #1"),
                 (4, "Depende de #5"), (5, "Depende de #4"), (9, "Depende de #7 y #8"))
        out = self.plan(cfg=config.with_defaults({"concurrency": 3}))
        self.assertEqual(out.splitlines(), [
            "Tanda 1 (arranca ya): #1 @autora Tarea 1",
            "Tanda 2 (después de #1): #2 @autora Tarea 2, #3 @autora Tarea 3",
            "Detenido: #4 dependencia circular (#4 → #5 → #4): decide una persona.",
            "Detenido: #5 dependencia circular (#5 → #4 → #5): decide una persona.",
            "En espera: #9 espera a #7 y #8: todavía no están mergeados.",
        ])
        self.assertEqual(self.store.list_ids(), [])
        self.assertEqual([c for c in self.gh_calls() if c[:2] not in (["issue", "list"], ["issue", "view"])], [])

    def test_concurrency_splits_independent_issues_and_running_jobs_show(self):
        self.put((1, None), (2, None), (3, "Depende de #4"), (4, None))
        self.make_job(4, "build")
        out = self.plan(cfg=config.with_defaults({"concurrency": 2}))
        # A3: #2 is held only by capacity, so it does not borrow #3's blocker.
        self.assertEqual(out.splitlines(), [
            "En curso: #4 Tarea 4 (build)",
            "Tanda 1 (arranca ya): #1 @autora Tarea 1",
            "Tanda 2 (cuando haya cupo): #2 @autora Tarea 2",
            "Tanda 3 (después de #4): #3 @autora Tarea 3",
        ])
        data = json.loads(self.plan("--json", cfg=config.with_defaults({"concurrency": 2})))
        self.assertEqual([(w["wave"], w["now"], w["after"]) for w in data["waves"]],
                         [(1, True, []), (2, False, []), (3, False, [4])])

    def test_blocked_by_a_running_job_is_never_arranca_ya(self):  # B1
        self.put((1, None), (2, "Depende de #1"))
        self.make_job(1, "intake")
        cfg = config.with_defaults({"concurrency": 3})
        self.assertEqual(self.queue(cfg)[2]["action"], "wait")
        out = self.plan(cfg=cfg)
        self.assertNotIn("arranca ya", out)
        self.assertEqual(out.splitlines(), ["En curso: #1 Tarea 1 (intake)",
                                            "Tanda 1 (después de #1): #2 @autora Tarea 2"])
        data = json.loads(self.plan("--json", cfg=cfg))
        self.assertEqual([w["now"] for w in data["waves"]], [False])

    def test_diamond_waves_and_read_only(self):
        self.put((1, None), (2, "Depende de #1"), (3, "Depende de #1"),
                 (4, "Depende de #2 y #3"))
        out = self.plan(cfg=config.with_defaults({"concurrency": 3}))
        self.assertEqual(out.splitlines(), [
            "Tanda 1 (arranca ya): #1 @autora Tarea 1",
            "Tanda 2 (después de #1): #2 @autora Tarea 2, #3 @autora Tarea 3",
            "Tanda 3 (después de #2 y #3): #4 @autora Tarea 4",
        ])
        self.assertEqual(self.store.list_ids(), [])

    def test_jobs_waiting_for_a_person_are_listed(self):  # A1
        self.put((1, None), (2, "Depende de #1"), (3, None))
        self.make_job(1, "needs-human")
        self.make_job(3, "needs-info")
        cfg = config.with_defaults({"concurrency": 3})
        out = self.plan(cfg=cfg)
        self.assertEqual(out.splitlines(), [
            "Esperando a una persona: #1 Tarea 1 (needs-human)",
            "Esperando a una persona: #3 Tarea 3 (needs-info)",
            "En espera: #2 espera a #1: todavía no está mergeado.",
        ])
        data = json.loads(self.plan("--json", cfg=cfg))
        self.assertEqual([(h["issue"], h["stage"]) for h in data["human"]],
                         [(1, "needs-human"), (3, "needs-info")])

    def test_json(self):
        self.put((1, None), (2, "Depende de #1"))
        data = json.loads(self.plan("--json"))
        self.assertEqual([w["issues"][0]["issue"] for w in data["waves"]], [1, 2])
        self.assertEqual(data["waves"][1]["after"], [1])
        self.assertEqual(data["waves"][0]["wave"], 1)

    def test_empty(self):
        self.write_state({"user": "operador", "issues": {}, "prs": []})
        self.assertEqual(self.plan(), "No hay issues abiertos con la label atta.\n")


if __name__ == "__main__":
    unittest.main()
