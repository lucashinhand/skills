import importlib.util
import json
import shlex
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location(
    "workflow", Path(__file__).resolve().parent / "plan_workflow.py"
)
workflow = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(workflow)


MARKER = "<!-- plan-slug: native-plan -->\n"


class PlanWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.repo = self.root / "repo with spaces"
        self.repo.mkdir()
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        self.skill = self.root / "installed-skill"
        self.skill.mkdir()
        self.calls = []
        self.results = ["LGTM"]

    def reviewer(self, repo, plan, context, session, timeout=None):
        self.calls.append((repo, plan, context, session))
        verdict = self.results.pop(0)
        if isinstance(verdict, Exception):
            raise verdict
        return verdict, "Verdict: " + verdict, "claude-session"

    def event(self, body="# First plan\nDo the scoped work.", turn="1", session="one", **extra):
        marker = f"<!-- plan-slug: plan-{session} -->"
        if "<!-- plan-slug:" not in body:
            body = marker + "\n" + body
        response = extra.get("last_assistant_message")
        if isinstance(response, str) and "<plan_review_context>" in response and "<!-- plan-slug:" not in response:
            extra["last_assistant_message"] = marker + "\n" + response
        return {
            "hook_event_name": "Stop", "permission_mode": "plan",
            "cwd": str(self.repo), "session_id": session, "turn_id": turn,
            "last_assistant_message": "<proposed_plan>" + body + "</proposed_plan>",
            **extra,
        }

    def run_hook(self, event):
        return workflow.process(event, self.skill, self.reviewer)

    def native_event(self, mode="plan", session="one", turn="1"):
        transcript = self.root / "rollout.jsonl"
        rows = [
            {"type": "session_meta", "payload": {"id": session, "cwd": str(self.repo)}},
            {"type": "turn_context", "payload": {"turn_id": turn, "cwd": str(self.repo), "collaboration_mode": {"mode": mode}}},
            {"type": "event_msg", "payload": {"type": "item_completed", "thread_id": session, "turn_id": turn, "item": {"type": "Plan", "text": MARKER + "# Native plan\nScoped work."}}},
        ]
        transcript.write_text("\n".join(json.dumps(row) for row in rows) + "\n")
        return self.event(permission_mode="bypassPermissions", last_assistant_message=None, transcript_path=str(transcript))

    def test_native_plan_uses_collaboration_mode_and_completed_item(self):
        self.run_hook(self.native_event())
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0][1].read_text(), MARKER + "# Native plan\nScoped work.\n")

    def test_native_default_mode_ignores_plan_item(self):
        self.assertEqual(self.run_hook(self.native_event(mode="default")), {})
        self.assertEqual(self.calls, [])

    def test_native_revision_within_same_turn_reaches_same_reviewer(self):
        self.results = ["CHANGES NEEDED", "LGTM"]
        event = self.native_event()
        self.run_hook(event)
        with Path(event["transcript_path"]).open("a") as stream:
            stream.write(json.dumps({"type": "event_msg", "payload": {"type": "item_completed", "thread_id": "one", "turn_id": "1", "item": {"type": "Plan", "text": MARKER + "# Native plan\nCorrected work."}}}) + "\n")
        self.run_hook(event)
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.calls[1][3], "claude-session")
        self.assertEqual(self.calls[1][1].read_text(), MARKER + "# Native plan\nCorrected work.\n")
        self.assertEqual(self.run_hook(event), {})

    def test_native_context_after_plan_is_current_output(self):
        self.results = ["CHANGES NEEDED", "LGTM"]
        event = self.native_event()
        self.run_hook(event)
        with Path(event["transcript_path"]).open("a") as stream:
            stream.write(json.dumps({"type": "response_item", "payload": {"role": "assistant", "phase": "final_answer", "internal_chat_message_metadata_passthrough": {"turn_id": "1"}, "content": [{"type": "output_text", "text": MARKER + "<plan_review_context>Author context</plan_review_context>"}]}}) + "\n")
        self.run_hook(event)
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.calls[1][2].read_text(), "Author context\n")

    def test_native_wrong_session_or_turn_fails_closed(self):
        for overrides in ({"session": "other"}, {"turn": "old"}):
            self.assertFalse(self.run_hook(self.native_event(**overrides))["continue"])
        self.assertEqual(self.calls, [])

    def test_native_clarification_does_not_reuse_old_plan(self):
        event = self.native_event()
        transcript = Path(event["transcript_path"])
        with transcript.open("a") as stream:
            stream.write(json.dumps({"type": "turn_context", "payload": {"turn_id": "2", "cwd": str(self.repo), "collaboration_mode": {"mode": "plan"}}}) + "\n")
        self.assertEqual(self.run_hook({**event, "turn_id": "2"}), {})
        self.assertEqual(self.calls, [])

    def state(self):
        return json.loads(next(self.skill.glob(".state/*/review.json")).read_text())

    def test_export_absolute_path_and_lgtm(self):
        response = self.run_hook(self.event())
        self.assertEqual(response["decision"], "block")
        self.assertIn("Report this completed review", response["reason"])
        self.assertIn("Await explicit human", response["reason"])
        self.assertEqual(self.calls[0][1].read_text(), "<!-- plan-slug: plan-one -->\n# First plan\nDo the scoped work.\n")
        self.assertTrue(self.calls[0][1].is_absolute())
        self.assertEqual(self.state()["status"], "reviewed")
        result = self.run_hook(self.event(turn="2", last_assistant_message="Claude returned LGTM; here are the evidence links."))
        self.assertEqual(result, {})
        self.assertEqual(len(self.calls), 1)

    def test_default_mode_does_not_write_or_review(self):
        self.assertEqual(self.run_hook(self.event(permission_mode="default")), {})
        self.assertEqual(self.calls, [])
        self.assertFalse((self.skill / ".state").exists())

    def test_clarification_preserves_existing_plan(self):
        self.run_hook(self.event())
        path = self.calls[0][1]
        before = path.stat().st_mtime_ns
        result = self.run_hook(self.event(turn="2", last_assistant_message="Which option?"))
        self.assertEqual(result, {})
        self.assertEqual(path.stat().st_mtime_ns, before)
        self.assertEqual(len(self.calls), 1)

    def test_revision_keeps_path_and_reviewer_session(self):
        self.results = ["CHANGES NEEDED", "LGTM"]
        first = self.run_hook(self.event())
        self.assertEqual(first["decision"], "block")
        self.run_hook(self.event("# New title\nRevised work.", turn="2", stop_hook_active=True))
        self.assertNotEqual(self.calls[0][1], self.calls[1][1])
        self.assertEqual(self.calls[1][3], "claude-session")
        self.assertIn("Revised work.", self.calls[1][1].read_text())
        self.assertEqual(self.state()["passes"], 2)

    def test_replayed_turn_and_unchanged_approval_do_not_review(self):
        self.run_hook(self.event())
        self.assertEqual(self.run_hook(self.event()), {})
        self.run_hook(self.event(turn="2"))
        self.assertEqual(len(self.calls), 1)

    def test_unchanged_rejected_plan_stops(self):
        self.results = ["CHANGES NEEDED"]
        self.run_hook(self.event())
        result = self.run_hook(self.event(turn="2"))
        self.assertFalse(result["continue"])
        self.assertEqual(len(self.calls), 1)

    def test_session_isolation(self):
        self.results = ["LGTM", "LGTM"]
        self.run_hook(self.event())
        self.run_hook(self.event(session="two"))
        self.assertNotEqual(self.calls[0][1], self.calls[1][1])
        self.assertEqual(len(list(self.skill.glob(".state/*/review.json"))), 2)


    def test_same_slug_across_author_sessions_resumes_reviewer(self):
        self.results = ["CHANGES NEEDED", "LGTM"]
        self.run_hook(self.event("<!-- plan-slug: shared-plan -->\n# Plan\nFirst"))
        self.run_hook(self.event("<!-- plan-slug: shared-plan -->\n# Renamed\nRevised", session="two", turn="2"))
        self.assertNotEqual(self.calls[0][1], self.calls[1][1])
        self.assertEqual(self.calls[1][3], "claude-session")
        self.assertEqual(self.state()["passes"], 2)

    def test_different_slugs_in_one_author_session_have_separate_budgets(self):
        self.results = ["LGTM", "LGTM"]
        self.run_hook(self.event("<!-- plan-slug: first-plan -->\n# First"))
        self.run_hook(self.event("<!-- plan-slug: second-plan -->\n# Second", turn="2"))
        self.assertNotEqual(self.calls[0][1], self.calls[1][1])
        self.assertIsNone(self.calls[1][3])
        self.assertEqual(len(list(self.skill.glob(".state/*/review.json"))), 2)

    def test_missing_unsafe_or_duplicate_slug_pauses(self):
        for marker in ("", "<!-- plan-slug: ../outside -->", "<!-- plan-slug: valid -->\n<!-- plan-slug: duplicate -->"):
            event = self.event(last_assistant_message="<proposed_plan>" + marker + "\n# Plan</proposed_plan>")
            self.assertFalse(self.run_hook(event)["continue"])
        self.assertEqual(self.calls, [])

    def test_repository_isolation(self):
        self.results = ["LGTM", "LGTM"]
        self.run_hook(self.event())
        other = self.root / "other-repo"
        subprocess.run(["git", "init", "-q", str(other)], check=True)
        self.run_hook(self.event(cwd=str(other)))
        self.assertEqual(len(list(self.skill.glob(".state/*/review.json"))), 2)

    def test_breaker_hands_outstanding_findings_to_the_human_without_locking(self):
        self.results = ["CHANGES NEEDED"] * 3
        for turn in range(1, 4):
            result = self.run_hook(self.event(f"# Plan\nRevision {turn}", turn=str(turn)))
        self.assertNotIn("decision", result)
        self.assertNotIn("continue", result)
        self.assertIn("Approving this plan waives review", result["systemMessage"])
        command = next(line for line in result["systemMessage"].splitlines() if line.startswith("python3 "))
        self.assertEqual(shlex.split(command)[2:], ["reset", "--codex-slug", "plan-one", "--repo", str(self.repo),
                                                    "--reason", "<why>"])
        self.assertEqual(self.state()["status"], "breaker")
        self.assertTrue(self.calls[0][1].exists())
        fourth = self.run_hook(self.event("# Plan\nFourth revision", turn="4"))
        self.assertIn("this revision is unreviewed", fourth["systemMessage"])
        self.assertEqual(len(self.calls), 3)

    def test_context_request_reuses_plan_and_session(self):
        self.results = ["CHANGES NEEDED", "LGTM"]
        self.run_hook(self.event())
        original = self.calls[0][1].read_text()
        self.run_hook(self.event(
            turn="2", last_assistant_message="<plan_review_context>User chose A.</plan_review_context>"
        ))
        self.assertEqual(self.calls[1][1].read_text(), original)
        self.assertEqual(self.calls[1][2].read_text(), "User chose A.\n")
        self.assertEqual(self.calls[1][3], "claude-session")

    def test_unrequested_context_is_ignored(self):
        result = self.run_hook(self.event(last_assistant_message="<plan_review_context>foo</plan_review_context>"))
        self.assertEqual(result, {})
        self.assertEqual(self.calls, [])

    def test_unavailable_retries_once_with_fresh_session_then_hands_to_human(self):
        self.results = ["CHANGES NEEDED", RuntimeError("tool denial"), RuntimeError("tool denial again")]
        self.run_hook(self.event())
        revised = self.event("# Plan\nRevised", turn="2")
        first = self.run_hook(revised)
        self.assertEqual(first["decision"], "block")
        self.assertIn("No pass used", first["reason"])
        self.assertEqual(self.calls[1][3], "claude-session")
        second = self.run_hook(revised)
        self.assertNotIn("decision", second)
        self.assertIn("review unavailable: tool denial again", second["systemMessage"])
        self.assertIn("Approving this plan waives review", second["systemMessage"])
        self.assertIsNone(self.calls[2][3], "a retry must start a fresh reviewer session")
        state = self.state()
        self.assertEqual((state["status"], state["passes"]), ("unavailable", 1))
        self.assertNotIn("approved_plan_sha256", state)
        self.assertEqual(self.run_hook(revised), second)
        self.assertEqual(len(self.calls), 3)

    def test_unavailable_then_success_consumes_one_pass(self):
        self.results = [RuntimeError("transport dropped"), "LGTM"]
        self.run_hook(self.event())
        result = self.run_hook(self.event())
        self.assertIn("LGTM", result["reason"])
        self.assertEqual(self.state()["passes"], 1)
        attempts = sorted(json.loads(p.read_text())["outcome"] for p in self.skill.glob(".state/*/pass-*/review.json"))
        self.assertEqual(attempts, ["reviewed", "unavailable"])

    def test_timeout_is_unavailable_not_approval(self):
        self.results = [subprocess.TimeoutExpired("claude", 300)]
        result = self.run_hook(self.event())
        self.assertEqual(result["decision"], "block")
        self.assertEqual(self.state()["status"], "unavailable")
        self.assertNotIn("approved_plan_sha256", self.state())

    def test_legacy_failed_lock_is_retried(self):
        self.results = [RuntimeError("old failure"), "LGTM"]
        self.run_hook(self.event())
        state_file = next(self.skill.glob(".state/*/review.json"))
        state = self.state()
        state.update(status="failed", unavailable_attempts=0)
        state_file.write_text(json.dumps(state))
        self.assertIn("LGTM", self.run_hook(self.event())["reason"])

    def test_concurrent_review_returns_immediately_without_a_pass(self):
        import fcntl
        self.run_hook(self.event())
        state_dir = next(self.skill.glob(".state/*"))
        with (state_dir / "lock").open("a") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            result = self.run_hook(self.event("# Plan\nRevised", turn="2"))
        self.assertFalse(result["continue"])
        self.assertIn("already running", result["systemMessage"])
        self.assertEqual((len(self.calls), self.state()["passes"]), (1, 1))

    def test_nested_working_directory_anchors_to_repository_root(self):
        """#767: a session that cd'd into a subdirectory exports and keys at the root."""
        self.results = ["CHANGES NEEDED", "LGTM"]
        nested = self.repo / "docs" / "vendor"
        nested.mkdir(parents=True)
        self.run_hook(self.event())
        self.run_hook(self.event("# Plan\nRevised", turn="2", cwd=str(nested)))
        self.assertEqual(self.calls[1][0], self.repo)
        self.assertEqual(self.calls[1][3], "claude-session")
        self.assertFalse((nested / ".agents").exists())
        self.assertEqual(len(list(self.skill.glob(".state/*/review.json"))), 1)
        self.assertEqual(self.state()["passes"], 2)

    def test_outside_a_checkout_pauses_visibly(self):
        outside = self.root / "not-a-repo"
        outside.mkdir()
        self.assertIn("Git checkout", self.run_hook(self.event(cwd=str(outside)))["systemMessage"])
        self.assertEqual(self.calls, [])

    def test_default_models_note_until_pinned(self):
        self.results = ["LGTM", "LGTM"]
        self.assertIn("default reviewer models", self.run_hook(self.event())["reason"])
        (self.repo / ".agents" / "models.toml").write_text('[review.claude]\nmodel = "m"\neffort = "high"\n')
        self.assertNotIn("default reviewer models", self.run_hook(self.event("# Changed", turn="2"))["reason"])

    def test_partial_or_multiple_plans_do_not_write(self):
        for text in ["<proposed_plan>partial", "<proposed_plan>a</proposed_plan><proposed_plan>b</proposed_plan>"]:
            result = self.run_hook(self.event(last_assistant_message=text))
            self.assertFalse(result["continue"])
        self.assertEqual(self.calls, [])

    def test_missing_assistant_text_fails_visibly(self):
        self.assertFalse(self.run_hook(self.event(last_assistant_message=None))["continue"])

    def test_symlinked_plan_destination_refused(self):
        (self.repo / ".agents").mkdir()
        outside = self.root / "outside"
        outside.mkdir()
        (self.repo / ".agents" / "plans").symlink_to(outside)
        self.assertFalse(self.run_hook(self.event())["continue"])
        self.assertEqual(list(outside.iterdir()), [])

    def test_skill_symlink_uses_physical_state(self):
        alias = self.root / "alias"
        alias.symlink_to(self.skill, target_is_directory=True)
        workflow.process(self.event(), alias, self.reviewer)
        self.assertTrue(next(self.skill.glob(".state/*/review.json")).exists())

    def test_approval_hashes_exact_export_and_retains_per_pass_evidence(self):
        self.results = ["CHANGES NEEDED", "LGTM"]
        self.run_hook(self.event())
        first = self.calls[0][1]
        first_bytes = first.read_bytes()
        self.run_hook(self.event("# Revision\nNew scope.", turn="2"))
        state = self.state()
        exported = self.repo / ".agents/plans" / state["plan_name"]
        self.assertEqual(first.read_bytes(), first_bytes)
        self.assertEqual(state["approved_plan_sha256"], workflow.file_hash(exported))
        self.assertNotEqual(state["plan_hash"], state["approved_plan_sha256"])
        self.assertTrue(workflow.evidence_matches(state, exported, approved=True))
        self.assertEqual(len(list(self.skill.glob(".state/*/pass-*/review.json"))), 2)
        exported.write_text("Changed after approval")
        self.assertFalse(workflow.evidence_matches(state, exported, approved=True))

    def test_changed_or_deleted_review_inputs_refuse_lgtm(self):
        for target in ("canonical", "snapshot"):
            for remove in (False, True):
                with self.subTest(target=target, remove=remove):
                    slug = f"{target}-{str(remove).lower()}"
                    def reviewer(repo, snapshot, context, session, timeout=None):
                        path = snapshot if target == "snapshot" else repo / ".agents/plans" / f"{slug}.md"
                        if remove:
                            path.unlink()
                        else:
                            path.write_text("Different proposal")
                        return "LGTM", "Verdict: LGTM", "claude-session"
                    event = self.event(f"<!-- plan-slug: {slug} -->\n# Scope")
                    result = workflow.process(event, self.skill, reviewer)
                    self.assertFalse(result["continue"])
                    self.assertIn("No current approval", result["systemMessage"])
                    record = next(p for p in self.skill.glob(".state/*/review.json")
                                  if json.loads(p.read_text())["plan_name"] == f"{slug}.md")
                    state = json.loads(record.read_text())
                    self.assertEqual(state["status"], "stale")
                    self.assertNotIn("approved_plan_sha256", state)
                    self.assertTrue(Path(state["feedback_path"]).exists())

    def test_legacy_approval_neither_approves_nor_consumes_pass(self):
        self.run_hook(self.event())
        state_file = next(self.skill.glob(".state/*/review.json"))
        state = self.state()
        for key in ("schema_version", "submitted_plan_sha256", "approved_plan_sha256", "snapshot_path", "feedback_path"):
            state.pop(key)
        state_file.write_text(json.dumps(state))
        result = self.run_hook(self.event(turn="2"))
        self.assertFalse(result["continue"])
        self.assertIn("Historical/unverified", result["systemMessage"])
        self.assertEqual(self.state()["passes"], 1)
        self.assertEqual(len(self.calls), 1)
        self.results = ["LGTM"]
        self.run_hook(self.event("# Changed proposal", turn="3"))
        self.assertEqual(self.state()["passes"], 2)
        self.assertEqual(self.calls[1][3], "claude-session")

    def test_missing_feedback_cannot_use_unchanged_approval(self):
        self.run_hook(self.event())
        Path(self.state()["feedback_path"]).unlink()
        self.assertFalse(self.run_hook(self.event(turn="2"))["continue"])
        self.assertEqual(len(self.calls), 1)

    def reset(self, slug="plan-one", reason="Lucas asked"):
        return workflow.reset(self.repo, slug, reason, self.skill)

    def test_reset_after_breaker_starts_fresh_budget_and_keeps_history(self):
        self.results = ["CHANGES NEEDED"] * 3 + ["LGTM"]
        for turn in range(1, 4):
            self.run_hook(self.event(f"# Plan\nRevision {turn}", turn=str(turn)))
        old_snapshots = [call[1] for call in self.calls]
        message = self.reset(reason="Lucas: reset the review for this plan")
        self.assertIn("never approves", message)
        state = self.state()
        self.assertEqual((state["status"], state["passes"]), ("reset", 0))
        self.assertNotIn("reviewer_session", state)
        self.assertEqual(state["budget_resets"][0]["reason"], "Lucas: reset the review for this plan")
        self.assertEqual(state["budget_resets"][0]["status"], "breaker")
        self.assertTrue(all(path.exists() for path in old_snapshots))
        self.assertEqual(len(list(self.skill.glob(".state/*/review-before-reset-*.json"))), 1)
        result = self.run_hook(self.event("# Plan\nRevision 3", turn="4"))
        self.assertIn("LGTM", result["reason"])
        self.assertIsNone(self.calls[3][3])
        record = json.loads((self.calls[3][1].parent / "review.json").read_text())
        self.assertEqual((record["budget"], record["pass"]), (2, 1))

    def test_reset_refuses_the_wrong_identity_type(self):
        self.run_hook(self.event())
        with self.assertRaisesRegex(ValueError, "Codex-authored plan here; use --codex-slug"):
            workflow.reset(self.repo, "plan-one", "Lucas asked", self.skill, native=True)
        self.assertEqual(self.state()["status"], "reviewed")
        workflow.reset(self.repo, "plan-one", "Lucas asked", self.skill, native=False)
        self.assertEqual(self.state()["status"], "reset")

    def test_reset_invalidates_stale_approval(self):
        self.run_hook(self.event())
        self.reset()
        self.assertNotIn("approved_plan_sha256", self.state())
        self.results = ["CHANGES NEEDED"]
        result = self.run_hook(self.event(turn="2"))
        self.assertEqual(result["decision"], "block")
        self.assertEqual(len(self.calls), 2)

    def test_reset_refuses_missing_or_other_plans_and_running_reviews(self):
        import fcntl
        with self.assertRaisesRegex(ValueError, "nothing to reset"):
            self.reset()
        self.results = ["LGTM", "LGTM"]
        self.run_hook(self.event())
        self.run_hook(self.event(session="two"))
        with self.assertRaisesRegex(ValueError, "nothing to reset"):
            self.reset(slug="plan-three")
        state_dir = next(path.parent for path in self.skill.glob(".state/*/review.json")
                         if json.loads(path.read_text())["plan_name"] == "plan-one.md")
        with (state_dir / "lock").open("a") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            with self.assertRaisesRegex(ValueError, "running"):
                self.reset()
        self.reset()
        statuses = sorted(json.loads(path.read_text())["status"] for path in self.skill.glob(".state/*/review.json"))
        self.assertEqual(statuses, ["reset", "reviewed"])


if __name__ == "__main__":
    unittest.main()
