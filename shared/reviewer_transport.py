#!/usr/bin/env python3
"""Subscription-only reviewer transports and model pins for the review skills.

Single source: shared/reviewer_transport.py in lucashinhand/skills. Each skill
carries a synced copy so it installs on its own. Edit the source and run
scripts/sync_shared.py; never edit a copy.
"""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tomllib

DEFAULT_MODELS = {
    "review.codex": ("gpt-6.3-astra", "high"),
    "review.claude": ("claude-opus-5-6", "xhigh"),
    "explorer.codex": ("gpt-6-luna", "xhigh"),
    "explorer.claude": ("claude-sonnet-5-6", "medium"),
    "advisor.codex": ("gpt-6.3-astra", "high"),
    "advisor.claude": ("claude-opus-5-6", "xhigh"),
}
MODELS_FILE = Path(".agents") / "models.toml"
DEFAULTS_NOTE = "Using default reviewer models; ask to pin them in .agents/models.toml."
SAFE_VALUE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
# A hook times out at 600 s and a timed-out PreToolUse falls through to approval,
# so one reviewer attempt must finish well inside it.
ATTEMPT_SECONDS = 480

LAT_RULE = ("Read-only review: do not run `lat search` (it writes a lock the sandbox refuses); "
            "use `lat locate`, `lat section` or `rg` over `lat.md/`.")
EXPLORER_RULE = ("For broad repository sweeps, spawn `explorer` sub-agents; verify anything they "
                 "report against the primary source before relying on it.")


class ReviewUnavailable(RuntimeError):
    """The reviewer could not do its job; never an approval."""


def repository_root(directory):
    result = subprocess.run(["git", "-C", str(directory), "rev-parse", "--show-toplevel"],
                            capture_output=True, encoding="utf-8")
    if result.returncode or not result.stdout.strip():
        raise ValueError(f"{directory} is not inside a Git checkout; review needs a repository root.")
    return Path(result.stdout.strip()).resolve()


def load_models(repo):
    """Return ({role: (model, effort)}, pinned) from the repository's models file."""
    path = Path(repo) / MODELS_FILE
    models = dict(DEFAULT_MODELS)
    if not path.is_file():
        return models, False
    for group, roles in tomllib.loads(path.read_text(encoding="utf-8")).items():
        for name, entry in roles.items():
            models[f"{group}.{name}"] = (entry["model"], entry["effort"])
    return models, True


def save_model(repo, role, model, effort):
    if role not in DEFAULT_MODELS:
        raise ValueError(f"Unknown role {role}; expected one of {', '.join(DEFAULT_MODELS)}.")
    if not (SAFE_VALUE.fullmatch(model) and SAFE_VALUE.fullmatch(effort)):
        raise ValueError("Model and effort must be plain identifiers.")
    models, _ = load_models(repo)
    models[role] = (model, effort)
    lines = ["# Model and effort pins for the review and consultant skills."]
    for name, (pinned_model, pinned_effort) in models.items():
        lines += ["", f"[{name}]", f'model = "{pinned_model}"', f'effort = "{pinned_effort}"']
    path = Path(repo) / MODELS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
    temporary.replace(path)
    return models


def models_main(argv, cwd="."):
    """`models show` or `models set <role> <model> <effort>` for the repository at cwd."""
    repo = repository_root(cwd)
    if argv[:1] == ["set"] and len(argv) == 4:
        save_model(repo, *argv[1:])
    elif argv != ["show"]:
        raise SystemExit("usage: models show | models set <role> <model> <effort>")
    models, pinned = load_models(repo)
    print(json.dumps({"file": str(repo / MODELS_FILE), "pinned": pinned,
                      "roles": {role: {"model": model, "effort": effort} for role, (model, effort) in models.items()}}, indent=2))


# A denied or disabled tool means the reviewer could not do its job. An ordinary
# non-zero exit does not: exploring a repository legitimately cats a file that is
# not there or runs a search that matches nothing. Tool output also carries whole
# files that mention denials, so it is searched only once the command itself
# failed, and successful output is never searched.
#
# Refusals and auth failures lead a code-mode script error or MCP error; other
# errors (a missing path, an unknown issue) are ordinary exploration.
REFUSAL = re.compile(r"rejected|not permitted|permission denied|sandbox denied|approval review|cancelled|unauthori[sz]ed|forbidden|bad credentials|\b40[13]\b", re.I)
# A denied command reports errno-style (`zsh:1: operation not permitted: <path>`,
# `[Errno 1] Operation not permitted`), unlike prose quoting the phrase.
ERRNO_DENIAL = re.compile(r"(?:: |\] )(?:operation not permitted|permission denied|read-only file system)\b", re.I)


# exec_command called outside code mode returns a text header, not a JSON chunk.
PLAIN_EXEC = re.compile(r"^Process exited with code (\d+)$.*?^Output:\n(.*)", re.M | re.S)
TRUNCATED_FAILURE = re.compile(r'"exit_code":\s*[1-9]')
MISSING_EXECUTABLE = (126, 127)
TIMED_OUT = re.compile(r"timed? ?out|deadline exceeded", re.I)
NOT_FOUND = re.compile(r"not found|does not exist|no such|\b404\b", re.I)


def first_line(text):
    return text.strip().split("\n", 1)[0]


def parsed(text):
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        pass
    plain = PLAIN_EXEC.search(text)
    if plain:
        return {"exit_code": int(plain.group(1)), "output": plain.group(2)}
    # Outer truncation elides the middle of the JSON, so it no longer parses. Only
    # a JSON body counts: a truncated file read may quote exit codes as content.
    body = text.partition("\n\n")[2].lstrip()
    if text.startswith("Warning: truncated output") and body.startswith(("{", "[")) and TRUNCATED_FAILURE.search(body):
        return {"exit_code": 1, "output": body}
    return None


def results(value):
    # Code-mode scripts may wrap chunks, e.g. Promise.allSettled's {status, value}.
    if isinstance(value, dict):
        yield value
        value = list(value.values())
    if isinstance(value, list):
        for item in value:
            yield from results(item)


def tool_failure(blocks):
    texts = [str(block.get("text", "")) for block in blocks]
    script_error = next((text for text in texts if text.startswith("Script error:")), "")
    refused_script = texts and texts[0].startswith("Script failed") and REFUSAL.search(first_line(script_error.removeprefix("Script error:")))
    if refused_script:
        return "Reviewer tool denial; review unavailable."
    for result in (result for text in texts for result in results(parsed(text))):
        rejected_call = result.get("status") == "rejected" and REFUSAL.search(first_line(str(result.get("reason", ""))))
        if rejected_call:
            return "Reviewer tool denial; review unavailable."
        mcp_error = "".join(item.get("text", "") for item in result.get("content") or []) if result.get("isError") else ""
        if REFUSAL.search(first_line(mcp_error)):
            return "Reviewer tool failed; review unavailable."
        if TIMED_OUT.search(first_line(mcp_error)):
            return "Reviewer tool timed out; review unavailable."
        denied_command = result.get("exit_code") not in (0, None) and ERRNO_DENIAL.search(str(result.get("output", "")))
        if denied_command:
            return "Reviewer tool denial; review unavailable."
        if result.get("exit_code") in MISSING_EXECUTABLE:
            return "Reviewer tool unavailable; review unavailable."
    return None


def classify(item):
    """None for success, "ordinary"/"unexplained" for a harmless or unknown failure, else the denial."""
    if item.get("status") != "failed" and not item.get("error"):
        return None
    kind = item.get("type")
    if kind == "command_execution" and item.get("exit_code") is not None:
        if item["exit_code"] in MISSING_EXECUTABLE:
            return "Reviewer tool unavailable"
        denied = ERRNO_DENIAL.search(str(item.get("aggregated_output", "")))
        return "Reviewer tool denial" if denied else "ordinary"
    if kind == "mcp_tool_call":
        error = item.get("error")
        text = error.get("message", "") if isinstance(error, dict) else str(error or "")
        text = text or "".join(part.get("text", "") for part in (item.get("result") or {}).get("content") or [])
        if REFUSAL.search(first_line(text)):
            return "Reviewer tool failed"
        if TIMED_OUT.search(first_line(text)):
            return "Reviewer tool timed out"
        # A missing file or issue is an exploratory answer; anything else is unknown.
        return "ordinary" if NOT_FOUND.search(first_line(text)) else "unexplained"
    return "unexplained"


def parse_events(stdout):
    """Return (final message, session, failed items) from `codex exec --json` output."""
    events = [json.loads(line) for line in stdout.splitlines() if line.strip()]
    sessions = {event["thread_id"] for event in events if event.get("type") == "thread.started"}
    complete = any(event.get("type") == "turn.completed" for event in events)
    if len(sessions) != 1 or not complete:
        raise ReviewUnavailable("Codex returned no completed review/session.")
    messages, failures = [], []
    for event in events:
        item = event.get("item", {})
        if event.get("type") in ("error", "turn.failed") or item.get("type") == "error":
            raise ReviewUnavailable("Codex reported an execution error; no approval recorded.")
        if event.get("type") != "item.completed":
            continue
        if item.get("type") == "agent_message":
            messages.append(item.get("text", ""))
        outcome = classify(item)
        if outcome:
            failures.append({"type": item.get("type"), "command": item.get("command") or item.get("tool"),
                             "exit_code": item.get("exit_code"), "outcome": outcome,
                             "output": str(item.get("aggregated_output") or item.get("result") or "")[-400:]})
            if outcome not in ("ordinary", "unexplained"):
                raise ReviewUnavailable(f"{outcome}; review unavailable.")
    return (messages[-1].strip() if messages else ""), sessions.pop(), failures


def verdict_of(feedback, failures=()):
    verdicts = re.findall(r"^Verdict: (LGTM|CHANGES NEEDED)\s*$", feedback, re.MULTILINE)
    if len(verdicts) != 1:
        raise ReviewUnavailable("Reviewer returned no unambiguous verdict.")
    if verdicts[0] == "LGTM" and any(failure["outcome"] == "unexplained" for failure in failures):
        raise ReviewUnavailable("Codex approved after an unexplained failed tool call; no approval recorded.")
    return verdicts[0]


def verify_transcript(session, repo, codex_home):
    if not re.fullmatch(r"[0-9a-f-]{36}", session):
        raise ReviewUnavailable("Invalid Codex reviewer session ID.")
    paths = list((codex_home / "sessions").glob("**/*-" + session + ".jsonl"))
    if len(paths) != 1:
        raise ReviewUnavailable("Cannot identify the exact Codex reviewer transcript.")
    rows = [json.loads(line) for line in paths[0].read_text(encoding="utf-8").splitlines() if line.strip()]
    metadata = [row["payload"] for row in rows if row.get("type") == "session_meta"]
    contexts = [row["payload"] for row in rows if row.get("type") == "turn_context"]
    if len(metadata) != 1 or metadata[0].get("id") != session or not contexts:
        raise ReviewUnavailable("Reviewer transcript identity unavailable.")
    context = contexts[-1]
    if Path(context.get("cwd", "")).resolve() != repo.resolve() or context.get("sandbox_policy", {}).get("type") != "read-only":
        raise ReviewUnavailable("Reviewer cwd/read-only sandbox could not be verified.")
    turn = context["turn_id"]
    # Exec JSONL omits nested code-mode results; inspect this turn only.
    for row in rows:
        payload = row.get("payload", {})
        if payload.get("type") not in ("custom_tool_call_output", "function_call_output"):
            continue
        if payload.get("internal_chat_message_metadata_passthrough", {}).get("turn_id") != turn:
            continue
        output = payload.get("output", [])
        failure = tool_failure(output if isinstance(output, list) else [{"text": output}])
        if failure:
            raise ReviewUnavailable(failure)


READ_TOOLS = ["get_me", "get_file_contents", "issue_read", "pull_request_read", "search_issues", "search_code", "list_commits", "get_commit"]


def codex_command(repo, prompt, session, model, effort, explorer=None):
    binary = shutil.which("codex")
    if not binary:
        raise ReviewUnavailable("Codex CLI unavailable; no fallback used.")
    if any(os.environ.get(key) for key in ("OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_BASE_URL")):
        raise ReviewUnavailable("API/provider override set; subscription-only review paused.")
    servers = '{}'
    if os.environ.get("GITHUB_PERSONAL_ACCESS_TOKEN"):
        servers = '{github = {url = "https://api.githubcopilot.com/mcp/", bearer_token_env_var = "GITHUB_PERSONAL_ACCESS_TOKEN", enabled_tools = ' + json.dumps(READ_TOOLS) + '}}'
    args = [binary, "-a", "never", "exec", "-C", str(repo), "-s", "read-only",
            "-m", model, "-c", f'model_reasoning_effort="{effort}"',
            "-c", 'model_provider="openai"', "--ignore-user-config",
            "--disable", "hooks", "--disable", "apps", "--disable", "plugins",
            "-c", "mcp_servers=" + servers]
    if explorer:
        # Passed explicitly: discovered project roles depend on trust that
        # --ignore-user-config can drop.
        args += ["-c", 'agents.explorer.description="Read-only explorer for broad repository sweeps."',
                 "-c", "agents.explorer.config_file=" + json.dumps(str(explorer))]
    if session:
        args.extend(["resume", "--json", session, prompt])
    else:
        args.extend(["--json", prompt])
    return args


def explorer_role(directory, model, effort):
    path = Path(directory) / "explorer.toml"
    instructions = "Read-only explorer. Report facts with file:line references; edit nothing. " + LAT_RULE
    path.write_text(f'model = {json.dumps(model)}\nmodel_reasoning_effort = {json.dumps(effort)}\n'
                    f'sandbox_mode = "read-only"\ndeveloper_instructions = {json.dumps(instructions)}\n', encoding="utf-8")
    return path


def run_codex(repo, prompt, workdir, session=None, role="review.codex", timeout=ATTEMPT_SECONDS):
    """Run one read-only Codex turn; return (final message, session, failed items)."""
    models, _ = load_models(repo)
    explorer = explorer_role(workdir, *models["explorer.codex"])
    args = codex_command(repo, f"{prompt} {EXPLORER_RULE} {LAT_RULE}", session, *models[role], explorer)
    auth = subprocess.run([args[0], "login", "status"], capture_output=True, encoding="utf-8", timeout=20)
    if auth.returncode or "Logged in using ChatGPT" not in auth.stdout + auth.stderr:
        raise ReviewUnavailable("Codex ChatGPT subscription login is required.")
    try:
        completed = subprocess.run(args, cwd=repo, stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", timeout=timeout)
    except subprocess.TimeoutExpired as error:
        raise ReviewUnavailable(f"Codex did not finish within {timeout} s.") from error
    if completed.returncode:
        raise ReviewUnavailable(f"Codex exited {completed.returncode}; no approval recorded.")
    try:
        message, thread, failures = parse_events(completed.stdout)
    except ReviewUnavailable:
        (Path(workdir) / "codex-events.jsonl").write_text(completed.stdout, encoding="utf-8")
        raise
    if failures:
        (Path(workdir) / "failed-items.json").write_text(json.dumps(failures, indent=2) + "\n", encoding="utf-8")
    if session and thread != session:
        raise ReviewUnavailable("Codex resumed a different session; review paused.")
    verify_transcript(thread, repo, Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))))
    return message, thread, failures


def claude_command(prompt, session, model, effort, add_dirs=(), tools="Read,Glob,Grep"):
    binary = shutil.which("claude")
    if not binary:
        raise ReviewUnavailable("Claude CLI is unavailable; no reviewer fallback was used.")
    # Safe mode preserves subscription auth but disables user/project customisations.
    forbidden = (
        "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN",
        "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY",
    )
    if any(os.environ.get(key) for key in forbidden):
        raise ReviewUnavailable("An API/provider auth override is set; subscription-only review paused.")
    command = [
        binary, "-p", prompt, "--model", model, "--effort", effort,
        "--safe-mode", "--restricted", "--disable-slash-commands",
        "--tools", tools, "--allowedTools", tools,
        "--permission-mode", "plan", "--permission-prompts", "none",
        "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
        "--output-format", "json",
    ]
    for directory in add_dirs:
        command.extend(["--add-dir", str(directory)])
    if session:
        command.extend(["--resume", session])
    return command


def run_claude(repo, prompt, session=None, role="review.claude", add_dirs=(), tools="Read,Glob,Grep", timeout=ATTEMPT_SECONDS):
    """Run one read-only Claude turn; return (final message, session)."""
    models, _ = load_models(repo)
    environment = dict(os.environ)
    if "Agent" in tools.split(","):
        explorer, effort = models["explorer.claude"]
        family = explorer.removeprefix("claude-").split("-")[0]
        # Agent takes a family alias, not a model ID; bind the alias to the pin.
        environment[f"ANTHROPIC_DEFAULT_{family.upper()}_MODEL"] = explorer
        prompt += (f" For broad repository sweeps, dispatch read-only Agent sub-agents with model "
                   f'"{family}" ({explorer}) and effort "{effort}"; verify what they report before relying on it.')
    try:
        result = subprocess.run(claude_command(f"{prompt} {LAT_RULE}", session, *models[role], add_dirs, tools),
                                cwd=repo, env=environment, capture_output=True, encoding="utf-8", timeout=timeout)
    except subprocess.TimeoutExpired as error:
        raise ReviewUnavailable(f"Claude did not finish within {timeout} s.") from error
    if result.returncode:
        raise ReviewUnavailable(f"Claude reviewer exited {result.returncode}; no approval recorded.")
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as error:
        raise ReviewUnavailable("Claude returned invalid JSON; no approval recorded.") from error
    if payload.get("is_error") or not payload.get("session_id"):
        raise ReviewUnavailable("Claude reported an invocation failure; no approval recorded.")
    if payload.get("permission_denials"):
        raise ReviewUnavailable("Reviewer hit a tool permission denial; review unavailable.")
    return payload.get("result", "").strip(), payload["session_id"]
