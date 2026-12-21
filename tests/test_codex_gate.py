"""The wait for the Codex review before the heavy CI jobs (scripts/codex_gate.py)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import io  # noqa: E402
import urllib.error  # noqa: E402
from contextlib import redirect_stdout  # noqa: E402
from unittest import mock  # noqa: E402

import codex_gate  # noqa: E402
from codex_gate import review_state, started_on, verdict  # noqa: E402

HEAD = "a" * 40


def state(code=(HEAD, "completed", False), security=(HEAD, "completed", None)):
    return {"code_review": {"commit_sha": code[0], "status": code[1], "has_unresolved_findings": code[2]},
            "security_review": {"commit_sha": security[0], "status": security[1], "has_unresolved_findings": security[2]}}


class GateTests(unittest.TestCase):
    def test_the_head_commit_must_be_reviewed_twice_without_open_findings(self):
        self.assertEqual(verdict(None, HEAD)[0], "waiting")
        self.assertEqual(verdict(state(), HEAD)[0], "passed")
        self.assertEqual(verdict(state(code=("b" * 40, "completed", False)), HEAD)[0], "waiting",
                         "a review of an earlier commit says nothing of the head")
        self.assertEqual(verdict(state(security=(HEAD, "running", None)), HEAD)[0], "waiting")
        failed = verdict(state(code=(HEAD, "completed", True)), HEAD)
        self.assertEqual(failed[0], "failed")
        self.assertIn("code_review", failed[1])

    def test_known_findings_fail_without_waiting_for_the_other_review(self):
        for security in ((HEAD, "running", None), ("b" * 40, "completed", False), (None, None, None)):
            failed = verdict(state(code=(HEAD, "completed", True), security=security), HEAD)
            self.assertEqual(failed[0], "failed", security)
            self.assertIn("code_review", failed[1])
        self.assertEqual(verdict(state(code=(HEAD, "running", True)), HEAD)[0], "waiting",
                         "a running review has not decided its findings yet")
        self.assertEqual(verdict(state(code=("b" * 40, "completed", True)), HEAD)[0], "waiting",
                         "findings on an earlier commit say nothing of the head")

    def test_a_refused_request_warns_and_is_not_repeated(self):
        refused = urllib.error.HTTPError("https://api.github.com", 403, "Forbidden", None, None)
        out = io.StringIO()
        with mock.patch.object(codex_gate, "call", side_effect=refused) as call, redirect_stdout(out):
            self.assertFalse(codex_gate.ask_review("owner/repo", 1, "token", "<!-- m -->"))
        self.assertEqual(call.call_count, 1)
        self.assertIn("::warning::", out.getvalue())
        self.assertIn("403", out.getvalue())

    def test_the_gate_survives_a_refused_request_and_failed_reads(self):
        refused = urllib.error.HTTPError("https://api.github.com", 403, "Forbidden", None, None)
        posts = []

        def call(method, path, token, body=None):
            if method == "POST":
                posts.append(body)
                raise refused
            if call.reads < 2:
                call.reads += 1
                raise urllib.error.URLError("down")
            return []
        call.reads = 0
        argv = ["codex_gate", "--pull-request", "1", "--head", HEAD, "--request-after", "0",
                "--timeout", "3", "--interval", "0"]
        # Two failed reads, a read that asks and is refused, then the timeout.
        clock = iter([0.0, 0.0, 1.0, 2.0, 3.0, 4.0, 5.0])
        with (mock.patch.object(codex_gate, "call", side_effect=call), mock.patch.object(sys, "argv", argv),
              mock.patch.dict("os.environ", {"GITHUB_TOKEN": "t", "GITHUB_REPOSITORY": "owner/repo"}),
              mock.patch.object(codex_gate.time, "monotonic", side_effect=lambda: next(clock)),
              mock.patch.object(codex_gate.time, "sleep"), redirect_stdout(io.StringIO()) as out):
            self.assertEqual(codex_gate.main(), 0, "an unavailable review never fails the gate")
        self.assertEqual(len(posts), 1, "a refused request is not repeated")
        self.assertIn("could not be read", out.getvalue())

    def test_a_review_is_asked_only_when_none_started_on_the_head(self):
        self.assertTrue(started_on(state(code=(HEAD, "running", None)), HEAD))
        self.assertFalse(started_on(state(code=("b" * 40, "completed", False)), HEAD))
        self.assertFalse(started_on(None, HEAD))

    def test_the_state_is_read_from_the_newest_codex_summary(self):
        body = ('<!-- codex-pull-request-review-summary -->\n<!-- codex-review-state:v1 {"code_review":{"commit_sha":"'
                + HEAD + '","status":"completed","has_unresolved_findings":false},"security_review":{"commit_sha":"'
                + HEAD + '","status":"completed","has_unresolved_findings":null}} -->')
        items = [{"user": {"login": "someone"}, "body": "@codex review"},
                 {"user": {"login": "chatgpt-codex-connector[bot]"}, "body": body},
                 {"user": {"login": "chatgpt-codex-connector[bot]"}, "body": "<!-- codex-review-state:v1 {broken} -->"}]
        self.assertIsNone(review_state(items), "a damaged newest state is no state")
        self.assertEqual(verdict(review_state(items[:2]), HEAD)[0], "passed")
        self.assertIsNone(review_state([{"user": {"login": "someone"}, "body": body}]),
                          "only Codex speaks for Codex")


if __name__ == "__main__":
    unittest.main()
