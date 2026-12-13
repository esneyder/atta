"""S1: a review that keeps breaking the same point escalates to a person, not another build."""

import support  # noqa: F401
from test_next import CODE, JID, MODELS, NextBase, refute

from atta.spine import config, voice
from atta.spine import next as nxt

FILE = "src/run-agent-turn.ts"


def review(where, text="la heurística `withoutGreeting` rompe el saludo — corrígela", sev="major"):
    return ("VERDICT: CHANGES\n\n## Summary\n\nFalta.\n\n## Findings\n\n"
            f"- [{sev}] {where} — {text}\n\nPREVENTION: test \"saludo\".\n")


class LoopBase(NextBase):
    def setUp(self):
        super().setUp()
        self.routed(risk="low", reviewers=(CODE,))
        self.with_worktree()
        self.job.update(stage="review", pr=7)

    def round(self, n, where=f"{FILE}:40", verdict="UPHELD", **kw):
        """Round n as #101 left it: a review with one finding and the Refutador's verdict."""
        self.write(f"round-{n}/review-code.md", review(where, **kw))
        self.write(f"round-{n}/refute.md", refute(
            verdict, f"{verdict} code {where} — la Refutadora lo confirma"))

    def human_round(self, n):
        self.write(f"round-{n}/feedback-1.md", "Sigue.\n")

    def at(self, n):
        """The job is reviewing round n (n - 1 rounds already spent)."""
        self.job["total_rounds"] = n - 1
        self.jobs.save(self.job)
        return nxt.plan(self.jobs.load(JID), self.dir, self.root, self.cfg, MODELS)

    def build(self):
        return self.run_action("advance", JID, "build")


class ReviewLoopTest(LoopBase):
    def test_three_rounds_on_the_same_point_escalate_instead_of_building(self):
        self.round(1, f"{FILE}:40")
        self.round(2, f"{FILE}:44")
        self.round(3, f"{FILE}:50")
        action = self.at(3)
        self.assertEqual(action["action"], "run")
        note = self.dir / "round-3" / "bucle-revision.md"
        self.assertEqual(action["argv"], ["atta", "label", JID, "add", "atta:needs-human"])
        self.assertEqual(action["then"], [
            ["atta", "comment", JID, "--role", "jardineras", "--file", str(note)],
            ["atta", "advance", JID, "needs-human"]])
        self.assertEqual(action["write_note"]["path"], str(note))
        text = action["write_note"]["text"]
        self.assertIn("La revisión sigue rompiendo el mismo punto", text)
        self.assertIn(f"`{FILE}`", text)
        self.assertIn("`withoutGreeting`", text)
        for n, line in ((1, 40), (2, 44), (3, 50)):
            self.assertIn(f"- Ronda {n}: [major] {FILE}:{line} — la heurística", text)
        self.assertIn("¿Cambiamos de enfoque?", text)
        self.assertEqual(action["refute"], {"refute": "UPHELD", "round": 3})
        public = nxt.decide(self.jobs.load(JID), self.dir, self.root, self.cfg, MODELS)
        self.assertEqual(public["argv"], action["argv"])
        self.assertNotIn("write_note", public)

    def test_human_rounds_in_between_do_not_break_the_loop(self):
        # #101: rounds 3-7 reviewed, a person's answer between each pair.
        self.round(3, f"{FILE}:40")
        self.human_round(4)
        self.round(5, f"{FILE}:45")
        self.human_round(6)
        self.round(7, f"{FILE}:52")
        action = self.at(7)
        self.assertIn("Ronda 3:", action["write_note"]["text"])
        self.assertIn("Ronda 7:", action["write_note"]["text"])
        self.assertNotIn("Ronda 4", action["write_note"]["text"])

    def test_same_symbol_far_apart_still_counts_as_the_same_point(self):
        self.round(1, f"{FILE}:10")
        self.round(2, f"{FILE}:300")
        self.round(3, f"{FILE}:900")
        text = self.at(3)["write_note"]["text"]
        self.assertIn("`withoutGreeting`", text)

    def test_only_the_last_k_review_rounds_count(self):
        self.round(1, "src/otro.ts:1", text="otra cosa")
        self.round(2, f"{FILE}:40")
        self.round(3, f"{FILE}:41")
        self.round(4, f"{FILE}:42")
        text = self.at(4)["write_note"]["text"]
        self.assertNotIn("Ronda 1:", text)
        self.assertIn("Ronda 2:", text)

    def test_k_is_a_setting(self):
        self.cfg = config.with_defaults({"review_loop_rounds": 2})
        self.round(1)
        self.round(2)
        self.assertEqual(self.at(2)["write_note"]["text"].count("- Ronda"), 2)

    def test_no_second_alert_until_new_rounds_accumulate_after_the_answer(self):
        for n, line in ((1, 40), (2, 41), (3, 42)):
            self.round(n, f"{FILE}:{line}")
        self.at(3)
        self.write("round-3/bucle-revision.md", "La revisión sigue rompiendo el mismo punto.\n")
        self.human_round(4)
        self.round(5, f"{FILE}:43")
        self.assertEqual(self.at(5), self.build() | {"refute": {"refute": "UPHELD", "round": 5}})
        self.round(6, f"{FILE}:44")
        self.assertEqual(self.at(6), self.build() | {"refute": {"refute": "UPHELD", "round": 6}})
        self.round(7, f"{FILE}:45")
        text = self.at(7)["write_note"]["text"]
        self.assertIn("Ronda 5:", text)
        self.assertNotIn("Ronda 3:", text)

    def test_human_answer_after_the_escalation_goes_to_build(self):
        # The escalated job is in needs-human; a person's answer is today's feedback flow.
        self.round(1)
        self.round(2)
        self.round(3)
        self.write("round-3/bucle-revision.md", "x\n")
        self.round(4)
        self.assertEqual(self.at(4), self.build() | {"refute": {"refute": "UPHELD", "round": 4}})


class ReplayTest(LoopBase):
    def test_rerun_after_the_note_is_written_escalates_again_not_build(self):
        # `atta next` wrote the note, then label/comment failed: the job is still in review.
        for n, line in ((1, 40), (2, 44), (3, 50)):
            self.round(n, f"{FILE}:{line}")
        first = self.at(3)
        self.write("round-3/bucle-revision.md", first["write_note"]["text"])
        again = self.at(3)
        self.assertEqual(again["argv"], first["argv"])
        self.assertEqual(again["then"], first["then"])
        self.assertEqual(again["write_note"], first["write_note"])
        self.assertNotEqual(again["argv"], ["atta", "advance", JID, "build"])

    def test_a_note_in_an_earlier_round_is_still_seen(self):
        for n, line in ((1, 40), (2, 44), (3, 50)):
            self.round(n, f"{FILE}:{line}")
        self.write("round-3/bucle-revision.md", "x\n")
        self.round(4, f"{FILE}:51")
        self.assertEqual(self.at(4), self.build() | {"refute": {"refute": "UPHELD", "round": 4}})


class BoundaryTest(LoopBase):
    def lines(self, a, b, c):
        for n, line in ((1, a), (2, b), (3, c)):
            self.round(n, f"{FILE}:{line}", text=f"problema {n}")

    def test_window_boundary(self):
        self.lines(10, 50, 90)  # exactly 40 apart: the same area
        self.assertIn("write_note", self.at(3))
        self.write("round-3/bucle-revision.md", "x\n")
        self.lines(10, 51, 92)  # 41 apart: not
        (self.dir / "round-3" / "bucle-revision.md").unlink()
        action = self.at(3)
        self.assertEqual({k: v for k, v in action.items() if k != "refute"}, self.build())

    def test_upheld_for_another_reviewer_does_not_count(self):
        self.round(1)
        self.round(2)
        self.round(3)
        self.write("round-2/refute.md", refute(
            "UPHELD", f"UPHELD security {FILE}:40 — otro revisor"))
        action = self.at(3)
        self.assertEqual({k: v for k, v in action.items() if k != "refute"}, self.build())


class SymbolTest(LoopBase):
    def far(self, text):
        for n, line in ((1, 10), (2, 300), (3, 900)):
            self.round(n, f"{FILE}:{line}", text=text.format(n=n))

    def test_literals_and_punctuation_are_not_shared_symbols(self):
        for shared in ("`false`", "`,`", "`true`", "`null`", "`none`", "`undefined`", "`-`"):
            with self.subTest(shared=shared):
                self.far("problema {n} con " + shared)
                action = self.at(3)
                self.assertEqual({k: v for k, v in action.items() if k != "refute"}, self.build())

    def test_identifier_shaped_symbols_still_match(self):
        for shared in ("`withoutGreeting`", "`understood_sentence()`", "`this.#x`", "`$el`"):
            with self.subTest(shared=shared):
                self.far("problema {n} con " + shared)
                self.assertIn("write_note", self.at(3))


class NoLoopTest(LoopBase):
    """PRESERVE: whatever is not a loop goes back to build as before."""

    def assertBuilds(self, n):
        action = self.at(n)
        self.assertEqual({k: v for k, v in action.items() if k != "refute"}, self.build())

    def test_different_files(self):
        self.round(1, "src/a.ts:40", text="uno")
        self.round(2, "src/b.ts:40", text="dos")
        self.round(3, "src/c.ts:40", text="tres")
        self.assertBuilds(3)

    def test_same_file_but_far_apart_without_a_shared_symbol(self):
        for n, line in ((1, 10), (2, 200), (3, 400)):
            self.round(n, f"{FILE}:{line}", text=f"problema {n}")
        self.assertBuilds(3)

    def test_findings_not_upheld(self):
        self.round(1)
        self.round(2, verdict="REFUTED")
        self.round(3)
        self.assertBuilds(3)

    def test_minor_findings(self):
        self.round(1)
        self.write("round-2/review-code.md", review(f"{FILE}:40", sev="minor"))
        self.round(3)
        self.assertBuilds(3)

    def test_a_passing_review_in_the_window_breaks_the_loop(self):
        self.round(1)
        self.write("round-2/review-code.md", "VERDICT: PASS\n\n## Summary\n\nBien.\n")
        self.round(3)
        self.assertBuilds(3)

    def test_fewer_than_k_rounds(self):
        self.round(1)
        self.round(2)
        self.assertBuilds(2)

    def test_budget_exhausted_without_a_loop_is_the_old_needs_human(self):
        self.round(1, "src/a.ts:1", text="a")
        self.round(2, "src/b.ts:1", text="b")
        self.round(3, "src/c.ts:1", text="c")
        self.job["review_rounds"] = 3
        self.assertEqual(self.at(3), dict(self.run_action("advance", JID, "needs-human"),
                                          refute={"refute": "UPHELD", "round": 3}))


class SettingTest(LoopBase):
    def test_default_and_validation(self):
        self.assertEqual(config.with_defaults({})["review_loop_rounds"], 3)
        for bad in (1, 0, -1, True, "3", 2.5, None):
            with self.subTest(bad=bad), self.assertRaises(config.ConfigError):
                config.with_defaults({"review_loop_rounds": bad})

    def test_it_is_in_the_settings_registry(self):
        from atta.spine import settings_registry
        entry = settings_registry.find("review_loop_rounds")
        self.assertEqual((entry.type, entry.default, entry.editable), ("int", 3, True))


class VoiceTest(LoopBase):
    def test_message_names_file_area_and_every_round(self):
        def f(line, text):
            return {"file": "a.ts", "start": line, "end": line, "symbols": set(),
                    "line": f"[major] a.ts:{line} — {text}"}
        text = voice.review_loop([(3, f(10, "uno")), (5, f(14, "dos")), (7, f(12, "tres"))])
        self.assertIn("`a.ts` (líneas 10-14)", text)
        self.assertIn("- Ronda 3: [major] a.ts:10 — uno\n- Ronda 5: [major] a.ts:14 — dos\n"
                      "- Ronda 7: [major] a.ts:12 — tres", text)
        self.assertIn("¿Cambiamos de enfoque?", text)
