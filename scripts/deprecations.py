"""List what Home Assistant and the directly imported libraries report as deprecated.

Two sources count, and nothing else:

* what Home Assistant attributes to this integration: its reports of deprecated use, which
  name the integration and say when the use stops working;
* what a library the integration imports itself reports when the integration calls it: a
  Python deprecation warning raised at a line of the integration, and an npm package named
  in ``frontend/package.json`` that its registry marks as deprecated.

Warnings raised inside Home Assistant or inside a library on its own account, packages that
are only out of date, and dependencies of dependencies are not listed: the first belong to
their authors, the others are followed by the dependency updates.

Usage:
  deprecations.py collect-python --out FILE   run the unit tests and the Home Assistant test
                                              on the installed Core and write what was reported
  deprecations.py collect-npm [--registry] --out FILE
                                              read the direct npm dependencies, and ask the
                                              registry about each when --registry is given
  deprecations.py render --core VERSION --target VERSION --count FILE [--status FILE] REPORT...
                                              print the issue text, write the number of findings
                                              and, with --status, what the inventory concludes:
                                              ``clear``, ``reported`` or ``incomplete``
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import runpy
import subprocess
import sys
import unittest
import warnings
from pathlib import Path
from typing import Any

DOMAIN = "ha_network_center"
ROOT = Path(__file__).resolve().parents[1]
OWN_CODE = str(ROOT / "custom_components" / DOMAIN) + os.sep
MARKER = "<!-- network-center-deprecations -->"
# How Home Assistant words a deprecated use it attributes to an integration.
CORE_WORDING = re.compile(r"deprecat|will stop working|stop working in|will be removed", re.IGNORECASE)
DEPRECATION_WARNINGS = (DeprecationWarning, PendingDeprecationWarning, FutureWarning)


def core_report(message: str) -> str | None:
    """The text of a Home Assistant log line when it reports a deprecated use by this integration."""
    if DOMAIN in message and CORE_WORDING.search(message):
        return " ".join(message.split())[:600]
    return None


def library_report(message: object, category: type[Warning], filename: str, lineno: int) -> tuple[str, str] | None:
    """The text and place of a deprecation warning raised at a line of this integration."""
    if not issubclass(category, DEPRECATION_WARNINGS) or not os.path.abspath(filename).startswith(OWN_CODE):
        return None
    place = f"{Path(os.path.abspath(filename)).relative_to(ROOT).as_posix()}:{lineno}"
    return f"{category.__name__}: {' '.join(str(message).split())[:400]}", place


class Findings:
    """What was reported, once each."""

    def __init__(self) -> None:
        self.items: dict[tuple[str, str, str], dict[str, str]] = {}

    def add(self, kind: str, text: str, where: str = "") -> None:
        self.items.setdefault((kind, text, where), {"kind": kind, "text": text, "where": where})

    def listed(self) -> list[dict[str, str]]:
        return [self.items[key] for key in sorted(self.items)]


def listen(findings: Findings) -> None:
    """Record Home Assistant's reports and the deprecation warnings raised from this integration."""

    class CoreReports(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            if text := core_report(record.getMessage()):
                findings.add("home_assistant", text)

    logging.getLogger("homeassistant").addHandler(CoreReports(logging.WARNING))

    def show(message: Any, category: type[Warning], filename: str, lineno: int, file: Any = None, line: Any = None) -> None:
        if report := library_report(message, category, filename, lineno):
            findings.add("library", *report)

    warnings.showwarning = show
    warnings.simplefilter("always")


def _run_part(part: str, out: Path) -> None:
    """One part of the Python inventory, in a process of its own: the unit tests, or the Home Assistant test."""
    findings = Findings()
    listen(findings)
    passed = False
    try:
        if part == "tests":
            suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"))
            passed = unittest.TextTestRunner(stream=sys.stderr, verbosity=0, warnings="always").run(suite).wasSuccessful()
        else:
            runpy.run_path(str(ROOT / "scripts" / "smoke_ha.py"), run_name="__main__")
            passed = True
    except (Exception, SystemExit) as error:  # noqa: BLE001 - a failed check is reported, the inventory goes on
        print(f"deprecations: the {part} part stopped: {type(error).__name__}", file=sys.stderr)
    out.write_text(json.dumps({"findings": findings.listed(), "checks": {part: passed}}), encoding="utf-8")


def collect_python(out: Path) -> None:
    """Run the unit tests and the Home Assistant test on the installed Core, each in its own process."""
    merged: dict[str, Any] = {"findings": [], "checks": {}}
    for part in ("tests", "smoke"):
        partial = out.with_name(f"{out.stem}-{part}.json")
        partial.unlink(missing_ok=True)
        subprocess.run([sys.executable, __file__, "part", part, "--out", str(partial)], cwd=ROOT, check=False,
                       stdout=sys.stderr, env={**os.environ, "PYTHONPATH": str(ROOT)})
        if partial.exists():
            result = json.loads(partial.read_text(encoding="utf-8"))
            merged["findings"].extend(result["findings"])
            merged["checks"].update(result["checks"])
            partial.unlink()
        else:
            merged["checks"][part] = False
    out.write_text(json.dumps(merged, indent=2), encoding="utf-8")


def npm_findings(package: dict[str, Any], lock: dict[str, Any], notices: dict[str, str]) -> list[dict[str, str]]:
    """The direct npm dependencies their registry, or else the lock file, marks as deprecated."""
    found = []
    direct = {**package.get("dependencies", {}), **package.get("devDependencies", {})}
    for name in sorted(direct):
        entry = lock.get("packages", {}).get(f"node_modules/{name}", {})
        version = entry.get("version", direct[name])
        notice = notices.get(name) or entry.get("deprecated")
        if notice:
            found.append({"kind": "library", "text": f"npm package {name}@{version} is deprecated: {' '.join(str(notice).split())[:400]}",
                          "where": "frontend/package.json"})
    return found


def collect_npm(out: Path, registry: bool) -> None:
    package = json.loads((ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))
    lock = json.loads((ROOT / "frontend" / "package-lock.json").read_text(encoding="utf-8"))
    notices: dict[str, str] = {}
    asked = True
    for name in sorted({**package.get("dependencies", {}), **package.get("devDependencies", {})}) if registry else ():
        version = lock.get("packages", {}).get(f"node_modules/{name}", {}).get("version")
        if not version:
            continue
        try:
            answer = subprocess.run(["npm", "view", f"{name}@{version}", "deprecated", "--json"], capture_output=True,
                                    text=True, timeout=120, check=True).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            asked = False
            continue
        if answer:
            notices[name] = str(json.loads(answer))
    out.write_text(json.dumps({"findings": npm_findings(package, lock, notices),
                               "checks": {"npm_registry": asked} if registry else {}}, indent=2), encoding="utf-8")


def status(count: int, stopped: list[str]) -> str:
    """What an inventory concludes: something is reported, a check did not finish, or nothing is.

    An inventory that could not finish proves nothing: it keeps the issue open as a finding does.
    """
    if count:
        return "reported"
    return "incomplete" if stopped else "clear"


def render(reports: list[dict[str, Any]], core: str, target: str) -> tuple[str, int, list[str]]:
    """The issue text for these reports, the number of findings it lists and the checks that did not finish."""
    findings: dict[tuple[str, str, str], dict[str, str]] = {}
    checks: dict[str, bool] = {}
    for report in reports:
        for item in report.get("findings", []):
            findings.setdefault((item["kind"], item["text"], item.get("where", "")), item)
        checks.update(report.get("checks", {}))
    lines = [MARKER, "", f"Checked on Home Assistant Core **{core}**"
             + ("." if core == target else f"; the integration is qualified on **{target}**."), ""]
    titles = {"home_assistant": "Reported by Home Assistant", "library": "Reported by the libraries the integration imports"}
    for kind, title in titles.items():
        items = [item for key, item in sorted(findings.items()) if key[0] == kind]
        if items:
            lines += [f"## {title}", ""]
            lines += [f"- {item['text']}" + (f" (`{item['where']}`)" if item.get("where") else "") for item in items]
            lines.append("")
    stopped = [name for name, passed in sorted(checks.items()) if not passed]
    names = {"tests": "the unit tests", "smoke": "the Home Assistant test", "npm_registry": "the npm registry"}
    if stopped:
        lines += ["## Incomplete inventory", "",
                  "These checks did not finish on this Core, so the list above may be incomplete: "
                  + ", ".join(names.get(name, name) for name in stopped) + ". "
                  "The issue stays open until they finish with nothing reported.", ""]
    lines += ["---", "",
              "The **Track deprecations** workflow keeps this issue: it rewrites it each day, closes it when nothing "
              "is reported any more and reopens it if something comes back, so closing it by hand does not last. "
              "While it is open, the first version for a new Home Assistant Core series is not qualified."]
    return "\n".join(lines) + "\n", len(findings), stopped


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    python = commands.add_parser("collect-python")
    python.add_argument("--out", type=Path, required=True)
    part = commands.add_parser("part")
    part.add_argument("part", choices=("tests", "smoke"))
    part.add_argument("--out", type=Path, required=True)
    npm = commands.add_parser("collect-npm")
    npm.add_argument("--registry", action="store_true")
    npm.add_argument("--out", type=Path, required=True)
    issue = commands.add_parser("render")
    issue.add_argument("--core", required=True)
    issue.add_argument("--target", required=True)
    issue.add_argument("--count", type=Path, required=True)
    issue.add_argument("--status", type=Path)
    issue.add_argument("reports", type=Path, nargs="+")
    args = parser.parse_args()
    if args.command == "collect-python":
        collect_python(args.out)
    elif args.command == "part":
        _run_part(args.part, args.out)
    elif args.command == "collect-npm":
        collect_npm(args.out, args.registry)
    else:
        text, count, stopped = render([json.loads(path.read_text(encoding="utf-8")) for path in args.reports],
                                      args.core, args.target)
        args.count.write_text(str(count), encoding="utf-8")
        if args.status:
            args.status.write_text(status(count, stopped), encoding="utf-8")
        sys.stdout.write(text)


if __name__ == "__main__":
    main()
