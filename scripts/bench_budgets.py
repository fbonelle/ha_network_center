"""Budgets of the load bench: the figures they apply to, their calibration, and what a run concludes.

``load_bench.py`` measures; this module decides. It is kept apart, without any import of
Home Assistant, so that the decision is tested for itself (``tests/test_bench_budgets.py``).

A run ends in one of five ways, and says which:

- **measured**: nothing was compared, because no budgets were asked for, or because the
  machine has none yet and the run did not require them (a new machine being calibrated);
- **compared**: every checked figure is within its budget;
- **exceeded**: at least one checked figure is above its budget;
- **missing**: the run requires budgets (``--require-budgets``) and their file is absent;
- **invalid**: the budgets file exists and cannot be compared (it is not a budgets document,
  it lacks a checked figure, or it holds a figure the bench no longer checks).

Only *measured* and *compared* succeed, and they are told apart everywhere: on the error
output, in the exit code of the three failures (1 for *exceeded*, 2 for *missing* and
*invalid*) and in the Markdown summary a workflow shows with its job. A run that measured
without comparing never reads as a run that respected its budgets.

Budgets belong to one machine and to what is measured: compare figures from the same machine
only, and calibrate again after a deliberate change of what is measured.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import math
from pathlib import Path
from typing import Any

SIZES = (300, 1000)
SUBSCRIBERS = (0, 1, 10)
TIME_MARGIN, TIME_FLOOR_MS, BYTES_MARGIN = 1.5, 5.0, 1.1

# The figures a budget applies to, and whether each is a time or a size.
CHECKED: tuple[tuple[str, str], ...] = tuple(
    item for size in SIZES for item in (
        (f"{size}.steady.p95_ms", "time"), (f"{size}.steady.p99_ms", "time"),
        *((f"{size}.burst_{n}.p95_ms", "time") for n in SUBSCRIBERS),
        *((f"{size}.burst_{n}.lag_p99_ms", "time") for n in SUBSCRIBERS),
        (f"{size}.burst_10.bytes_per_revision", "bytes"),
        (f"{size}.reconnect.ms", "time"), (f"{size}.reconnect.lag_max_ms", "time"), (f"{size}.reconnect.bytes", "bytes")))

MEASURED, COMPARED, EXCEEDED, MISSING, INVALID = "measured", "compared", "exceeded", "missing", "invalid"
EXIT_CODES = {MEASURED: 0, COMPARED: 0, EXCEEDED: 1, MISSING: 2, INVALID: 2}


class BudgetsError(ValueError):
    """A budgets file that cannot be compared, with the reason in words."""


@dataclass(frozen=True)
class Verdict:
    """What a run concludes: its status, the budgets it was compared with and what to say."""

    status: str
    detail: str
    budgets: dict[str, Any] | None = None
    over: tuple[str, ...] = ()

    @property
    def code(self) -> int:
        """The exit code of the run."""
        return EXIT_CODES[self.status]


def figure(report: dict[str, Any], path: str) -> float:
    """One figure of a report, by its dotted path."""
    value: Any = report
    for part in path.split("."):
        value = value[part]
    return float(value)


def budgets_from(reports: list[dict[str, Any]], machine: str, home_assistant: str, python: str) -> dict[str, Any]:
    """Budgets from several runs on one machine: the highest value with its margin."""
    limits: dict[str, float] = {}
    for path, kind in CHECKED:
        highest = max(figure(report, path) for report in reports)
        limits[path] = (round(max(highest * TIME_MARGIN, highest + TIME_FLOOR_MS), 2) if kind == "time"
                        else round(highest * BYTES_MARGIN))
    return {"machine": machine, "home_assistant": home_assistant, "python": python,
            "runs": len(reports), "budgets": limits}


def read_budgets(path: Path) -> dict[str, Any]:
    """The budgets of a file, or why it cannot be compared.

    Every checked figure must have a budget, a positive number, and the file may hold no
    other figure: a file that lacks one would compare fewer figures than the bench checks,
    and one that holds another was calibrated for a bench that measured something else.
    """
    try:
        document = json.loads(path.read_text())
    except (OSError, UnicodeDecodeError):
        raise BudgetsError("the file cannot be read") from None
    except json.JSONDecodeError:
        raise BudgetsError("the file is not a JSON document") from None
    limits = document.get("budgets") if isinstance(document, dict) else None
    if not isinstance(limits, dict):
        raise BudgetsError("the file holds no budgets")
    expected = [path for path, _ in CHECKED]
    lacking = [path for path in expected if path not in limits]
    if lacking:
        raise BudgetsError(f"{len(lacking)} checked figure(s) have no budget, {lacking[0]} first")
    unknown = sorted(set(limits) - set(expected))
    if unknown:
        raise BudgetsError(f"{len(unknown)} budget(s) are for figures the bench no longer checks, {unknown[0]} first")
    for name in expected:
        limit = limits[name]
        if isinstance(limit, bool) or not isinstance(limit, (int, float)) or not math.isfinite(limit) or limit <= 0:
            raise BudgetsError(f"the budget of {name} is not a positive number")
    return document


def exceeded(report: dict[str, Any], budgets: dict[str, Any]) -> list[str]:
    """The checked figures above their budget, worded for the log."""
    return [f"{path}: {figure(report, path)} > {limit}" for path, limit in budgets["budgets"].items()
            if figure(report, path) > limit]


def judge(report: dict[str, Any], budgets_path: Path | None, required: bool) -> Verdict:
    """What a run concludes from its report and the budgets it was given."""
    if budgets_path is None:
        return Verdict(MEASURED, "Measured only: no budgets were asked for. Nothing was compared.")
    if not budgets_path.is_file():
        if required:
            return Verdict(MISSING, f"Not compared: this run requires budgets and {budgets_path} is missing. "
                                    "Calibrate the machine and commit its budgets.")
        return Verdict(MEASURED, f"Measured only: this machine has no budgets ({budgets_path}). Nothing was compared.")
    try:
        budgets = read_budgets(budgets_path)
    except BudgetsError as error:
        return Verdict(INVALID, f"Not compared: {budgets_path} cannot be compared ({error}). Calibrate the machine again.")
    machine = budgets.get("machine", "this machine")
    over = tuple(exceeded(report, budgets))
    if over:
        return Verdict(EXCEEDED, f"Compared with the budgets of {machine}: {len(over)} of {len(CHECKED)} "
                                 "figures exceed their budget.", budgets, over)
    return Verdict(COMPARED, f"Compared with the budgets of {machine}: {len(CHECKED)} figures, all within budget.", budgets)


def summary(verdict: Verdict, report: dict[str, Any], home_assistant: str) -> str:
    """The Markdown summary of a run: what it concluded, then each checked figure."""
    lines = ["### Load bench", "", f"**{verdict.detail}**", ""]
    budgets = verdict.budgets
    if budgets is not None:
        calibrated = budgets.get("home_assistant")
        lines.append(f"Budgets calibrated on Home Assistant {calibrated} over {budgets.get('runs')} run(s); "
                     f"this run measured Home Assistant {home_assistant}.")
        if calibrated != home_assistant:
            lines.append("The two versions differ: calibrate again if the figures moved for that reason.")
        lines.append("")
    limits = budgets["budgets"] if budgets is not None else {}
    lines += ["| Figure | Measured | Budget | |", "| --- | ---: | ---: | --- |"]
    for path, _ in CHECKED:
        measured = figure(report, path)
        limit = limits.get(path)
        mark = "" if limit is None else ("over" if measured > limit else "within")
        lines.append(f"| `{path}` | {measured:g} | {'' if limit is None else format(limit, 'g')} | {mark} |")
    return "\n".join(lines) + "\n"


def calibration_summary(budgets: dict[str, Any]) -> str:
    """The Markdown summary of a calibration: whose budgets, from how many runs, and each one."""
    lines = ["### Load bench", "",
             f"**Calibrated: budgets of {budgets['machine']} from {budgets['runs']} run(s) on Home Assistant "
             f"{budgets['home_assistant']}. Nothing was compared.**", "",
             "| Figure | Budget |", "| --- | ---: |"]
    lines += [f"| `{path}` | {budgets['budgets'][path]:g} |" for path, _ in CHECKED]
    return "\n".join(lines) + "\n"
