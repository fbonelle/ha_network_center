"""Entry point: ``python -m hnc_agent`` runs the agent.

``python -m hnc_agent health`` is the container check, and ``python -m hnc_agent remove``
clears from the broker everything an agent taken out of service retained there.
"""

from __future__ import annotations

import sys


def main() -> int:
    """Answer the container check, or run the command asked for.

    Docker asks the check twice a minute, in a process of its own: it imports nothing of the
    service, whose libraries take ten times as long to load as the check itself.
    """
    if sys.argv[1:] == ["health"]:
        from .core.health import check

        return check()
    from .commands import run

    return run(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
