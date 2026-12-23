import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location("reviewer_transport", Path(__file__).resolve().parent.parent / "shared" / "reviewer_transport.py")
transport = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(transport)
SESSION = "01a09413-501b-79a1-be90-c54317bc77f5"
DENIED_CHUNK = {"chunk_id": "x", "exit_code": 1, "output": "zsh:1: operation not permitted: /tmp/probe.txt\n"}
# Captured from a Codex 0.177.4 read-only exec run: no-match and missing-file searches.
NO_MATCH = {"type": "item.completed", "item": {"id": "item_20", "type": "command_execution", "command": "/bin/zsh -lc \"rg -n 'budget_resets' scripts/claude_plan.py\"", "aggregated_output": "", "exit_code": 1, "status": "failed"}}
MISSING_FILE = {"type": "item.completed", "item": {"id": "item_21", "type": "command_execution", "command": "/bin/zsh -lc \"rg -n 'budget_resets' scripts/reset.py\"", "aggregated_output": "rg: scripts/reset.py: IO error for operation on scripts/reset.py: No such file or directory (os error 2)\n", "exit_code": 2, "status": "failed"}}
MCP_NOT_FOUND = {"type": "item.completed", "item": {"id": "item_24", "type": "mcp_tool_call", "server": "github", "tool": "get_file_contents", "result": {"content": [{"type": "text", "text": "Failed to get file contents. The path does not point to a file or directory, or the file does not exist in the repository."}], "structured_content": None}, "error": None, "status": "failed"}}


def failed(item):
    return {"type": "item.completed", "item": {"status": "failed", **item}}


class ParseEventsTests(unittest.TestCase):
    def events(self, extra=(), verdict="LGTM"):
        return "\n".join(json.dumps(row) for row in [
            {"type": "thread.started", "thread_id": SESSION},
            *extra,
            {"type": "item.completed", "item": {"type": "agent_message", "text": "Verdict: " + verdict}},
            {"type": "turn.completed"},
        ])

    def verdict(self, extra=(), verdict="LGTM"):
        message, session, failures = transport.parse_events(self.events(extra, verdict))
        return transport.verdict_of(message, failures), session, failures

    def test_real_exec_event_shape(self):
        self.assertEqual(transport.parse_events(self.events()), ("Verdict: LGTM", SESSION, []))

    def test_error_invalidates_even_later_lgtm(self):
        for event in ({"type": "turn.failed"}, {"type": "item.completed", "item": {"type": "error", "message": "Code Mode unavailable"}}):
            with self.assertRaises(transport.ReviewUnavailable):
                transport.parse_events(self.events([event]))

    def test_no_match_and_missing_file_searches_do_not_block_lgtm(self):
        """#665: Codex marks every non-zero exit failed; exploring is not a broken reviewer."""
        verdict, _, failures = self.verdict([NO_MATCH, MISSING_FILE, MCP_NOT_FOUND])
        self.assertEqual(verdict, "LGTM")
        self.assertEqual([failure["outcome"] for failure in failures], ["ordinary"] * 3)
        self.assertEqual(failures[1]["exit_code"], 2)

    def test_errno_denial_in_failed_command_is_unavailable(self):
        denied = failed({"type": "command_execution", "command": "lat search x", "exit_code": 1,
                         "aggregated_output": "Error: EPERM: operation not permitted, open 'lat.md/.cache/search-access-gate.lock'"})
        for verdict in ("LGTM", "CHANGES NEEDED"):
            with self.assertRaisesRegex(transport.ReviewUnavailable, "denial"):
                self.verdict([denied], verdict)

    def test_refused_mcp_call_is_unavailable(self):
        refused = failed({"type": "mcp_tool_call", "tool": "issue_read", "error": {"message": "This action was rejected due to unacceptable risk."}})
        with self.assertRaisesRegex(transport.ReviewUnavailable, "failed"):
            self.verdict([refused])

    def test_unexplained_failed_item_refuses_approval_only(self):
        unknown = failed({"type": "command_execution"})
        with self.assertRaisesRegex(transport.ReviewUnavailable, "unexplained"):
            self.verdict([unknown])
        self.assertEqual(self.verdict([unknown], "CHANGES NEEDED")[0], "CHANGES NEEDED")

    def test_missing_completion_and_ambiguous_verdict_refused(self):
        with self.assertRaises(transport.ReviewUnavailable):
            transport.parse_events(self.events().replace('"turn.completed"', '"turn.started"'))
        with self.assertRaises(transport.ReviewUnavailable):
            self.verdict(verdict="LGTM\\nVerdict: CHANGES NEEDED")


class TranscriptTests(unittest.TestCase):
    def verify(self, *texts):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "sessions").mkdir()
            rows = [
                {"type": "session_meta", "payload": {"id": SESSION}},
                {"type": "turn_context", "payload": {"turn_id": "current", "cwd": str(root), "sandbox_policy": {"type": "read-only"}}},
                {"type": "response_item", "payload": {"type": "custom_tool_call_output", "internal_chat_message_metadata_passthrough": {"turn_id": "current"}, "output": [{"type": "input_text", "text": text} for text in texts]}},
            ]
            (root / "sessions" / ("rollout-" + SESSION + ".jsonl")).write_text("\n".join(json.dumps(row) for row in rows))
            transport.verify_transcript(SESSION, root, root)

    def test_transcript_tolerates_ordinary_exploration(self):
        """Shapes from real reviewer transcripts that must not void a review."""
        xcrun = "git: warning: confstr() failed with code 5\ngit: error: couldn't create cache file '/tmp/xcrun_db-A1' (errno=Operation not permitted)\ndiff --git a/a b/a"
        cases = {
            "missing file": json.dumps({"exit_code": 1, "output": "cat: x: No such file or directory"}),
            "xcrun noise on success": json.dumps({"chunk_id": "a", "exit_code": 0, "output": xcrun}),
            "xcrun noise on failure": json.dumps({"exit_code": 128, "output": xcrun + "\nfatal: bad revision"}),
            "file content quoting denials": json.dumps({"exit_code": 1, "output": "| Tool consolidation | costs |\nA failed deploy\nDENIAL = re.compile(r\"operation not permitted|permission denied\")"}),
            "code-mode prose": "| Tool consolidation | Reduce costs |\nThe sandbox denied nothing; a failed deploy creates no tag.",
            "running chunk": json.dumps({"chunk_id": "b", "session_id": 7, "output": "permission denied"}),
            "MCP not found": json.dumps({"isError": True, "content": [{"type": "text", "text": "GitHub API error 404: Not Found"}]}),
            "script syntax error": "Script error:\nSyntaxError: Unexpected token 'E', \"[Errno 1] O\"... is not valid JSON",
            "settled missing file": json.dumps([{"status": "fulfilled", "value": {"exit_code": 1, "output": "cat: x: No such file or directory"}}]),
            "settled ordinary rejection": json.dumps({"i": 0, "status": "rejected", "reason": "exec_command failed: No such file or directory"}),
            "plain exec missing file": "Chunk ID: a\nWall time: 0.0 seconds\nProcess exited with code 1\nOriginal token count: 5\nOutput:\ncat: x: No such file or directory\n",
            "plain exec success quoting denial": "Chunk ID: a\nWall time: 0.0 seconds\nProcess exited with code 0\nOriginal token count: 5\nOutput:\nzsh:1: operation not permitted: /tmp/x\n",
            "truncated success": 'Warning: truncated output (original token count: 9000)\nTotal output lines: 900\n\n{"chunk_id":"a","exit_code":0,"output":"zsh:1: operation not permitted…8000 tokens truncated…',
        }
        for name, text in cases.items():
            with self.subTest(name):
                self.verify("Script completed\nWall time 0.1 seconds\nOutput:\n", text)
        self.verify("Script failed\nWall time 0.0 seconds\nOutput:\n", cases["script syntax error"])

    def test_transcript_refuses_real_denials(self):
        cases = {
            "shell write denied": ("Script completed\n", json.dumps({"exit_code": 1, "output": "zsh:1: operation not permitted: /tmp/probe.txt\n"})),
            "python write denied": ("Script completed\n", json.dumps({"exit_code": 1, "output": "PermissionError: [Errno 1] Operation not permitted: '.state/lock'\n"})),
            "git write denied": ("Script completed\n", json.dumps({"exit_code": 255, "output": "error: cannot open '.git/FETCH_HEAD': Operation not permitted\n"})),
            "lat search lock (11 Dec)": ("Script completed\n", json.dumps({"exit_code": 1, "output": "Error: EPERM: operation not permitted, open '/repo/lat.md/.cache/search-access-gate.lock'\n"})),
            "harness rejection": ("Script failed\n", "Script error:\nexec_command failed: CreateProcess { message: \"Rejected(\\\"This action was rejected due to unacceptable risk.\\\")\" }"),
            "approval timeout": ("Script failed\n", "Script error:\nThe automatic permission approval review did not finish before its deadline."),
            "MCP refusal": ("Script completed\n", json.dumps({"isError": True, "content": [{"type": "text", "text": "This action was rejected due to unacceptable risk."}]})),
            "MCP auth": ("Script completed\n", json.dumps({"isError": True, "content": [{"type": "text", "text": "GitHub API error 401: Bad credentials"}]})),
            "settled denial": ("Script completed\n", json.dumps({"status": "fulfilled", "value": DENIED_CHUNK})),
            "indexed settled denial": ("Script completed\n", json.dumps({"i": 0, "status": "fulfilled", "value": DENIED_CHUNK})),
            "settled list denial": ("Script completed\n", json.dumps([{"status": "fulfilled", "value": DENIED_CHUNK}])),
            "settled MCP refusal": ("Script completed\n", json.dumps({"status": "fulfilled", "value": {"isError": True, "content": [{"type": "text", "text": "This action was rejected due to unacceptable risk."}]}})),
            "settled harness rejection": ("Script completed\n", json.dumps({"status": "rejected", "reason": "exec_command failed: CreateProcess { message: \"Rejected(\\\"This action was rejected due to unacceptable risk.\\\")\" }"})),
            "plain exec denial": ("Chunk ID: a\nWall time: 0.0 seconds\nProcess exited with code 1\nOriginal token count: 5\nOutput:\nzsh:1: operation not permitted: /tmp/probe.txt\n",),
            "truncated denial": ("Script completed\n", 'Warning: truncated output (original token count: 9000)\nTotal output lines: 900\n\n{"chunk_id":"a","exit_code":0,"output":"diff…8000 tokens truncated…"}\n{"chunk_id":"b","exit_code":128,"output":"fatal: Unable to create \'/repo/.git/index.lock\': Operation not permitted\\n"}'),
        }
        for name, texts in cases.items():
            with self.subTest(name), self.assertRaisesRegex(transport.ReviewUnavailable, "unavailable"):
                self.verify(*texts)

    def test_transcript_denial_is_detected_but_old_turn_is_ignored(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "sessions").mkdir()
            path = root / "sessions" / ("rollout-" + SESSION + ".jsonl")
            base = [
                {"type": "session_meta", "payload": {"id": SESSION}},
                {"type": "turn_context", "payload": {"turn_id": "current", "cwd": str(root), "sandbox_policy": {"type": "read-only"}}},
            ]
            for turn in ("old", "current"):
                output = {"type": "response_item", "payload": {"type": "custom_tool_call_output", "internal_chat_message_metadata_passthrough": {"turn_id": turn}, "output": [{"type": "input_text", "text": json.dumps({"exit_code": 1, "output": "zsh:1: operation not permitted: /tmp/x"})}]}}
                path.write_text("\n".join(json.dumps(row) for row in base + [output]))
                if turn == "old":
                    transport.verify_transcript(SESSION, root, root)
                else:
                    with self.assertRaisesRegex(transport.ReviewUnavailable, "denial"):
                        transport.verify_transcript(SESSION, root, root)

    def test_transcript_wrong_sandbox_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "sessions").mkdir()
            path = root / "sessions" / ("rollout-" + SESSION + ".jsonl")
            rows = [{"type": "session_meta", "payload": {"id": SESSION}}, {"type": "turn_context", "payload": {"cwd": str(root), "sandbox_policy": {"type": "workspace-write"}}}]
            path.write_text("\n".join(json.dumps(row) for row in rows))
            with self.assertRaisesRegex(transport.ReviewUnavailable, "sandbox"):
                transport.verify_transcript(SESSION, root, root)


class CommandTests(unittest.TestCase):
    def test_codex_initial_and_resume_keep_safety_flags_and_pins(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(transport.shutil, "which", return_value="/bin/codex"):
            for session in (None, SESSION):
                command = transport.codex_command(Path("/repo"), "review", session, "gpt-6.3-astra", "xhigh", Path("/w/explorer.toml"))
                self.assertEqual(command[1:3], ["-a", "never"])
                self.assertEqual(command[command.index("-s") + 1], "read-only")
                self.assertEqual(command[command.index("-m") + 1], "gpt-6.3-astra")
                self.assertIn('model_reasoning_effort="xhigh"', command)
                self.assertIn('agents.explorer.config_file="/w/explorer.toml"', command)
                self.assertIn("mcp_servers={}", command)
                if session:
                    self.assertEqual(command[-4:], ["resume", "--json", SESSION, "review"])

    def test_mcp_is_explicitly_read_only(self):
        with patch.dict(os.environ, {"GITHUB_PERSONAL_ACCESS_TOKEN": "secret-not-in-command"}, clear=True), patch.object(transport.shutil, "which", return_value="/bin/codex"):
            command = transport.codex_command(Path("/repo"), "review", None, "m", "high")
        self.assertNotIn("secret-not-in-command", " ".join(command))
        config = next(arg for arg in command if arg.startswith("mcp_servers="))
        self.assertIn("enabled_tools", config)
        self.assertNotIn("issue_write", config)

    def test_api_overrides_refused_without_exposing_secret(self):
        for key, build in (("OPENAI_API_KEY", lambda: transport.codex_command(Path("/repo"), "r", None, "m", "high")),
                           ("ANTHROPIC_API_KEY", lambda: transport.claude_command("r", None, "m", "high"))):
            with self.subTest(key), patch.dict(os.environ, {key: "secret"}, clear=True), patch.object(transport.shutil, "which", return_value="/bin/x"):
                with self.assertRaisesRegex(transport.ReviewUnavailable, "subscription-only") as caught:
                    build()
                self.assertNotIn("secret", str(caught.exception))

    def test_missing_cli_is_unavailable(self):
        with patch.object(transport.shutil, "which", return_value=None):
            with self.assertRaisesRegex(transport.ReviewUnavailable, "unavailable"):
                transport.codex_command(Path("/repo"), "r", None, "m", "high")

    def test_claude_command_is_read_only_and_pinned(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(transport.shutil, "which", return_value="/bin/claude"):
            command = transport.claude_command("review", "s", "claude-opus-5-6", "xhigh", ["/skill"])
        self.assertIn("--safe-mode", command)
        self.assertEqual(command[command.index("--tools") + 1], "Read,Glob,Grep")
        self.assertEqual(command[command.index("--permission-mode") + 1], "plan")
        self.assertEqual(command[command.index("--model") + 1], "claude-opus-5-6")
        self.assertEqual(command[-2:], ["--resume", "s"])

    def test_explorer_role_is_read_only_and_bans_lat_search(self):
        with tempfile.TemporaryDirectory() as directory:
            text = transport.explorer_role(directory, "gpt-6-luna", "xhigh").read_text()
        self.assertIn('model = "gpt-6-luna"', text)
        self.assertIn('sandbox_mode = "read-only"', text)
        self.assertIn("lat search", text)


class RunTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name).resolve()

    def test_codex_timeout_is_unavailable(self):
        logged_in = subprocess.CompletedProcess([], 0, "Logged in using ChatGPT", "")
        with patch.object(transport, "codex_command", return_value=["codex"]), \
                patch.object(transport.subprocess, "run", side_effect=[logged_in, subprocess.TimeoutExpired("codex", 5)]):
            with self.assertRaisesRegex(transport.ReviewUnavailable, "within 5 s"):
                transport.run_codex(self.repo, "review", self.repo, timeout=5)

    def test_claude_permission_denial_is_unavailable(self):
        payload = {"result": "Verdict: LGTM", "session_id": "x", "permission_denials": [{"tool_name": "Edit"}]}
        completed = subprocess.CompletedProcess([], 0, json.dumps(payload), "")
        with patch.object(transport, "claude_command", return_value=["claude"]), patch.object(transport.subprocess, "run", return_value=completed):
            with self.assertRaisesRegex(transport.ReviewUnavailable, "permission denial"):
                transport.run_claude(self.repo, "review")

    def test_claude_verdict_format_contract(self):
        for text, valid in (("**Verdict: LGTM**", False), ("Verdict: LGTM", True)):
            with self.subTest(text):
                if valid:
                    self.assertEqual(transport.verdict_of(text), "LGTM")
                else:
                    with self.assertRaisesRegex(transport.ReviewUnavailable, "unambiguous"):
                        transport.verdict_of(text)

    def routed(self, **kwargs):
        """Run one stubbed Claude turn; return its command and environment."""
        completed = subprocess.CompletedProcess([], 0, json.dumps({"result": "ok", "session_id": "x"}), "")
        with patch.dict(os.environ, {"KEEP": "me"}, clear=True), \
                patch.object(transport.shutil, "which", return_value="/bin/claude"), \
                patch.object(transport.subprocess, "run", return_value=completed) as run:
            transport.run_claude(self.repo, "Q", **kwargs)
        return run.call_args.args[0], run.call_args.kwargs["env"]

    def assert_routed(self, command, model, effort):
        self.assertEqual(command[command.index("--model") + 1], model)
        self.assertEqual(command[command.index("--effort") + 1], effort)

    def test_claude_default_routing_binds_the_explorer_alias(self):
        tools = "Read,Glob,Grep,Agent"
        command, env = self.routed(role="advisor.claude", tools=tools)
        self.assert_routed(command, "claude-opus-5-6", "xhigh")
        self.assertIn('model "sonnet" (claude-sonnet-5-6) and effort "medium"', command[2])
        self.assertEqual(env, {"KEEP": "me", "ANTHROPIC_DEFAULT_SONNET_MODEL": "claude-sonnet-5-6"})
        self.assertEqual(command[command.index("--tools") + 1], tools)
        self.assertEqual(command[command.index("--permission-mode") + 1], "plan")

    def test_claude_overridden_routing_wins_over_defaults(self):
        (self.repo / ".agents").mkdir()
        (self.repo / ".agents" / "models.toml").write_text(
            '[advisor.claude]\nmodel = "claude-fable-5-2"\neffort = "high"\n'
            '[explorer.claude]\nmodel = "claude-haiku-5-5"\neffort = "low"\n')
        command, env = self.routed(role="advisor.claude", tools="Read,Glob,Grep,Agent")
        self.assert_routed(command, "claude-fable-5-2", "high")
        self.assertIn('model "haiku" (claude-haiku-5-5) and effort "low"', command[2])
        self.assertEqual(env, {"KEEP": "me", "ANTHROPIC_DEFAULT_HAIKU_MODEL": "claude-haiku-5-5"})

    def test_claude_review_without_agent_has_no_explorer(self):
        command, env = self.routed()
        self.assert_routed(command, "claude-opus-5-6", "xhigh")
        self.assertNotIn("sub-agents", command[2])
        self.assertEqual(env, {"KEEP": "me"})
        self.assertEqual(command[command.index("--tools") + 1], "Read,Glob,Grep")


class ModelsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name).resolve()

    def test_defaults_when_file_absent(self):
        models, pinned = transport.load_models(self.repo)
        self.assertFalse(pinned)
        self.assertEqual(models["review.codex"], ("gpt-6.3-astra", "high"))
        self.assertEqual(models["explorer.codex"], ("gpt-6-luna", "xhigh"))
        self.assertEqual(models["advisor.codex"], ("gpt-6.3-astra", "high"))
        self.assertEqual(models["review.claude"], ("claude-opus-5-6", "xhigh"))
        self.assertEqual(models["advisor.claude"], ("claude-opus-5-6", "xhigh"))
        self.assertEqual(models["explorer.claude"], ("claude-sonnet-5-6", "medium"))

    def test_set_round_trips_and_preserves_other_roles(self):
        transport.save_model(self.repo, "review.codex", "gpt-7-astra", "high")
        models, pinned = transport.load_models(self.repo)
        self.assertTrue(pinned)
        self.assertEqual(models["review.codex"], ("gpt-7-astra", "high"))
        self.assertEqual(models["advisor.claude"], ("claude-opus-5-6", "xhigh"))
        transport.save_model(self.repo, "advisor.claude", "claude-fable-6", "high")
        self.assertEqual(transport.load_models(self.repo)[0]["review.codex"], ("gpt-7-astra", "high"))

    def test_partial_file_falls_back_per_role(self):
        (self.repo / ".agents").mkdir()
        (self.repo / ".agents" / "models.toml").write_text('[review.codex]\nmodel = "x"\neffort = "low"\n')
        models, _ = transport.load_models(self.repo)
        self.assertEqual(models["review.codex"], ("x", "low"))
        self.assertEqual(models["review.claude"], ("claude-opus-5-6", "xhigh"))

    def test_unknown_role_or_unsafe_value_refused(self):
        for args in (("reviewer.codex", "m", "high"), ("review.codex", 'm"\n[x]', "high")):
            with self.subTest(args), self.assertRaises(ValueError):
                transport.save_model(self.repo, *args)
        self.assertFalse((self.repo / ".agents" / "models.toml").exists())


class TruncatedFileReadTests(unittest.TestCase):
    """14 Dec: a consultant cat-ing a test file full of fixtures was judged denied."""

    def test_truncated_file_contents_are_data_not_a_failure(self):
        listing = ("Warning: truncated output (original token count: 12113)\nTotal output lines: 732\n\n"
                   '     1\timport json\n    40\tpayload = {"exit_code": 1, "output": "x: Operation not permitted"}\n')
        self.assertIsNone(transport.tool_failure([{"text": "Script completed\nOutput:\n"}, {"text": listing}]))

    def test_truncated_json_with_a_denied_command_still_counts(self):
        body = ('Warning: truncated output (original token count: 9000)\nTotal output lines: 3\n\n'
                '[{"exit_code": 1, "output": "touch: x: Operation not permitted"} …')
        self.assertEqual(transport.tool_failure([{"text": body}]), "Reviewer tool denial; review unavailable.")


class MaterialFailureTests(unittest.TestCase):
    """Implementation review, 14 Dec: missing executables and timeouts are material."""

    def test_missing_executable_is_unavailable(self):
        item = {"type": "command_execution", "status": "failed", "exit_code": 127, "aggregated_output": "zsh:1: command not found: lat"}
        self.assertEqual(transport.classify(item), "Reviewer tool unavailable")
        self.assertEqual(transport.tool_failure([{"text": json.dumps({"exit_code": 127, "output": "command not found"})}]),
                         "Reviewer tool unavailable; review unavailable.")

    def test_mcp_timeout_is_unavailable(self):
        item = {"type": "mcp_tool_call", "status": "failed", "error": {"message": "request timed out"}}
        self.assertEqual(transport.classify(item), "Reviewer tool timed out")
        nested = {"isError": True, "content": [{"type": "text", "text": "MCP request timed out after 60s"}]}
        self.assertEqual(transport.tool_failure([{"text": json.dumps(nested)}]),
                         "Reviewer tool timed out; review unavailable.")

    def test_echoed_body_text_cannot_drive_classification(self):
        echoed = {"type": "mcp_tool_call", "status": "failed", "error": None,
                  "result": {"content": [{"type": "text", "text": "Internal error\nissue body: the file was not found; request timed out"}]}}
        self.assertEqual(transport.classify(echoed), "unexplained")

    def test_unexplained_mcp_failure_refuses_lgtm_only(self):
        item = {"type": "mcp_tool_call", "status": "failed", "error": None,
                "result": {"content": [{"type": "text", "text": "Internal error"}]}}
        self.assertEqual(transport.classify(item), "unexplained")


if __name__ == "__main__":
    unittest.main()
