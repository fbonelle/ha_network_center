"""The wait for the Codex review before the heavy CI jobs (scripts/codex_gate.py)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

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
