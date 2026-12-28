"""How the agent's image is published: which release moves ``latest``, and what the image says of itself.

Publication pushes the qualified image under its version, and under ``latest`` only when
that version is the highest one released. What the labels of the image say is said of the
list of its processors too, the only place where GitHub reads the description of an image
made for several. Both are one shell function of the release workflow; they are run here
as the workflow writes them.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "release.yml"


def run(function: str, given: str) -> str:
    """What a shell function of the release workflow answers."""
    found = re.search(rf"^\s*({function}\(\) \{{.*\}})\s*$", WORKFLOW.read_text(encoding="utf-8"), re.MULTILINE)
    assert found is not None, f"the release workflow no longer defines {function}"
    # As GitHub runs a step: any failing command of a pipeline fails it.
    return subprocess.run(["bash", "-eo", "pipefail", "-c", f"{found[1]}; {function}"], input=given,
                          capture_output=True, text=True, check=True).stdout.strip()


def highest(tags: list[str]) -> str:
    return run("highest_released", "\n".join(tags) + "\n")


def labels() -> dict[str, str]:
    """What the image says of itself, as its Dockerfile writes it."""
    return dict(re.findall(r'(org\.opencontainers\.image\.\w+)="([^"]*)"', (ROOT / "agent" / "Dockerfile").read_text(encoding="utf-8")))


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
        self.assertRegex(text, r'if \[ "\$highest" = "\$VERSION" \]; then\n\s+docker buildx imagetools create --tag "\$IMAGE:latest" "\$IMAGE@\$digest"')
        self.assertLess(text.index('--tag "$IMAGE:$VERSION"'), text.index('--tag "$IMAGE:latest"'), "the version first")


class DescribedImageTests(TestCase):
    def test_what_the_labels_say_is_said_of_the_list_of_processors(self):
        said = run("index_annotations", json.dumps({**labels(), "maintainer": "somebody"})).splitlines()
        self.assertEqual(said[::2], ["--annotation"] * len(labels()), "one option each, and nothing of a label that is not a standard one")
        self.assertEqual({one.removeprefix("index:").partition("=")[::2] for one in said[1::2]}, set(labels().items()))

    def test_the_image_has_a_description_github_can_show(self):
        description = labels()["org.opencontainers.image.description"]
        self.assertIn("Home Assistant", description)
        self.assertLessEqual(len(description), 512, "GitHub shows no longer one")

    def test_an_image_that_takes_no_description_is_refused_when_it_is_built(self):
        agent = (ROOT / ".github" / "workflows" / "agent.yml").read_text(encoding="utf-8")
        self.assertIn("--output type=image,oci-mediatypes=true", agent)
        self.assertLess(agent.index("== application/vnd.oci.image.manifest.v1+json ]]"), agent.index("actions/upload-artifact"), "before it is kept for a release")
        for workflow in (agent, WORKFLOW.read_text(encoding="utf-8")):
            self.assertIn("run: scripts/containerd_image_store.sh", workflow, "built and pushed from the same kind of store")
