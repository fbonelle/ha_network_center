"""What a run of the load bench concludes from its budgets, and what the main-branch job promises.

The bench itself needs a quiet machine and minutes; its decision does not. These tests give
``bench_budgets.py`` synthetic reports and budgets files, then run the command line of
``load_bench.py`` with its measure replaced, so that a run which compared nothing can never
again read as a run that respected its budgets.
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest import TestCase
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import bench_budgets as budgets_module  # noqa: E402
import load_bench  # noqa: E402
from bench_budgets import (  # noqa: E402
    CHECKED, COMPARED, EXCEEDED, INVALID, MEASURED, MISSING, SLOWER, budgets_from, calibration_summary, judge, summary)

TIME, SIZE = 10.0, 1000


def report(**changed: float) -> dict[str, Any]:
    """A synthetic report: every checked time at 10 ms and every checked size at 1,000 bytes."""
    document: dict[str, Any] = {}
    for path, kind in CHECKED:
        node = document
        *parents, leaf = path.split(".")
        for part in parents:
            node = node.setdefault(part, {})
        node[leaf] = changed.get(path, TIME if kind == "time" else SIZE)
    return document


def budgets(**changed: Any) -> dict[str, Any]:
    """Budgets calibrated on the synthetic report, with some of them replaced."""
    document = budgets_from([report()], "bench-machine", "2026.12.3", "3.14.0")
    document["budgets"].update(changed)
    return document


class Calibration(TestCase):
    def test_a_time_gets_half_more_and_at_least_five_milliseconds(self) -> None:
        limits = budgets_from([report(**{"300.steady.p95_ms": 2.0, "300.steady.p99_ms": 40.0})],
                              "bench-machine", "2026.12.3", "3.14.0")["budgets"]
        self.assertEqual(limits["300.steady.p95_ms"], 7.0)
        self.assertEqual(limits["300.steady.p99_ms"], 60.0)

    def test_a_size_gets_a_tenth_more(self) -> None:
        self.assertEqual(budgets()["budgets"]["300.reconnect.bytes"], 1100)

    def test_the_highest_of_several_runs_is_the_base(self) -> None:
        runs = [report(), report(**{"1000.reconnect.ms": 30.0}), report(**{"1000.reconnect.ms": 20.0})]
        document = budgets_from(runs, "bench-machine", "2026.12.3", "3.14.0")
        self.assertEqual(document["budgets"]["1000.reconnect.ms"], 45.0)
        self.assertEqual((document["machine"], document["home_assistant"], document["runs"]),
                         ("bench-machine", "2026.12.3", 3))

    def test_every_checked_figure_has_a_budget(self) -> None:
        self.assertEqual(sorted(budgets()["budgets"]), sorted(path for path, _ in CHECKED))


class Verdicts(TestCase):
    def setUp(self) -> None:
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "budgets" / "bench-machine.json"

    def stored(self, document: Any) -> Path:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_text(document if isinstance(document, str) else json.dumps(document))
        return self.file

    def test_without_budgets_asked_for_the_run_only_measured(self) -> None:
        verdict = judge(report(), None, required=False)
        self.assertEqual((verdict.status, verdict.code), (MEASURED, 0))
        self.assertIn("Nothing was compared", verdict.detail)

    def test_a_missing_file_only_measures_when_budgets_are_not_required(self) -> None:
        verdict = judge(report(), self.file, required=False)
        self.assertEqual((verdict.status, verdict.code), (MEASURED, 0))
        self.assertIn("Nothing was compared", verdict.detail)
        self.assertIsNone(verdict.budgets)

    def test_a_missing_file_fails_when_budgets_are_required(self) -> None:
        verdict = judge(report(), self.file, required=True)
        self.assertEqual((verdict.status, verdict.code), (MISSING, 2))
        self.assertIn("Not compared", verdict.detail)

    def test_figures_within_their_budgets_pass_and_say_they_were_compared(self) -> None:
        verdict = judge(report(), self.stored(budgets()), required=True)
        self.assertEqual((verdict.status, verdict.code, verdict.over), (COMPARED, 0, ()))
        self.assertIn(f"{len(CHECKED)} figures, all within budget", verdict.detail)
        self.assertIn("bench-machine", verdict.detail)

    def test_a_figure_at_its_budget_is_within_it(self) -> None:
        verdict = judge(report(**{"300.steady.p95_ms": 15.0}), self.stored(budgets()), required=True)
        self.assertEqual(verdict.status, COMPARED)

    def test_a_time_above_its_budget_is_a_warning_and_is_named(self) -> None:
        verdict = judge(report(**{"1000.burst_10.lag_p99_ms": 15.01}), self.stored(budgets()), required=True)
        self.assertEqual((verdict.status, verdict.code), (SLOWER, 0))
        self.assertEqual((verdict.over, verdict.slower), ((), ("1000.burst_10.lag_p99_ms: 15.01 > 15.0",)))
        self.assertIn("every size is within budget. 1 of 20 times exceed their budget, which is a warning only", verdict.detail)

    def test_every_time_above_its_budget_is_still_a_warning(self) -> None:
        slow = {path: 1000.0 for path, kind in CHECKED if kind == "time"}
        verdict = judge(report(**slow), self.stored(budgets()), required=True)
        self.assertEqual((verdict.status, verdict.code, len(verdict.slower)), (SLOWER, 0, len(slow)))

    def test_each_size_above_its_budget_fails_and_is_named(self) -> None:
        sizes = [path for path, kind in CHECKED if kind == "bytes"]
        self.assertEqual(len(sizes), 4)
        for path in sizes:
            with self.subTest(path):
                verdict = judge(report(**{path: 1101}), self.stored(budgets()), required=False)
                self.assertEqual((verdict.status, verdict.code), (EXCEEDED, 1))
                self.assertEqual((verdict.over, verdict.slower), ((f"{path}: 1101.0 > 1100",), ()))
                self.assertIn("1 of 4 sizes exceed their budget, which fails the run", verdict.detail)
                self.assertNotIn("warning", verdict.detail)

    def test_a_size_and_a_time_above_their_budgets_fail_and_both_are_named(self) -> None:
        verdict = judge(report(**{"300.reconnect.bytes": 1101, "300.reconnect.ms": 41.5}), self.stored(budgets()), required=True)
        self.assertEqual((verdict.status, verdict.code), (EXCEEDED, 1))
        self.assertEqual(verdict.over, ("300.reconnect.bytes: 1101.0 > 1100",))
        self.assertEqual(verdict.slower, ("300.reconnect.ms: 41.5 > 15.0",))
        self.assertIn("1 of 4 sizes", verdict.detail)
        self.assertIn("1 of 20 times", verdict.detail)

    def test_a_file_that_cannot_be_compared_fails_even_when_budgets_are_not_required(self) -> None:
        lacking = budgets()
        del lacking["budgets"]["300.reconnect.ms"]
        cases = {
            "not a JSON document": "{",
            "holds no budgets": {"machine": "bench-machine"},
            "holds no budgets ": ["300.steady.p95_ms"],
            "have no budget, 300.reconnect.ms first": lacking,
            "no longer checks, 41.steady.p95_ms first": budgets(**{"41.steady.p95_ms": 9.0}),
            "300.steady.p95_ms is not a positive number": budgets(**{"300.steady.p95_ms": 0}),
            "300.steady.p99_ms is not a positive number": budgets(**{"300.steady.p99_ms": True}),
            "300.reconnect.bytes is not a positive number": budgets(**{"300.reconnect.bytes": "1100"}),
            "1000.reconnect.ms is not a positive number": budgets(**{"1000.reconnect.ms": float("nan")}),
        }
        for reason, document in cases.items():
            for required in (False, True):
                with self.subTest(reason=reason, required=required):
                    verdict = judge(report(), self.stored(document), required=required)
                    self.assertEqual((verdict.status, verdict.code), (INVALID, 2))
                    self.assertIn(reason.strip(), verdict.detail)
                    self.assertIn("Not compared", verdict.detail)

    def test_a_folder_in_place_of_the_file_is_a_missing_file(self) -> None:
        self.file.mkdir(parents=True)
        self.assertEqual(judge(report(), self.file, required=True).status, MISSING)

    def test_only_measured_compared_and_slower_succeed(self) -> None:
        self.assertEqual({status for status, code in budgets_module.EXIT_CODES.items() if code == 0},
                         {MEASURED, COMPARED, SLOWER})


class Summaries(TestCase):
    def test_a_compared_run_shows_each_figure_with_its_budget(self) -> None:
        document = budgets()
        verdict = budgets_module.Verdict(COMPARED, "Compared with the budgets of bench-machine.", document)
        text = summary(verdict, report(), "2026.12.3")
        self.assertIn("**Compared with the budgets of bench-machine.**", text)
        self.assertIn("| `300.steady.p95_ms` | 10 | 15 | within |", text)
        self.assertIn("calibrated on Home Assistant 2026.12.3 over 1 run(s)", text)
        self.assertNotIn("The two versions differ", text)
        self.assertEqual(text.count("| within |"), len(CHECKED))

    def test_an_exceeded_figure_is_marked(self) -> None:
        document = budgets()
        measured = report(**{"300.reconnect.bytes": 1101})
        verdict = budgets_module.Verdict(EXCEEDED, "One figure exceeds its budget.", document, ("300.reconnect.bytes",))
        text = summary(verdict, measured, "2026.12.3")
        self.assertIn("| `300.reconnect.bytes` | 1101 | 1100 | over |", text)
        self.assertEqual(text.count("| over |"), 1)

    def test_a_slower_time_is_marked_as_a_warning(self) -> None:
        verdict = budgets_module.Verdict(SLOWER, "One time exceeds its budget.", budgets(), slower=("300.reconnect.ms",))
        text = summary(verdict, report(**{"300.reconnect.ms": 41.5}), "2026.12.3")
        self.assertIn("| `300.reconnect.ms` | 41.5 | 15 | over (warning) |", text)
        self.assertNotIn("| over |", text)

    def test_a_measured_run_shows_no_budget_and_no_mark(self) -> None:
        text = summary(judge(report(), None, required=False), report(), "2026.12.3")
        self.assertIn("**Measured only: no budgets were asked for. Nothing was compared.**", text)
        self.assertIn("| `300.steady.p95_ms` | 10 |  |  |", text)
        self.assertNotIn("within", text)
        self.assertNotIn("calibrated on", text)

    def test_budgets_of_another_home_assistant_are_pointed_out(self) -> None:
        verdict = budgets_module.Verdict(COMPARED, "Compared.", budgets())
        self.assertIn("The two versions differ", summary(verdict, report(), "2027.1.0"))

    def test_a_calibration_says_nothing_was_compared(self) -> None:
        text = calibration_summary(budgets())
        self.assertIn("**Calibrated: budgets of bench-machine from 1 run(s) on Home Assistant 2026.12.3. "
                      "Nothing was compared.**", text)
        self.assertIn("| `1000.reconnect.bytes` | 1100 |", text)


class CommandLine(TestCase):
    """The command of the bench, with its measure replaced by a synthetic report."""

    def setUp(self) -> None:
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.budgets = self.folder / "budgets" / "bench-machine.json"
        self.summary = self.folder / "reports" / "load-bench.md"
        self.measured = report()

    def run_bench(self, *arguments: str) -> tuple[int, str]:
        async def measure() -> dict[str, Any]:
            return self.measured

        errors, output = io.StringIO(), io.StringIO()
        with patch.object(load_bench, "measure", measure), contextlib.redirect_stdout(output), \
                contextlib.redirect_stderr(errors):
            try:
                code = load_bench.main([*arguments, "--machine", "bench-machine"])
            except SystemExit as stop:
                code = int(stop.code or 0)
        self.output = output.getvalue()
        return code, errors.getvalue()

    def compare(self, *arguments: str) -> tuple[int, str]:
        return self.run_bench("--budgets", str(self.budgets), "--summary", str(self.summary), *arguments)

    def test_missing_budgets_fail_the_run_that_requires_them(self) -> None:
        code, errors = self.compare("--require-budgets")
        self.assertEqual(code, 2)
        self.assertIn("Not compared: this run requires budgets", errors)
        self.assertIn("**Not compared: this run requires budgets", self.summary.read_text())
        self.assertNotIn("Budgets this run would give", errors)

    def test_missing_budgets_only_measure_without_the_requirement_and_say_so(self) -> None:
        code, errors = self.compare()
        self.assertEqual(code, 0)
        self.assertIn("Measured only", errors)
        self.assertIn("Budgets this run would give", errors)
        self.assertIn("**Measured only: this machine has no budgets", self.summary.read_text())

    def test_respected_budgets_pass_and_the_summary_says_compared(self) -> None:
        self.budgets.parent.mkdir(parents=True)
        self.budgets.write_text(json.dumps(budgets()))
        code, errors = self.compare("--require-budgets")
        self.assertEqual(code, 0)
        self.assertIn("all within budget", errors)
        self.assertIn("all within budget", self.summary.read_text())

    def test_an_exceeded_size_fails_and_names_the_figure(self) -> None:
        self.budgets.parent.mkdir(parents=True)
        self.budgets.write_text(json.dumps(budgets()))
        self.measured = report(**{"1000.reconnect.bytes": 2000})
        code, errors = self.compare("--require-budgets", "--annotate")
        self.assertEqual(code, 1)
        self.assertIn("Budget exceeded: 1000.reconnect.bytes: 2000.0 > 1100", errors)
        self.assertNotIn("::warning", self.output)
        self.assertIn("| `1000.reconnect.bytes` | 2000 | 1100 | over |", self.summary.read_text())

    def test_a_slower_time_passes_and_is_reported(self) -> None:
        self.budgets.parent.mkdir(parents=True)
        self.budgets.write_text(json.dumps(budgets()))
        self.measured = report(**{"300.steady.p99_ms": 99.0, "300.reconnect.ms": 41.5})
        code, errors = self.compare("--require-budgets")
        self.assertEqual(code, 0)
        self.assertIn("Slower than its budget (warning only): 300.steady.p99_ms: 99.0 > 15.0", errors)
        self.assertNotIn("Budget exceeded", errors)
        self.assertNotIn("::warning", self.output, "a run by hand prints no workflow command")
        self.assertIn("| `300.steady.p99_ms` | 99 | 15 | over (warning) |", self.summary.read_text())
        self.assertEqual(self.compare("--require-budgets", "--annotate")[0], 0)
        self.assertIn("::warning title=Load bench slower than its budgets::"
                      "300.steady.p99_ms: 99.0 > 15.0; 300.reconnect.ms: 41.5 > 15.0\n", self.output)

    def test_a_calibration_writes_budgets_a_later_run_respects(self) -> None:
        code, _ = self.run_bench("--calibrate", "2", "--write", str(self.budgets), "--summary", str(self.summary))
        self.assertEqual(code, 0)
        written = json.loads(self.budgets.read_text())
        self.assertEqual((written["machine"], written["runs"]), ("bench-machine", 2))
        self.assertIn("Nothing was compared", self.summary.read_text())
        self.assertEqual(self.compare("--require-budgets")[0], 0)

    def test_the_report_is_written_whatever_the_run_concludes(self) -> None:
        target = self.folder / "reports" / "load-bench.json"
        code, _ = self.compare("--require-budgets", "--report", str(target))
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(target.read_text()), self.measured)

    def test_options_that_contradict_each_other_are_refused(self) -> None:
        self.assertEqual(self.run_bench("--require-budgets")[0], 2)
        self.assertEqual(self.run_bench("--calibrate", "0")[0], 2)
        self.assertEqual(self.run_bench("--calibrate", "2", "--budgets", str(self.budgets))[0], 2)


class MainBranchJob(TestCase):
    """The job that promises a comparison on main requires its budgets and says how it ended."""

    def setUp(self) -> None:
        text = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
        start = text.index("- name: Measure the supervision under load against the runner's budgets")
        self.compare = text[start:text.index("- name: Calibrate the load budgets of the runner")]
        self.calibrate = text[text.index("- name: Calibrate the load budgets of the runner"):text.index("core-and-frontend:")]
        self.heavy = text[text.index("  heavy:\n"):start]

    def test_only_the_frontend_part_leaves_the_machine_of_the_budgets(self) -> None:
        self.assertIn("fromJSON(matrix.part == 'frontend' && '[\"self-hosted\", \"nas\"]' "
                      "|| '[\"self-hosted\", \"trigkey\"]')", self.heavy)
        self.assertEqual(self.heavy.count("runs-on:"), 1)

    def test_the_comparison_requires_the_budgets_of_the_runner(self) -> None:
        self.assertIn("--budgets benchmarks/budgets/trigkey.json --require-budgets", self.compare)

    def test_the_comparison_shows_its_slower_times_on_the_page_of_the_run(self) -> None:
        self.assertIn("--annotate", self.compare)

    def test_the_comparison_shows_how_it_ended_in_the_summary_of_the_job(self) -> None:
        self.assertIn("--summary reports/load-bench.md", self.compare)
        self.assertIn('cat reports/load-bench.md >> "$GITHUB_STEP_SUMMARY"', self.compare)
        self.assertIn("Not compared: the bench did not finish.", self.compare)
        self.assertIn('exit "$status"', self.compare)

    def test_a_calibration_never_compares_and_hands_its_budgets_over(self) -> None:
        self.assertIn("!inputs.calibrate_load_budgets", self.compare)
        self.assertIn("--calibrate 5 --machine trigkey", self.calibrate)
        self.assertNotIn("--budgets ", self.calibrate)
        self.assertIn("name: load-budgets", self.calibrate)
        self.assertIn("if-no-files-found: error", self.calibrate)
