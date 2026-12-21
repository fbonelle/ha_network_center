"""Wait for the Codex review of a pull request's head commit before the heavy CI jobs start.

Codex reviews a pull request on GitHub and keeps one summary comment up to date, whose hidden
state names, for its code review and its security review, the commit it reviewed, whether
it is still running and whether findings remain open. This script, run by the CI on a
pull request, reads that state until both reviews of the head commit are complete:

- both complete without an open finding: success, the heavy jobs may start;
- an open finding on the head commit: failure, naming the review, so that nothing heavy
  runs on code that is about to change;
- no review of the head commit after ``--request-after`` seconds (Codex reviews a pull
  request when it opens, not at every push): one ``@codex review`` comment asks for it;
- nothing complete after ``--timeout`` seconds: a warning, and the heavy jobs start
  anyway, so that an unavailable Codex never blocks the CI.

Standard library only; it reads ``GITHUB_TOKEN``, ``GITHUB_REPOSITORY``, the pull request
number and the head commit from its arguments, and writes nothing but the one comment.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.request
from typing import Any

API = "https://api.github.com"
CODEX = re.compile(r"codex", re.IGNORECASE)
STATE = re.compile(r"codex-review-state:v1 (\{.*?\}) -->", re.DOTALL)
REQUEST = "@codex review"


def call(method: str, path: str, token: str, body: dict[str, Any] | None = None) -> Any:
    """One GitHub REST call; its JSON answer."""
    request = urllib.request.Request(
        f"{API}{path}", method=method, data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                 "X-GitHub-Api-Version": "2022-11-28", "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as answer:
        return json.loads(answer.read() or b"null")


def comments(repository: str, number: int, token: str) -> list[dict[str, Any]]:
    """Every comment of the pull request's conversation, oldest first."""
    found: list[dict[str, Any]] = []
    page = 1
    while batch := call("GET", f"/repos/{repository}/issues/{number}/comments?per_page=100&page={page}", token):
        found.extend(batch)
        page += 1
    return found


def review_state(items: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The state the Codex summary comment holds, from its newest version."""
    for item in reversed(items):
        if CODEX.search(item.get("user", {}).get("login", "")) and (match := STATE.search(item.get("body") or "")):
            try:
                return json.loads(match.group(1))
            except ValueError:
                return None
    return None


def started_on(state: dict[str, Any] | None, head: str) -> bool:
    """Whether Codex has started reviewing the head commit (its code review names it)."""
    return bool(state and (state.get("code_review") or {}).get("commit_sha") == head)


def verdict(state: dict[str, Any] | None, head: str) -> tuple[str, str]:
    """``waiting``, ``passed`` or ``failed``, with what the log says of it."""
    if state is None:
        return "waiting", "no Codex review yet"
    reviews = {name: state.get(name) or {} for name in ("code_review", "security_review")}
    for name, review in reviews.items():
        if review.get("commit_sha") != head:
            return "waiting", f"{name} has not reviewed the head commit yet"
        if review.get("status") != "completed":
            return "waiting", f"{name} is still running"
    for name, review in reviews.items():
        if review.get("has_unresolved_findings"):
            return "failed", f"{name} left open findings on the head commit"
    return "passed", "both Codex reviews of the head commit are complete without open findings"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pull-request", type=int, required=True)
    parser.add_argument("--head", required=True, help="head commit of the pull request")
    parser.add_argument("--request-after", type=int, default=300)
    parser.add_argument("--timeout", type=int, default=1200)
    parser.add_argument("--interval", type=int, default=30)
    options = parser.parse_args()
    token, repository = os.environ["GITHUB_TOKEN"], os.environ["GITHUB_REPOSITORY"]
    started, requested = time.monotonic(), False
    marker = f"<!-- codex-gate:{options.head} -->"
    while True:
        items = comments(repository, options.pull_request, token)
        outcome, reason = verdict(review_state(items), options.head)
        print(f"Codex review: {reason}", flush=True)
        if outcome == "passed":
            return 0
        if outcome == "failed":
            print(f"::error::{reason}: the heavy jobs wait for a commit that addresses them.")
            return 1
        elapsed = time.monotonic() - started
        if elapsed >= options.timeout:
            print(f"::warning::{reason} after {options.timeout} s: the heavy jobs start without it.")
            return 0
        already = requested or any(marker in (item.get("body") or "") for item in items)
        if elapsed >= options.request_after and not already and not started_on(review_state(items), options.head):
            call("POST", f"/repos/{repository}/issues/{options.pull_request}/comments", token,
                 {"body": f"{REQUEST}\n\n{marker}"})
            requested = True
            print("Asked Codex to review the head commit", flush=True)
        time.sleep(options.interval)


if __name__ == "__main__":
    sys.exit(main())
