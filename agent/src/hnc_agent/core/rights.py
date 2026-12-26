"""The rights Docker gives the agent, as the kernel holds them for this process."""

from __future__ import annotations

from pathlib import Path

# Two capabilities, as bits of the effective set (linux/capability.h): to drive a network
# interface, and to read raw frames.
NET_ADMIN, NET_RAW = 1 << 12, 1 << 13
STATUS = Path("/proc/self/status")


def holds(wanted: int) -> bool:
    """Whether this process holds every capability of ``wanted``; yes when nobody can tell."""
    try:
        line = next(line for line in STATUS.read_text(encoding="ascii").splitlines() if line.startswith("CapEff:"))
        held = int(line.split()[1], 16)
    except (OSError, StopIteration, ValueError, IndexError):
        return True
    return held & wanted == wanted
