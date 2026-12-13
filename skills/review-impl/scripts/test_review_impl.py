import json
from pathlib import Path
import subprocess
import tempfile
import unittest

import review_impl


class ImplementationReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.git("init", "-q")
        self.git("config", "user.name", "Review fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        (self.repo / "greet.py").write_text('def greet():\n    return "Hello world"\n')
        self.git("add", "greet.py")
        self.git("commit", "-qm", "base")
        self.base = self.git("rev-parse", "HEAD").strip()
        (self.repo / "greet.py").write_text('def greet(name="world"):\n    return f"Hello {name}"\n')
        self.git("add", "greet.py")
        self.git("commit", "-qm", "named greeting")
        self.head = self.git("rev-parse", "HEAD").strip()
        self.plan = self.root / "approved.md"
        self.plan.write_text("# Approved plan\nSupport an optional greeting name.\n")
        self.calls = []

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repo, text=True)

    def reviewer(self, reviewer, repo, plan, scope, context, session, timeout=None):
        self.calls.append((reviewer, plan, json.loads(scope.read_text()), context, session))
        verdict = self.verdicts.pop(0) if getattr(self, "verdicts", None) else "LGTM"
        if isinstance(verdict, Exception):
            raise verdict
        return verdict, "Verdict: " + verdict, "review-session"

    def new_head(self, text):
        (self.repo / "greet.py").write_text(text)
        self.git("commit", "-qam", text[:20])
        self.head = self.git("rev-parse", "HEAD").strip()

    def run_review(self, author="codex", reviewer=None, **kwargs):
        return review_impl.run(self.repo, self.plan, self.base, self.head, author,
                               state_root=self.root / "state", run_review=reviewer or self.reviewer, **kwargs)

    def test_exact_scope_snapshot_and_opposite_reviewers(self):
        for author, expected in (("codex", "claude"), ("claude", "codex")):
            result = self.run_review(author)
            self.assertEqual(result["reviewer"], expected)
            self.assertEqual(result["head"], self.head)
            self.assertEqual(result["merge_base"], self.base)
            self.assertEqual(self.calls[-1][1].read_bytes(), self.plan.read_bytes())
            self.assertIn('+def greet(name="world"):', Path(result["diff"]).read_text())

    def test_external_context_is_snapshotted_beside_readable_plan_and_scope(self):
        context = self.root / "external-context.md"
        context.write_bytes("Author clarification: café\n".encode("utf-8"))
        for author in ("codex", "claude"):
            result = self.run_review(author, context=context)
            supplied = self.calls[-1][3]
            self.assertNotEqual(supplied, context)
            self.assertEqual(supplied.parent, self.calls[-1][1].parent)
            self.assertEqual(supplied.parent, Path(result["artefacts"]))
            self.assertEqual(supplied.read_bytes(), context.read_bytes())
        self.run_review()
        self.assertIsNone(self.calls[-1][3])

    def test_untracked_work_is_not_silently_omitted(self):
        (self.repo / "extra.py").write_text("extra = True\n")
        with self.assertRaisesRegex(RuntimeError, "clean checkout"):
            self.run_review()
        self.assertEqual(self.calls, [])

    def test_checkout_must_match_supplied_head(self):
        self.git("checkout", "--detach", "-q", self.base)
        with self.assertRaisesRegex(RuntimeError, "HEAD differs"):
            self.run_review()

    def test_plan_change_during_review_invalidates_lgtm(self):
        def changing(*args):
            self.plan.write_text("A different plan")
            return self.reviewer(*args)
        with self.assertRaisesRegex(RuntimeError, "plan changed"):
            self.run_review(reviewer=changing)
        self.assertEqual(list((self.root / "state").glob("*/review.json")), [])

    def test_checkout_change_during_review_invalidates_lgtm(self):
        def changing(*args):
            (self.repo / "greet.py").write_text("changed = True")
            return self.reviewer(*args)
        with self.assertRaisesRegex(RuntimeError, "clean checkout"):
            self.run_review(reviewer=changing)

    def test_changes_needed_is_completed_advisory_review(self):
        self.verdicts = ["CHANGES NEEDED"]
        result = self.run_review()
        self.assertEqual((result["status"], result["verdict"], result["pass"]), ("reviewed", "CHANGES NEEDED", 1))

    def test_fix_rebut_ticket_loop_resumes_one_reviewer_across_heads(self):
        self.verdicts = ["CHANGES NEEDED", "LGTM"]
        self.run_review()
        self.new_head('def greet(name="world"):\n    return f"Hello, {name}"\n')
        context = self.root / "triage.md"
        context.write_text("Fixed finding 1 in the new head. Finding 2 rebutted: out of scope. Finding 3 ticketed as #901.\n")
        result = self.run_review(context=context)
        self.assertEqual((result["verdict"], result["pass"], result["head"]), ("LGTM", 2, self.head))
        self.assertIsNone(self.calls[0][4])
        self.assertEqual(self.calls[1][4], "review-session")
        self.assertIn("#901", self.calls[1][3].read_text())

    def test_breaker_after_three_passes_hands_scope_to_human(self):
        self.verdicts = ["CHANGES NEEDED"] * 3
        for number in range(3):
            if number:
                self.new_head(f"# revision {number}\n")
            result = self.run_review()
        self.assertEqual((result["status"], result["pass"]), ("needs_human", 3))
        self.assertIn("go-ahead on this scope waives review", result["reason"])
        self.assertEqual(result["head"], self.head)
        again = self.run_review()
        self.assertEqual(again["status"], "needs_human")
        self.assertEqual(len(self.calls), 3)

    def test_unavailable_retries_once_with_fresh_session(self):
        self.verdicts = ["CHANGES NEEDED", RuntimeError("tool denial"), "LGTM"]
        self.run_review()
        self.new_head("# fixed\n")
        result = self.run_review()
        self.assertEqual((result["verdict"], result["pass"]), ("LGTM", 2))
        self.assertEqual([call[4] for call in self.calls], [None, "review-session", None])

    def test_plan_changed_during_unavailable_review_is_not_handed_over(self):
        def changing(*args):
            self.plan.write_text("A different plan")
            raise RuntimeError("tool denial")
        with self.assertRaisesRegex(RuntimeError, "plan changed"):
            self.run_review(reviewer=changing)

    def test_unavailable_twice_needs_human_without_consuming_a_pass(self):
        self.verdicts = [RuntimeError("tool denial"), RuntimeError("timed out")]
        result = self.run_review()
        self.assertEqual(result["status"], "needs_human")
        self.assertIn("tool denial; timed out", result["reason"])
        self.assertNotIn("verdict", result)
        state = json.loads(next((self.root / "state").glob("*/review.json")).read_text())
        self.assertEqual((state["passes"], state["status"]), (0, "unavailable"))
        self.verdicts = ["LGTM"]
        self.assertEqual(self.run_review()["pass"], 1)
        self.assertIsNone(self.calls[-1][4])

    def test_resumed_reviewer_returning_another_session_is_retried_fresh(self):
        self.verdicts = ["CHANGES NEEDED"]
        self.run_review()
        self.new_head("# revised\n")
        def other_session(*args):
            self.calls.append(args)
            return "LGTM", "Verdict: LGTM", "other-session"
        result = self.run_review(reviewer=other_session)
        self.assertEqual((result["status"], result["session_id"]), ("reviewed", "other-session"))
        self.assertEqual([call[5] for call in self.calls[1:]], ["review-session", None])
        errors = [json.loads(path.read_text()).get("error") for path in (self.root / "state").glob("*/pass-*/result.json")]
        self.assertIn("Reviewer resumed a different session.", errors)

    def test_concurrent_review_returns_busy(self):
        import fcntl
        self.run_review()
        state_dir = next((self.root / "state").glob("*"))
        with (state_dir / "lock").open("a") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            self.assertEqual(self.run_review()["status"], "busy")
        self.assertEqual(len(self.calls), 1)


if __name__ == "__main__":
    unittest.main()
