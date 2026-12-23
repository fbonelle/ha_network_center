"""Which release moves the ``latest`` tag of the listener image.

Publication pushes the qualified image under its version, and under ``latest`` only when
that version is the highest one released. The comparison is one shell function of the
release workflow; it is run here as the workflow writes it.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from unittest import TestCase

WORKFLOW = Path(__file__).resolve().parent.parent / ".github" / "workflows" / "release.yml"


def highest(tags: list[str]) -> str:
    found = re.search(r"^\s*(highest_released\(\) \{.*\})\s*$", WORKFLOW.read_text(encoding="utf-8"), re.MULTILINE)
    assert found is not None, "the release workflow no longer defines highest_released"
    # As GitHub runs a step: any failing command of a pipeline fails it.
    done = subprocess.run(["bash", "-eo", "pipefail", "-c", f"{found[1]}; highest_released"], input="\n".join(tags) + "\n",
                          capture_output=True, text=True, check=True)
    return done.stdout.strip()


class LatestTagTests(TestCase):
    def test_the_highest_version_is_read_number_by_number(self):
        self.assertEqual(highest(["2026.12.3.9", "2026.12.3.10", "2026.12.2.3"]), "2026.12.3.10", "10 comes after 9")
        self.assertEqual(highest(["2026.12.3.11", "2027.1.0.1", "2026.12.4.1"]), "2027.1.0.1")

    def test_an_older_series_published_later_is_not_the_highest(self):
        released = ["2026.12.3.11", "2026.11.4.7"]
        self.assertNotEqual(highest(released), "2026.11.4.7", "latest stays on the newer series")

    def test_a_tag_that_is_no_four_part_version_is_left_out(self):
        self.assertEqual(highest(["v9999", "nightly", "2026.12.3.10-rc1", "2026.12.3.10"]), "2026.12.3.10")
        self.assertEqual(highest(["nightly"]), "", "no version released: nothing is the highest, and latest does not move")

    def test_the_workflow_pushes_latest_only_for_the_highest_version(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertRegex(text, r'if \[ "\$highest" = "\$VERSION" \]; then\n\s+docker tag "\$IMAGE:\$VERSION" "\$IMAGE:latest"\n\s+docker push "\$IMAGE:latest"')
        self.assertLess(text.index('docker push "$IMAGE:$VERSION"'), text.index('docker push "$IMAGE:latest"'), "the version first")
