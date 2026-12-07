"""T5 (S4, D5): the queue gives the free slots round-robin by author, not by issue number."""

import contextlib
import io
import json
import unittest
from unittest import mock

import support  # noqa: F401
from test_flow import issue
from flow_support import ANSWER, QUESTION
from test_queue_deps import DepsBase

from atta.spine import config, work


class TurnBase(DepsBase):
    def put_by(self, *specs):
        """specs: (number, author or None[, depends line])."""
        st = self.state()
        st["issues"] = {}
        for number, author, *dep in specs:
            it = issue(number, f"Tarea {number}", author=author or "")
            if author is None:
                del it["author"]
            it["body"] = "## Resumen\nx\n\n## Dependencias\n- " + (dep[0] if dep else "Ninguna")
            st["issues"][str(number)] = it
        self.write_state(st)

    def cap(self, n):
        return config.with_defaults({"concurrency": n})

    def rows(self, n):
        return json.loads(self.ok("queue", "--json", cfg=self.cap(n)))

    def starts(self, n):
        new = [r for r in self.rows(n) if r["action"] == "new"]
        return [r["issue"] for r in sorted(new, key=lambda r: r["turn"])]


class TurnTests(TurnBase):
    def test_a_with_three_and_b_with_one_start_1_and_4(self):
        self.put_by((1, "ana"), (2, "ana"), (3, "ana"), (4, "beto"))
        rows = self.rows(2)
        self.assertEqual([r["issue"] for r in rows if r["action"] == "new"], [1, 4])
        by = {r["issue"]: r for r in rows}
        self.assertEqual((by[2]["action"], by[2]["reason"]), ("wait", "sin cupo: 2 de 2 jobs corriendo."))
        self.assertEqual(by[3]["action"], "wait")
        self.assertEqual(by[4]["reason"], "sin job; hay cupo (1 de 2 corriendo).")
        self.assertEqual([by[n]["author"] for n in (1, 4)], ["ana", "beto"])

    def test_round_robin_recounts_picked_ones(self):
        self.put_by((1, "ana"), (2, "ana"), (3, "ana"), (4, "beto"), (5, "beto"))
        self.assertEqual(self.starts(4), [1, 4, 2, 5])
        self.assertEqual(self.starts(3), [1, 4, 2])

    def test_author_with_a_running_job_goes_after(self):
        self.put_by((1, "ana"), (2, "ana"), (3, "beto"))
        self.make_job(1, "build", author="ana")
        self.assertEqual(self.starts(2), [3])
        self.assertEqual(self.starts(3), [3, 2])

    def test_three_authors_tie_by_oldest_issue(self):
        self.put_by((5, "cris"), (3, "beto"), (8, "ana"), (9, "ana"), (4, "beto"), (6, "cris"))
        self.assertEqual(self.starts(3), [3, 5, 8])
        self.assertEqual(self.starts(6), [3, 5, 8, 4, 6, 9])

    def test_blocked_candidate_does_not_take_the_turn(self):
        self.put_by((1, "ana"), (2, "ana"), (3, "beto", "Depende de #9"), (4, "cris"))
        rows = {r["issue"]: r for r in self.rows(2)}
        self.assertEqual({n: r["action"] for n, r in rows.items()},
                         {1: "new", 2: "wait", 3: "wait", 4: "new"})
        self.assertEqual(rows[3]["reason"], "espera a #9: todavía no está mergeado.")

    def test_capacity_is_unchanged(self):
        self.put_by((1, "ana"), (2, "beto"), (3, "cris"))
        self.make_job(9, "build", author="ana")
        self.assertEqual(self.starts(1), [])
        self.assertEqual(self.starts(2), [2])
        self.assertEqual(self.starts(10), [2, 3, 1])

    def test_rows_without_author_form_their_own_group(self):
        self.put_by((1, None), (2, None), (3, "ana"))
        self.assertEqual(self.starts(2), [1, 3])
        row = {r["issue"]: r for r in self.rows(2)}[1]
        self.assertIsNone(row["author"])

    def test_logins_group_without_case(self):
        self.put_by((1, "Ana"), (2, "ana"), (3, "beto"))
        self.assertEqual(self.starts(2), [1, 3])

    def test_table_and_plan_show_the_author(self):
        self.put_by((1, "ana"), (2, None))
        lines = self.ok("queue", cfg=self.cap(2)).splitlines()
        self.assertEqual(lines[0].split()[:3], ["ACCIÓN", "ISSUE", "AUTOR"])
        self.assertEqual(lines[1].split()[:3], ["new", "#1", "@ana"])
        self.assertEqual(lines[2].split()[:3], ["new", "#2", "-"])
        plan = self.ok("queue", "--plan", cfg=self.cap(2))
        self.assertIn("#1 @ana Tarea 1", plan)
        self.assertIn("#2 Tarea 2", plan)
        data = json.loads(self.ok("queue", "--plan", "--json", cfg=self.cap(2)))
        self.assertEqual([(i["issue"], i["author"]) for i in data["waves"][0]["issues"]],
                         [(1, "ana"), (2, None)])

    def test_plan_first_wave_follows_the_turns(self):
        self.put_by((1, "ana"), (2, "ana"), (3, "beto"))
        data = json.loads(self.ok("queue", "--plan", "--json", cfg=self.cap(2)))
        self.assertEqual([i["issue"] for i in data["waves"][0]["issues"]], [1, 3])
        self.assertEqual([i["issue"] for i in data["waves"][1]["issues"]], [2])

    def test_conductor_starts_in_the_new_order(self):
        self.put_by((1, "ana"), (2, "ana"), (3, "beto"), (4, "cris"))
        queue_out = self.ok("queue", "--json", cfg=self.cap(3))
        calls = []

        def spine(root, jobs_dir, rest, timeout=0):
            calls.append(list(rest))
            return work.Proc(0, queue_out if rest[0] == "queue" else "", "")

        with mock.patch.object(work, "run_spine", spine), \
                mock.patch.object(work, "_notify_pass"), \
                contextlib.redirect_stdout(io.StringIO()):
            work.Conductor(self.root, self.store).run_pass()
        self.assertEqual([c[1] for c in calls if c[0] == "start"], ["1", "3", "4"])


class WaveTurnTests(TurnBase):
    def waves(self, n):
        data = json.loads(self.ok("queue", "--plan", "--json", cfg=self.cap(n)))
        return [[i["issue"] for i in w["issues"]] for w in data["waves"]]

    def test_every_wave_follows_the_turns(self):
        self.put_by((1, "ana"), (2, "ana"), (3, "ana"), (4, "beto"), (5, "ana"), (6, "ana"),
                    (7, "beto"))
        waves = self.waves(2)
        self.assertEqual(waves[:2], [[1, 4], [2, 7]])
        self.assertEqual(sorted(n for w in waves for n in w), [1, 2, 3, 4, 5, 6, 7])

    def test_later_waves_single_author_keep_number_order(self):
        self.put_by((3, "ana"), (1, "ana"), (2, "ana"), (4, "ana"), (5, "ana"))
        self.assertEqual(self.waves(2), [[1, 2], [3, 4], [5]])


class BusyCountTests(TurnBase):
    def test_running_job_without_author_counts_for_the_issue_author(self):
        self.put_by((1, "ana"), (2, "ana"), (3, "beto"))
        self.make_job(1, "build")  # no author field
        plan = json.loads(self.ok("queue", "--plan", "--json", cfg=self.cap(2)))
        self.assertEqual([i["issue"] for i in plan["waves"][0]["issues"]], [3])
        starts = self.starts(2)  # `queue` backfills the author first
        self.assertEqual(starts, [3])

    def test_answered_needs_info_counts_as_running_for_its_author(self):
        self.put_by((1, "ana"), (2, "ana"), (3, "beto"))
        st = self.state()
        st["issues"]["1"]["comments"] = [QUESTION, {"author": {"login": "ana"}, "body": "CSV"}]
        self.write_state(st)
        self.make_job(1, "needs-info", author="ana")
        rows = {r["issue"]: r["action"] for r in self.rows(2)}
        self.assertEqual(rows, {1: "resume", 2: "wait", 3: "new"})

    def test_holds_and_awaiting_merge_keep_their_rows(self):
        self.put_by((1, "ana"), (4, "ana"), (5, "beto"), (6, "ana"), (7, "dani"))
        self.make_job(1, "needs-human", author="ana")
        self.make_job(4, "awaiting-merge", author="ana", pr=44)
        rows = self.rows(1)
        self.assertEqual([(r["issue"], r["action"]) for r in rows],
                         [(1, "hold"), (4, "resume"), (5, "new"), (6, "wait"), (7, "wait")])


class RowOrderTests(TurnBase):
    def busy_ana(self):
        self.put_by((1, "ana"), (2, "ana"), (3, "ana"), (4, "beto"))
        self.make_job(9, "build", author="ana")

    def test_rows_stay_in_number_order_and_new_rows_carry_the_turn(self):
        self.busy_ana()
        rows = self.rows(2)
        self.assertEqual([r["issue"] for r in rows], [1, 2, 3, 4])
        self.assertEqual({r["issue"]: r["action"] for r in rows},
                         {1: "wait", 2: "wait", 3: "wait", 4: "new"})
        self.assertEqual({r["issue"]: r.get("turn") for r in self.rows(3)},
                         {1: 2, 2: None, 3: None, 4: 1})
        table = [ln.split()[1] for ln in self.ok("queue", cfg=self.cap(3)).splitlines()[1:]]
        self.assertEqual(table, ["#1", "#2", "#3", "#4"])

    def test_conductor_starts_new_rows_in_turn_order(self):
        self.busy_ana()
        queue_out = self.ok("queue", "--json", cfg=self.cap(3))
        calls = []

        def spine(root, jobs_dir, rest, timeout=0):
            calls.append(list(rest))
            return work.Proc(0, queue_out if rest[0] == "queue" else "", "")

        with mock.patch.object(work, "run_spine", spine), \
                mock.patch.object(work, "_notify_pass"), \
                contextlib.redirect_stdout(io.StringIO()):
            work.Conductor(self.root, self.store).run_pass()
        self.assertEqual([c[1] for c in calls if c[0] == "start"], ["4", "1"])


class SingleAuthorTests(TurnBase):
    """Non-regression: with one author (or none) the order is the issue number, as before."""

    def test_same_order_and_output_as_by_number(self):
        self.put_by((7, "ana"), (2, "ana"), (5, "ana", "Depende de #2"), (1, "ana"), (9, "ana"))
        self.make_job(3, "build", author="ana")
        rows = self.rows(3)
        self.assertEqual([(r["issue"], r["action"]) for r in rows],
                         [(1, "new"), (2, "new"), (5, "wait"), (7, "wait"), (9, "wait")])
        self.assertEqual([r["reason"] for r in rows],
                         ["sin job; hay cupo (1 de 3 corriendo).", "sin job; hay cupo (2 de 3 corriendo).",
                          "espera a #2: todavía no está mergeado.",
                          "sin cupo: 3 de 3 jobs corriendo.", "sin cupo: 3 de 3 jobs corriendo."])
        table = self.ok("queue", cfg=self.cap(3))
        self.assertEqual(table.splitlines()[1].split()[:4], ["new", "#1", "@ana", "-"])
        data = json.loads(self.ok("queue", "--plan", "--json", cfg=self.cap(3)))
        self.assertEqual([i["issue"] for i in data["waves"][0]["issues"]], [1, 2])

    def test_without_authors_order_is_by_number(self):
        self.put_by((4, None), (2, None), (3, None))
        self.assertEqual(self.starts(2), [2, 3])


class TurnFieldTests(TurnBase):
    """Re-verification of T5: the conductor tolerates rows without `turn` and rows keep issue order."""

    def test_conductor_tolerates_rows_without_turn(self):
        rows = [{"issue": 7, "action": "new"},
                {"issue": 2, "action": "resume", "stage": "needs-info", "job": "2-x"},
                {"issue": 9, "action": "new"}, "junk", {"issue": 3, "action": "new", "turn": "x"}]
        calls = []

        def spine(root, jobs_dir, rest, timeout=0):
            calls.append(list(rest))
            return work.Proc(0, json.dumps(rows) if rest[0] == "queue" else "", "")

        with mock.patch.object(work, "run_spine", spine), mock.patch.object(work, "_notify_pass"), \
                contextlib.redirect_stdout(io.StringIO()):
            work.Conductor(self.root, self.store).run_pass()
        self.assertEqual([(c[0], c[1]) for c in calls if c[0] in ("start", "refresh")],
                         [("start", "7"), ("refresh", "2-x"), ("start", "9"), ("start", "3")])

    def test_rows_stay_in_issue_order_and_turn_is_the_start_order(self):
        self.put_by((1, "ana"), (2, "ana"), (3, "beto"), (4, "ana"), (5, "cris"))
        self.make_job(1, "build", author="ana")
        rows = self.rows(4)
        self.assertEqual([(r["issue"], r["action"], r.get("turn")) for r in rows],
                         [(1, "resume", None), (2, "new", 3), (3, "new", 1), (4, "wait", None),
                          (5, "new", 2)])


if __name__ == "__main__":
    unittest.main()
