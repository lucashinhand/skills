#!/usr/bin/env python3
"""Review a clean committed implementation against an explicit approved plan.

Each approved plan gets up to three review passes, resuming one reviewer session
as the author fixes, rebuts or tickets findings. An unavailable reviewer or a
spent budget hands the exact scope to the human; it never approves anything.
"""
import argparse
import fcntl
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
import subprocess
import sys
import uuid

import reviewer_transport as transport

SKILL = Path(__file__).resolve().parent.parent
MAX_PASSES = 3


def git(repo, *args):
    result = subprocess.run(["git", *args], cwd=repo, capture_output=True, check=True)
    return result.stdout


def commit(repo, ref):
    return git(repo, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}").decode().strip()


def assert_checkout(repo, head):
    if commit(repo, "HEAD") != head:
        raise RuntimeError("Checkout HEAD differs from the reviewed head; review paused.")
    if git(repo, "status", "--porcelain=v1", "--untracked-files=all"):
        raise RuntimeError("Pre-PR review requires a clean checkout, including untracked files. Commit intended changes first.")


def prompt_for(rubric, plan, scope, context):
    prompt = (f"Read the implementation-review rubric at {rubric} in full. Review the implementation scope and "
              f"complete diff referenced by {scope} against the approved plan at {plan}. The plan and full diff "
              "are the brief; choose relevant repository evidence yourself. Read-only review: do not implement, "
              "execute project code or tests, or launch another reviewer. Return the rubric's exact verdict. It is "
              "advisory, never implementation or shipping approval. Report missing required evidence instead of "
              "assuming it was checked.")
    if context:
        prompt += (f" Read the author's response at {context} before reassessing: findings it rebuts or tickets "
                   "(#NNN) are for you to accept or contest.")
    return prompt


def transport_review(reviewer, repo, plan, scope, context, session, timeout):
    prompt = prompt_for(SKILL / "SKILL.md", plan, scope, context)
    if reviewer == "claude":
        feedback, session = transport.run_claude(repo, prompt, session, "review.claude",
                                                 [Path(scope).parent, SKILL], timeout=timeout)
        return transport.verdict_of(feedback), feedback, session
    # No shell heredocs: they need temporary writes the read-only sandbox refuses.
    feedback, session, failures = transport.run_codex(repo, prompt + " Do not use shell heredocs.", Path(scope).parent,
                                                      session, timeout=timeout)
    return transport.verdict_of(feedback, failures), feedback, session


def write_json(path, value):
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\n")
    temporary.replace(path)


def run(repo, plan, base, head, author, context=None, state_root=None, run_review=transport_review):
    repo, plan = repo.resolve(), plan.resolve(strict=True)
    if not plan.read_text().strip():
        raise ValueError("Approved plan is empty.")
    if author not in ("claude", "codex"):
        raise ValueError("Author must be claude or codex.")
    head_sha, base_sha = commit(repo, head), commit(repo, base)
    assert_checkout(repo, head_sha)
    merge_base = git(repo, "merge-base", base_sha, head_sha).decode().strip()
    diff = git(repo, "diff", "--binary", "--no-ext-diff", "--no-textconv", "--submodule=diff", merge_base, head_sha, "--")
    if not diff:
        raise RuntimeError("The supplied branch scope has no changes to review.")
    reviewer = "claude" if author == "codex" else "codex"
    plan_bytes = plan.read_bytes()
    scope = {"repo": str(repo), "base": base_sha, "merge_base": merge_base, "head": head_sha,
             "approved_plan": str(plan), "plan_sha256": hashlib.sha256(plan_bytes).hexdigest(), "reviewer": reviewer}
    # One budget per approved plan and reviewer, whatever heads the fixes produce.
    key = hashlib.sha256(f"{transport.repository_root(repo)}\0{plan.name}\0{reviewer}".encode()).hexdigest()[:24]
    state_dir = (state_root or SKILL / ".state") / key
    state_dir.mkdir(parents=True, exist_ok=True)
    with (state_dir / "lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {**scope, "status": "busy", "reason": "A review of this plan is already running."}
        state_file = state_dir / "review.json"
        state = json.loads(state_file.read_text()) if state_file.exists() else {"passes": 0}
        if state["passes"] >= MAX_PASSES and state.get("verdict") != "LGTM":
            return {**scope, "status": "needs_human", "pass": state["passes"],
                    "reason": f"{MAX_PASSES} review passes used without LGTM. Ask Lucas: his explicit go-ahead on this scope waives review.",
                    "state": str(state_file)}
        session = None if state.get("status") == "unavailable" else state.get("reviewer_session")
        errors = []
        # One retry, with a fresh session: the old one may have seen its own invalid verdict.
        for attempt_session in (session, None):
            artefacts = state_dir / f"pass-{state['passes'] + 1}-{uuid.uuid4().hex}"
            artefacts.mkdir()
            snapshot = artefacts / "approved-plan.md"
            snapshot.write_bytes(plan_bytes)
            context_snapshot = None
            if context is not None:
                context_snapshot = artefacts / "author-context.md"
                context_snapshot.write_bytes(context.read_bytes())
            (artefacts / "implementation.diff").write_bytes(diff)
            scope_path = artefacts / "scope.json"
            write_json(scope_path, {**scope, "diff": str(artefacts / "implementation.diff")})
            try:
                verdict, feedback, reviewer_session = run_review(reviewer, repo, snapshot, scope_path, context_snapshot,
                                                                 attempt_session, transport.ATTEMPT_SECONDS)
                if attempt_session and reviewer_session != attempt_session:
                    raise RuntimeError("Reviewer resumed a different session.")
            except (RuntimeError, ValueError, subprocess.TimeoutExpired, OSError) as error:
                errors.append(str(error))
                write_json(artefacts / "result.json", {**scope, "status": "unavailable", "error": str(error)})
                continue
            break
        else:
            state.update(status="unavailable", reason=errors[-1])
            write_json(state_file, state)
            # The human's go-ahead may only cover the scope that was submitted.
            assert_checkout(repo, head_sha)
            if plan.read_bytes() != plan_bytes:
                raise RuntimeError("Approved plan changed during review; rerun on the current plan.")
            return {**scope, "status": "needs_human", "pass": state["passes"],
                    "reason": f"Reviewer unavailable twice ({'; '.join(errors)}). Ask Lucas: his explicit go-ahead on this scope waives review.",
                    "artefacts": str(artefacts)}
        # A result is only current for the plan and head it reviewed.
        assert_checkout(repo, head_sha)
        if plan.read_bytes() != plan_bytes:
            raise RuntimeError("Approved plan changed during review; result is stale.")
        state.update(passes=state["passes"] + 1, reviewer_session=reviewer_session, status="reviewed",
                     verdict=verdict, head=head_sha, reviewed_at=datetime.now(timezone.utc).isoformat())
        result = {**scope, "status": "reviewed", "verdict": verdict, "feedback": feedback, "pass": state["passes"],
                  "session_id": reviewer_session, "artefacts": str(artefacts),
                  "diff": str(artefacts / "implementation.diff")}
        write_json(artefacts / "result.json", result)
        write_json(state_file, state)
        if verdict != "LGTM" and state["passes"] >= MAX_PASSES:
            return {**result, "status": "needs_human",
                    "reason": f"{MAX_PASSES} review passes used; changes outstanding. Ask Lucas: his explicit go-ahead on this scope waives review."}
        return result


if __name__ == "__main__":
    if sys.argv[1:2] == ["models"]:
        transport.models_main(sys.argv[2:])
        raise SystemExit
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", required=True)
    parser.add_argument("--author", choices=("claude", "codex"), required=True)
    parser.add_argument("--context", type=Path, help="pushbacks and ticket links for the reviewer to accept or contest")
    args = parser.parse_args()
    try:
        print(json.dumps(run(args.repo, args.plan, args.base, args.head, args.author,
                             args.context.resolve(strict=True) if args.context else None)))
    except Exception as error:
        print(json.dumps({"status": "failed", "error": str(error)}))
        raise SystemExit(1)
