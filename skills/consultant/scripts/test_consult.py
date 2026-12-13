import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

import consult
import reviewer_transport as transport


class ConsultTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.repo = self.root / "repo"
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        environment = mock.patch.dict(os.environ, {}, clear=False)
        environment.start()
        self.addCleanup(environment.stop)
        for key in ("CODEX_THREAD_ID", "CLAUDE_CODE_SESSION_ID", "CODEX_HOME"):
            os.environ.pop(key, None)
        skill = mock.patch.object(consult, "SKILL", self.root / "skill")
        skill.start()
        self.addCleanup(skill.stop)
        home = mock.patch.object(consult.Path, "home", return_value=self.root / "home")
        home.start()
        self.addCleanup(home.stop)
        self.calls = []

    def claude_transcript(self, session="claude-session"):
        os.environ["CLAUDE_CODE_SESSION_ID"] = session
        path = self.root / "home" / ".claude" / "projects" / "-repo" / f"{session}.jsonl"
        path.parent.mkdir(parents=True)
        rows = [
            {"type": "user", "message": {"content": "Should reviews block approval?"}},
            {"type": "assistant", "message": {"content": [{"type": "thinking", "thinking": "private"},
                                                          {"type": "tool_use", "name": "Bash", "input": {"command": "cat secrets.txt"}}]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "content": "TOKEN=do-not-send"}]}},
            {"type": "assistant", "message": {"content": [{"type": "text", "text": "Two options: gate or evidence."}]}},
        ]
        path.write_text("\n".join(json.dumps(row) for row in rows))

    def codex(self, repo, prompt, workdir, session, role, timeout):
        self.calls.append(("codex", prompt, workdir, session, role))
        return "Recommendation: evidence, not gates.", "codex-thread", []

    def claude(self, repo, prompt, session, role, add_dirs, tools, timeout):
        self.calls.append(("claude", prompt, add_dirs, session, role, tools))
        return "Recommendation from Claude.", "claude-thread"

    def run_consult(self, **kwargs):
        return consult.consult("Gate or evidence?", cwd=self.repo, run_codex=self.codex, run_claude=self.claude, **kwargs)

    def test_claude_session_consults_codex_with_condensed_conversation(self):
        self.claude_transcript()
        result = self.run_consult()
        self.assertEqual(result["status"], "consulted")
        self.assertEqual(result["consultant"], "codex gpt-6.3-astra/xhigh")
        self.assertEqual(self.calls[0][4], "advisor.codex")
        context = (self.calls[0][2] / "context.md").read_text()
        self.assertTrue(context.startswith("# Question\n\nGate or evidence?"))
        self.assertIn("USER: Should reviews block approval?", context)
        self.assertIn("[tool call Bash:", context)
        self.assertIn("Two options: gate or evidence.", context)
        self.assertNotIn("do-not-send", context)
        self.assertNotIn("private", context)
        self.assertEqual(Path(result["answer_path"]).read_text(), "Recommendation: evidence, not gates.\n")

    def test_codex_session_consults_claude_even_with_inherited_claude_env(self):
        self.claude_transcript()
        os.environ["CODEX_THREAD_ID"] = "thread-1"
        rollout = self.root / "codex" / "sessions" / "2026" / "rollout-2026-thread-1.jsonl"
        rollout.parent.mkdir(parents=True)
        os.environ["CODEX_HOME"] = str(self.root / "codex")
        rows = [
            {"type": "response_item", "payload": {"type": "message", "role": "developer", "content": [{"type": "input_text", "text": "system rules"}]}},
            {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "Fix the hook."}]}},
            {"type": "response_item", "payload": {"type": "custom_tool_call", "name": "exec", "input": "rg hook"}},
            {"type": "response_item", "payload": {"type": "custom_tool_call_output", "output": "SECRET=no"}},
        ]
        rollout.write_text("\n".join(json.dumps(row) for row in rows))
        result = self.run_consult()
        self.assertEqual(result["consultant"], "claude claude-fable-5-2/high")
        self.assertEqual(self.calls[0][4:], ("advisor.claude", "Read,Glob,Grep,Agent"))
        context = (self.calls[0][2][0] / "context.md").read_text()
        self.assertIn("USER: Fix the hook.", context)
        self.assertIn("[tool call exec: rg hook]", context)
        self.assertNotIn("SECRET", context)
        self.assertNotIn("system rules", context)

    def test_unavailable_recommends_advisor(self):
        self.claude_transcript()
        def broken(*args, **kwargs):
            raise transport.ReviewUnavailable("Codex CLI unavailable; no fallback used.")
        result = consult.consult("Q?", cwd=self.repo, run_codex=broken)
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["fallback"], "Use /advisor instead.")

    def test_codex_fallback_is_not_the_claude_only_advisor(self):
        os.environ["CODEX_THREAD_ID"] = "thread-1"
        def broken(*args, **kwargs):
            raise transport.ReviewUnavailable("Claude CLI unavailable.")
        brief = self.root / "brief.md"
        brief.write_text("Context.")
        result = consult.consult("Q?", brief=brief, cwd=self.repo, run_claude=broken)
        self.assertIn("Codex has no native /advisor", result["fallback"])
        self.assertIn("advisor.codex", result["fallback"])

    def test_no_transcript_needs_a_brief(self):
        os.environ["CLAUDE_CODE_SESSION_ID"] = "missing"
        self.assertIn("--brief", self.run_consult()["reason"])
        brief = self.root / "brief.md"
        brief.write_text("Narrow question context.")
        self.assertEqual(self.run_consult(brief=brief)["status"], "consulted")
        self.assertIn("Narrow question context.", (self.calls[0][2] / "context.md").read_text())

    def test_unknown_harness_is_unavailable(self):
        self.assertEqual(self.run_consult()["status"], "unavailable")
        self.assertEqual(self.calls, [])

    def test_follow_up_resumes_the_consultant(self):
        self.claude_transcript()
        self.run_consult(session="codex-thread")
        self.assertEqual(self.calls[0][3], "codex-thread")

    def test_long_conversation_keeps_the_latest_turns(self):
        path = self.root / "t.jsonl"
        rows = [{"type": "user", "message": {"content": f"message {n} " + "x" * 500}} for n in range(300)]
        path.write_text("\n".join(json.dumps(row) for row in rows))
        text = consult.condensed_conversation("claude", path)
        self.assertTrue(text.startswith("[earlier conversation omitted]"))
        self.assertIn("message 299", text)
        self.assertLessEqual(len(text), consult.TRANSCRIPT_CHARS + 40)


if __name__ == "__main__":
    unittest.main()
