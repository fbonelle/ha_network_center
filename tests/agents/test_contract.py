"""The contract of the agents: its page, its schema and what Network Center reads say the same thing."""

from __future__ import annotations

import json
import re
from pathlib import Path
from unittest import TestCase

import jsonschema

from custom_components.ha_network_center.agents.messages import DEVICES_LIMIT, FACTS, FUNCTIONS, REASONS, STATES, read_asked, read_found, read_info

ROOT = Path(__file__).resolve().parents[2]
PAGE = (ROOT / "docs/agent-contract.md").read_text(encoding="utf-8")
SCHEMA = json.loads((ROOT / "agent/agent.schema.json").read_text(encoding="utf-8"))
EXAMPLES = dict(re.findall(r"<!-- example: (\S+) -->\n```json\n(.*?)```", PAGE, re.DOTALL))
NOW = 1_767_002_500.0


class ContractTest(TestCase):
    def test_every_example_follows_the_schema(self):
        self.assertEqual(set(EXAMPLES), {"config", "info", "kept", *(f"found/{key}" for key in FUNCTIONS if key != "wifi")})
        for name, example in EXAMPLES.items():
            with self.subTest(name):
                definition = "#/$defs/" + name.replace("/", "~1")
                jsonschema.Draft202012Validator({"$defs": SCHEMA["$defs"], "$ref": definition}, format_checker=jsonschema.FormatChecker()).validate(json.loads(example))

    def test_every_example_is_read_whole(self):
        info = read_info(EXAMPLES["info"].encode(), NOW)
        self.assertEqual((info.name, info.encrypted, len(info.networks), info.listener, info.interface), ("Office agent", True, 1, "02005e00ff01", "wlan0"))
        said = json.loads(EXAMPLES["info"])["functions"]
        self.assertEqual({key: (state.state, state.reason, dict(state.figures)) for key, state in info.functions.items()},
                         {key: (raw["state"], raw.get("reason"), {field: value for field, value in raw.items() if isinstance(value, int)}) for key, raw in said.items()})
        asked = read_asked(EXAMPLES["config"].encode())
        self.assertEqual(json.loads(asked.message()), json.loads(EXAMPLES["config"]))
        for key in FACTS:
            with self.subTest(key):
                for raw, device in zip(json.loads(EXAMPLES[f"found/{key}"])["devices"], read_found(key, EXAMPLES[f"found/{key}"].encode(), NOW), strict=True):
                    read = {"ip": device.ip, "mac": device.mac, "at": device.at, **device.facts, "services": list(device.services), "alive": device.alive, "ms": device.ms}
                    self.assertEqual({field: read[field] for field in raw}, raw)

    def test_the_page_and_the_schema_name_what_is_read(self):
        def rows(title):
            part = PAGE.split(f"\n## {title}\n")[1].split("\n## ")[0]
            return set(re.findall(r"`([a-z_]+)`", " ".join(line.split("|")[1] for line in part.splitlines() if line.startswith("| `"))))

        self.assertEqual(rows("Functions"), set(FUNCTIONS))
        self.assertLessEqual(REASONS, rows("What it says of itself"))
        function = SCHEMA["$defs"]["function"]["properties"]
        self.assertEqual((set(function["reason"]["enum"]), function["state"]["enum"]), (REASONS, list(STATES)))
        for key, facts in FACTS.items():
            devices = SCHEMA["$defs"][f"found/{key}"]["properties"]["devices"]
            self.assertEqual(devices["maxItems"], DEVICES_LIMIT)
            self.assertEqual(set(devices["items"]["properties"]) - {"ip", "mac", "at", "services", "alive", "ms"}, set(facts), key)
            self.assertLessEqual(set(devices["items"]["properties"]), rows("What it found") | {"ip", "mac", "at"})
