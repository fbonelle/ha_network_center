"""What an administrator decided of each agent, kept in the options of the entry.

An agent keeps what it is asked on its own side too; the options are what holds: an agent
installed again finds its settings back, and the full backup carries them. An agent nobody
ever set has no entry here, and works as it says it does.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, TypedDict

from ..probes.names import readable
from .messages import ASK_EVERY, FUNCTIONS, SETTING_BOUNDS, is_agent_id, read_values

# The option that keeps the settings, by agent.
AGENTS = "agents"
# Agents kept at most: beyond, an identifier is no agent of a home.
AGENTS_LIMIT = 32
# Equipment the ping of one agent follows at most, as the contract bounds it.
FOLLOWED_LIMIT = 64
# The characters of the name given to an agent at most.
NAME_LIMIT = 64
# The settings decided agent by agent, with their bounds: how often the devices are asked who they are is
# the interrogation cycle, one for the whole network.
DECIDED_BOUNDS = {key: bounds for key, bounds in SETTING_BOUNDS.items() if key != ASK_EVERY}


class AgentSettings(TypedDict, total=False):
    """The settings of one agent; an absent field was never decided."""

    # The functions to run.
    functions: list[str]
    # The equipment whose presence its ping follows, by record.
    followed: list[str]
    # The name Network Center shows it by; absent, the agent has the one of its own.
    name: str
    # The settings that are not those of its own: the level of its log, and ``DECIDED_BOUNDS``.
    values: dict[str, str | int]


def read_settings(options: Mapping[str, Any]) -> dict[str, AgentSettings]:
    """The settings of every agent, each field read on its own: what cannot be read was never decided."""
    stored = options.get(AGENTS)
    found: dict[str, AgentSettings] = {}
    for agent_id, raw in stored.items() if isinstance(stored, Mapping) else ():
        if not is_agent_id(agent_id) or not isinstance(raw, Mapping) or len(found) >= AGENTS_LIMIT:
            continue
        settings = AgentSettings()
        if isinstance(raw.get("functions"), (list, tuple)):
            settings["functions"] = [key for key in FUNCTIONS if key in raw["functions"]]
        if isinstance(raw.get("followed"), (list, tuple)):
            settings["followed"] = list(dict.fromkeys(item for item in raw["followed"] if isinstance(item, str)))
        if isinstance(raw.get("name"), str) and (name := readable(raw["name"].strip())[:NAME_LIMIT].strip()):
            settings["name"] = name
        if values := {key: value for key, value in read_values(raw.get("values")).items() if key != ASK_EVERY}:
            settings["values"] = values
        found[agent_id] = settings
    return found


def with_settings(options: Mapping[str, Any], agent_id: str, **changed: Any) -> dict[str, Any]:
    """The options once some settings of an agent are decided; one that is None goes back to what the agent has of its own."""
    agents = {key: dict(value) for key, value in read_settings(options).items()}
    agents[agent_id] = {key: value for key, value in {**agents.get(agent_id, {}), **changed}.items() if value is not None}
    return {**options, AGENTS: agents}


def without_agent(options: Mapping[str, Any], agent_id: str) -> dict[str, Any]:
    """The options once an agent is removed."""
    agents = {key: value for key, value in read_settings(options).items() if key != agent_id}
    return {**{key: value for key, value in options.items() if key != AGENTS}, **({AGENTS: agents} if agents else {})}


def with_followed(options: Mapping[str, Any], heir: Callable[[str], str | None]) -> dict[str, dict[str, Any]]:
    """The settings of every agent once the records changed: ``heir`` gives the record that stands for a followed one, or none."""
    found: dict[str, dict[str, Any]] = {}
    for agent_id, settings in read_settings(options).items():
        found[agent_id] = {**settings}
        if "followed" in settings:
            found[agent_id]["followed"] = list(dict.fromkeys(kept for node_id in settings["followed"] if (kept := heir(node_id)) is not None))
    return found
