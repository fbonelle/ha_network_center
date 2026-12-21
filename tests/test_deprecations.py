"""The deprecation inventory lists what Home Assistant and the imported libraries report, and nothing else."""

import importlib.util
import logging
from pathlib import Path
import unittest
import warnings

SPEC = importlib.util.spec_from_file_location("deprecations", Path(__file__).resolve().parents[1] / "scripts" / "deprecations.py")
assert SPEC and SPEC.loader
deprecations = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(deprecations)

OWN_FILE = deprecations.OWN_CODE + "synthetic.py"


class ScopeTests(unittest.TestCase):
    def test_home_assistant_reports_count_when_they_name_the_integration(self):
        attributed = ("Detected that custom integration 'ha_network_center' reads a synthetic field, "
                      "which is deprecated and will stop working in Home Assistant 2027.6")
        self.assertIn("will stop working", deprecations.core_report(attributed))
        self.assertIsNone(deprecations.core_report(attributed.replace("ha_network_center", "another_integration")),
                          "a report about another integration is not ours")
        self.assertIsNone(deprecations.core_report("Setup of ha_network_center took 12 seconds"),
                          "a log line that reports no deprecated use is not a finding")

    def test_library_warnings_count_when_raised_at_a_line_of_the_integration(self):
        text, place = deprecations.library_report("synthetic_call() is deprecated", DeprecationWarning, OWN_FILE, 12)
        self.assertEqual((text, place), ("DeprecationWarning: synthetic_call() is deprecated",
                                         "custom_components/ha_network_center/synthetic.py:12"))
        self.assertIsNone(deprecations.library_report("old", DeprecationWarning, "/usr/lib/python3/synthetic.py", 1),
                          "a warning raised inside a library on its own account is its author's")
        self.assertIsNone(deprecations.library_report("slow", ResourceWarning, OWN_FILE, 1),
                          "another kind of warning is not a deprecation")

    def test_listening_records_both_sources_once(self):
        findings = deprecations.Findings()
        logger = logging.getLogger("homeassistant")
        # The listeners already there are set aside: when the inventory itself runs these
        # tests, its own listener must not take the synthetic report for a real one.
        handlers = list(logger.handlers)
        for handler in handlers:
            logger.removeHandler(handler)
        with warnings.catch_warnings():
            deprecations.listen(findings)
            try:
                for _ in range(2):
                    warnings.warn_explicit("synthetic_call() is deprecated", DeprecationWarning, OWN_FILE, 7)
                    logging.getLogger("homeassistant.helpers.frame").warning(
                        "Detected that custom integration 'ha_network_center' uses a synthetic call, which is deprecated")
                warnings.warn_explicit("old", DeprecationWarning, "/usr/lib/python3/synthetic.py", 1)
            finally:
                for handler in list(logger.handlers):
                    logger.removeHandler(handler)
                for handler in handlers:
                    logger.addHandler(handler)
        self.assertEqual([item["kind"] for item in findings.listed()], ["home_assistant", "library"])

    def test_npm_keeps_direct_dependencies_only(self):
        package = {"dependencies": {"synthetic-charts": "1.0.0"}, "devDependencies": {"synthetic-builder": "2.0.0"}}
        lock = {"packages": {
            "node_modules/synthetic-charts": {"version": "1.0.0"},
            "node_modules/synthetic-builder": {"version": "2.0.0", "deprecated": "Use synthetic-builder-next"},
            "node_modules/synthetic-transitive": {"version": "3.0.0", "deprecated": "No longer maintained"},
        }}
        found = deprecations.npm_findings(package, lock, {})
        self.assertEqual([item["text"] for item in found],
                         ["npm package synthetic-builder@2.0.0 is deprecated: Use synthetic-builder-next"])
        asked = deprecations.npm_findings(package, lock, {"synthetic-charts": "Renamed"})
        self.assertEqual(len(asked), 2, "what the registry says today is added to what the lock file recorded")


class IssueTests(unittest.TestCase):
    def test_the_issue_lists_each_source_and_counts_the_findings(self):
        reports = [
            {"findings": [{"kind": "home_assistant", "text": "A synthetic use will stop working", "where": ""}],
             "checks": {"tests": True, "smoke": True}},
            {"findings": [{"kind": "library", "text": "npm package synthetic-builder@2.0.0 is deprecated: moved",
                           "where": "frontend/package.json"}], "checks": {"npm_registry": True}},
            {"findings": [{"kind": "home_assistant", "text": "A synthetic use will stop working", "where": ""}], "checks": {}},
        ]
        text, count, stopped = deprecations.render(reports, "2027.1.0", "2026.12.0")
        self.assertEqual(count, 2, "the same report read twice is one finding")
        self.assertEqual(stopped, [])
        self.assertEqual(deprecations.status(count, stopped), "reported")
        self.assertTrue(text.startswith(deprecations.MARKER))
        self.assertIn("## Reported by Home Assistant", text)
        self.assertIn("(`frontend/package.json`)", text)
        self.assertIn("**2027.1.0**; the integration is qualified on **2026.12.0**", text)
        self.assertNotIn("Incomplete inventory", text)

    def test_a_check_that_did_not_finish_is_said_and_nothing_reported_counts_zero(self):
        text, count, stopped = deprecations.render([{"findings": [], "checks": {"tests": False, "smoke": True}}],
                                                   "2026.12.0", "2026.12.0")
        self.assertEqual(count, 0)
        self.assertEqual(stopped, ["tests"])
        self.assertIn("may be incomplete: the unit tests.", text)
        self.assertIn("The issue stays open until they finish", text)

    def test_an_inventory_that_did_not_finish_never_reads_as_clear(self):
        self.assertEqual(deprecations.status(0, []), "clear")
        self.assertEqual(deprecations.status(0, ["smoke"]), "incomplete",
                         "an inventory that stopped proves nothing, so it keeps the issue open")
        self.assertEqual(deprecations.status(3, ["smoke"]), "reported")
