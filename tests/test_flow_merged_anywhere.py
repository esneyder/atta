"""S2: `atta merge` finishes a job as merged from any active stage when its PR is merged."""

import support  # noqa: F401

from flow_support import JID, MergeBase, git


class MergedFromAnyStageTests(MergeBase):
    def merged_in(self, stage):
        self.set_job(stage=stage)
        self.set_pr(state="MERGED", headRefOid="a" * 40)

    def finishes_from(self, stage):
        self.set_job(stage=stage)
        sha = git(self.wt(), "rev-parse", "HEAD")
        self.set_pr(state="MERGED", headRefOid=sha)
        code, out, err = self.merge()
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(self.job()["stage"], "merged")
        self.assertEqual(self.stages()[-1], (stage, "merged"))
        self.assertEqual(self.gh_by("pr", "merge"), [])
        self.assertIn("ya está mergeado en develop", out)
        self.assertTrue(self.merge_md().startswith(f"MERGE: DONE\nCOMMIT: {sha}"))

    def test_merged_pr_finishes_a_spec_job(self):
        self.finishes_from("spec")

    def test_merged_pr_finishes_a_spec_review_job(self):
        self.finishes_from("spec-review")

    def test_merged_pr_finishes_a_build_job(self):
        self.finishes_from("build")

    def test_merged_pr_finishes_a_gate_job(self):
        self.finishes_from("gate")

    def test_merged_pr_finishes_a_review_job(self):
        self.finishes_from("review")

    def test_preserve_open_pr_outside_approve_is_refused_and_untouched(self):
        self.set_job(stage="gate")
        before = (self.store.job_dir(JID) / "job.json").read_bytes()
        code, out, err = self.merge()
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, f"El job {JID} está en gate; merge exige la etapa approve.\n")
        self.assertEqual((self.store.job_dir(JID) / "job.json").read_bytes(), before)

    def test_preserve_approve_with_an_open_pr_merges_as_before(self):
        code, out, err = self.merge()
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(self.stages()[-2:], [("approve", "merging"), ("merging", "merged")])
        self.assertEqual(len(self.gh_by("pr", "merge")), 1)

    def test_approve_whose_pr_a_person_merged_finishes_without_our_merge(self):
        self.set_pr(state="MERGED", headRefOid=git(self.wt(), "rev-parse", "HEAD"))
        code, out, err = self.merge()
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(self.stages()[-1], ("approve", "merged"))
        self.assertEqual(self.gh_by("pr", "merge"), [])

    def test_foreign_or_unmerged_pr_never_closes(self):
        sha = git(self.wt(), "rev-parse", "HEAD")
        cases = {"open": {"state": "OPEN"}, "closed": {"state": "CLOSED"},
                 "other base": {"baseRefName": "main"},
                 "other head": {"headRefName": "atta/otro"},
                 "fork": {"isCrossRepository": True},
                 "non-sha head": {"headRefOid": "no-es-un-sha"}}
        for stage in ("spec", "spec-review", "build", "gate", "review"):
            for name, fields in cases.items():
                self.set_job(stage=stage)
                self.set_pr(**{"state": "MERGED", "headRefOid": sha, **fields})
                before = (self.store.job_dir(JID) / "job.json").read_bytes()
                code, out, err = self.merge()
                self.assertEqual(code, 2, (stage, name, out, err))
                self.assertEqual(err, f"El job {JID} está en {stage}; merge exige la etapa approve.\n")
                self.assertEqual((self.store.job_dir(JID) / "job.json").read_bytes(), before,
                                 (stage, name))
