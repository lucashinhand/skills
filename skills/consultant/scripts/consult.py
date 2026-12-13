#!/usr/bin/env python3
"""Ask the other vendor's model for an outside opinion on this session's question.

Claude authors consult Codex and Codex authors consult Claude, each read-only with
its own explorers. The consultant reads the author's conversation, condensed to
messages and tool calls with every tool output dropped, so no brief is needed.
"""
import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
import sys
import uuid

import reviewer_transport as transport

SKILL = Path(__file__).resolve().parent.parent
TRANSCRIPT_CHARS = 60_000
INPUT_CHARS = 300
# Codex has no native /advisor, so its in-house fallback is a pinned subagent.
FALLBACK = {"claude": "Use /advisor instead.",
            "codex": "Codex has no native /advisor: spawn one read-only advisor subagent on the "
                     "advisor.codex pin in .agents/models.toml with the same question, or proceed on your own judgement."}


def author_harness():
    # A Codex process started from Claude inherits CLAUDE_CODE_*, so Codex goes first.
    if os.environ.get("CODEX_THREAD_ID"):
        return "codex"
    if os.environ.get("CLAUDE_CODE_SESSION_ID"):
        return "claude"
    return None


def transcript_path(author):
    if author == "codex":
        pattern, root = f"rollout-*-{os.environ['CODEX_THREAD_ID']}.jsonl", Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")) / "sessions"
    else:
        pattern, root = f"{os.environ['CLAUDE_CODE_SESSION_ID']}.jsonl", Path.home() / ".claude" / "projects"
    matches = list(root.glob(f"**/{pattern}"))
    return matches[0] if len(matches) == 1 else None


def tool_call(name, arguments):
    text = arguments if isinstance(arguments, str) else json.dumps(arguments)
    return f"[tool call {name}: {text[:INPUT_CHARS]}]"


def condense_claude(rows):
    for row in rows:
        if row.get("type") not in ("user", "assistant") or row.get("isSidechain"):
            continue
        content = (row.get("message") or {}).get("content")
        parts = [{"type": "text", "text": content}] if isinstance(content, str) else content or []
        lines = [part["text"] if part.get("type") == "text" else tool_call(part.get("name"), part.get("input"))
                 for part in parts if part.get("type") in ("text", "tool_use")]
        if lines:
            yield f"{row['type'].upper()}: " + "\n".join(lines)


def condense_codex(rows):
    for row in rows:
        payload = row.get("payload") or {}
        if row.get("type") != "response_item":
            continue
        if payload.get("type") == "message" and payload.get("role") in ("user", "assistant"):
            text = "\n".join(part.get("text", "") for part in payload.get("content") or [] if part.get("type") in ("input_text", "output_text"))
            if text.strip():
                yield f"{payload['role'].upper()}: {text}"
        elif payload.get("type") in ("custom_tool_call", "function_call"):
            yield "ASSISTANT: " + tool_call(payload.get("name"), payload.get("input") or payload.get("arguments"))


def condensed_conversation(author, path):
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    text = "\n\n".join((condense_codex if author == "codex" else condense_claude)(rows))
    # The latest turns matter most; keep the tail when a long session overflows.
    return text if len(text) <= TRANSCRIPT_CHARS else "[earlier conversation omitted]\n" + text[-TRANSCRIPT_CHARS:]


def consult(question, brief=None, session=None, author=None, cwd=".", run_codex=None, run_claude=None):
    author = author or author_harness()
    if author not in ("claude", "codex"):
        return {"status": "unavailable", "reason": "Cannot tell whether this is a Claude or Codex session; pass --author.", "fallback": FALLBACK["claude"]}
    repo = transport.repository_root(cwd)
    workdir = SKILL / ".state" / f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:8]}"
    workdir.mkdir(parents=True)
    sections = [f"# Question\n\n{question}"]
    if brief:
        sections.append(f"# Brief\n\n{Path(brief).read_text(encoding='utf-8')}")
    path = transcript_path(author)
    if path:
        sections.append(f"# The author's conversation so far (tool outputs omitted)\n\n{condensed_conversation(author, path)}")
    elif not brief:
        return {"status": "unavailable", "reason": "This session's transcript was not found; pass --brief.", "fallback": FALLBACK[author]}
    context = workdir / "context.md"
    context.write_text("\n\n".join(sections) + "\n", encoding="utf-8")
    consultant = "claude" if author == "codex" else "codex"
    model, effort = transport.load_models(repo)[0][f"advisor.{consultant}"]
    prompt = (f"You are an external consultant engaged by the {author.title()} agent working in this repository. "
              f"Read {context} in full: the question first, then the author's conversation. Give your own "
              "recommendation with reasons, the risks or alternatives the author may be missing, and what you "
              "would check before deciding. Ground claims in file:line or the source you read. This is advice "
              "only: the author decides and nothing you say approves anything. Read-only: edit nothing.")
    try:
        if consultant == "codex":
            answer, thread, _ = (run_codex or transport.run_codex)(repo, prompt, workdir, session, role="advisor.codex", timeout=900)
        else:
            answer, thread = (run_claude or transport.run_claude)(repo, prompt, session, "advisor.claude", [workdir],
                                                                  tools="Read,Glob,Grep,Agent", timeout=900)
    except (RuntimeError, ValueError, OSError) as error:
        return {"status": "unavailable", "reason": str(error), "fallback": FALLBACK[author], "evidence": str(workdir)}
    answer_path = workdir / "answer.md"
    answer_path.write_text(answer + "\n", encoding="utf-8")
    return {"status": "consulted", "consultant": f"{consultant} {model}/{effort}", "session_id": thread,
            "answer_path": str(answer_path), "answer": answer}


if __name__ == "__main__":
    if sys.argv[1:2] == ["models"]:
        transport.models_main(sys.argv[2:])
        raise SystemExit
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--question", required=True, help="the decision or problem, in one or two sentences")
    parser.add_argument("--brief", type=Path, help="optional focused brief; the conversation is attached anyway")
    parser.add_argument("--resume", help="session_id from an earlier consultation, for a follow-up")
    parser.add_argument("--author", choices=("claude", "codex"), help="override harness detection")
    args = parser.parse_args()
    print(json.dumps(consult(args.question, args.brief, args.resume, args.author), indent=2))
